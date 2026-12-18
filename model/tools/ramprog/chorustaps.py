# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus types on the DAC bus (docs/mb87137.md, "DAC bus check"): records 3 long windows per static type (if not there yet) and
fits the measured output against the chorus model's taps (mb87137.py --ir) for the same register state."""
import sys, time, pickle, numpy as np, subprocess, re, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rx import *
sys.path.insert(0, ROOT + '/model/tools'); import mso, dacbus, need
S = os.path.join(tempfile.gettempdir(), 'chorustaps')      # scratch: the emulator's MIDI script and FX logs ($TMPDIR)
os.makedirs(S, exist_ok=True)
NAMES = ['Chorus 1', 'Chorus 2', 'Flanger 1', 'Flanger 2', 'Feedback Chorus', 'Tremolo', 'Chorus Tremolo', 'Dimension']
CH = ' '.join(f'90{n:02X}64' for n in (0x3C, 0x40, 0x43)); OFF = ' '.join(f'80{n:02X}00' for n in (0x3C, 0x40, 0x43))
def run(t, m=None, scale=24.57, maxlag=1300):
    tag = f'ty{t}'; syx = f'{D}/{tag}.syx'
    subprocess.run([sys.executable, ROOT + '/model/tools/d50syx.py', 'temp', BANK, '0', '--dry', *hs.HOLD, *hs.s(rev_type=0, rev_bal=50),
                    *hs.s(u_type=t, u_bal=100, u_depth=0), '--set', '415=0', '-o', syx], check=True, stdout=subprocess.DEVNULL)
    open(S + '/m.txt', 'w').write(f'10.0 @{syx} 50\n')
    subprocess.run([ROOT + '/build/d550emu', '--irom', ROOT + '/' + need.path('ic25'), '--eprom', ROOT + '/' + need.path('eprom'),
                    '--seconds', '11.5', '--midi-in', S + '/m.txt', '--fx-log', S + f'/fx_{tag}.log'], cwd=ROOT, capture_output=True)
    ir = subprocess.run([sys.executable, ROOT + '/model/tools/mb87137.py', S + f'/fx_{tag}.log', '--ir', '--tone', 'upper', '--len', '2400'],
                        capture_output=True, text=True).stdout
    taps = {line[0]: [(int(a), float(b)) for a, b in re.findall(r'(\d+)=([+-][\d.]+)', line)] for line in ir.splitlines() if line[:1] in 'LR'}
    if m is not None and not os.path.exists(f'{D}/T_{tag}_3.pkl'):
        put(syx, f'{benchhost.DIR}/{tag}.syx'); host(f'cd ~/{benchhost.DIR} && python3 host.py {tag}.syx {CH}'); time.sleep(0.5)
        for i in range(3):
            m.w(':ACQuire:MODE RTIMe'); m.w(':TIMebase:SCALe 5E-3'); m.w(':TIMebase:POSition 24.9E-3')
            c = m.capture(); pickle.dump(c, open(f'{D}/T_{tag}_{i + 1}.pkl', 'wb')); time.sleep(1.0)
        host(f'cd ~/{benchhost.DIR} && python3 host.py - {OFF}'); time.sleep(1.5)
    A = [x.astype(float) for x in dacbus.load(f'T_{tag}_*.pkl').values()]
    print(f'type {t} {NAMES[t]}:', flush=True)
    for oi, chn, extra in ((1, 'R', 1), (0, 'L', 2)):
        tp = [(d, g) for d, g in taps.get(chn, []) if abs(g) >= 0.02 and d + extra < maxlag]
        if not tp: print(f'   {chn}: no model taps'); continue
        lags = [d + extra for d, _ in tp]; mx = max(lags) + 5
        X = np.concatenate([np.stack([a[mx - l:len(a) - l, 3] for l in lags] + [np.ones(len(a) - mx)], 1) for a in A])
        y = np.concatenate([a[mx:, oi] for a in A])
        k, *_ = np.linalg.lstsq(X, y, rcond=None); r = y - X @ k
        print(f'   {chn}: ' + '  '.join(f'{d}:{g:+.3f}->{kk / scale:+.3f}' for (d, g), kk in zip(tp, k)) + f'   resid {r.std() / y.std() * 100:.2f} %', flush=True)
if __name__ == '__main__':
    m = mso.MSO()
    for t in [int(x) for x in sys.argv[1:]] or (0, 1, 2, 3, 4, 6):
        run(t, m)
