# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""LA32 bench sweep (docs/la32_registers.md, "Bench through the monitor"), general cases: a case sets some partials (any slot,
output, pan, synth or PCM, ring) and fits the captured words one after the other. Sequence per case: all partials silent
(both ramps to 0), the case's partials held (PITCH FFFF), their registers written (ramps at speed 127, so they sit on their
targets before the capture), then released in order (PITCH writes last).

Fits: ('phase', word, p, fixed) = exact search over the 19 phase bits of partial p (synth), with the phases found for the
partials in `fixed` held ('phase26': all 26 bits, for PCM, about 2 minutes); ('release', word) = exact search over the
frames since the release (the phase starts from 0 at the release; even slots only, an odd slot follows the reset of the slot
before it under 1C1 = C1); ('ramp', word, p) = ramps still moving: frames since the release and the low 16 bits each ramp
kept through the hold.

  sweep2.py run CASES...    capture (bench) and compare;  sweep2.py check CASES...   compare stored captures again;
  sweep2.py list"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('LA32SIM_SKIP', '1')   # the first frame after a phase is set uses the old ring operand
import exp
import la32bench as B

WORDS = {(0, 0): 'lower1', (2, 1): 'lower2', (2, 0): 'upper2', (0, 1): 'upper1'}   # (out, side B) -> word


def P(out=0, pan=7, pitch=0x9134, f0=0xFF, f2=0xFF, wave=0, ctrl_hi=0x01, mode=1, pcm=0, ring=0, s0=0x7F, s2=0x7F):
    return dict(out=out, pan=pan, pitch=pitch, f0=f0, f2=f2, wave=wave, ctrl_hi=ctrl_hi, mode=mode, pcm=pcm, ring=ring,
                s0=s0, s2=s2)


def syn(out=0, pan=7, pitch=0x9134, cut=0xFF, amp=0xFF, res=0, pw=0, saw=1, ctrl_hi=0x01, ring=0):
    return P(out, pan, pitch, cut, amp, res << 8 | pw, ctrl_hi, saw, 0, ring)


def pcm(out=0, pan=7, pitch=0x9000, amp=0xFF, f2=0xFF, start=0x54, loop=0x54, len1=1, len2=8, interp=1, ring=0):
    return P(out, pan, pitch, amp, f2, start << 8 | loop, len1 << 4 | len2, interp, 1, ring)


def writes(p, s):
    ctrl = s['ctrl_hi'] << 8 | s['pcm'] << 7 | s['mode'] << 6 | s['ring'] << 5 | s['out'] << 3 | s['pan']
    return [(B.reg(0, p), s['f0'] << 8 | s['s0']), (B.reg(2, p), s['f2'] << 8 | s['s2']), (B.reg(1, p), s['wave']),
            (B.reg(4, p), ctrl)], (B.reg(3, p), s['pitch'])


CASES = {}


def case(name, parts, fits, group='lo', ctl=(), order=None):
    """ctl: control writes (LA32 offset 1C0 / 1C2, word = 1C1 1C0 / 1C3 1C2) before the case, on the bench and in the model
    (default 1C0 = 55, 1C1 = E1, 1C2 = 00, 1C3 = 60); order: release order of the partials (default: as listed)"""
    CASES[name] = dict(parts=parts, fits=fits, group=group, ctl=list(ctl), order=order)


A, Bw = 'lower1', 'lower2'          # out0-A (p16 default), out2-B
# ring modulation: partner = the slot before (the firmware allocates ring pairs as v, v + 1: p16 / p17)
case('r_ss', [(16, syn(0, 7)), (17, syn(2, 0, ring=1, pitch=0x9834))], [('phase', A, 16, []), ('phase', Bw, 17, [16])])
case('r_ss2', [(16, syn(0, 7, cut=0x80, res=0x80)), (17, syn(2, 0, ring=1, pitch=0x8F00, saw=0, pw=0x40))],
     [('phase', A, 16, []), ('phase', Bw, 17, [16])])
case('r_ss3', [(16, syn(0, 7, pitch=0x8800)), (17, syn(2, 0, ring=1, pitch=0x9F00))],
     [('phase', A, 16, []), ('phase', Bw, 17, [16])])
case('r_ss4', [(16, syn(0, 7, pitch=0xA234, saw=0, pw=0x20)), (17, syn(2, 0, ring=1, pitch=0x8C00, cut=0xA0, res=0x60))],
     [('phase', A, 16, []), ('phase', Bw, 17, [16])])
case('r_sp', [(16, syn(0, 7, pitch=0x9000)), (17, pcm(2, 0, start=0xB1, loop=0xB1, len1=8, len2=8, interp=0, pitch=0x9100, ring=1))],
     [('phase', A, 16, []), ('phase26', Bw, 17, [16])])
case('r_sq1', [(16, syn(0, 7, cut=0x80, res=0x80)), (17, syn(2, 0, ring=1, pitch=0x8F00, saw=0, pw=0x40))],
     [('phase', A, 16, []), ('phase', Bw, 17, [16])])     # r_ss2 again
case('r_sq2', [(16, syn(0, 7, pitch=0x9600)), (17, syn(2, 0, ring=1, pitch=0x8600, saw=0, pw=0x00))],
     [('phase', A, 16, []), ('phase', Bw, 17, [16])])
case('r_alone', [(17, syn(2, 0, ring=1))], [('phase', Bw, 17, [])])
# reset pairs: slot v + 8 takes its reset from slot v (control 1C1 = E1); both with the same settings
case('pair', [(16, syn(0, 7)), (24, syn(2, 0))], [('phase', A, 16, []), ('phase', Bw, 24, [])])
# pan: side A of out0 (p16) and side B of out2 (p17) for the same pan value
for k in range(1, 7):
    case(f'pan{k}', [(16, syn(0, k)), (17, syn(2, k, pitch=0x8A00))], [('phase', A, 16, []), ('phase', Bw, 17, [])])
# PCM: the firmware's Fantasia waves, interpolating and not

# envelope ramps still running at the capture (release fit: ramps start from their reset values at the release, file 0 from 0,
# file 2 from 1C3 & F0 = 0x60): level up slowly, cutoff up slowly, level down
def ramp(sp, **k):
    s = syn(**k)
    s.update(sp)
    return s



# which LA32 frame does a word sample? reset pairs (v, v + 8, released together, same settings) on the same output: the word
# is the sum of both in the same frame if the output takes every slot of one LA32 frame
case('lag1', [(0, syn(0, 7)), (8, syn(0, 7)), (7, syn(2, 0, pitch=0x8A00)), (15, syn(2, 0, pitch=0x8A00))],
     [('phase', A, '0,8', []), ('phase', Bw, '7,15', [])], order=[8, 15, 0, 7])
case('lag2', [(16, syn(0, 7)), (24, syn(0, 7)), (23, syn(2, 0, pitch=0x8A00)), (31, syn(2, 0, pitch=0x8A00))],
     [('phase', A, '16,24', []), ('phase', Bw, '23,31', [])], order=[24, 31, 16, 23])

# audible PCM (even slots 16 / 18: their own reset in both pairings, so the release fit holds) and ramps
case('pcm3', [(16, pcm(0, 7, start=0x54, loop=0x54, len1=9, len2=8)), (18, pcm(2, 0, start=0x40, loop=0x5A, len1=9, len2=8,
                                                                             interp=0, f2=0xE0, pitch=0x8C00))],
     [('release', A), ('release', Bw)])
case('pcm4', [(16, pcm(0, 7, start=0xB1, loop=0xB1, len1=8, len2=8, pitch=0xA800)), (18, pcm(2, 0, start=0x9C, loop=0x9C, len1=0xC,
                                                                                            len2=0xC, pitch=0x8000))],
     [('release', A), ('release', Bw)])
case('ramp3', [(16, ramp(dict(f0=0xFF, s0=0x58), out=0, pan=7)), (18, ramp(dict(f2=0x80, s2=0xD0), out=2, pan=0, pitch=0x8A00))],
     [('ramp', A, 16), ('ramp', Bw, 18)], ctl=[(0x1C2, 0xF000)])
case('ramp4', [(16, ramp(dict(f2=0x90, s2=0xC8, f0=0xC0, s0=0x5C), out=0, pan=7, res=0x80)), (18, ramp(dict(f0=0xE0, s0=0x50), out=2,
                                                                                                  pan=0, saw=0, pw=0x60))],
     [('ramp', A, 16), ('ramp', Bw, 18)], ctl=[(0x1C2, 0xF000)])

# level 0 with the filter open: the leak of a level-0 synth partial (docs/la32_registers.md, "Bit-exact check")
case('leak', [(16, syn(0, 7, amp=0x00)), (18, syn(2, 0, amp=0x00, cut=0x80, res=0x80, pitch=0x8A00))],
     [('phase', A, 16, []), ('phase', Bw, 18, [])])
case('leak2', [(16, syn(0, 7, amp=0x00, saw=0, pw=0x40, pitch=0x7000)), (18, syn(2, 0, amp=0x08, pitch=0xA000))],
     [('phase', A, 16, []), ('phase', Bw, 18, [])])

# smoothing (file 5): group 2 (partials 16-23) working copies w186 / w187 / w188 (pulse width / cutoff / level offsets:
# la32.cpp adds w187 to the WAVE high byte, the cutoff base; the "resonance" here was the old name of that byte)
# from other targets than the firmware's 8000 / 8000 / Fxxx
SM = lambda a, b, c: [(B.reg(5, 16), a), (B.reg(5, 17), b), (B.reg(5, 18), c)]
case('smooth1', [(16, syn(0, 7, saw=0, pw=0x40, cut=0xC0, res=0x40)), (18, syn(2, 0, cut=0x90, res=0x80, pitch=0x8A00))],
     [('phase', A, 16, []), ('phase', Bw, 18, [])], ctl=SM(0xA000, 0x6000, 0xE000))
case('smooth2', [(16, syn(0, 7, saw=0, pw=0x80, cut=0xC0)), (18, syn(2, 0, cut=0x70, res=0xC0, pitch=0x8A00))],
     [('phase', A, 16, []), ('phase', Bw, 18, [])], ctl=SM(0x3000, 0xC000, 0x7FFF))

SILENT = [x for p in range(32) for x in ((B.reg(0, p), 0x00FF), (B.reg(2, p), 0x00FF))]


CTL0 = [(0x1C0, 0xE155), (0x1C2, 0x6000)]


def setup_of(c):
    regs, rel = list(CTL0) + list(c.get('ctl', [])), {}
    for p, s in c['parts']:
        r, x = writes(p, s)
        regs += r
        rel[p] = x
    order = c.get('order') or [p for p, _ in c['parts']]
    return regs + [('run', 64)], [rel[p] for p in order]     # held with the new registers for a while, as on the bench


def _sim(script):
    import subprocess
    return subprocess.run(B.SIMCMD, input=script, capture_output=True, text=True, cwd=B.ROOT,
                          env={**os.environ, 'LA32SIM_SKIP': '0'}).stdout


def rampfit(setup, h, p, acc, ncand=12, ks=None):
    """ramps still moving at the capture: the frames since the release k (candidates from the release search) and the
    low 16 bits each moving ramp kept through the hold (unknown on the bench: the ramp accumulates during the hold with its
    level bits cleared), fitted exactly; returns dict(exact, k, ramps)"""
    pre = exp.INIT + B.script_writes(exp.SMOOTH) + B.script_writes(exp.RESET) + 'run 4000\n' + B.script_writes(setup)
    a = B.sim(pre + 'out 300000\n')[:, acc]
    from numpy.lib.stride_tricks import sliding_window_view
    e = (sliding_window_view(a, len(h)) == h).sum(1)
    best = dict(exact=0)
    for k in (ks if ks is not None else np.argsort(-e)[:ncand]):
        st = [int(x, 16) for x in _sim(pre + f'run {k}\nget 0 {p}\nget 1 {p}\n').split()]
        tg = [B.reg(0, p), B.reg(2, p)]
        regs = dict(x for x in setup if x[0] != 'run')
        moving = [f for f in (0, 1) if (st[f] & 0xffff) != 0 or (st[f] >> 18) != (regs[tg[f]] >> 8)]
        vals = h.tolist()
        hv = ' '.join(map(str, vals))
        if not moving:
            continue
        if len(moving) == 1:
            f = moving[0]
            out = _sim(pre + f'run {k}\nphasefit {f}:{p} {acc} {st[f] - 65536} 1 {2 * 65536} 0 {len(h)} {hv}\n')
            end = [l for l in out.split('\n') if l.startswith('end')][0].split()
            r = dict(exact=int(end[3]), k=int(k), ramps={f: int(end[2]) - st[f]})
        else:
            r = dict(exact=0)
            for d0 in range(-65536, 65536, 512):
                out = _sim(pre + f'run {k}\nram 0 {p} {(st[0] + d0) & 0x3ffffff:X}\n'
                           f'phasefit 1:{p} {acc} {st[1] - 65536} 1 {2 * 65536} 0 {len(h)} {hv}\n')
                end = [l for l in out.split('\n') if l.startswith('end')][0].split()
                if int(end[3]) > r['exact']:
                    r = dict(exact=int(end[3]), k=int(k), ramps={0: d0, 1: int(end[2]) - st[1]})
                if r['exact'] == len(h):
                    break
        if r['exact'] > best['exact']:
            best = r
        if best['exact'] == len(h):
            break
    best['n'] = len(h)
    return best


def run_case(name, hw, scope=None):
    c = CASES[name]
    regs, rel = setup_of(c)
    if hw:
        B.write(SILENT + [(B.reg(3, p), 0xFFFF) for p, _ in c['parts']] + exp.SMOOTH + regs + rel + list(CTL0))
        d = scope.capture(c['group'], name)
    else:
        d = B.load(name)
    res, phases = {}, {}
    for f in c['fits']:
        w = f[1]
        h, fr = d[w], d['frame']
        if f[0] in ('phase', 'phase26'):
            p, fixed = f[2], f[3]
            extra = ''.join(f'ram 2 {q} {phases[q]:X}\n' for q in fixed if q in phases)
            hits, bp, bk = exp.phasefit(regs + rel, h, p, B.WORD_ACC[w], tol=0, n=len(h), extra=extra,
                                        count=1 << (26 if f[0] == 'phase26' else 19))
            if hits:
                phases[p] = hits[0][0]
            r = dict(exact=bk, n=len(h), phases=[x[0] for x in hits][:4])
        elif f[0] == 'ramp':
            r = rampfit(regs + rel, h, f[2], B.WORD_ACC[w])
        else:
            m = exp.model(regs + rel, 300000, [w])[w]
            k, e = B.best(m, h, fr)
            r = dict(exact=e, n=len(h), offset=k)
        r['peak'] = int(np.abs(h).max())
        res[w] = r
        print(f'{name} {w}: exact {r["exact"]} / {r["n"]}, peak {r["peak"]}', flush=True)
    return res


if __name__ == '__main__':
    cmd = sys.argv[1]
    names = sys.argv[2:] or list(CASES)
    if cmd == 'list':
        for n, c in CASES.items():
            print(n, c)
        sys.exit()
    scope = B.Scope() if cmd == 'run' else None
    out = os.path.join(B.OUT, 'sweep2.json')
    allres = json.load(open(out)) if os.path.exists(out) else {}
    for n in names:
        allres[n] = dict(case=CASES[n], result=run_case(n, cmd == 'run', scope))
        json.dump(allres, open(out, 'w'), indent=1)
