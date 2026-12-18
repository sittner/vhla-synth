#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage 2's PCM images for the flash (hdl/stage2/README.md 4.2): the D-50's two PCM ROMs as the boot loads them.

  s2images.py OUTDIR      writes OUTDIR/s2_pcma.bin, s2_pcmb.bin (each 256 KiB: the chip; the PCM dumps are 512 KiB
                          dumps of a 256 KiB chip read twice, docs/pcm_rom.md: both halves are checked equal) and
                          s2_pcma8k.bin, s2_pcmb8k.bin (their first 8 KiB: the joined simulation's flash image, whose boot
                          would take hours with the whole ROMs)

The ROMs are flash data only: no PCM byte is in the bitstream (romcheck probes them)."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
ROMS = {'a': os.path.join(ROOT, 'roms', 'pcm', 'D50-PCM-ROM-A-IC30.bin'),
        'b': os.path.join(ROOT, 'roms', 'pcm', 'D50-PCM-ROM-B-IC29.bin')}
CHIP = 0x40000
SIM = 0x2000


def main(out):
    os.makedirs(out, exist_ok=True)
    for k, f in ROMS.items():
        d = open(f, 'rb').read()
        if len(d) != 2 * CHIP or d[:CHIP] != d[CHIP:]:
            sys.exit(f's2images: {f} is not a 256 KiB chip read twice ({len(d)} bytes)')
        open(os.path.join(out, f's2_pcm{k}.bin'), 'wb').write(d[:CHIP])
        open(os.path.join(out, f's2_pcm{k}8k.bin'), 'wb').write(d[:SIM])
    print(f's2images: {out}/s2_pcma.bin, s2_pcmb.bin (256 KiB each), s2_pcma8k.bin, s2_pcmb8k.bin (8 KiB each)')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'build', 'boot'))
