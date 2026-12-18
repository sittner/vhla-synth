# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np, arith
from fractions import Fraction
C=arith.load(); p,ops=arith.program()
A=np.concatenate(list(C.values())).astype(np.int64)
def cw(s):
    w=p[s][1]; e=(w>>12)&3; m=w&0xfff
    if m&0x800: m-=4096
    return m,e      # value m * 4^(e-1) / 2048 = m * 2^(2e-2) / 2^11
F={0x09:[(0x05,0x02),(0x07,0x03)], 0x0C:[(1,0x03),(0x0A,0x09),(0x08,0x06)], 0x10:[(1,0x06),(0x0D,0x0C),(0x0E,0x0A)],
   0x15:[(1,0x0A),(0x12,0x10),(0x13,0x0E)], 0x18:[(1,0x0E),(0x16,0x15)], 0x45:[(0x42,0x3D),(0x43,0x3E)],
   0x47:[(0x45,0x41),(0x44,0x3F)], 0x48:[(0x3F,0x3C),(0x46,0x45)], 0x4A:[(0x3F,0x3C),(0x48,0x47)], 0x4C:[(0x49,0x42),(0x4A,0x43)],
   0x50:[(0x4D,0x44),(0x4E,0x46)], 0x51:[(0x3F,0x3C),(0x4F,0x4C)], 0x54:[(0x3F,0x3C),(0x52,0x50)], 0x56:[(0x54,0x4B),(0x53,0x49)],
   0x59:[(0x3F,0x3C),(0x57,0x56)], 0x5D:[(0x5A,0x4E),(0x5B,0x57)], 0x60:[(0x3F,0x3C),(0x5E,0x5D)]}
SH=13   # products in units of 2^-13 (coefficient e=0: m/2^13, e=1: m/2^11, e=2: m/2^9, e=3: m/2^7)
def prods(w):
    out=[]
    for cs,src in F[w]:
        x=A[:,src]
        if cs==1: out.append(x<<SH)          # plain add of a read
        else:
            m,e=cw(cs); out.append(x*m*(1<<(2*e)))   # x*m*4^e / 2^13 = x * m*4^(e-1)/2^11
    return out
modes={
 'sum, floor':        lambda P: np.floor_divide(sum(P),1<<SH),
 'sum, round':        lambda P: np.floor_divide(sum(P)+(1<<(SH-1)),1<<SH),
 'sum, toward zero':  lambda P: np.trunc(sum(P)/(1<<SH)).astype(np.int64),
 'each floor':        lambda P: sum(np.floor_divide(q,1<<SH) for q in P),
 'each toward zero':  lambda P: sum(np.trunc(q/(1<<SH)).astype(np.int64) for q in P),
 'each round':        lambda P: sum(np.floor_divide(q+(1<<(SH-1)),1<<SH) for q in P),
}
print('share of exact matches per write step and rounding rule')
print('      '+' '.join(f'{k:>16s}' for k in modes))
tot={k:[0,0] for k in modes}
for w in F:
    P=prods(w); y=A[:,w]
    row=[]
    for k,f in modes.items():
        e=np.mean(f(P)==y); row.append(e); tot[k][0]+=np.sum(f(P)==y); tot[k][1]+=len(y)
    print(f'W {w:02X} '+' '.join(f'{e:16.3f}' for e in row))
print('all  '+' '.join(f'{tot[k][0]/tot[k][1]:16.3f}' for k in modes))
