#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""LA32 check against the hardware: the reverb chip's tone input words (steps 73 upper / 33 lower = LA32 output x partial
coefficient, docs/mb87126.md) from the DRAM bus versus the emulator's (--tone-log). A held tone's LA32 phase restarts at key-on, so
once the envelopes have settled the output is a fixed sequence from the note-on; each hardware window is located in it by search.

  la32chk.py emu PATCH.syx NOTE [--at T] [--seconds S] -o out.npy      emulator tone log (frames from note-on: acc[0..7], 73, 33, core internals)
"""
import argparse, os, subprocess, sys, tempfile
import numpy as np
TOOLS = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(TOOLS))
sys.path.insert(0, TOOLS)
import hwcap
RATE = 32000.0

def emu(patch, note, at=3.0, seconds=6.0, vel=100, args=()):
    """tone log from the frame of the note-on (rounded) on; returns int array (n, 10)"""
    with tempfile.TemporaryDirectory() as d:
        sc = os.path.join(d, 's.txt'); log = os.path.join(d, 't.bin')
        with open(sc, 'w') as f:
            f.write(f'1.500000 {hwcap.RESET.hex(" ")}\n2.000000 @{os.path.abspath(patch)} 50\n')
            f.write(f'{at:.6f} 90 {note:02x} {vel:02x}\n')
        cmd = [hwcap.EMU, '--irom', hwcap.IROM, '--eprom', hwcap.EPROM, '--seconds', f'{at + seconds:.3f}', '--midi-in', sc,
               '--tone-log', log, '--wav', os.path.join(d, 'w.wav'), *args]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if r.returncode or 'FAULT' in r.stderr: sys.exit('emulator failed:\n' + r.stderr)
        x = np.fromfile(log, '<i4').reshape(-1, 22)
    return x[int(round(at * RATE)) - 200:]

def locate(seq, ref, col=8, mask=None):
    """offsets k where ref[k:k+len(seq), col] matches seq (masked bits) exactly"""
    m = -1 if mask is None else mask
    r = ref[:, col] & m; s = np.asarray(seq) & m; n = len(s)
    cand = np.flatnonzero(r[:len(r) - n + 1] == s[0])
    return [int(k) for k in cand if np.array_equal(r[k:k + n], s)]

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest='cmd', required=True)
    e = sp.add_parser('emu'); e.add_argument('patch'); e.add_argument('note', type=lambda v: int(v, 0))
    e.add_argument('--at', type=float, default=3.0); e.add_argument('--seconds', type=float, default=6.0); e.add_argument('-o', required=True)
    a = ap.parse_args()
    if a.cmd == 'emu': np.save(a.o, emu(a.patch, a.note, a.at, a.seconds))
