# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Chorus write timing (docs/mb87137.md, "Write timing"): the loaded program fw/remon/prog/chtoggle.asm toggles two registers A
and B in a loop (commit of B a fixed time after the commit of A) while the DAC bus is captured.  Per event the first frame that
uses the new value of A and of B is read from the outputs; over many events at all phases against the sample frame
    mean(frame B - frame A) x 128 = delta + sA - sB        (steps of 244 ns; delta = commit A -> commit B, s = step of the use)
A == B (three values) measures delta itself: the fraction of events in which the first value is used for one frame.
  python3 chtime.py capture <name> <A> <A1> <A0> <B> <B1> <B0> [windows]      python3 chtime.py <name> ..."""
import json, os, subprocess, sys, time
import numpy as np
import chdacint as C
F, U, sg = C.F, C.U, C.sg
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
PROG = os.path.join(ROOT, 'build', 'remon', 'chtoggle.bin')
BASE = {0xD4: 0, 0xD5: 0x800, 0xDE: 0x800, 0xDF: 0x800}      # all four lines carry the upper input; taps: E 16, F 32


def capture(name, B, windows=40, events=250, delay=None, cal=False):
    """cal: the reference register alone, three values (measures delta)"""
    import chdac, chbench
    if delay is None: delay = 220 if not cal and TARGETS[B].get('lfo') else 48
    if cal:
        A = B; regs = {**BASE, A: H}; par = [A, 2, 0, A, 3, 0, 4, 0, 4, 0, events, delay]
    else:
        t = TARGETS[B]; A = t['ref']; (b1, b0), (a1, a0) = t['vals'], REFV
        regs = {**BASE, **t['extra'], A: a0, B: b0}
        par = [A, a1 >> 8, a1 & 255, B, b1 >> 8, b1 & 255, a0 >> 8, a0 & 255, b0 >> 8, b0 & 255, events, delay]
    chdac.run(chdac.scope(), 'tmp', [regs], n=1)
    code = open(PROG, 'rb').read()
    chbench.remon('write 0xC000 ' + ' '.join(f'{b:02X}' for b in code))
    chbench.remon('write 0xC0C0 ' + ' '.join(f'{b:02X}' for b in par))
    m = chdac.scope(10)
    p = subprocess.Popen(['ssh', '-o', 'BatchMode=yes', chbench.HOST, chbench.REMON + '--timeout 300 call 0xC000'],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(1.0)
    wins = []
    while len(wins) < windows and p.poll() is None:
        try:
            wins.append(chdac.decode(m.capture()).tolist())
        except TimeoutError:                # the scope's USB link stalls now and then: reopen it and go on
            time.sleep(5); m = chdac.scope(10)
    out = p.communicate()[0]
    if 'A=' not in out: raise RuntimeError(out)
    json.dump(dict(par=par, B=B, cal=cal, regs={f'{k:02X}': v for k, v in regs.items()}, win=wins),
              open(os.path.join(chdac.OUT, f'T_{name}.json'), 'w'))


# ---- per-frame decoding: which value of a register does a frame's output use? ------------------------------------------------
# All four lines carry the upper input x (BASE): line[j] = x[j].  A target = the register B under test with the extra settings
# that make it visible on the R channel alone, two values, and pred(v, x, xl, k) = the R word of frame k if the product of
# sample k - off used the value v.  The reference A is an E tap -> L gain (98, or 88 where B changes the upper line 1).
N, H, Z = 0x800, 0x400, 0
T = lambda x, i: F(U, F(U, x[i]))                      # a static tap (weight 0, tremolo gain U) of a line that carries x
OUT = lambda y: C.dac(F(U, C.sat(y)))
gain = lambda d: dict(ref=0x98, extra={}, vals=(0x200, H), off=3, pred=lambda v, x, xl, k, d=d: OUT(F(sg(v), T(x, k - 3 - d))))
thru = lambda line: OUT(F(H, F(U, F(U, line))))        # a line sample seen through a static tap and an output gain of 0.5
J = 35                                                 # line sample j = k - 35 is in the R word of frame k through an F tap (32)


def _t(ref, extra, vals, off, pred):
    return dict(ref=ref, extra=extra, vals=vals, off=off, pred=pred)


G2, V2 = (0x200, H), (0xC00, N)
p_in = lambda v, x, xl, k: thru(F(-2048, C.sat(F(sg(v), x[k - J]))))                        # input gain, then the write gain -1
p_wr = lambda v, x, xl, k: thru(F(sg(v), F(-2048, x[k - J])))                               # write gain of a line
p_fc = lambda v, x, xl, k: thru(F(U, F(sg(v), T(x, k - J - 16))))                       # block 1 feed C (E tap) into line 2
p_fd = lambda v, x, xl, k: thru(F(sg(v), T(x, k - J - 32)))                             # block 1 feed D (F tap)
p_fb = lambda v, x, xl, k: thru(F(-2048, C.sat(F(-2048, x[k - J]) + F(sg(v), F(H, T(x, k - J - 16))))))      # other tone's S2 into v
p_sc = lambda d: (lambda v, x, xl, k: thru(F(-2048, C.sat(F(-2048, x[k - J]) + F(H, F(sg(v), T(x, k - J - d)))))))   # S2 coefficient
TARGETS = {
    **{r: gain(16) for r in (0x8A, 0x9A, 0xAA, 0xBA)}, **{r: gain(32) for r in (0x8B, 0x9B, 0xAB, 0xBB)},
    0xD2: _t(0x98, {}, G2, 3, lambda v, x, xl, k: OUT(F(sg(v), x[k - 3]))),
    0xD3: _t(0x98, {0xD4: N}, G2, 3, lambda v, x, xl, k: OUT(F(sg(v), xl[k - 2]))),
    0xD6: _t(0x88, {0x9B: H}, V2, J, p_in), 0xDD: _t(0x88, {0x9B: H}, V2, J, p_wr),     # upper line 1 through 9B
    0xD5: _t(0x98, {0x8B: H}, V2, J, p_in), 0xDC: _t(0x98, {0x8B: H}, V2, J, p_wr),     # lower line 1 through 8B
    0xDF: _t(0x88, {0xBB: H}, V2, J, p_wr), 0xDE: _t(0x98, {0xAB: H}, V2, J, p_wr),     # line 2 through BB / AB
    0x9C: _t(0x88, {0xBB: H, 0xDF: Z}, G2, J, p_fc), 0x9D: _t(0x88, {0xBB: H, 0xDF: Z}, G2, J, p_fd),
    0x8C: _t(0x98, {0xAB: H, 0xDE: Z}, G2, J, p_fc), 0x8D: _t(0x98, {0xAB: H, 0xDE: Z}, G2, J, p_fd),
    0xDB: _t(0x88, {0x9B: H, 0xAC: H}, G2, J, p_fb), 0xD9: _t(0x98, {0x8B: H, 0xBC: H}, G2, J, p_fb),
    0xAC: _t(0x88, {0x9B: H, 0xDB: H}, G2, J, p_sc(16)), 0xAD: _t(0x88, {0x9B: H, 0xDB: H}, G2, J, p_sc(32)),
    0xBC: _t(0x98, {0x8B: H, 0xD9: H}, G2, J, p_sc(16)), 0xBD: _t(0x98, {0x8B: H, 0xD9: H}, G2, J, p_sc(32)),
}
# tremolo depths: the tap's (or the output's) gain is U at depth 0 and an unknown constant g at the other depth (frozen LFO,
# rate 0); g is fitted per run.  The effect is expected only when the LFO is recomputed (every 5 frames).
g_tap = lambda g, x, xl, k: OUT(F(H, F(g, F(U, x[k - J]))))
g_out = lambda g, x, xl, k: C.dac(F(g, C.sat(F(H, T(x, k - J)))))
for r, via in ((0x95, 0x9B), (0xB5, 0xBB), (0x85, 0x8B), (0xA5, 0xAB)):
    TARGETS[r] = dict(ref=0x88 if via == 0x9B else 0x98, extra={via: H}, vals=(0x7FF, Z), off=3, fit=g_tap, lfo=True)
TARGETS[0xC5] = dict(ref=0x98, extra={0x9B: H}, vals=(0x7FF, Z), off=3, fit=g_out, lfo=True)
# tap delay registers (F tap: 32 or 48 samples) and delay LFO depths (frozen LFO: the F tap moves by an unknown constant
# offset in 1/256 samples, fitted per run; `fit` gets the offset - 2048 as its first argument)
p_dly = lambda v, x, xl, k: OUT(F(H, T(x, k - 3 - (4096 - v))))


def g_off(o, x, xl, k):
    tot = 32 * 256 + o - 2048; ip = tot // 256; w = (tot - ip * 256) * 8
    return OUT(F(H, F(U, F(U - w, x[k - 3 - ip]) + F(w, x[k - 4 - ip]))))


for r, via in ((0x9F, 0x9B), (0xBF, 0xBB), (0x8F, 0x8B), (0xAF, 0xAB)):
    TARGETS[r] = _t(0x88 if via == 0x9B else 0x98, {via: H}, (0xFD0, 0xFE0), 3, p_dly)
    for o in (0x06, 0x07):
        TARGETS[(r & 0xF0) | o] = dict(ref=0x88 if via == 0x9B else 0x98, extra={via: H}, vals=(0x040, Z), off=3, fit=g_off, lfo=True, base=2048)
REFV = (0x200, H)                                      # reference gain values; L[k] belongs to sample k - 4


def labels(pred, y, k, n):
    lab = np.full(n, -1)
    hit = np.array([p == y for p in pred]); one = hit.sum(0) == 1
    lab[k[one]] = hit.argmax(0)[one]
    return lab


def fitgain(wins, fit):
    """the gain other than U that explains the most frames of a run"""
    G = np.arange(4096 if fit is g_off else 2047)[:, None]; tot = np.zeros(len(G), int)
    for a in wins:
        k = np.arange(120, len(a) - 2)
        tot += (fit(G, a[:, 1], a[:, 0], k[None, :]) == a[k, 3][None, :]).sum(1)
    if fit is g_off: tot[2048] = -1                     # offset 0 is the other state
    return int(tot.argmax())


def decode(a, B, g=None):
    """labels of the reference (L) and of the target (R) per frame, with their sample offsets"""
    x, xl = a[:, 1], a[:, 0]; n = len(a); k = np.arange(120, n - 2)
    t = TARGETS[B]
    la = labels([OUT(F(sg(v), T(x, k - 4 - 16))) for v in REFV], a[k, 2], k, n)
    if 'fit' in t: lb = labels([t['fit'](g, x, xl, k), t['fit'](t.get('base', U), x, xl, k)], a[k, 3], k, n)
    else: lb = labels([t['pred'](v, x, xl, k) for v in t['vals']], a[k, 3], k, n)
    return la, 4, lb, t['off']


def events(lab, off, frm, to):
    """sample numbers of the first frame with label `to` after a run of `frm` (None where frames around are undecided)"""
    out = []
    for k in range(1, len(lab)):
        if lab[k] == to and lab[k - 1] == frm:
            out.append(k - off)
    return out


def analyse(name, quiet=False):
    d = json.load(open(os.path.join(C.OUT, f'T_{name}.json')))
    res = []
    t = None if d['cal'] else TARGETS[d['B']]
    g = fitgain([np.array(w, np.int64) for w in d['win']], t['fit']) if t and 'fit' in t else None
    maxd = 9 if t and t.get('lfo') else 3
    for w in d['win']:
        a = np.array(w, np.int64)
        if d['cal']:                     # values per period: 0x200 (for delta), 0x300, then 0x400
            x = a[:, 1]; k = np.arange(120, len(a) - 2)
            lab = labels([OUT(F(v, T(x, k - 4 - 16))) for v in (H, 0x200, 0x300)], a[k, 2], k, len(a))
            for k in range(2, len(lab) - 1):
                if lab[k] == 2 and lab[k + 1] == 2 and lab[k - 2] == 0 and lab[k - 1] in (0, 1): res.append(int(lab[k - 1] == 1))
        else:
            la, oa, lb, ob = decode(a, d['B'], g)
            for frm, to in ((0, 1), (1, 0)):
                ea, eb = events(la, oa, frm, to), events(lb, ob, frm, to)
                for e in ea:
                    near = [f for f in eb if abs(f - e) <= maxd]
                    if len(near) == 1: res.append(near[0] - e)
    res = np.array(res)
    if not len(res):
        print(name, 'no events'); return None
    vals, cnt = np.unique(res, return_counts=True)
    m, e = res.mean() * 128, res.std() / np.sqrt(len(res)) * 128
    if g is not None: print(f'   fitted gain {g}')
    if not quiet: print(f'{name}: {len(res)} events {dict(zip(vals.tolist(), cnt.tolist()))}, mean x 128 = {m:.1f} +- {e:.1f} steps')
    return m, e, len(res)


def table(anchor=28):
    """all runs on disk: step of each register's use relative to the reference 98 (E tap -> L gain of upper block 1), and on
    the frame's step grid (first RAM read = step 0) with 98 at `anchor` (from the line-write gains at the RAM write steps)"""
    import glob
    cal, rows = [], {}
    for f in sorted(glob.glob(os.path.join(C.OUT, 'T_*.json'))):
        name = os.path.basename(f)[2:-5]
        d = json.load(open(f))
        if 'cal' not in d: continue
        r = analyse(name, quiet=True)
        if r is None: continue
        (cal if d['cal'] else rows.setdefault(d['B'], [])).append(r)
    w = lambda rs: (sum(m * n for m, e, n in rs) / sum(n for m, e, n in rs), sum(n for m, e, n in rs))
    delta, nc = w(cal)
    print(f'delta (commit A -> commit B) = {delta:.1f} steps from {len(cal)} runs, {nc} events (runs: {" ".join(f"{m:.1f}" for m, e, n in cal)})')
    ref88 = delta - w(rows[0x8A])[0] - (delta - w(rows[0x9A])[0])      # 88 against 98 = 8A against 9A
    print(f'reference 88 against 98: {ref88:.1f} steps')
    out = []
    for B, rs in rows.items():
        m, n = w(rs)
        r = delta - m + (ref88 if TARGETS[B]['ref'] == 0x88 else 0)
        out.append((r, B, n))
    for r, B, n in sorted(out):
        print(f'  {B:02X}  {r:+6.1f}   step {r + anchor:6.1f}   ({n} events)')
    return out


if __name__ == '__main__':
    if sys.argv[1] == 'capture':
        for nm in sys.argv[2:]:
            cal = nm.startswith('cal'); B = 0x98 if cal else int(nm[:2], 16)
            capture(nm, B, cal=cal); analyse(nm)
    elif sys.argv[1] == 'table':
        table()
    else:
        for n in sys.argv[1:]: analyse(n)
