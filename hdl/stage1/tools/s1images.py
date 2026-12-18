#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage 1b's two test images for the flash data image (hdl/stage1/README.md 4.2), written into build/ only:

  s1images.py REMON.bin OUT_EPROM.bin OUT_PCMA.bin

OUT_EPROM.bin: the unmodified monitor build/remon/remon.bin (64 KiB) with its 0000-1FFF, which the monitor never uses
(the assembler's fill 00H there: checked, as gen_eprom.py did), replaced by the test pattern fpat of the HyperRAM
addresses it is loaded to (110000H + A); OUT_PCMA.bin: 8 KiB of fpat for the PCM test region 040000-041FFF (loaded as
the PCM A image, 8 KiB of the 256 KiB). fpat at HyperRAM byte address b, word w = b / 2: the even byte w(7:0) xor A5H,
the odd byte w(15:8) + w(7:0) + 3CH (mod 256): stage1_test's PCM checker and the host test's expectation."""
import sys


def fpat(b):
    w = b >> 1
    return (w & 0xFF) ^ 0xA5 if b % 2 == 0 else ((w >> 8) + (w & 0xFF) + 0x3C) & 0xFF


img = bytearray(open(sys.argv[1], 'rb').read())
if len(img) != 0x10000:
    sys.exit(f's1images: {sys.argv[1]} has {len(img)} bytes, not 65536')
low = [a for a in range(0x2000) if img[a]]
if low:
    sys.exit(f's1images: the monitor image has {len(low)} bytes other than 00H in 0000-1FFF (first {low[0]:04X})')
img[0:0x2000] = bytes(fpat(0x110000 + a) for a in range(0x2000))
open(sys.argv[2], 'wb').write(bytes(img))
open(sys.argv[3], 'wb').write(bytes(fpat(0x040000 + a) for a in range(0x2000)))
print(f's1images: {sys.argv[2]} (the monitor, 0000-1FFF = fpat of 110000H), {sys.argv[3]} (8 KiB fpat of 040000H)')
