#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""levelcheck.py EMU_DRY.wav HW_DRY.wav HW_CAP.wav --type N [--ratio 1.0002]: exact level check of the reverb model.

The model's wet response (mb87126.py, reverb balance 50) is convolved with the emulator's dry click recording (EMU_DRY, the same
click schedule as the hardware, 32 kHz) and added to it; this synthetic capture goes through reverbir.py exactly like the hardware
capture (HW_CAP against HW_DRY). Prints the hardware / model gain and the residual per channel (from 300 samples after the click).
Per window: the correlation gain and (in brackets) the rms ratio; they differ where the waveforms decorrelate.
"""
import argparse
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mb87126 as mb                 # noqa: E402
import reverbprog as rp              # noqa: E402
from hwcap import read_wav           # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))


def reverbir(dry, cap, npy):
    subprocess.run([sys.executable, os.path.join(TOOLS, 'reverbir.py'), dry, cap, '--npy', npy], check=True, capture_output=True)
    return npy


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('emu_dry'); ap.add_argument('hw_dry'); ap.add_argument('hw_cap')
    ap.add_argument('--type', type=int, required=True)
    ap.add_argument('--eprom', default=os.path.join(TOOLS, '..', '..', 'roms', 'firmware', 'D550-V1.02.bin'))
    ap.add_argument('--ratio', type=float, default=1.00022, help='chip clock / interface clock (1.00022 for the captures of 2026-11-10)')
    ap.add_argument('--len', type=float, default=0.3, help='compared length in s')
    a = ap.parse_args()
    q = mb.params(rp.program(rp.records(a.eprom)[a.type - 1]))
    x, fs = read_wav(a.emu_dry)
    x = x[:, 0]
    assert fs == mb.FS
    h = mb.wet_ir(q, 2 * mb.FS, 2.598 * 0.5)
    N = 1 << int(np.ceil(np.log2(len(x) + len(h))))
    y = x[:, None] + np.array([np.fft.irfft(np.fft.rfft(x, N) * np.fft.rfft(h[:, c], N), N)[:len(x)] for c in (0, 1)]).T
    with tempfile.TemporaryDirectory() as d:
        fn = os.path.join(d, 'syn.wav')
        with wave.open(fn, 'wb') as w:
            w.setnchannels(2); w.setsampwidth(4); w.setframerate(fs)
            w.writeframes((np.clip(y, -1, 1) * 2 ** 31 * 0.999).astype('<i4').tobytes())
        sy = np.load(reverbir(a.emu_dry, fn, os.path.join(d, 'syn.npy')))
        hw = mb.measured(reverbir(a.hw_dry, a.hw_cap, os.path.join(d, 'hw.npy')), int(a.len * fs), ratio=a.ratio)
    n = len(hw)
    for c, name in enumerate('LR'):
        yy, xx = hw[300:n, c], sy[300:n, c]
        k = np.dot(xx, yy) / np.dot(xx, xx)
        win = []
        for lo, hi in ((300, 1500), (1500, 3000), (3000, 6000), (6000, n)):
            xw, yw = sy[lo:hi, c], hw[lo:hi, c]
            win.append(f'{lo / fs * 1000:.0f}-{hi / fs * 1000:.0f} ms {np.dot(xw, yw) / np.dot(xw, xw):.3f}'
                       f' (rms {np.sqrt(np.sum(yw ** 2) / np.sum(xw ** 2)):.3f})')
        print(f'type {a.type} ({q["kind"]}) {name}: hardware / model gain {k:.3f}, residual {np.sum((yy - k * xx) ** 2) / np.sum(yy ** 2):.3f}'
              f'; per window: ' + ', '.join(win))


if __name__ == '__main__':
    main()
