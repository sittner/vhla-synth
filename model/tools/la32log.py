#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Decode LA32 register write logs from build/d550emu --la32-log.

Log lines: "<time_us> <offset hex> <byte hex>"; offset = file*64 + partial*2 + (0 = low, 1 = high byte),
offsets 1C0-1C3 = control registers. A word is committed when its high byte is written (Nuked la32.cpp).

  la32log.py LOG [--from T] [--to T]           list decoded word writes (T in seconds)
  la32log.py LOG --summary [--from T --to T]   counts per file and partial
  la32log.py LOG --partial N                   all writes to one partial

Field meanings follow Nuked-MT32 la32.cpp (see docs/la32_registers.md):
  file 0  "TVA" ramp hi = target level, lo bit7 = direction (1 = down), lo bits 0-6 = speed (0 = hold);
                     synth partial: the cutoff envelope, PCM partial: the level (the file names TVA / TVF are this
                     tool's, from before the bench; for a synth partial they are the wrong way round)
  file 1  wave       PCM: hi = start, lo = loop start (4 KiB units, bit 7 = LA32 A19); synth: lo = pulse width,
                     hi = cutoff base (added to the file 0 ramp by the chip)
  file 2  "TVF" ramp same format as file 0; synth partial: the level
  file 3  pitch      16-bit log frequency (phase increment = 2^(value/4096)...)
  file 4  control    b15-12 / b11-8 wave length codes, b7 PCM, b6 PCM-interp/2nd-length mode, b5 ring,
                     b4-3 output, b2-0 pan
  file 5  smoothing  targets (index bit 2 = 0) slewed by the chip into working copies (bit 2 = 1)
"""
import argparse
import collections

FILES = {0: 'TVA', 1: 'WAVE', 2: 'TVF', 3: 'PITCH', 4: 'CTRL', 5: 'SMOOTH'}


def words(path):
    lo = {}
    for line in open(path):
        t, off, v = line.split()
        t, off, v = float(t) / 1e6, int(off, 16), int(v, 16)
        if off >= 0x1c0:
            yield t, 'C', off - 0x1c0, v
            continue
        if off & 1 == 0:
            lo[off] = v
        else:
            f, p = off >> 6, (off >> 1) & 31
            yield t, f, p, v << 8 | lo.get(off - 1, 0)


def decode(f, w):
    hi, lo = w >> 8, w & 0xff
    if f in (0, 2):
        if lo & 0x7f == 0:
            return f'hold, target {hi}'
        return f'target {hi:3d} {"down" if lo & 0x80 else "up  "} speed {lo & 0x7f}'
    if f == 1:
        return f'pcm start {hi << 12:05X} loop {lo << 12:05X} | synth pw {lo} cutoff base {hi}'
    if f == 3:
        return f'pitch {w:04X} ({w / 4096:.3f} oct units)'
    if f == 4:
        parts = []
        parts.append('PCM' if w & 0x80 else 'SYN')
        if w & 0x40: parts.append('mode')
        if w & 0x20: parts.append('ring')
        parts.append(f'out{(w >> 3) & 3}')
        parts.append(f'pan{w & 7}')
        parts.append(f'len{(w >> 12) & 15}/{(w >> 8) & 15}')
        return ' '.join(parts)
    if f == 5:
        return f'value {w:04X}'
    return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('log')
    ap.add_argument('--from', dest='t0', type=float, default=0)
    ap.add_argument('--to', dest='t1', type=float, default=1e9)
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--partial', type=int)
    a = ap.parse_args()
    ws = [w for w in words(a.log) if a.t0 <= w[0] < a.t1 and (a.partial is None or (w[1] != 'C' and w[2] == a.partial))]
    if a.summary:
        c = collections.Counter((w[1], w[2]) for w in ws)
        for f in [0, 1, 2, 3, 4, 5]:
            row = ' '.join(f'{c.get((f, p), 0):4d}' for p in range(32))
            print(f'{FILES[f]:6} {row}')
        print('partial', ' '.join(f'{p:4d}' for p in range(32)))
        return
    for t, f, p, w in ws:
        if f == 'C':
            print(f'{t:10.6f} CTRL 1C{p}       = {w:02X}')
        else:
            print(f'{t:10.6f} {FILES[f]:6} p{p:02d} = {w:04X}  {decode(f, w)}')


if __name__ == '__main__':
    main()
