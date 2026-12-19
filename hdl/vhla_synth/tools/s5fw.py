#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The runner and judge of the full design's firmware bench (hdl/vhla_synth/README.md 7.2; make check-hdl-synth-fw).

  s5fw.py run [--us N]        run build/hdl/vhla_synth/fw/tb_s5fw (hdl/vhla_synth/tools/build_fw.sh builds it) for N us of
                              simulated time (default 330 000: the firmware's start to its first key scans, 296 ms), then
                              judge its debug stream
  s5fw.py judge FILE          judge a stream the bench wrote (one byte per line), e.g. one run on the computing host

What it judges (prints one line per check, then "s5fw: N / N checks passed"):
  - the stream: no decode error, no framing error, no lost record (OVF), the START of the firmware's run (the second
    rst end, boot 0, settings 00H, the bench's build identity 5F5F5F5FH), no frame-phase error;
  - against the emulator run of the same time (no MIDI, the tone RAM all FFH, AN1 = AN2 = 99H; 10 % longer, so that a design
    a few % faster still ends inside it): per device the design's events are a prefix of the emulator's, as sequences
    of their data (reverb words, chorus writes, LCD bytes, tone RAM writes, P0's output bits 0-4; the LA32 as the values
    each register took, without the time-sampled ones: the order of the main code's and la32_int's writes depends on
    when the LA32's interrupts fall, hdl/vhla_synth/README.md 6.4); the raw LA32 sequence is printed; the times
    differ (the emulator's cycle mode is not the core: hdl/vhla_synth/README.md 6.4) and are printed, not judged;
  - every BLK record against the chain's reference fed with the design's own writes (s5ref.judge_blocks: exact).

The EPROM image: the environment's EPROM, the variable build_fw.sh builds the bench's EPROM packages from (default
s5ref.EPROM, the stock v1.02): the bench's HyperRAM part (its 0000-1FFF) and the emulator's reference take the same image
as the bench was built with."""
import argparse
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s5dbg  # noqa: E402
import s5ref  # noqa: E402

W = os.path.join(ROOT, 'build', 'hdl', 'vhla_synth', 'fw')
BENCH_ID = 0x5F5F5F5F
EPROM = os.environ.get('EPROM') or s5ref.EPROM               # build_fw.sh's variable: one image for the bench and its judge


def run_bench(us):
    out = os.path.join(W, f'fw{us}.txt')
    subprocess.run([os.path.join(W, 'tb_s5fw'), f'-gSIM_US={us}', f'-gOUTF={out}', f'-gEPROMF={EPROM}',
                    f'-gPCMAF={s5ref.PCM[0]}', f'-gPCMBF={s5ref.PCM[1]}', '--ieee-asserts=disable'],
                   check=True, stdout=subprocess.DEVNULL, cwd=W)
    return out


def judge(path):
    n_ok = n_all = 0

    def check(cond, text):
        nonlocal n_ok, n_all
        n_all += 1
        n_ok += bool(cond)
        print(f'  {"pass" if cond else "FAIL"}: {text}')
    lines = [ln.strip() for ln in open(path)]
    framing = sum(1 for ln in lines if ln == 'framing')
    end = next((ln for ln in lines if ln.startswith('end')), '')
    data = bytes(int(ln) for ln in lines if ln.isdigit())
    recs, errs = s5dbg.decode(data)
    check(not errs and framing == 0 and end, f'the stream: {len(data)} bytes, {len(recs)} records, decode errors '
          f'{[e for p, e in errs[:2]]}, {framing} framing errors; bench: {end}')
    check('hr_violations 0' in end, 'the HyperRAM model saw no protocol violation')
    run = s5ref.last_run(recs)
    starts = [(r.nrst, r.boot, r.settings, r.build) for r in recs if r.kind == 'START']
    check(run is not None and run[0].nrst == 2 and run[0].settings == 0 and run[0].build == BENCH_ID,
          f'the START records (nrst, boot, settings, build): {[(a, b, c, hex(d)) for a, b, c, d in starts]}')
    if run is None:
        print(f's5fw: {n_ok} / {n_all} checks passed')
        return False
    dmg = s5dbg.damage(data, recs, errs, run)
    check(not any(r.kind == 'OVF' for r in recs) and not dmg, f'no record lost ({[r.lost for r in recs if r.kind == "OVF"]}); '
          f'the blocks\' byte CRC32 equal to the bytes ({[t for p, f, t in dmg[:2]]})')
    timed = [r for r in run if s5dbg.TYPES[s5dbg.BYNAME[r.kind]][3]]
    last = max((r.frame for r in timed), default=0)
    secs = (last + 1) / 32000
    print(f'  the firmware ran {secs * 1000:.1f} ms in the bench (frame {last}); the emulator runs '
          f'{secs * 1100:.1f} ms')
    dev = s5ref.design_events(run)
    print(f'  the reference: the emulator on {s5ref.image_id(EPROM)}')
    emu_lines, mo = s5ref.emulator(secs * 1.1, keep=os.path.join(W, 'emu.bus'), eprom=EPROM)
    emu = s5ref.emu_events(emu_lines)
    s5ref.compare_la32_changes(dev, emu, check)
    s5ref.compare_sequences(dev, emu, check, ('RVW', 'CHO', 'LCD', 'NV', 'P0'))
    s5ref.compare_sequences(dev, emu, lambda ok, text: print(f'  info: {text}'), ('LA32',))
    d1, d2 = s5ref.screen(dev)
    print(f'  the design\'s LCD at the end: |{d1}| / |{d2}|')
    s5ref.judge_blocks(run, check)
    print(f's5fw: {n_ok} / {n_all} checks passed')
    return n_ok == n_all


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('run', 'judge'))
    ap.add_argument('file', nargs='?')
    ap.add_argument('--us', type=int, default=330000)
    a = ap.parse_args()
    path = run_bench(a.us) if a.cmd == 'run' else a.file
    return 0 if judge(path) else 1


if __name__ == '__main__':
    sys.exit(main())
