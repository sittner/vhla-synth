#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Round 5 bank: type 1 with one coefficient zeroed per slot (diffusion and comb path; docs/mb87126.md, "Custom programs in RAM").
Run from this directory with RAMPROG_DIR set; writes round5.syx and round5.json there."""
import sys, json
sys.path.insert(0, '.')
from mkbank import *
import need                                     # the inputs' places (docs/checks.md); mkbank put model/tools on the path

t1 = bytes(rp.records(ROOT + '/' + need.path('eprom'))[0])


def mod(rec, coef):
    w = [rec[2 * k] | rec[2 * k + 1] << 8 for k in range(94)]
    for s, c in coef.items():
        k = 39 + rp.W2_STEPS.index(s)
        w[k] = (w[k] & 0xC000) | c
    return bytes(b for x in w for b in (x & 0xff, x >> 8))


ZERO = [0x05, 0x07, 0x08, 0x0A, 0x0D, 0x0E, 0x12, 0x13, 0x16,   # first-section input?, allpass +-g pairs
        0x03,                                                   # first section feedback
        0x42, 0x43, 0x40, 0x58, 0x46]                           # comb 1: 1-a, a, end gain, mid gain, -g
slots = [('type1 copy', t1)] + [(f'{s:02X}=0', mod(t1, {s: 0})) for s in ZERO]
assert len(slots) == 16
bank([r for _, r in slots], D + '/round5.syx')
json.dump(dict(zero=[f'{s:02X}' for s in ZERO], slots=[n for n, _ in slots]), open(D + '/round5.json', 'w'))
chk = rp.records(ROOT + '/' + need.path('eprom'), D + '/round5.syx')
print('slot 17 == ROM type 1:', bytes(chk[16]) == t1)
for k, s in enumerate(ZERO):
    p = rp.program(chk[17 + k])
    print(f'type {18 + k}: step {s:02X} = {rp.coef(p[s][1])}')
