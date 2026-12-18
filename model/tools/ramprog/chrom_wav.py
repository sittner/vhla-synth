#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""make check-chorus: the emulator's chorus is the program ROM interpreter (model/emu/mb87137_rom.h, the ROM image
mb87137_rom.txt by default; the integer model mb87137_int.h is not in the emulator; it is checked per sample against
the ROM by chint_check.py / chrom_check.py). On the factory Dimension patch (dimU.syx, as in the DAC-bus captures of 2026-11-12)
with a chord: the default renders the same WAV as an explicit --chorus-rom mb87137_rom.txt, and differs from --no-chorus
(the chorus is heard).
  python3 chrom_wav.py [PATCH.syx]"""
import os, subprocess, sys, tempfile, wave
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import hwcap
PATCH = os.path.join(hwcap.ROOT, 'assets', 'captures', '2026-11-12', 'dac', 'dimU.syx')
ROMTXT = os.path.join(HERE, 'mb87137_rom.txt')


def render(d, patch, *extra):
    sc = os.path.join(d, 's.txt'); out = os.path.join(d, f'w{len(extra)}.wav')
    open(sc, 'w').write(f'1.5 {hwcap.RESET.hex(" ")}\n2.0 @{os.path.abspath(patch)} 50\n'
                        '3.0 90 3c 64 90 40 64 90 43 64 90 48 64\n4.5 80 3c 40 80 40 40 80 43 40 80 48 40\n')
    subprocess.run([hwcap.EMU, '--irom', hwcap.IROM, '--eprom', hwcap.EPROM, '--seconds', '5.5', '--midi-in', sc, '--wav', out,
                    *extra], cwd=hwcap.ROOT, capture_output=True, check=True)
    with wave.open(out) as w: return w.readframes(w.getnframes())


def main(patch=PATCH):
    with tempfile.TemporaryDirectory() as d:
        a = render(d, patch); b = render(d, patch, '--chorus-rom', ROMTXT); c = render(d, patch, '--no-chorus')
    ok = a == b and a != c
    print(f'default WAV = --chorus-rom mb87137_rom.txt WAV: {"yes" if a == b else "NO"} ({len(a) // 4} frames; '
          f'{"differs from --no-chorus, so the chorus is heard" if a != c else "SAME as --no-chorus: the check sees no chorus"})')
    return ok


if __name__ == '__main__':
    sys.exit(0 if main(*sys.argv[1:]) else 1)
