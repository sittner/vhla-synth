#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The LA32's /INT into the CPU's INTE0, joined (hdl/vhla_synth/README.md 7.4): builds and runs
tb/tb_s5int.vhd (upd78312_chip + the LA32 core + tb/s5int.asm) and judges its log.

    s5int.py [--rtl-la32 FILE] [--keep DIR]     make check-hdl-synth-int (about 2 minutes, GHDL mcode)

The verdict, each a check:
  1. the program ran every round (ROUNDS results and its end marker);
  2. every round was answered: B's report, made again behind A's hold word, reached the handler (no time-out);
  3. /INT was never high for less than 2 CPU states (2 x 16.384 clocks) between a clear and the next report: the
     CPU's noise remover takes INTE0 once per state and needs two equal samples in a row (cpu.md 6.9, [M p.178]),
     so a shorter high level makes no edge (it can be seen only by chance of the phase from 16.4 clocks on);
  4. coverage (printed, and required): the rounds' clears fell at least once within 33 clocks in front of slot 6's
     report test (the old /INT rule's short high time), so the bench did meet the case it is for.
--rtl-la32 compiles another la32.vhd in place of hdl/la32/rtl/la32.vhd. --plant runs the planted fault: the old /INT
rule (int_n = not INTF: the pin falls in the test's clock) put back into the current la32.vhd; it must
fail with the expected diagnostic, written before any run: the first failing check is "every round answered" (rounds
hung behind a clear less than 2 states in front of the pending report's test: the board's hang)."""
import argparse
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import need                                             # noqa: E402  the inputs' places (docs/checks.md)
import cpuroot                                          # noqa: E402  the CPU tree's place
ROUNDS = 8
PLANT = ('  int_n    <= int_q;', '  int_n    <= not intf;')
PLANT_TEXT = 'the old /INT rule (int_n = not INTF)'
PLANT_DIAG = 'every round answered'
STATE = 16.384                      # clocks of 98.304 MHz per CPU state (6 MHz)
CPU_RTL = ['upd78312_dp', 'upd78312_seq', 'upd78312_biu', 'upd78312_ic', 'upd78312_sys', 'upd78312_core',
           'upd78312_periph_pkg', 'upd78312_serial', 'upd78312_ports', 'upd78312_mcu', 'upd78312_extint',
           'upd78312_tbase', 'upd78312_timer', 'upd78312_count', 'upd78312_adc', 'upd78312_chip']


def sh(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f's5int: {" ".join(cmd[:3])} failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}')
    return r.stdout


def build(work, la32_vhd):
    b = os.path.join(ROOT, 'build', 'hdl')
    img = open(os.path.join(b, 'vhla_synth', 's5int.bin'), 'rb').read()
    with open(os.path.join(work, 's5int.hex'), 'w') as f:
        f.write(''.join(f'{x:02X}\n' for x in img))
    sh(['python3', cpuroot.cpu('hdl/upd78312/tools/gen_maskrom.py'),
        os.path.join(ROOT, need.path('irom')), os.path.join(work, 'upd78312_maskrom_pkg.vhd')])
    src = [cpuroot.cpu('hdl/upd78312/rtl/upd78312_tab_pkg.vhd'), os.path.join(work, 'upd78312_maskrom_pkg.vhd')]
    src += [cpuroot.cpu('hdl/upd78312/rtl', n + '.vhd') for n in CPU_RTL]
    src += [os.path.join(ROOT, 'hdl/la32/rtl/la32_gen_pkg.vhd'), os.path.join(ROOT, 'hdl/la32/rtl/la32_pkg.vhd'), la32_vhd,
            os.path.join(ROOT, 'hdl/vhla_synth/tb/tb_s5int.vhd')]
    sh(['ghdl', '-a', '--std=08', '-frelaxed', '--workdir=' + work] + src, cwd=work)
    sh(['ghdl', '-e', '--std=08', '-frelaxed', '--workdir=' + work, 'tb_s5int'], cwd=work)


def judge(log):
    res, clears, highs, edges, sets, end = {}, [], [], [], [], None
    for ln in open(log):
        f = ln.split()
        if f[0] == 'R':
            res[int(f[1])] = int(f[2])
        elif f[0] == 'C':
            clears.append(int(f[1]))
        elif f[0] == 'H':
            highs.append((int(f[1]), int(f[2])))
        elif f[0] == 'I':
            sets.append(int(f[1]))
        elif f[0] == 'E':
            edges.append(int(f[1]))
        elif f[0] == 'END':
            end = f[1:]
    ok, first = True, None

    def check(c, text):
        nonlocal ok, first
        print(f'  {"pass" if c else "FAIL"}: {text}')
        if not c and first is None:
            first = text
        ok = ok and c
    hung = sorted(k for k, v in res.items() if v != 1)
    check(len(res) == ROUNDS and end is not None and len(end) == 1,
          f'the program ran {len(res)} of {ROUNDS} rounds and {"ended" if end and len(end) == 1 else "did not end"}')
    check(not hung, f'every round answered: {ROUNDS - len(hung)} answered, {len(hung)} hung' +
          (f' (rounds {hung[:12]})' if hung else ''))
    short = [n for t, n in highs if n < 2 * STATE]
    lo = min((n for t, n in highs), default=None)
    check(not short, f'/INT high at least 2 CPU states (33 clocks) before every fall: {len(highs)} falls, shortest high '
          f'{lo} clocks; {len(short)} shorter than 33 ({sorted(short)[:12]})')
    # coverage: the clock gap from a clear to the next report (INTF's rise), when that comes within a slot
    import bisect
    gaps = []
    for c in clears:
        i = bisect.bisect_right(sets, c)
        if i < len(sets) and sets[i] - c < 96:
            gaps.append(sets[i] - c)
    near = sorted(g for g in gaps if g < 34)
    print(f'  info: {len(clears)} clears, {len(gaps)} of them followed by a report within a slot, {len(near)} within 33 '
          f'clocks ({near[:16]}); {len(edges)} edges taken by INTE0')
    check(len(near) > 0, 'coverage: a clear fell within 33 clocks in front of the pending report\'s test')
    return ok, first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rtl-la32', default=os.path.join(ROOT, 'hdl/la32/rtl/la32.vhd'))
    ap.add_argument('--keep')
    ap.add_argument('--plant', action='store_true')
    a = ap.parse_args()
    work = os.path.abspath(a.keep) if a.keep else tempfile.mkdtemp(prefix='s5int-', dir=os.path.join(ROOT, 'build', 'hdl', 'vhla_synth'))
    os.makedirs(work, exist_ok=True)
    rtl = os.path.abspath(a.rtl_la32)
    if a.plant:
        src = open(rtl).read()
        if src.count(PLANT[0]) != 1:
            raise SystemExit(f's5int: the plant no longer applies: {PLANT[0]!r} not once in {rtl}')
        rtl = os.path.join(work, 'la32_plant.vhd')
        open(rtl, 'w').write(src.replace(*PLANT))
    build(work, rtl)
    log = os.path.join(work, 's5int.log')
    sh(['ghdl', '-r', '--std=08', '-frelaxed', '--workdir=' + work, 'tb_s5int', '-gIMG=s5int.hex', '-gLOG=' + log,
        '--ieee-asserts=disable'], cwd=work)
    print(f's5int: the LA32\'s /INT into INTE0 ({"plant: " + PLANT_TEXT if a.plant else os.path.relpath(rtl, ROOT)})')
    ok, first = judge(log)
    if a.plant:
        caught = not ok and first is not None and first.startswith(PLANT_DIAG)
        print(f's5int: plant {"caught" if caught else "MISSED"} (first failing check: {first})')
        ok = caught
    else:
        print(f's5int: {"PASS" if ok else "FAIL"}')
    if not a.keep:
        subprocess.run(['rm', '-rf', work])
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
