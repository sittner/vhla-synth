# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np, json, itertools, arith, warnings
warnings.filterwarnings('ignore')
rule=lambda q: np.floor_divide(q,1<<13)+(q<0)
def tab(f): return {int(k,16):v for k,v in json.load(open(f)).items()}
def cw(T,s):
    w=T[s][1]&0x3fff; e=(w>>12)&3; m=w&0xfff
    if m&0x800: m-=4096
    return m,e
def cval(T,s): m,e=cw(T,s); return m*4.0**(e-1)/2048
sets={'boost':(tab('t5eqb_program.json'),np.concatenate(list(arith.load('fq_eqb_*.pkl').values())).astype(np.int64)),
      'cut':(tab('t5eqc_program.json'),np.concatenate(list(arith.load('fq_eqc_*.pkl').values())).astype(np.int64)),
      'flat':(tab('t5_program.json'),np.concatenate(list(arith.load('fs_t5_*.pkl').values())).astype(np.int64))}
def term(T,A,cs,src):
    x=A[:,src]
    if cs is None: return x
    m,e=cw(T,cs); return rule(x*m*(1<<(2*e)))
for w,srcs in ((0x30,(0x25,0x1E,0x21,0x22,0x24)),(0x7A,(0x6B,0x65,0x62,0x67,0x6A))):
    T,A=sets['boost']
    X=A[:,srcs].astype(float); c,*_=np.linalg.lstsq(X,A[:,w].astype(float),rcond=None)
    print(f'W {w:02X} real fit (boost):', ' '.join(f'{s:02X}:{v:+.5f}' for s,v in zip(srcs,c)), ' resid', np.std(A[:,w]-X@c).round(2))
    opts=[[None] if abs(v-1)<2e-3 else [s for s in T if cval(T,s)!=0 and abs(cval(T,s)-v)<=0.03*abs(v)+1e-3] for v in c]
    print('   candidates per term:', [[f'{s:02X}' if s is not None else '1' for s in o] for o in opts])
    best=(0,None)
    for ch in itertools.product(*opts):
        e=np.mean(sum(term(T,A,cs,s) for cs,s in zip(ch,srcs))==A[:,w])
        if e>best[0]: best=(e,ch)
    e,ch=best
    print('   best:',round(e,4),' '+' + '.join(('' if cs is None else f'c{cs:02X}({cval(T,cs):+.5f})·')+f'{s:02X}' for cs,s in zip(ch,srcs)))
    for name,(T2,A2) in sets.items():
        print(f'     {name:5s}: exact {np.mean(sum(term(T2,A2,cs,s) for cs,s in zip(ch,srcs))==A2[:,w]):.4f}')
