# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus: in which frame of the 5-frame cycle each LFO is advanced (the DAC-bus captures of 2026-11-14, set G; docs/mb87137.md, "LFO
schedule").  Reference: the R output tremolo (C1 / C5) on a static tap; the LFO under test acts on the L channel.  All four
lines carry the upper input (D4 = 0, D5 = -1).  Rates 0x7FF, so every step changes the gain or the delay.
python3 chstep.py [capture]"""
import sys
import numpy as np
import chdacint as C
import chlfo
F, U, sg = C.F, C.U, C.sg
RATE = 0x7FF
REF = {0xD4: 0, 0xD5: 0x800, 0xDE: 0x800, 0xDF: 0x800, 0x9B: 0x400, 0xC1: RATE, 0xC5: 0x7FF}
TESTS = []
for b, nm in ((0x80, 'lower 1'), (0x90, 'upper 1'), (0xA0, 'lower 2'), (0xB0, 'upper 2')):
    TESTS += [(f'{nm} tremolo E (+0)', 'trem', {b + 8: 0x400, b + 4: 0x7FF, b + 0: RATE}),
              (f'{nm} tremolo F (+1)', 'trem', {b + 9: 0x400, b + 5: 0x7FF, b + 1: RATE, b + 15: 0xFF0}),
              (f'{nm} delay LFO 1 (+2)', 'delay', {b + 8: 0x400, b + 6: 0x100, b + 2: RATE, b + 14: 0xFA0}),
              (f'{nm} delay LFO 2 (+3)', 'delay', {b + 8: 0x400, b + 7: 0x100, b + 3: RATE, b + 14: 0xFA0})]
TESTS.append(('output tremolo L (C0)', 'out', {0x98: 0x400, 0xC0: RATE, 0xC4: 0x7FF}))


def groups(ok, first, rate, index):
    """for each alignment 0..4 of the 5-frame groups (frame index modulo 5 of a group's first frame): number of start phases
    that reproduce every group"""
    n = len(ok); res = []
    for al in range(5):
        good = np.ones(65536, bool)
        for j, k in enumerate(range(first + (al - first) % 5, n - 7, 5)):
            good &= ok[k:k + 5].all(0)[index[(chlfo.P + j * rate) & 0xffff]]
        res.append(int(good.sum()))
    return res


def table(a, kind, ch, delay, first):
    x = a[:, 1]; G = np.arange(2048)
    if kind == 'delay':
        lim = (0x100 * 16384 >> 9) + 2
        O = np.arange(-lim, lim + 1); tot = 96 * 256 - O
        ip = -(-tot // 256); w = (ip * 256 - tot) * 8
        ok = np.zeros((len(x), len(O)), bool)
        for k in range(first, len(x) - 2):
            ok[k] = C.dac(F(U, F(0x400, F(U, F(U - w, x[k - ip - 4]) + F(w, x[k - ip - 3]))))) == a[k, ch]
        return ok, ((0x100 * chlfo.T) >> 9) + lim
    ok = np.zeros((len(x), 2048), bool)
    for k in range(first, len(x) - 2):
        t = F(U, x[k - delay])
        ok[k] = C.dac(F(U, F(0x400, F(G, t))) if kind == 'trem' else F(G, F(0x400, F(U, t)))) == a[k, ch]
    return ok, (2047 - ((0x7FF * chlfo.V) >> 15)) & 2047


def main():
    for (regs, wins), (name, kind, _) in zip(C.load('G'), TESTS):
        rel = []
        for a in wins:
            okr, ir = table(a, 'out', 3, 35, 60 if kind != 'delay' else 170)
            okl, il = table(a, kind, 2, 20, 60 if kind != 'delay' else 170)
            gr, gl = groups(okr, 170, RATE, ir), groups(okl, 170, RATE, il)
            # frame index k -> the chip's sample: L is one frame later than R
            ar = [(al - 3) % 5 for al in range(5) if gr[al]]; al_ = [(al - 4) % 5 for al in range(5) if gl[al]]
            rel.append('/'.join(str((x - ar[0]) % 5) for x in al_) if len(ar) == 1 and al_ else f'? {gr} {gl}')
        print(f'{name}: step frame relative to the R output tremolo: {" ".join(rel)}')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'capture':
        import chdac
        # the reference tap is block 90's F tap, or block B0's for the tests that touch block 90
        ref = lambda t: {**{k: v for k, v in REF.items() if k != 0x9B}, 0xBB: 0x400} if any(0x90 <= r < 0xA0 for r in t) else REF
        chdac.run(chdac.scope(10), 'G', [{**ref(t[2]), **t[2]} for t in TESTS], n=3)
    main()
