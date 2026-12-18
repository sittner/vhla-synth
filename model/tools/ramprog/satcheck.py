# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Saturation from the loud captures (loud.py layout): every formula of verify.py evaluated with the partial-precision inputs
(low 5 bits unknown: taken at +16), compared with the written value; reports frames where the prediction leaves the 21-bit range."""
import numpy as np, json, sys, loud, warnings
warnings.filterwarnings('ignore')
import verify
from verify import F, cw, rule
def tab(f): return {int(k,16):v for k,v in json.load(open(f)).items()}
LIM=1<<20
for tag in sys.argv[1:] or ('L1','L13'):
    T=tab(f'loud_{tag}_program.json'); C=[a for a in loud.load(f'LD_{tag}_*.pkl').values()]
    over=[]; err=[]
    for a in C:
        A=np.where(np.isnan(a),0,a).astype(np.int64)+16      # mid of the unknown low bits
        for w in list(F)+[0x23,0x63]:
            if w in (0x23,0x63):
                def t(x,cs): m,e=cw(T,cs); return rule(x*m*(1<<(2*e)))
                pr=t(A[:,0x1C if w==0x23 else 0x5C],0x1F if w==0x23 else 0x5F)+t(A[:,0x1D if w==0x23 else 0x5E],0x20 if w==0x23 else 0x60)+t(np.full(len(A),255),0x21 if w==0x23 else 0x61)
            else:
                pr=verify.predict(T,A,w)
            y=a[:,w]; ok=~np.isnan(y); sl=np.arange(1,len(y)) if w in (0x05,0x5A,0x09) else np.arange(len(y))
            sl=sl[ok[sl]]
            d=y[sl]-pr[sl]; err.append(np.abs(d[np.abs(pr[sl])<LIM-4096]))
            for i in sl[np.abs(pr[sl])>=LIM-4096]: over.append((w,int(pr[i]),int(y[i])))
    e=np.concatenate(err)
    print(f'{tag}: prediction error inside the range: median {np.median(e):.0f}, 99th percentile {np.percentile(e,99):.0f} (inputs lack 5 bits)')
    print(f'   predictions at or beyond the limit: {len(over)}')
    for w,p,y in over[:20]: print(f'     W{w:02X}: predicted {p:+9d}, written {y:+9d}')
