# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus delay arithmetic at the edges (the DAC-bus captures of 2026-11-14, L1-L3, 50 ms windows; docs/mb87137.md, "Line length"):
every line holds 1024 samples, tap delays count modulo 1024 and all reads of a frame come before its writes, so delay 0 reads
the sample written 1024 frames ago.  A frozen delay LFO that pushes a tap of delay 1 below zero wraps the same way:
total = (256 D -+ offset) mod 2^18.  python3 chwrap.py"""
import sys
import numpy as np
import chdacint as C
import chlower as CL
F, U = C.F, C.U


def eff(d):
    return (d - 1) % 1024 + 1


def frozen(a, depth, skip=1100):
    """best LFO offset (1/256 samples) for the E tap -> L and the F tap -> R, both taps at delay 1; (offset, hits, frames) each"""
    x = a[:, 1]; k = np.arange(skip, len(a) - 2)
    lim = abs(depth) * 16384 >> 9
    best = [(0, -1), (0, -1)]
    for off in range(-lim - 1, lim + 2):
        tot = 256 - off; ip = -(-tot // 256); w = (ip * 256 - tot) * 8
        L = C.dac(F(U, F(0x400, F(U, F(U - w, x[k - 4 - eff(ip)]) + F(w, x[k - 4 - eff(ip - 1)])))))
        tot = 256 + off; ip = tot // 256; w = (tot - ip * 256) * 8
        R = C.dac(F(U, F(0x400, F(U, F(U - w, x[k - 3 - eff(ip)]) + F(w, x[k - 3 - eff(ip + 1)])))))
        for i, (o, y) in enumerate(((L, a[k, 2]), (R, a[k, 3]))):
            h = int(np.sum(o == y))
            if h > best[i][1]: best[i] = (off, h)
    return best, len(k)


def main():
    n = k = 0
    for name in ('L1', 'L2'):
        for regs, wins in C.load(name):
            for a in wins:
                if name == 'L1' and ((4096 - regs[0x9E]) % 1024 in (0, 1023) or (4096 - regs[0x9F]) % 1024 in (0, 1023)): continue
                l, r, m = CL.persample(regs, a, skip=1100 if len(a) > 1200 else 80)
                k += l + r; n += 2 * m
    print(f'delays 0, 1, 1023, 1024, 1040, 2064, 3071, 4095 (modulo 1024, read before write): {k} / {n}')
    ok = k == n
    for regs, wins in C.load('L3'):
        for a in wins:
            best, m = frozen(a, C.sg(regs[0x96]))
            print(f'   depth {regs[0x96]:03X}: offset E / F {best[0][0]} / {best[1][0]} (1/256 samples), {best[0][1]} + {best[1][1]} / {2 * m}')
            # one window has decode glitches in the captured input words (9 frames, each seen through two reads)
            ok &= best[0][0] == best[1][0] and best[0][1] + best[1][1] >= 2 * m - 18
    return ok


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
