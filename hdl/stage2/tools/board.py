#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The verdict of a board plant of the second-stage design (hdl/stage2/README.md 7.3) and its self-test. The
stage's board gate and its plant runs are retired with the stage's bitstream (docs/checks.md).

  board.py selftest       the plants' verdicts on made-up runs (no board)
"""
import sys

# each board plant's expected diagnostic (README 7.3): the first failing check of stage2test --stop
PLANT_EXPECT = {
    1: 'no CPU read waited behind two transactions',
    2: 'one frame late (a stale capture)',
    3: 'INTE0: /INT fell',
}


def plant_verdict(f, link_before, load_ok, id_ok, rc, fails):
    want = PLANT_EXPECT[f]
    if not link_before:
        return 'inconclusive: the good design from the flash did not answer before the plant (link or board)'
    if not load_ok:
        return 'inconclusive: the plant\'s load failed'
    if not id_ok:
        return 'inconclusive: the running design\'s build identity is not the plant\'s (another bitstream)'
    if rc == 0 and not fails:
        return 'MISSED'
    if not fails:
        return f'inconclusive: stage2test failed (exit {rc}) without a failing check (a crash?)'
    if want not in fails[0]:
        return f'inconclusive: the first failing check is "{fails[0]}", expected "{want}"'
    if f == 3 and 'fell 0 times' in fails[0]:
        return 'inconclusive: the LA32\'s /INT never fell (the plant needs a fall the CPU does not see)'
    return 'caught'


def plants_selftest():
    cases = [('plant 1: its check first', (1, True, True, True, 1, ['FAIL no CPU read waited behind two transactions '
                                                                     '(answer <= 30 clocks): the PCM is not served']), 'caught'),
             ('plant 1: a CRC failure first', (1, True, True, True, 1, ['FAIL LA32 note start: the CRC32 of ...']),
              'inconclusive'),
             ('plant 2: the stale capture', (2, True, True, True, 1, ['FAIL LA32 note start: the captured words differ '
                                                                       'from the reference\'s (128 of 128): one frame late (a stale capture)']), 'caught'),
             ('plant 2: another identity', (2, True, True, False, 1, ['FAIL x']), 'inconclusive'),
             ('plant 3: no EXIF0 behind falls', (3, True, True, True, 1, ['FAIL INTE0: /INT fell 7 times, EXIC0 47 '
                                                                          '(C7H: EXIF0 set by its fall)']), 'caught'),
             ('plant 3: no fall at all', (3, True, True, True, 1, ['FAIL INTE0: /INT fell 0 times, EXIC0 47']),
              'inconclusive'),
             ('plant 3: the link was not there', (3, False, True, True, 1, ['FAIL INTE0: /INT fell 7 times']),
              'inconclusive'),
             ('plant 2: stage2test passes', (2, True, True, True, 0, []), 'MISSED'),
             ('plant 1: a crash', (1, True, True, True, 1, []), 'inconclusive')]
    bad = 0
    for what, args, want in cases:
        got = plant_verdict(*args)
        ok = got.split(':')[0] == want
        bad += not ok
        print(f'stage2 board plants selftest: {what}: {got} (want {want}): {"pass" if ok else "WRONG"}')
    return bad


if __name__ == '__main__':
    if sys.argv[1:] != ['selftest']:
        sys.exit(__doc__)
    sys.exit(1 if plants_selftest() else 0)
