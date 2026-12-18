#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the audio_out testbench against the model (hdl/audio_out/README.md 2).

  python3 tbrun.py model                 gate 1: the model's own checks (model/tools/audio_out/audio_out.py checks)
  python3 tbrun.py short                 gate 2: impulse, sines 1 / 10 / 15 kHz, full-scale
                                         square, silence; 48 kHz with and without the offset, raw; strobes moved
  python3 tbrun.py volume                the volume input: fixed gains (0, 1, -9 dB, 65535, -3 dB on a square) and a gain
                                         change inside a run, each in the three modes
  python3 tbrun.py timing                gate 3: a mode change without reset (no effect), then a reset (effect);
                                         XSMT before and after boot_done; the clock periods are checked in every run

Each simulation compares the decoded I2S words with the model word for word; a run fails instead of hanging (a
time limit per run) and the simulation's memory is bounded (ulimit -v, 1.5 GB)."""
import os, struct, subprocess, sys, tempfile, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools', 'audio_out'))
import audio_out as model                                       # noqa: E402

BUILD = os.path.join(ROOT, 'build')
WORK = os.environ.get('GHDL_WORK', os.path.join(BUILD, 'hdl', 'audio_out'))
MEM_KB = 1500 * 1024
MARK = -2 ** 31


def write_stim(path, lo, up):
    a = np.empty(2 * len(lo), dtype='<i4'); a[0::2] = lo; a[1::2] = up
    a.tofile(path)


def read_out(path):
    a = np.fromfile(path, dtype='<i4')
    segs, cur = [], []
    for i in range(0, len(a) - 1, 2):
        if a[i] == MARK: segs.append(cur); cur = []
        else: cur.append((int(a[i]), int(a[i + 1])))
    segs.append(cur)
    return segs


US_PER_CLOCK = 150      # the time limit of a run: GHDL mcode takes 14-45 us per clock on the shared machine; fail, do not hang


def sim(lo, up, frames=None, work=None, timeout=None, **gen):
    """one simulation; returns (passed TB checks, decoded segments, tb output)"""
    work = work or WORK
    frames = len(lo) if frames is None else frames
    clocks = (frames + 3) * 192 * int(gen.get('BHALF', 16))
    timeout = timeout or int(clocks * US_PER_CLOCK * 1e-6) + 60
    with tempfile.TemporaryDirectory(dir=BUILD) as td:
        sp, op = os.path.join(td, 'stim.bin'), os.path.join(td, 'out.bin')
        write_stim(sp, lo, up)
        args = ['ghdl', '-r', '--std=08', f'--workdir={work}', 'tb_audio_out', f'-gSTIM={sp}', f'-gOUTF={op}',
                f'-gFRAMES={frames}'] + [f'-g{k}={v}' for k, v in gen.items()] + ['--ieee-asserts=disable-at-0']
        try:
            r = subprocess.run(['bash', '-c', f'ulimit -v {MEM_KB}; exec "$@"', 'run'] + args, cwd=work,
                               capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, [[]], f'TIMEOUT after {timeout} s'
        out = r.stdout + r.stderr
        if not os.path.exists(op): return False, [[]], out
        return r.returncode == 0 and 'TB PASS' in out, read_out(op), out


def compare(ref_l, ref_r, got, name, n=None):
    n = len(ref_l) if n is None else n
    if len(got) < n:
        return False, f'{name}: {len(got)} words decoded, {n} expected'
    for i in range(n):
        if got[i][0] != ref_l[i] or got[i][1] != ref_r[i]:
            return False, f'{name}: word {i} differs: model {ref_l[i]} {ref_r[i]}, vhdl {got[i][0]} {got[i][1]}'
    return True, f'{name}: {n} words equal'


def gains(n, raw, g1, g2=None, at=None, clk=1000):
    """the gain of each of n output words: g1, and g2 for the words loaded after clock `clk` of frame `at` (word m
    is loaded at clock 2048 m, raw 3072 m, from the end of rst; README 4.5)"""
    g = np.full(n, g1, dtype=np.int64)
    if at is not None:
        per = 3072 if raw else 2048
        m = np.arange(n)
        g[m * per > 3072 * at + clk] = g2
    return g


def case(name, lo, up, raw=False, offset=True, gain=65536, gain2=None, gain_at=None, **gen):
    """the model and the VHDL on one stimulus; returns (ok, line, words compared)"""
    lo = np.asarray(lo, dtype=np.int64); up = np.asarray(up, dtype=np.int64)
    rl, rr = model.process_unity(lo, up, raw=raw, offset=offset)
    g = gains(len(rl), raw, gain, gain2, gain_at)
    rl, rr = model.volume(rl, g), model.volume(rr, g)
    if gain != 65536 or gain_at is not None:
        gen.update(GAIN=gain)
        if gain_at is not None: gen.update(GAIN2=gain2, GAIN_AT=gain_at)
    t0 = time.time()
    ok, segs, out = sim(lo, up, MODE_RAW=int(raw), MODE_NOOFFS=int(not offset), **gen)
    if not ok:
        tail = '\n'.join(l for l in out.splitlines() if 'error' in l or 'FAIL' in l or 'TIMEOUT' in l)[:1500]
        return False, f'{name}: testbench FAIL\n{tail}', 0
    good, line = compare(rl, rr, segs[0], name)
    info = [l.split('): ')[-1] for l in out.splitlines() if 'words ' in l and 'bck periods' in l]
    if raw and good and (g == 65536).all():            # raw mode: the decoded words are the input words << 4
        good = all(segs[0][k + 1] == (int(lo[k]) << 4, int(up[k]) << 4) for k in range(len(lo)))
        line += '; = the input words << 4' if good else '; NOT the input words'
    return good, f'{line} ({time.time() - t0:.0f} s; {info[0] if info else ""})', len(rl) if good else 0


MODES = [('48k offset', False, True), ('48k no offset', False, False), ('raw', True, True)]


def short_cases():
    K = 800                                            # 25 ms per case
    imp = np.zeros(K, dtype=np.int64); imp[100] = 1 << 18
    imp_u = np.zeros(K, dtype=np.int64); imp_u[100] = -(1 << 19)
    out = [('impulse', imp, imp_u), ('silence', np.zeros(K, np.int64), np.zeros(K, np.int64))]
    for f in (1000, 10000, 15000):
        x = model.tone(f, K, (1 << 19) - 1, fade=0)    # full scale from the first word: transients included
        out.append((f'sine {f // 1000} kHz', x, -x - 1))
    sq = np.where((np.arange(K) // 160) % 2 == 0, (1 << 19) - 1, -(1 << 19)).astype(np.int64)
    out.append(('square 100 Hz', sq, -sq - 1))
    return out


def run_cases(cases, gen_extra=None, vol=None):
    allok, total, lines = True, 0, []
    for name, lo, up in cases:
        for mname, raw, off in MODES:
            ok, line, n = case(f'{name}, {mname}', lo, up, raw=raw, offset=off, **(vol or {}), **(gen_extra or {}))
            print(' ', line, flush=True)
            allok &= ok; total += n
    return allok, total


def gate_short():
    ok, n = run_cases(short_cases())
    # the contract: strobes anywhere inside their frame give the same bits (pseudo-random clocks in [0, 3060])
    rng = np.random.default_rng(7)
    x = rng.integers(-(1 << 19), 1 << 19, 800).astype(np.int64)
    ok2, n2 = run_cases([('noise, strobes at random clocks', x, x[::-1].copy())], {'L_AT': -1, 'U_AT': -1})
    ok3, n3 = run_cases([('noise, strobes at frame clock 0 / 3060', x, x[::-1].copy())], {'L_AT': 0, 'U_AT': 3060})
    ok = ok and ok2 and ok3
    print(f'gate 2 (short cases): {"pass" if ok else "FAIL"}: {n + n2 + n3} words equal')
    return ok


def gate_volume():
    """the volume (README 4.5): full-scale sine and square at fixed gains, and a gain change inside a run"""
    K = 200
    x = model.tone(1000, K, (1 << 19) - 1, fade=0)
    sq = np.where((np.arange(K) // 40) % 2 == 0, (1 << 19) - 1, -(1 << 19)).astype(np.int64)
    allok, total = True, 0
    for g in (0, 1, 23170, 65535):
        ok, n = run_cases([(f'sine 1 kHz, gain {g}', x, -x - 1)], vol={'gain': g})
        allok &= ok; total += n
    ok, n = run_cases([('square 400 Hz, gain 46341', sq, -sq - 1)], vol={'gain': 46341}); allok &= ok; total += n
    ok, n = run_cases([('sine 1 kHz, gain 65536 -> 2072 at frame 101', x, -x - 1)],
                      vol={'gain': 65536, 'gain2': 2072, 'gain_at': 101})
    allok &= ok; total += n
    print(f'volume: {"pass" if allok else "FAIL"}: {total} words equal')
    return allok


def gate_timing():
    """mode inputs inverted at frame 300 without reset: the output keeps the old mode (words = the model of the old
    mode, periods of the old mode); a reset at frame 600: from there the new mode (words = the model of the new mode
    on the frames after the reset). XSMT: boot_done at frame 2 (checked every clock)."""
    rng = np.random.default_rng(3)
    K = 900
    x = rng.integers(-(1 << 18), 1 << 18, K).astype(np.int64)
    y = model.tone(3000, K, 300000, fade=0)
    allok = True
    for raw0 in (False, True):
        ok, segs, out = sim(x, y, MODE_RAW=int(raw0), MODE_NOOFFS=0, FLIP_AT=300, RESET_AT=600)
        info = [l.split('): ')[-1] for l in out.splitlines() if 'bck periods' in l]
        if not ok or len(segs) != 2:
            print(f'  start {"raw" if raw0 else "48k"}: testbench FAIL\n' + out[-1500:]); allok = False; continue
        l1, r1 = model.process(x[:600], y[:600], raw=raw0, offset=True)
        l2, r2 = model.process(x[600:], y[600:], raw=not raw0, offset=False)
        # the reset at the start of frame 600 cuts the last slot: the words whose slot ended before it
        g1, s1 = compare(l1, r1, segs[0], 'before the reset (old mode, inputs inverted at frame 300)',
                         n=599 if raw0 else 899)
        g2, s2 = compare(l2, r2, segs[1], 'after the reset (new mode)')
        print(f'  start {"raw" if raw0 else "48k"}: {s1}; {s2}; {info[0] if info else ""}')
        allok &= g1 and g2
    print(f'gate 3: {"pass" if allok else "FAIL"}: periods exact in both modes, mode change at reset only, XSMT low '
          f'until boot_done')
    return allok


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ''
    if cmd == 'model':
        return 0 if model.checks() else 1
    if cmd == 'short': return 0 if gate_short() else 1
    if cmd == 'timing': return 0 if gate_timing() else 1
    if cmd == 'volume': return 0 if gate_volume() else 1
    sys.exit(__doc__)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
