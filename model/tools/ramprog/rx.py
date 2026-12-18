# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Custom reverb programs in the RAM types 17-32: bank building, handshake bulk load, click captures on the bench host, IRs.
See docs/mb87126.md ("Custom programs in RAM"). Host side: host_hs.py (bulk load, unit in bulk-load mode), host.py, host_syx.py."""
import sys, os, subprocess, json, numpy as np
ROOT=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))   # the repository root
D=os.environ.get('RAMPROG_DIR', ROOT + '/assets/captures/ramprog')   # working directory (WAVs, banks, npy)
sys.path.insert(0,ROOT+'/model/tools'); import cpuroot; sys.path.append(cpuroot.cpu('model', 'tools'))   # benchhost.py, the CPU side's
import reverbprog as rp, hwsession as hs, benchhost
BANK=ROOT+'/assets/sysex/PN-D50-00.syx'
def msgs(path):
    d=open(path,'rb').read(); out=[]; i=0
    while (s:=d.find(b'\xf0',i))>=0:
        e=d.find(b'\xf7',s); out.append(d[s:e+1]); i=e+1
    return out
def dt1(addr,data):
    a=[addr>>14&0x7f,addr>>7&0x7f,addr&0x7f]; body=a+list(data)
    return bytes([0xf0,0x41,0,0x14,0x12]+body+[-sum(body)&0x7f,0xf7])
def slot_syx(rec,slot=0,path=D+'/slot.syx'):
    """DT1 messages for reverb RAM slot (0 = type 17): record (188 bytes) as 376 nibbles, low first"""
    nib=[]
    for b in rec: nib+=[b&15,b>>4]
    base=0xF000+slot*376
    out=b''
    for k in range(0,376,128): out+=dt1(base+k,nib[k:k+128])
    open(path,'wb').write(out); return path
host=benchhost.out; put=benchhost.put; get=benchhost.get      # the bench host (benchhost.py): command, copy to, copy from
def clicks_txt(path,n=10,interval=0.5,start=0.5,note=0x48):
    t=start; L=[]
    while len(L)<2*n:
        L+= [f'{t:.3f} 90 {note:02X} 64', f'{t+0.03:.3f} 80 {note:02X} 00']; t+=interval
    open(path,'w').write('\n'.join(L)+'\n'); return path
def capture(name,patch_args,n=10,interval=0.5,tail=1.0):
    syx=f'{D}/{name}.syx'
    subprocess.run([sys.executable,ROOT+'/model/tools/d50syx.py','temp',BANK,'0',*patch_args,'-o',syx],check=True,stdout=subprocess.DEVNULL)
    put(syx,f'{benchhost.DIR}/rx_p.syx'); put(clicks_txt(f'{D}/clicks.txt',n,interval),f'{benchhost.DIR}/rx_c.txt')
    r=host(f'cd ~/{benchhost.DIR} && {benchhost.NOPULSE}python3 model/tools/hwcap.py hw --patch rx_p.syx rx_c.txt --tail {tail} -o rx_out.wav')
    get(f'{benchhost.DIR}/rx_out.wav',f'{D}/{name}.wav'); return r.splitlines()[-1] if r else ''
def ir(name,dry='dry',interval=0.5,length=0.45,npy=True):
    r=subprocess.run([sys.executable,ROOT+'/model/tools/reverbir.py',f'{D}/{dry}.wav',f'{D}/{name}.wav','--interval',str(interval),'--len',str(length),'--npy',f'{D}/{name}.npy'],capture_output=True,text=True)
    return np.load(f'{D}/{name}.npy'), r.stdout

def activity_round(prefix, types=range(17, 33), out=None):
    """DRAM activity per reverb type (scope probes on IC1): loads a held-tone patch with each type, plays a loud chord,
    captures mso.dram_activity(); writes {type: {step: (neg share, distinct)}} to D/<prefix>_activity.json"""
    import time
    from mso import MSO, dram_activity
    m = MSO(); res = {}
    for t in types:
        syx = f'{D}/act.syx'
        subprocess.run([sys.executable, ROOT + '/model/tools/d50syx.py', 'temp', BANK, '0', '--dry', *hs.HOLD,
                        *hs.s(rev_type=t - 1, rev_bal=50), '-o', syx], check=True, stdout=subprocess.DEVNULL)
        put(syx, f'{benchhost.DIR}/p.syx')
        host(f'cd ~/{benchhost.DIR} && python3 host.py p.syx ' + ' '.join(f'90{n:02X}7F' for n in (0x3C, 0x40, 0x43, 0x48, 0x4C, 0x4F)))
        time.sleep(1.5)
        res[t] = dram_activity(m)
        host(f'cd ~/{benchhost.DIR} && python3 host.py - B07B00')
        act = [s for s, (neg, nv) in sorted(res[t].items()) if 0.05 < neg < 0.95]
        print(t, 'steps with signal:', len(act), ' '.join(f'{s:02X}' for s in act), flush=True)
    json.dump({t: {f'{s:02X}': v for s, v in r.items()} for t, r in res.items()}, open(out or f'{D}/{prefix}_activity.json', 'w'))
    return res
