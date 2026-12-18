# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
import sys, json; sys.path.insert(0,'.')
from rx import *
sys.path.insert(0, ROOT + '/model/tools'); import need   # the inputs' places (docs/checks.md)
recs=rp.records(ROOT+'/'+need.path('eprom')); t1=recs[0]
W0=[t1[2*k]|t1[2*k+1]<<8 for k in range(94)]
steps=json.load(open(ROOT+'/assets/captures/2026-11-11/scope/reverb_steps.json'))['1']
ops={int(k):v[0] for k,v in steps.items()}
READS=[s for s in rp.W1_STEPS if ops.get(s)=='R']; WRITES=[s for s in rp.W1_STEPS if ops.get(s)=='W']
DLY={s:100+41*i for i,s in enumerate(READS)}
def enc(v):
    """coefficient word for value v (bits 13-12 exponent e, 12-bit signed mantissa: m * 4^(e-1) / 2048)"""
    if v==0: return 0
    for e in (0,1,2,3):
        m=round(v*2048/4**(e-1))
        if -2048<=m<2048 and (e==3 or abs(m)>=512 or e==0 and False): return e<<12|(m&0xfff)
    return 3<<12|(round(v*2048/16)&0xfff)
def record(coefs,dly=DLY):
    ww=list(W0)
    for k,s in enumerate(rp.W1_STEPS):
        ww[k]=(2-dly[s])%16384 if s in dly else 16383 if s==0x1B else 6000+64*WRITES.index(s)   # 1B: -1 in every type (output hand-over)
    for k,s in enumerate(rp.W2_STEPS):
        ww[39+k]=enc(coefs[s]) if s in coefs else 0
    return bytes(b for x in ww for b in (x&0xff,x>>8))
def bank(records,path):
    mem={}
    for m in msgs(BANK):
        a=m[5]<<14|m[6]<<7|m[7]
        for i,b in enumerate(m[8:-2]): mem[a+i]=b
    for t,rec in enumerate(records):
        nib=[]
        for b in rec: nib+=[b&15,b>>4]
        for i,x in enumerate(nib): mem[0xF000+t*376+i]=x
    out=b''
    for m in msgs(BANK):
        a=m[5]<<14|m[6]<<7|m[7]; out+=dt1(a,[mem[a+i] for i in range(len(m)-10)])
    open(path,'wb').write(out)
