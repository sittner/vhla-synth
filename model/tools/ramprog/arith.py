#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reverb DRAM arithmetic analysis (docs/mb87126.md, "DRAM data"): loads the full-word captures (fs_*.pkl, final probe layout),
builds per frame the value of every access (signed, units of the word's LSB), and offers the program (type 1) per step."""
import glob, json, os, pickle, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso, reverbprog as rp
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
DATA = os.path.join(ROOT, 'assets', 'captures', '2026-11-12', 'dram')


def load(pattern='fs_*.pkl'):
    """{capture: array [frames, 128] of signed values (nan where no access)}"""
    out = {}
    for f in sorted(glob.glob(os.path.join(DATA, pattern))):
        d = mso.dram_data_sf(*pickle.load(open(f, 'rb')))
        a = np.full((64, 128), np.nan)
        for (k, s), x in d.items():
            w = mso.dram_word(x)
            a[k, s] = w - 65536 if w & 0x8000 else w
        out[os.path.basename(f)[:-4]] = a[:63]
    return out


def program():
    p = rp.program(rp.records(os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin'))[0])
    st = json.load(open(os.path.join(ROOT, 'assets', 'captures', '2026-11-11', 'scope', 'reverb_steps.json')))
    st = st.get('1', st)
    ops = {int(k): v[0] for k, v in st.items()}
    return p, ops
