#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Decode SysEx captured from the uPD78312 dump EPROM (dump78312.s).

Message: F0 7D 55 01 a2 a1 a0 <128 nibbles> sum F7, address = a2<<14|a1<<7|a0,
64 data bytes high nibble first, sum = (sum of data bytes) & 7F.

Usage:
  decode_dump.py capture.syx [more.syx ...] [--eprom build/irom_dump/dump78312.bin] [-o irom.bin]
Blocks seen in several passes must agree. Writes CPU 0x0000-0x1FFF (internal ROM) to -o.
"""
import argparse
import hashlib
import os
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'model', 'tools'))
import need                                             # noqa: E402  the inputs' places (docs/checks.md)

MAME_022_CRC = 0x9564903f   # MAME d50: d78312g-022_15179266.ic25


def messages(data):
    i = 0
    while True:
        s = data.find(b'\xf0', i)
        if s < 0:
            return
        e = data.find(b'\xf7', s)
        if e < 0:
            return
        yield data[s:e + 1]
        i = e + 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('syx', nargs='+')
    ap.add_argument('--eprom', default='build/irom_dump/dump78312.bin', help='image burned into the EPROM')
    ap.add_argument('--fw', default=need.path('eprom'), help='normal firmware (to compare its low 8K)')
    ap.add_argument('-o', '--out', default=need.path('irom'))
    a = ap.parse_args()

    blocks = {}
    bad = conflicts = total = 0
    for fn in a.syx:
        for m in messages(open(fn, 'rb').read()):
            if len(m) < 4 or m[1:4] != b'\x7d\x55\x01':
                continue
            total += 1
            if len(m) != 1 + 3 + 3 + 128 + 1 + 1:
                bad += 1
                continue
            addr = m[4] << 14 | m[5] << 7 | m[6]
            nib = m[7:7 + 128]
            if any(n > 15 for n in nib):
                bad += 1
                continue
            blk = bytes(nib[i] << 4 | nib[i + 1] for i in range(0, 128, 2))
            if sum(blk) & 0x7f != m[135]:
                bad += 1
                continue
            if addr in blocks and blocks[addr] != blk:
                conflicts += 1
                print(f'CONFLICT at {addr:04X} between passes', file=sys.stderr)
            blocks.setdefault(addr, blk)
    print(f'{total} dump messages, {bad} bad (length/nibble/checksum), {conflicts} conflicts, '
          f'{len(blocks)}/512 distinct blocks')
    img = bytearray(0x8000)
    have = bytearray(0x8000)
    for addr, blk in blocks.items():
        if addr + 64 <= 0x8000 and addr % 64 == 0:
            img[addr:addr + 64] = blk
            have[addr:addr + 64] = b'\x01' * 64
    missing = [hex(x) for x in range(0, 0x8000, 64) if not have[x]]
    if missing:
        print(f'missing blocks: {len(missing)} (first: {missing[:8]})')

    # transfer check: 0x2000-0x7FFF must equal the EPROM image
    try:
        ep = open(a.eprom, 'rb').read()
        diff = [x for x in range(0x2000, 0x8000) if have[x] and img[x] != ep[x]]
        n = sum(have[0x2000:0x8000])
        print(f'transfer check 0x2000-0x7FFF vs EPROM image: {n - len(diff)}/{n} bytes match'
              + ('' if not diff else f'  FIRST MISMATCH at {diff[0]:04X}'))
    except OSError:
        print('(no EPROM image for transfer check)')

    if all(have[:0x2000]):
        irom = bytes(img[:0x2000])
        crc = zlib.crc32(irom)
        print(f'internal ROM: CRC32 {crc:08x}  SHA1 {hashlib.sha1(irom).hexdigest()}')
        print(f'  vs MAME d78312g-022 ({MAME_022_CRC:08x}): {"MATCH" if crc == MAME_022_CRC else "different"}')
        try:
            low = open(a.fw, 'rb').read()[:0x2000]
            same = sum(x == y for x, y in zip(irom, low))
            print(f'  vs {a.fw} low 8K: {same}/8192 bytes equal')
        except OSError:
            pass
        open(a.out, 'wb').write(irom)
        print(f'wrote {a.out}')
    else:
        print('internal ROM incomplete, nothing written')


if __name__ == '__main__':
    main()
