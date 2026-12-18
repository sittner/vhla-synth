# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus write timing with the CPU's write strobe on the scope (CH2 = CPU pin 54 / IC23 pin 27; CH1 = sample sync, logic pods
on the DAC bus; docs/mb87137.md, "Write timing").  The loaded routine fw/remon/prog/chpulse.asm toggles one register with a
constant period; the scope triggers on a write burst (three pulses: register select, high nibble, low byte = commit).  Per
capture (10 ms) the time of every burst and of the sync edges is read with edge-time measurements, the DAC bus is decoded per
frame, and for every commit the first chip sample that uses the new value is found.  With
    u = commit time - start of that sample's frame, in steps of 244 ns from the first RAM read (1.87 us after the sync edge)
the register is used at step s = the largest u seen (a later write misses the sample), and u > s - 128 for all events.
  python3 chwr.py capture 9B 98 D6 ...      python3 chwr.py 9B ...      python3 chwr.py table      python3 chwr.py mixed"""
import json, os, subprocess, sys, time
import numpy as np
import chdacint as C
import chtime as T
import dacbus
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
PROG = os.path.join(ROOT, 'build', 'remon', 'chpulse.bin')
STEP = 31.25e-6 / 128
READ0 = 1.87e-6                                 # first RAM read after the sync edge (measured on the RAM bus 2026-11-11)
F, U, sg = C.F, C.U, C.sg
# targets seen on the L channel (not in chtime.TARGETS, which uses L for its reference): tap -> L gains
LT = {r: dict(extra={}, vals=(0x200, 0x400), off=4, ch=2, pred=(lambda v, x, xl, k, d=d: T.OUT(F(sg(v), T.T(x, k - 4 - d)))))
      for r, d in ((0x88, 16), (0x98, 16), (0xA8, 16), (0xB8, 16), (0x89, 32), (0x99, 32), (0xA9, 32), (0xB9, 32))}
LT[0xD1] = dict(extra={}, vals=(0x200, 0x400), off=4, ch=2, pred=lambda v, x, xl, k: T.OUT(F(sg(v), x[k - 4])))

# E taps (delay 16 in the bench setting) through the E -> R gain: tap delay, tremolo depth (frozen LFO, gain fitted)
for _b in (0x80, 0x90, 0xA0, 0xB0):
    LT[_b | 0xE] = dict(extra={_b | 0xA: T.H}, vals=(0xFD0, 0xFE0), off=3, pred=T.p_dly)
    LT[_b | 0x4] = dict(extra={_b | 0xA: T.H}, vals=(0x7FF, 0), off=3, lfo=True,
                        fit=lambda g, x, xl, k: T.OUT(F(T.H, F(g, F(U, x[k - 19])))))
# the lower input word: dry into L (D0), into the lower line 1 (D4, without the upper word: D5 = 0), into the upper line 1 (D7)
_xin = lambda v, x, xl, k: T.thru(F(-2048, C.sat(F(sg(v), xl[k - T.J + 1]))))
LT[0xD0] = dict(extra={}, vals=(0x200, 0x400), off=4, ch=2, pred=lambda v, x, xl, k: T.OUT(F(sg(v), xl[k - 3])))
LT[0xD4] = dict(extra={0xD5: 0, 0x8B: T.H}, vals=T.V2, off=T.J, pred=_xin)
LT[0xD7] = dict(extra={0xD6: 0, 0x9B: T.H}, vals=T.V2, off=T.J, pred=_xin)


def target(B):
    return LT[B] if B in LT else T.TARGETS[B]


def q(m, c):
    return m.q(c)


TSYNC = 31.24826e-6                             # sync period on this scope's time base (31.248 us + 0.26 ns)
PULSE = (0.0, 7.333e-6, 14.666e-6)              # the three write pulses of a burst (44 CPU clocks apart), 247 ns wide


def phase(t, T):
    """mean of t modulo T (circular), in 0..T"""
    z = np.exp(2j * np.pi * np.asarray(t) / T).mean()
    return (np.angle(z) / (2 * np.pi) % 1) * T


def grab(m):
    """one capture: logic words with their time base, sync edge times and write strobe edge times (first and last 30 each;
    the scope's edge-time measurement has a resolution of 0.1 - 0.2 us on a 10 ms window, hence the fits in bursts() / sync0())"""
    m.w(':SINGle'); time.sleep(0.4)
    while int(m.q(':OPERegister:CONDition?')) & 8: time.sleep(0.1)
    p1, xi, xo, _ = m.wave('POD1'); time.sleep(0.2)
    p2, _, _, _ = m.wave('POD2')
    v = p1.astype(np.uint32) | (p2.astype(np.uint32) << 8)
    def edges(sign, ch):
        n = int(float(m.q(f':MEASure:NEDGes? CHANnel{ch}' if sign == '-' else f':MEASure:PEDGes? CHANnel{ch}')))
        idx = sorted(set(list(range(1, min(n, 30) + 1)) + list(range(max(1, n - 29), n + 1))))
        return [float(m.q(f':MEASure:TEDGe? {sign}{k},CHANnel{ch}')) for k in idx]
    return v, xi, xo, edges('+', 1), edges('-', 2)


def sync0(e):
    """time of a sync edge near the start of the window, and the period: phases of the early and of the late edges"""
    e = np.array([t for t in e if t < 1e30])
    early, late = e[e < e.min() + 1.5e-3], e[e > e.max() - 1.5e-3]
    T = TSYNC
    for _ in range(3):
        pe, pl = phase(early, T), phase(late, T)
        d = (pl - pe + T / 2) % T - T / 2                  # drift of the phase over the window
        T += d / round((late.mean() - early.mean()) / T)
    pe = phase(early, T)
    first = e.min()
    return first + ((pe - first + T / 2) % T - T / 2), T


def bursts(e, n=80):
    """burst start times from the measured falling edges: t_j = a + (j // 2) P + (j odd) H, fitted"""
    e = np.array([t for t in e if t < 1e30])
    P, a = 328.67e-6, 0.0
    st = [t for i, t in enumerate(e[:30]) if i == 0 or t - e[i - 1] > 50e-6]      # burst starts among the first edges
    H = st[1] - st[0]                           # 161.5 or 167.1 us, depending on which burst triggered
    for _ in range(4):
        rows, rhs = [], []
        for t in e:
            best = None
            for j in range(-1, n):
                for pu in PULSE:
                    pred = a + (j // 2) * P + (j % 2) * H + pu
                    if best is None or abs(t - pred) < abs(best[0]): best = (t - pred, j, pu)
            if abs(best[0]) < 2e-6:
                rows.append([1, best[1] // 2, best[1] % 2]); rhs.append(t - best[2])
        a, P, H = np.linalg.lstsq(np.array(rows, float), np.array(rhs), rcond=None)[0]
    res = np.array(rhs) - np.array(rows, float) @ np.array([a, P, H])
    return a, P, H, float(res.std()), len(rhs)


def capture(B, name=None, windows=12, delay=0x30):
    import chdac, chbench
    t = target(B); v1, v0 = t['vals']
    regs = {**T.BASE, **t['extra'], B: v0}
    par = [B, v1 >> 8, v1 & 255, v0 >> 8, v0 & 255, 255, delay]
    chdac.run(chdac.scope(), 'tmp', [regs], n=1)
    if t.get('lfo'):                                    # a delay depth shows only away from LFO phase 0: let the LFO run for 2 s
        rate = (B & 0xF0) | (2 if B & 0xF == 6 else 3)
        chbench.remon(f'poke F007={rate:02X} F000=00 F001=01'); time.sleep(2.0)
        chbench.remon(f'poke F007={rate:02X} F000=00 F001=00')
    chbench.remon('write 0xC000 ' + ' '.join(f'{b:02X}' for b in open(PROG, 'rb').read()))
    chbench.remon('write 0xC0C0 ' + ' '.join(f'{b:02X}' for b in par))
    m = chdac.scope(10)
    for c in (':CHANnel2:DISPlay ON', ':CHANnel2:SCALe 2', ':CHANnel2:OFFSet 5', ':TRIGger:EDGE:SOURce CHANnel2',
              ':TRIGger:EDGE:LEVel 1.5', ':TRIGger:EDGE:SLOPe NEGative', ':TRIGger:HOLDoff 100e-6'):
        m.w(c)
    wins = []
    while len(wins) < windows:
        p = subprocess.Popen(['ssh', '-o', 'BatchMode=yes', chbench.HOST, chbench.REMON + '--timeout 300 call 0xC000'],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1.0); t0 = time.time()
        while len(wins) < windows and time.time() - t0 < 15:           # the routine runs for 21 s
            v, xi, xo, es, ew = grab(m)
            s0, per = sync0(es)
            s0 -= per * np.ceil((s0 - xo) / per - 1)                    # the first edge inside the record
            sync = s0 + per * np.arange(int((xo + len(v) * xi - s0) / per))
            rows = [[dacbus.signed16(w[k]) for k in ('y3a', 'y3b', 'L16', 'U16')] for w in dacbus.words_robust(v, xi, xo, sync)]
            wins.append(dict(s0=float(s0), per=float(per), sync_edges=es, wr_edges=ew, rows=rows))
        out = p.communicate()[0]
        if 'A=' not in out: raise RuntimeError(out)
    m.w(':TRIGger:EDGE:SOURce CHANnel1'); m.w(':TRIGger:EDGE:SLOPe POSitive'); m.w(':TRIGger:HOLDoff 60e-9')
    json.dump(dict(B=B, par=par, regs={f'{k:02X}': v for k, v in regs.items()}, win=wins),
              open(os.path.join(C.OUT, f'W_{name or f"{B:02X}"}.json'), 'w'))


def analyse(name, quiet=False):
    d = json.load(open(os.path.join(C.OUT, f'W_{name}.json')))
    t = target(d['B']); us = []; bad = 0
    g = T.fitgain([np.array(w['rows'], np.int64) for w in d['win']], t['fit']) if 'fit' in t else None
    for w in d['win']:
        a = np.array(w['rows'], np.int64); n = len(a); k = np.arange(120, n - 2)
        ba, bP, bH, rms, ne = bursts(w['wr_edges'])
        commits = np.array([ba + (j // 2) * bP + (j % 2) * bH for j in range(-1, 80)]) + PULSE[2] + 0.247e-6
        if g is not None: lab = T.labels([t['fit'](g, a[:, 1], a[:, 0], k), t['fit'](t.get('base', U), a[:, 1], a[:, 0], k)], a[k, 3], k, n)
        else: lab = T.labels([t['pred'](v, a[:, 1], a[:, 0], k) for v in t['vals']], a[k, t.get('ch', 3)], k, n)
        # value 1 = index 0 of vals.  A transition of the label at frame k means chip sample k - off is the first with the new
        # value; its frame starts at sync[k - off + 1]
        for kk in range(121, n - 2):
            if lab[kk] >= 0 and lab[kk - 1] >= 0 and lab[kk] != lab[kk - 1]:
                tuse = w['s0'] + w['per'] * (kk - t['off'] + 1) + READ0          # step 0 of the first sample with the new value
                c = commits[commits < tuse + 128 * STEP]
                if not len(c): continue
                u = (c[-1] - tuse) / STEP                                        # the last commit before the end of that frame
                if -192 < u < 128: us.append(u)
                else: bad += 1
    us = np.array(us)
    if not len(us):
        print(name, 'no events'); return None
    sys.stdout.flush()
    if not quiet:
        h = np.histogram(us, bins=np.arange(-190, 131, 10))[0]
        print(f'{name}: {len(us)} events ({bad} unmatched), u from {us.min():.1f} to {us.max():.1f} steps; histogram (10 steps from -190): {h.tolist()}')
    return us


def edge(us):
    """the 128-step window with the most events (u wraps: a use at step s of the frame before shows as s - 128): its last
    event and its first + 128 enclose the register's step; the number of events outside"""
    us = np.sort(us)
    cnt = [np.searchsorted(us, x + 128, 'right') - i for i, x in enumerate(us)]
    i = int(np.argmax(cnt)); w = us[i:i + cnt[i]]
    n = len(us) - len(w)
    return float(w[-1]) % 128, float(w[0]) % 128, int(n)


def mixed(name):
    """frames between the old and the new value whose output fits neither (a product that saw the coefficient change)"""
    d = json.load(open(os.path.join(C.OUT, f'W_{name}.json'))); t = target(d['B']); clean = odd = 0
    if 'fit' in t: return None
    for w in d['win']:
        a = np.array(w['rows'], np.int64); n = len(a); k = np.arange(120, n - 2)
        hit = np.array([t['pred'](v, a[:, 1], a[:, 0], k) == a[k, t.get('ch', 3)] for v in t['vals']])
        lab = np.full(n, -9); lab[k] = np.where(hit.sum(0) == 1, hit.argmax(0), np.where(hit.sum(0) == 0, -1, -2))
        for kk in range(122, n - 3):
            clean += lab[kk] >= 0 and lab[kk - 1] >= 0 and lab[kk] != lab[kk - 1]
            odd += lab[kk] == -1 and lab[kk - 1] >= 0 and lab[kk + 1] >= 0 and lab[kk + 1] != lab[kk - 1]
    return int(clean), int(odd)


if __name__ == '__main__':
    if sys.argv[1] == 'capture':
        for nm in sys.argv[2:]:
            for attempt in range(2):
                try:
                    capture(int(nm[:2], 16), nm); analyse(nm); break
                except Exception as ex:                 # scope link stall, monitor timeout: note it and go on
                    print(nm, 'failed:', repr(ex)[:200], flush=True); time.sleep(20)
    elif sys.argv[1] == 'table':
        import glob
        res = []
        for f in sorted(glob.glob(os.path.join(C.OUT, 'W_*.json'))):
            nm = os.path.basename(f)[2:-5]
            us = analyse(nm, quiet=True)
            if us is not None: res.append((*edge(us), nm, len(us)))
        for hi, lo, out, nm, n in sorted(res):
            print(f'  {nm}  step {hi:6.1f} .. {lo:6.1f}   ({n} events, {out} outside the window)')
    elif sys.argv[1] == 'mixed':
        import glob
        tot = [0, 0]
        for f in sorted(glob.glob(os.path.join(C.OUT, 'W_*.json'))):
            r = mixed(os.path.basename(f)[2:-5])
            if r: tot[0] += r[0]; tot[1] += r[1]
        print(f'{tot[0]} clean changes of value, {tot[1]} with a frame between that fits neither value')
    else:
        for nm in sys.argv[1:]: analyse(nm)
