# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""LA32 check, hardware side: DRAM loud layout (loud.py), held notes, 2 ms windows; tone words 73 / 33 per frame.
  capture: RAMPROG_DIR=.../la32 python3 la32cap.py cap [CASE ...]
  compare: python3 la32cap.py cmp [CASE ...]        (emulator via la32chk.emu, bits 0-4 masked)"""
import sys, os, time, pickle, glob
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rx import *
sys.path.insert(0, ROOT + '/model/tools')
import mso, loud, la32chk
DATA = ROOT + '/assets/captures/2026-11-12/la32'
CASES = {'hold': 0x48, 'sq60': 0x48, 'res': 0x48, 'pcm60': 0x48, 'pcm90': 0x48, 'hold_hi': 0x60}
CASES.update({'m_' + c: n for c, n in list(CASES.items())})
CASES['nolfo'] = 0x48                     # as hold, upper partial 2 (level 0, leaking) without pitch LFO / P-env   # other partials off by the partial-mute bits (coefficients 0)
CASES['nolfo2'] = 0x48                    # as nolfo, and partial 2's PW / TVF / TVA LFO depths 0
CASES['nolfo3'] = 0x48                    # as nolfo2, and partial 2's TVF envelope depth 0
def patch(c): return f'{DATA}/{c.replace("_hi", "")}.syx'
def cap(cases, n=10):
    m = mso.MSO()
    for c in cases:
        note = CASES[c]; put(patch(c), f'{benchhost.DIR}/la32.syx')
        host(f'cd ~/{benchhost.DIR} && python3 host.py la32.syx 90{note:02X}64'); time.sleep(1.0)
        for i in range(1, n + 1):
            m.w(':ACQuire:MODE RTIMe'); m.w(':TIMebase:SCALe 200E-6'); m.w(':TIMebase:POSition 990E-6')
            pickle.dump(m.capture(), open(f'{DATA}/L_{c}_{i}.pkl', 'wb')); time.sleep(0.3)
        host(f'cd ~/{benchhost.DIR} && python3 host.py - 80{note:02X}00'); time.sleep(0.8)
        print(c, 'captured', flush=True)
def words(c):
    out = []
    for f in sorted(glob.glob(f'{DATA}/L_{c}_[0-9]*.pkl'), key=lambda f: int(f.split('_')[-1][:-4])):
        d = mso.dram_data_sf(*pickle.load(open(f, 'rb')))
        a = np.full((64, 128), np.iinfo(np.int64).min, np.int64)
        for (k, s), x in d.items(): a[k, s] = loud.value(x)
        out.append(a[:63])
    return out
def cmp(cases):
    for c in cases:
        ref = la32chk.emu(patch(c), CASES[c], at=3.0, seconds=15.0)
        res = []
        for a in words(c):
            for col, step in ((8, 0x73), (9, 0x33)):
                seq = a[:, step]
                ok = seq != np.iinfo(np.int64).min
                if not ok.all(): res.append((step, 'gaps')); continue
                hits = la32chk.locate(seq, ref, col, mask=-32)
                if not hits:                      # best partial match: longest equal run at any offset
                    r = ref[:, col] & -32; n = len(seq)
                    best = max(range(len(r) - n), key=lambda k: np.sum(r[k:k + n] == seq))
                    res.append((step, f'none (best {np.sum(r[best:best+n]==seq)}/{n} at {best})'))
                else: res.append((step, hits[0]))
        print(c, res, flush=True)
if __name__ == '__main__':
    cs = sys.argv[2:] or list(CASES)
    {'cap': cap, 'cmp': cmp}[sys.argv[1]](cs)
