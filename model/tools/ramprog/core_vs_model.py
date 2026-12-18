# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Impulse responses of the bit-exact core (core_ir.cpp) against the behavioural model (mb87126.py) for the ROM types."""
import json, subprocess, numpy as np, sys
sys.path.insert(0,'..'); import reverbprog as rp, mb87126 as mb
S=sys.argv[1]
base={int(k,16):v for k,v in json.load(open('t5_program.json')).items()}
recs=rp.records(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'..','..','..','roms','firmware','D550-V1.02.bin'))
def table(t):
    p=rp.program(recs[t-1]); T=dict(base)
    for s,(a,w) in p.items(): T[s]=(a if a is not None else T[s][0], w if w is not None else T[s][1])
    return p,T
def core(T,A=100000,N=16000):
    inp=''.join(f'{T[s][0]&0x3fff:x} {T[s][1]&0x3fff:x}\n' for s in range(128))
    return np.array([l.split() for l in subprocess.run([S+'/core_ir',str(A),str(N)],input=inp,capture_output=True,text=True).stdout.split('\n') if l],float)
if __name__=='__main__':
    for t in [int(x) for x in sys.argv[2:]] or (1,3,6,8,11,12,15,16):
        p,T=table(t); A=100000; N=16000; o=core(T,A,N); q=mb.params(p)
        xin=(rp.coef(T[0x02][1]&0x3fff) or rp.coef(T[0x04][1]&0x3fff))*(rp.coef(T[0x7E][1]&0x3fff)+rp.coef(T[0x7F][1]&0x3fff))*A
        m=mb.wet_ir(q,N,1.0)/(mb.K_HALL if q['kind']!='delay' else mb.K_DELAY)
        best=None
        for lag in range(0,6):
            x=m[:N-lag]; y=o[lag:]
            k=[np.dot(x[:,c],y[:,c])/max(np.dot(x[:,c],x[:,c]),1e-30) for c in (0,1)]
            r=[np.sum((y[:,c]-k[c]*x[:,c])**2)/max(np.sum(y[:,c]**2),1e-30) for c in (0,1)]
            if best is None or sum(r)<best[0]: best=(sum(r),lag,k,r)
        _,lag,k,r=best
        print(f'type {t:2d} {q["kind"]:5s}: lag {lag}, core/model gain L {k[0]/max(abs(xin),1e-9):+.4f} R {k[1]/max(abs(xin),1e-9):+.4f}, residual L {r[0]:.2e} R {r[1]:.2e}, core rms L {np.std(o[:,0]):.0f} R {np.std(o[:,1]):.0f}')
