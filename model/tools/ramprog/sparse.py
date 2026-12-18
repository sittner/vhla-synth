# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np, itertools, arith, sys
C=arith.load(); p,ops=arith.program()
A=np.concatenate(list(C.values()))
coef={s:arith.rp.coef(p[s][1]) for s in p if p[s][1] is not None}
W=[s for s in range(128) if ops.get(s)=='W']
res={}
for w in W:
    y=A[:,w]
    if np.std(y)==0: continue
    cand=[s for s in range(max(0,w-16),w) if s in ops]
    best=None
    for n in (1,2,3):
        for sub in itertools.combinations(cand,n):
            X=A[:,sub]; c,*_=np.linalg.lstsq(X,y,rcond=None); r=np.std(y-X@c)
            if best is None or r<best[0]: best=(r,sub,c)
        if best[0]<1.0: break
    r,sub,c=best; res[w]=(r,sub,c)
    near=lambda v: min(((abs(v-cv),s) for s,cv in coef.items() if cv), default=(9,0))
    print(f'W {w:02X}: resid {r:7.2f} = '+' + '.join(f'{cc:+.4f}·{ops[s]}{s:02X}' for s,cc in zip(sub,c))+'    nearest coefs: '+' '.join(f'{cc:+.4f}->{near(cc)[1]:02X}({coef[near(cc)[1]]:+.4f})' for cc in c))
