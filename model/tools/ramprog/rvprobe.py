# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reverb chip step probing through the monitor (docs/mb87126.md, "Machine", "Step probing"): one coefficient changed at a time,
the reverb DRAM captured before and after. Pods on DQ1-DQ4 of IC4 ... IC1 = DR8 ... DR23 (D0-D3 = IC4 = bits 8-11, ..., D12-D15 =
IC1 = bits 20-23, bit 23 stored inverted), the 32 kHz sync on CH2 (RVPROBE_TRIG or MSO_TRIG = n for another channel; the captures of 2026-11-15: CH2 sync,
CH3 /DOE, CH1 open); bench state from chsetup.sh. Values: the top 16 bits of each 24-bit
access word (word >> 8, signed).
  rvprobe.py check NAME                 capture once, compare the writes with the machine's prediction from the captured reads
  rvprobe.py probe STEP COEF NAME       capture, set coefficient STEP to COEF (14-bit word, hex), capture, restore, capture
  rvprobe.py la32 NAME [N [T0 T1]]      capture N windows and store the four LA32 output words of every frame (NAME.json);
                                        with T0 T1: before each window replay the LA32 writes T0..T1 s of chord.la32 (the
                                        note-ons) through the monitor and capture right after (delay recorded per window):
                                        the LA32 drives DR8-DR23 in slots 15 / 47 / 79 / 111 (lower partial 2, lower partial 1,
                                        upper partial 2, upper partial 1), 16-bit offset binary, latched for c10 / c30 / c50 / c70
CHDIR selects the replayed program (as for chsetup.sh)."""
import json, os, pickle, sys, time
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mso
import rvprog as R
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
OUT = os.path.join(ROOT, 'assets', 'captures', '2026-11-15', 'reverb')
FX = os.path.join(ROOT, os.environ.get('CHDIR', 'build/chbench'), 'chord_fx.txt')     # the program chsetup.sh replayed (CHDIR)


def scope():
    m = mso.MSO()
    m.setup(scale=200e-6, pos=990.64e-6, trig=int(os.environ.get('RVPROBE_TRIG', 0)) or None)   # 2 ms, 16 ns per sample: 63 frames
    m.w(':ACQuire:MODE RTIMe')
    return m


def grab(m, name):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name + '.pkl')
    if os.path.exists(path) and not os.environ.get('RVPROBE_OVERWRITE'):
        raise RuntimeError(f'{path} exists')
    c = m.capture()
    pickle.dump(c, open(path, 'wb'))
    return decode(c)


def top16(x):
    """D15..D0 = word bits 23..8, bit 23 inverted on the bus -> signed word >> 8"""
    x ^= 0x8000
    return x - 65536 if x & 0x8000 else x


def decode(c):
    """frames x 128 array of word >> 8 (NaN where a step has no access)"""
    d = mso.dram_data_sf(*c)
    nf = max(k for k, s in d) + 1
    a = np.full((nf, 128), np.nan)
    for (k, s), v in d.items():
        if R.OPS[s] != '-': a[k, s] = top16(v)
    return a


def program():
    """{step: (address word, coefficient word)} as replayed from the fx log (the patch's program)"""
    reg = {}
    for l in open(FX):
        p = l.split()
        if len(p) == 7 and p[1] == 'reverb':
            st, b1, b2, b3, b4 = (int(x, 16) for x in p[2:7])
            if st | b1 | b2 | b3 | b4: reg[st & 0x7f] = ((b2 << 8 | b1) & 0x3fff, (b4 << 8 | b3) & 0x3fff)
    return reg


def predict(a, words, local=False):
    """writes predicted by the machine from the captured reads (values x 256 + 128, so the truncation is about +-1 in the result).
    local: the captured write values replace the machine's own as operands (and as the base of a continued sum), so a change
    shows only at the write it enters directly. Also returns the held sums S, T, U per frame (for the operand search)."""
    cp = R.Compiled(); m = R.Machine(cp, words)
    out = np.full(a.shape, np.nan); held = {k: np.full(len(a), np.nan) for k in ('S', 'T', 'U')}
    for f in range(len(a)):
        for s in range(128):
            v = a[f, s]
            # reads from the capture; the outside words (tone inputs, chorus return) are not captured: their writes are not
            # compared (R.EXTERNAL) and nothing takes them as an operand register value
            bus = int(v) * 256 + 128 if R.OPS[s] == 'R' and not np.isnan(v) else 0 if R.MEM[s] in 'RX' else None
            got = m.step(bus)
            if R.OPS[s] == 'W' and got is not None:
                out[f, s] = got / 256
                if local and not np.isnan(v):
                    cv = int(v) * 256 + 128
                    if m.wf is not None: m.wf = (m.wf[0], cv)
                    if s in cp.chain.values(): m.acc[cp.acc_of[s]] += cv - got    # keeps a product added in the same step
            for k, at in (('S', 0x02), ('T', 0x09), ('U', 0x46)):
                if s == at: held[k][f] = m.acc[cp.acc_of[k]] / 256
    return out, held


def candidates(a, held, step):
    """operand candidates for a product at `step`: every access value usable there (reads from r + 2, writes from w + 1, of
    this or the previous frame) and the held sums; {name: series per frame (word >> 8)}"""
    c = {}
    for r in range(128):
        if R.OPS[r] == '-': continue
        lag = 2 if R.OPS[r] == 'R' else 1
        if (step - r) % 128 < lag: continue
        same = r <= step - lag
        ser = a[:, r] if same else np.concatenate(([np.nan], a[:-1, r]))
        c[f'{"" if same else "p"}{R.OPS[r]}{r:02X}'] = ser
    for k, v in held.items(): c[k] = v
    return c


def compare(a, words, skip=3):
    p, _ = predict(a, words)
    res = {}
    for s in range(128):
        if R.OPS[s] != 'W' or s in R.EXTERNAL or s not in R.SUMS: continue
        d = (a[skip:, s] - p[skip:, s])
        d = d[~np.isnan(d)]
        res[s] = (int(np.sum(np.abs(d) <= 2)), len(d), float(np.max(np.abs(d))) if len(d) else 0)
    return res


LA32_SLOTS = {'lower2': 15, 'lower1': 47, 'upper2': 79, 'upper1': 111}    # bus slot of each LA32 word (measured 2026-11-15)


def la32_words(c):
    """{name: the LA32 word (signed 16 bit) per frame of the sync grid, None where the frame is outside the capture}, sampled in
    the middle of its slot (frame k = the same index as in decode())"""
    v, xi, xo, sync = c
    slot = 31.248e-6 / 128
    out = {}
    for nm, sl in LA32_SLOTS.items():
        w = []
        for k in range(len(sync) - 1):
            i = int(round((sync[k] + k * 0.26e-9 + (sl + 0.45) * slot - xo) / xi))
            if 0 <= i < len(v):
                x = (int(v[i]) & 0xffff) ^ 0x8000
                w.append(x - 65536 if x & 0x8000 else x)
            else: w.append(None)
        out[nm] = w
    return out


def coefval(w):
    e, m = w >> 12 & 3, w & 0xfff
    m = m - 4096 if m & 0x800 else m
    return m * 4 ** (e - 1) / 2048 if e else m / 2 ** 21


def residuals(a, words, skip=2):
    """per write: captured - predicted (local), last frame dropped (incomplete)"""
    p, held = predict(a, words, local=True)
    r = (a - p)[skip:-1]
    return r, held


def analyse(name, step, new, words):
    """compare the capture with `step` set to `new` against the prediction with the old words: writes that changed, and the
    operand that explains the change"""
    a = decode(pickle.load(open(os.path.join(OUT, name + '.pkl'), 'rb')))
    r, held = residuals(a, words)
    dc = coefval(new) - coefval(words[step])
    out = []
    for w in range(128):
        if R.OPS[w] != 'W' or w in R.EXTERNAL or w not in R.SUMS: continue
        x = r[:, w]; x = x[~np.isnan(x)]
        if len(x) and np.mean(np.abs(x) > 2) > 0.3: out.append((w, x))
    print(f'{name}: c{step:02X} {words[step]:04X} -> {new:04X} (coefficient change {dc:+.5f}); writes off the prediction:',
          ' '.join(f'W{w:02X}(rms {np.sqrt(np.mean(x ** 2)):.0f})' for w, x in out) or 'none')
    for w, _ in out:
        y = r[:, w]
        best = []
        for nm, ser in candidates(a, held, step).items():
            s = ser[2:-1]; ok = ~np.isnan(y) & ~np.isnan(s)
            if ok.sum() < 20 or np.std(s[ok]) == 0: continue
            k = np.dot(y[ok], s[ok]) / np.dot(s[ok], s[ok])
            res = np.sqrt(np.mean((y[ok] - k * s[ok]) ** 2))
            best.append((res, nm, k))
        best.sort()
        print(f'  W{w:02X}: best operands', ', '.join(f'{nm} (gain {k:+.4f}, rms left {res:.1f})' for res, nm, k in best[:3]))
    return out


if __name__ == '__main__':
    cmd = sys.argv[1]
    words = [program().get(s, (0, 0))[1] for s in range(128)]
    if cmd == 'check':
        m = scope(); a = grab(m, sys.argv[2])
        print(len(a), 'frames; max |value| per step type: reads', np.nanmax(np.abs(a[:, [s for s in range(128) if R.OPS[s] == 'R']])))
        for s, (ok, n, mx) in compare(a, words).items(): print(f'  W{s:02X}: {ok}/{n} within 2 (max |diff| {mx:.0f})')
    elif cmd == 'probe':
        import chdac
        step, new, name = int(sys.argv[2], 16), int(sys.argv[3], 16), sys.argv[4]
        m = scope()
        grab(m, name + '_a')
        chdac.reverb({step: new}); time.sleep(0.3)
        grab(m, name + '_b')
        chdac.reverb({step: words[step]}); time.sleep(0.3)
        grab(m, name + '_c')
        for x in ('_a', '_b', '_c'): analyse(name + x, step, new if x == '_b' else words[step], words)
    elif cmd == 'la32':
        name, n = sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 4
        replay = (float(sys.argv[4]), float(sys.argv[5])) if len(sys.argv) > 5 else None
        m = scope(); res = []; delays = []
        for i in range(n):
            path = os.path.join(OUT, f'{name}_{i:02d}.pkl')
            if os.path.exists(path) and not os.environ.get('RVPROBE_OVERWRITE'): raise RuntimeError(f'{path} exists')
            if replay:
                import chbench
                chbench.remon(f'la32 chord.la32 --from {replay[0]} --to {replay[1]}', chbench.CHIPS); t0 = time.time()
            c = m.capture(); pickle.dump(c, open(path, 'wb'))
            if replay: delays.append(round(time.time() - t0, 2))      # replay end -> capture downloaded (upper bound)
            a = decode(c); wd = la32_words(c)
            # check: each word x its coefficient = the tone input write (minus the plain term), within the truncation
            ok = tot = 0
            for nm, (wr, base, cs) in {'lower2': (0x13, None, 0x10), 'lower1': (0x33, 0x2E, 0x30), 'upper2': (0x53, None, 0x50),
                                       'upper1': (0x73, 0x6E, 0x70)}.items():
                for k in range(len(wd[nm])):
                    y = a[k, wr] - (a[k, base] if base else 0) if k < len(a) else np.nan
                    if np.isnan(y) or wd[nm][k] is None: continue
                    tot += 1; ok += abs(coefval(words[cs]) * wd[nm][k] - y) <= 1.5
            print(f'window {i}: {sum(x is not None for x in wd["upper1"])} frames; words x coefficients = tone input writes in {ok} / {tot}')
            res.append(wd)
        json.dump(dict(slots=LA32_SLOTS, chdir=os.environ.get('CHDIR', 'build/chbench'), replay=replay, delays_s=delays, windows=res),
                  open(os.path.join(OUT, name + '.json'), 'w'))
    elif cmd == 'analyse':
        analyse(sys.argv[4], int(sys.argv[2], 16), int(sys.argv[3], 16), words)
