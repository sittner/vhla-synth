#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The HyperRAM block's simulation gates (hdl/hyperram/README.md 2). Runs the elaborated GHDL benches in the work
directory and judges their RESULT lines.

  gates.py WORKDIR quick     the bench once (every scenario, a 300-access soak): about 20 s
  gates.py WORKDIR full      the bench at three tCKD settings (1 - 7 ns per transaction, 1 ns, 7 ns; the full soak),
                             the board test's sequencer with the host judge
Prints one line per run and the verdict line "gate hyperram: ..."; exit status 1 on any wrong verdict.
"""
import os
import subprocess
import sys
import time

GHDL = os.environ.get('GHDL', 'ghdl')
HERE = os.path.dirname(os.path.abspath(__file__))


def run(w, unit, gen, log):
    t = time.time()
    p = subprocess.run([GHDL, '-r', '--std=08', '--workdir=.', unit] + [f'-g{g}' for g in gen],
                       cwd=w, capture_output=True, text=True)
    out = p.stdout + p.stderr
    open(os.path.join(w, log), 'w').write(out)
    res = [ln for ln in out.splitlines() if ln.startswith('RESULT')]
    return (res[-1] if res else 'RESULT none'), time.time() - t, out


def main(a):
    w, mode = a[0], a[1]
    bad = 0
    t0 = time.time()
    if mode == 'quick':
        r, dt, out = run(w, 'tb_hyperram', ['N_SOAK=300'], 'quick.log')
        for ln in out.splitlines():
            if ln[:1].isalpha() and not ln.startswith(('alone', 'pins')):
                print(ln)
        ok = r == 'RESULT PASS'
        bad += not ok
        print(f'gate hyperram quick: {"PASS" if ok else "FAIL"} ({dt:.0f} s)')
        sys.exit(1 if bad else 0)
    runs = [('bench, tCKD 1 - 7 ns', []), ('bench, tCKD 1 ns', ['TCKD_MAX=1000']),
            ('bench, tCKD 7 ns', ['TCKD_MIN=7000'])]
    for i, (name, gen) in enumerate(runs):
        r, dt, out = run(w, 'tb_hyperram', gen, f'full{i}.log')
        ok = r == 'RESULT PASS'
        bad += not ok
        print(f'{name}: {r} ({dt:.0f} s)')
        if i == 0:
            for ln in out.splitlines():
                if ln[:1].isalpha() and not ln.startswith('RESULT'):
                    print('  ' + ln)
    r, dt, out = run(w, 'tb_memtest', [], 'memtest.log')
    j = subprocess.run([sys.executable, os.path.join(HERE, '..', 'board', 'tools', 'hrtest.py'), '--file',
                        os.path.join(w, 'memtest.log.txt')], capture_output=True, text=True)
    ok = j.returncode == 0
    bad += not ok
    print(f'board sequencer (memtest, shrunk) + hrtest.py: {j.stdout.strip().splitlines()[-1] if j.stdout.strip() else "no output"} '
          f'({dt:.0f} s)')
    if not ok:
        print(j.stdout)
    print(f'gate hyperram full: {"PASS" if not bad else f"FAIL ({bad})"} ({time.time() - t0:.0f} s)')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main(sys.argv[1:])
