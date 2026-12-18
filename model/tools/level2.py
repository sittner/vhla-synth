#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The level-2 aggregate (docs/checks.md "Level 2"; make check-level2 [LINES="boot vol"]).

    level2.py LINE=TARGET,TARGET ...

Runs every target of the given lines one after the other (a target named by two lines runs once), each under a time
limit (L2_TIMEOUT seconds, default 900), its output in build/level2/<target>.log, and prints one row per target:

    PASS     make exited 0
    NOT RUN  the target ended with "SKIP <target>: needs ..." and make's "Error 77" (model/tools/need.py: a private
             input is missing); never counted as a pass
    FAIL     anything else, a time-out included

Exit status: 1 if any target failed, else 77 if any was not run, else 0."""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SKIP = 77


def verdict(rc, out):
    if rc == 0:
        return 'PASS', ''
    m = re.search(r'^SKIP (\S+): needs (.*)$', out, re.M)
    if m and re.search(r'(Error|Fehler) 77\b', out):
        return 'NOT RUN', m.group(0)
    if rc == 124:
        return 'FAIL', 'time-out'
    tail = [l for l in out.splitlines() if l.strip()][-1:] or ['']
    return 'FAIL', tail[0][:150]


def main():
    lines = []
    for a in sys.argv[1:]:
        name, _, ts = a.partition('=')
        lines.append((name, [t for t in ts.split(',') if t]))
    if not lines:
        sys.exit(__doc__)
    empty = [name for name, ts in lines if not ts]
    if empty:                                # an unknown line name must not pass on nothing (LINES is space-separated)
        sys.exit('check-level2: no targets for the line(s) ' + ', '.join(empty) + ' (LINES="boot vol": names of L2_<line> in the Makefile)')
    limit = int(os.environ.get('L2_TIMEOUT', '900'))
    logd = os.path.join(ROOT, 'build', 'level2')
    os.makedirs(logd, exist_ok=True)
    done, rows = {}, []
    env = {**os.environ, 'LC_ALL': 'C'}
    env.pop('MAKEFLAGS', None), env.pop('MAKELEVEL', None)
    for name, ts in lines:
        for t in ts:
            if t in done:
                continue
            t0 = time.time()
            log = os.path.join(logd, t + '.log')
            with open(log, 'w') as f:
                r = subprocess.run(['timeout', '-k', '10', str(limit), 'make', '--no-print-directory', t], cwd=ROOT,
                                   stdout=f, stderr=subprocess.STDOUT, env=env)
            out = open(log, errors='replace').read()
            v, why = verdict(r.returncode, out)
            done[t] = (v, time.time() - t0, why)
            rows.append((name, t))
            print(f'{v:8s} {time.time() - t0:7.0f} s  {name:12s} {t:32s} {why}', flush=True)
    n = {k: sum(1 for v in done.values() if v[0] == k) for k in ('PASS', 'NOT RUN', 'FAIL')}
    print(f'check-level2: {n["PASS"]} pass, {n["NOT RUN"]} not run, {n["FAIL"]} fail '
          f'({sum(v[1] for v in done.values()) / 60:.1f} min; logs in build/level2/)')
    sys.exit(1 if n['FAIL'] else SKIP if n['NOT RUN'] else 0)


if __name__ == '__main__':
    main()
