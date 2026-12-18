#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The guard in front of every flash programming target (hdl/boot/README.md 9): reads an MCS file (Intel HEX, as
write_cfgmem writes it) and states what programming it would erase.

  flashguard.py data MCS      refuses (exit 1) unless every byte of MCS lies at 200000H (DATA_BASE, docs/system.md
                              7.4.1) or above: the sectors below hold the configuration design
  flashguard.py bit MCS       the bitstream alone: refuses unless every erased sector lies below 200000H, and only
                              with CONFIRM=erase-the-configuration-design (it replaces the design; the data area stays)
  flashguard.py full MCS      the complete image (bitstream from 0): allowed only with the environment variable
                              CONFIRM=erase-the-configuration-design; states that it erases the design's sectors

Vivado's program_hw_cfgmem with PROGRAM.ADDRESS_RANGE {use_file} erases, programs and verifies only "the address space
required by the memory configuration file" (Vivado 2026.1 doc/eng/man/program_hw_cfgmem, lines 32-40); the erase unit
assumed here is the 64 KiB sector (the flash's SECTOR ERASE D8H: its data sheet p. 50; [O]: which erase command
Vivado's programming core issues is not documented in that page, a 4 KiB SUBSECTOR erase would erase less): the erased
range printed is the file's range widened to 64 KiB sectors."""
import os
import sys

DATA_BASE = 0x200000
SECTOR = 0x10000


def ranges(path):
    lo, hi, base, n = None, None, 0, 0
    for ln in open(path):
        ln = ln.strip()
        if not ln.startswith(':'):
            continue
        b = bytes.fromhex(ln[1:])
        if sum(b) & 0xFF:
            sys.exit(f'flashguard: {path}: a record with a wrong checksum: {ln}')
        cnt, addr, typ, data = b[0], b[1] << 8 | b[2], b[3], b[4:-1]
        if typ == 0x04:
            base = (data[0] << 8 | data[1]) << 16
        elif typ == 0x02:
            base = (data[0] << 8 | data[1]) << 4
        elif typ == 0x00 and cnt:
            a = base + addr
            lo = a if lo is None else min(lo, a)
            hi = a + cnt - 1 if hi is None else max(hi, a + cnt - 1)
            n += cnt
    if lo is None:
        sys.exit(f'flashguard: {path}: no data')
    return lo, hi, n


def main(a):
    mode, path = a[0], a[1]
    lo, hi, n = ranges(path)
    elo, ehi = lo // SECTOR * SECTOR, (hi // SECTOR + 1) * SECTOR - 1
    print(f'flashguard: {path}: {n} bytes at {lo:06X}H ... {hi:06X}H; programming erases the 64 KiB sectors '
          f'{elo:06X}H ... {ehi:06X}H ({(ehi - elo + 1) // SECTOR} sectors) and nothing else')
    if mode == 'data':
        if elo < DATA_BASE:
            print(f'flashguard: REFUSED: the erase would start at {elo:06X}H, below the data area {DATA_BASE:06X}H '
                  '(the configuration design)')
            return 1
        print('flashguard: the configuration design (000000H ... 1FFFFFH) is not touched')
        return 0
    if mode == 'bit':
        if ehi >= DATA_BASE:
            print(f'flashguard: REFUSED: the erase would reach {ehi:06X}H, into the data area from {DATA_BASE:06X}H')
            return 1
        if os.environ.get('CONFIRM') != 'erase-the-configuration-design':
            print('flashguard: REFUSED: this replaces the configuration design: set '
                  'CONFIRM=erase-the-configuration-design to go on')
            return 1
        print('flashguard: the configuration design WILL BE REPLACED by the file\'s; the data area is not touched')
        return 0
    if mode == 'full':
        if os.environ.get('CONFIRM') != 'erase-the-configuration-design':
            print('flashguard: REFUSED: this erases the configuration design (from 000000H): set '
                  'CONFIRM=erase-the-configuration-design to go on')
            return 1
        print('flashguard: the configuration design WILL BE ERASED and replaced by the file\'s')
        return 0
    sys.exit(__doc__)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
