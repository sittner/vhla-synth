# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The chorus chip's program ROM, read through its CPU port (docs/mb87137.md, "Read port and program ROM").
Words: mb87137_rom.txt (per address: select with a write to F007, then read F002-F007; a read returns what the read
before it selected, so the bytes read at F003-F007 are the word).
A ROM word = 40 bits (5 bytes); ROM address = step of the frame + 8.  Bit 7 of the last byte is the low bit of the cell
column (chrom.XBIT); its low 7 bits f are the coefficient fetch:
f >> 1 = 0x20 + n: register n (0-F) of the current block, 0x30 + n: Dn, 0x10 + n: rate register n of the frame's LFO block
(word +5 of each block, the LFO step; listed as Ln, the block changes every frame); f = 0: no fetch.  Bit 0 of f = tremolo
form of an LFO product.
  python3 chrom.py            listing
  python3 chrom.py check      fetch steps against the measured write deadlines (chwr.py table)"""
import glob, os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
XBIT = {}                                           # bit 7 of the last byte: low bit of the cell column (filled by load())
BLOCKS = (0x80, 0x90, 0xA0, 0xB0)                   # read order: lower 1, upper 1, lower 2, upper 2


def load(path=None):
    """{address: control word << 7 | fetch field} from mb87137_rom.txt; the 40th bit goes to XBIT (or from a raw read scan: `chrom.py scan <file>` compares one)"""
    rom = {}
    for l in open(path or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mb87137_rom.txt')):
        if l.startswith('#'): continue
        a, w, f = (int(x, 16) for x in l.split())
        rom[a] = w << 7 | (f & 0x7F); XBIT[a] = f >> 7
    return rom


def scan(path):
    """{address: word} from a scan with lines `<address> F002: b0 b1 b2 b3 f [..]` (the reads F002-F007 after a select)"""
    rom = {}
    for l in open(path):
        p = l.split(); b = [int(x, 16) for x in p[2:8]]
        rom[int(p[0], 16)] = int.from_bytes(bytes(b[1:5]), 'big') << 7 | (b[5] & 0x7F)
    return rom


def fetch(a, w):
    """the register a main-program word fetches (None: no fetch, str: rate register of the frame's LFO block, 'Ln')"""
    f = w & 0x7F
    if not f: return None
    i = f >> 1
    if i >= 0x30: return 0xD0 | (i & 15)
    if i >= 0x20:
        blk = (a - 1) // 24
        return (BLOCKS[blk] if blk < 4 else 0xC0) | (i & 15)
    return f'L{i & 3}'


def runs(rom):
    """{register: first ROM address of the run of consecutive fetch steps it is fetched in}"""
    out = {}; start = None
    for a in range(0x80):
        r = fetch(a, rom[a])
        if r is None: start = None; continue
        if start is None: start = a
        if isinstance(r, int): out[r] = (start, a)
    return out


if __name__ == '__main__':
    rom = load()
    if len(sys.argv) > 2 and sys.argv[1] == 'scan':
        other = scan(sys.argv[2]); bad = [a for a in rom if other.get(a) != rom[a]]
        print(f'{len(rom) - len(bad)} / {len(rom)} words agree', [f'{a:02X}' for a in bad])
    elif len(sys.argv) > 1 and sys.argv[1] == 'check':
        import io, contextlib, numpy as np
        import chwr, chdacint as C
        rr = runs(rom); res = []
        for f in sorted(glob.glob(os.path.join(C.OUT, 'W_*.json'))):
            nm = os.path.basename(f)[2:-5]
            us = chwr.analyse(nm, quiet=True)
            if us is None or int(nm, 16) not in rr: print(nm, 'not in the ROM listing' if us is not None else ''); continue
            hi, lo, n = chwr.edge(us); start, at = rr[int(nm, 16)]
            mid = hi + ((lo - hi + 64) % 128 - 64) / 2
            d = (mid + 8 - start + 64) % 128 - 64
            res.append(d)
            print(f'{nm}: fetched at ROM {at:02X}, run from {start:02X}; deadline {(mid + 8) % 128:6.1f} = run start {d:+.1f}')
        print(f'{len(res)} registers: deadline - run start from {min(res):+.1f} to {max(res):+.1f}, mean {np.mean(res):+.2f}')
    else:
        for a in range(0xA0):
            w = rom[a]; r = fetch(a, w) if a < 0x80 else None
            print(f'{a:02X} step {(a - 8) % 128 if a < 0x80 else "-":>3}  {w >> 7:032b} {w & 0x7F:07b}  ' + (f'{r:02X}' if isinstance(r, int) else r or ''))
