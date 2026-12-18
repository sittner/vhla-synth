# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np, itertools, json, arith, warnings
warnings.filterwarnings('ignore')
exec(open('eqfit.py').read().split("done={")[0])
SUBS={0x1A:((0x11,0x12,0x14),(-0.9907,1.0,0.9761)), 0x20:((0x14,0x16,0x1A),(-0.8833,0.8872,1.0)), 0x25:((0x12,),(1.0,)),
      0x35:((0x25,),(1.584,)), 0x64:((0x55,0x58,0x5B),(0.96,1.0,-0.9907)), 0x68:((0x58,0x64),(0.077,0.9067)),
      0x6B:((0x58,),(1.0,)), 0x7E:((0x6B,),(1.584,))}
for w,(sub,wt) in SUBS.items():
    opts=[]
    for src,v in zip(sub,wt):
        o=[None] if abs(v-1)<2e-3 else []
        o+=[s for s in range(max(0,w-10),w+1) if s in cval and cval[s]!=0 and abs(cval[s]-v)<=0.01*abs(v)+1e-4]
        if abs(v-1)<2e-3: o+=[s for s in range(max(0,w-10),w+1) if s in cval and abs(cval[s]-1)<1e-9]
        opts.append(o or [min(cval,key=lambda s: abs(cval[s]-v))])
    best=None
    for ch in itertools.product(*opts):
        pred=sum(term(cs,src) for cs,src in zip(ch,sub)); e=np.mean(pred==A[:,w])
        if best is None or e>best[0]: best=(e,ch)
    e,ch=best
    print(f'W {w:02X} = '+' + '.join(('' if cs is None else f'c{cs:02X}({cval[cs]:+.5f})·')+f'{ops[s]}{s:02X}' for cs,s in zip(ch,sub))+f'   exact {e:.4f}   (options per term: {[len(o) for o in opts]})')
