# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np, itertools, json, arith
C=arith.load(); p,ops=arith.program()
A=np.concatenate(list(C.values())).astype(np.int64)
T={int(k,16):v for k,v in json.load(open('t5_program.json')).items()}
def cw(s):
    w=T[s][1]&0x3fff; e=(w>>12)&3; m=w&0xfff
    if m&0x800: m-=4096
    return m,e
cval={s:cw(s)[0]*4.0**(cw(s)[1]-1)/2048 for s in T}
rule=lambda q: np.floor_divide(q,1<<13)+(q<0)
def term(cs,src):
    x=A[:,src]
    if cs is None: return x
    m,e=cw(cs); return rule(x*m*(1<<(2*e)))
done={0x09,0x0C,0x10,0x15,0x18,0x45,0x47,0x48,0x4A,0x4C,0x50,0x51,0x54,0x56,0x59,0x5D,0x60,0x1B}
W=[s for s in range(128) if ops.get(s)=='W' and s not in done]
out={}
for w in W:
    y=A[:,w].astype(float)
    if np.std(y)==0: print(f'W {w:02X}: constant {int(y[0])}'); continue
    cand=[s for s in range(max(0,w-20),w) if s in ops]
    best=None
    for n in (1,2,3,4):
        for sub in itertools.combinations(cand,n):
            X=A[:,sub].astype(float); c,*_=np.linalg.lstsq(X,y,rcond=None); r=np.std(y-X@c)
            if best is None or r<best[0]: best=(r,sub,c)
        if best[0]<1.5: break
    r,sub,c=best
    # match weights to coefficients (or 1.0 = plain add)
    assign=[]
    for cc in c:
        if abs(cc-1)<2e-3: assign.append(None); continue
        s=min(cval,key=lambda s: abs(cval[s]-cc)); assign.append(s)
    pred=sum(term(cs,src) for cs,src in zip(assign,sub))
    exact=np.mean(pred==A[:,w])
    out[w]=(sub,assign,exact,r)
    print(f'W {w:02X}: fit resid {r:7.2f}; ' + ' + '.join(f'{"" if cs is None else f"c{cs:02X}({cval[cs]:+.4f})·"}{ops[s]}{s:02X}' for cs,s in zip(assign,sub)) + f'   exact with the rule: {exact:.3f}')
