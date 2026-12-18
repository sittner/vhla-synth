#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""mkcard.py SYX OUT: a memory card's 32 KiB image from a D-50 bulk dump (the 64 patches and the reverb types 17-32,
as the factory cards' dumps PN-D50-0n.syx hold them): the layout of the tone RAM and of a card (docs/firmware.md, "The memory"; fwcov.py
factory_memory: patches at 0040 / 4000, reverb types at 7100 as merged nibbles), the 32 header bytes Int~Crd writes
(L:393F of the EPROM: "Roland D-50 ..."), FFH elsewhere. For the loader: d550load.py record N OUT."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwcov


def card(syx):
    img = bytearray(b'\xff' * 0x8000)
    for off, b in fwcov.factory_memory(syx).items():
        img[off:off + len(b)] = b
    img[0:32] = open(fwcov.EPROM, 'rb').read()[0x393f:0x395f]
    return bytes(img)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    img = card(sys.argv[1])
    assert img[:12] == b'Roland D-50 ', img[:32]
    open(sys.argv[2], 'wb').write(img)
    print(f'mkcard: {sys.argv[2]}: 32768 bytes, header {img[:12].decode()!r}')
