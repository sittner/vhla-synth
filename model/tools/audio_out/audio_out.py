#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bit-exact model of the audio output block (hdl/audio_out/README.md 4.1): the 20 Hz high pass, the 3 : 2 polyphase
interpolator with UPPER's half-sample offset, and raw mode. Integer arithmetic only in the signal path (numpy int64:
every product is below 2^43 and every sum below 2^47).

  python3 audio_out.py run IN OUT [--raw] [--no-offset] [--gain G]
        IN: one DAC word pair per 32 kHz frame, 'LOWER UPPER' (decimal, 20-bit signed) per line, or a WAV file
            (16-bit: word << 4; 24-bit: word >> 4; the left channel = LOWER); OUT: one output pair per line, 'L R'
            (24-bit signed; 48 kHz, or 32 kHz in raw mode); G: the volume, Q1.16, 0 ... 65536 (default 65536 = unity)
  python3 audio_out.py checks      the model's own checks (gate 1); exits 1 if one fails

Output word m (48 kHz) is the I2S word sent in the m-th 48 kHz period after reset; in raw mode output word k + 1 holds
the pair of frame k (output 0 = 0 0)."""
import os, sys, wave
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
COEF = os.path.join(ROOT, 'hdl', 'audio_out', 'coef.txt')
L = 48                  # taps per phase
LAT = 10                # output word m sits at grid position 4 m + 10 (hdl/audio_out/README.md 4.3)
FB = 12                 # fractional bits of the high-pass state
Y_MAX = 2 ** 20 << FB   # |Y| < 2^20 input LSB (hdl/audio_out/README.md 4.1)


def load_coef(path=COEF):
    w = [int(l.split('#')[0]) for l in open(path) if l.split('#')[0].strip()]
    assert len(w) == 6 * L
    return np.array(w, dtype=np.int64)


def highpass(x):
    """per input word: Y := Y - t + (x - x1) 2^12, t = (Y + (Y >= 0 ? 255 : 0)) >> 8; returns the buffer words
    v = (Y + 2^7) >> 8 (21 integer + 4 fractional bits)"""
    Y = 0; x1 = 0
    v = np.empty(len(x), dtype=np.int64)
    for i, xi in enumerate(x.tolist()):
        t = (Y + (255 if Y >= 0 else 0)) >> 8
        Y = Y - t + ((xi - x1) << FB)
        x1 = xi
        assert -Y_MAX < Y < Y_MAX, f'high-pass state out of range at word {i}: {Y}'
        v[i] = (Y + 128) >> 8
        assert -(1 << 24) <= v[i] < (1 << 24)
    return v


def interp(v, h, q, nout):
    """w[m] = sat24((2^16 + sum_j h[p + 6 j] v[k - j]) >> 17), n = 4 m - 10 - 3 q, k = n // 6, p = n % 6; v[k < 0] = 0.
    Returns (words, number of saturated words, largest |sum|)"""
    m = np.arange(nout, dtype=np.int64)
    n = 4 * m - LAT - 3 * q
    k = n // 6; p = n % 6
    vp = np.concatenate([np.zeros(L, dtype=np.int64), v])          # vp[i + L] = v[i]
    acc = np.full(nout, 1 << 16, dtype=np.int64)
    big = 0
    for j in range(L):
        idx = k - j
        x = np.where((idx >= 0) & (idx < len(v)), vp[np.clip(idx, -L, len(v) - 1) + L], 0)
        acc += h[p + 6 * j] * x
        big = max(big, int(np.abs(acc).max()) if nout else 0)
    assert big < 1 << 47, 'accumulator out of 48 bits'
    r = acc >> 17
    sat = int(((r > (1 << 23) - 1) | (r < -(1 << 23))).sum())
    return np.clip(r, -(1 << 23), (1 << 23) - 1), sat, big


def volume(w, gain):
    """the volume (hdl/audio_out/README.md 4.5): w' = (w g + 2^15) >> 16, g in Q1.16, 0 ... 65536; unity leaves w.
    gain: one value, or one per output word"""
    gain = np.asarray(gain, dtype=np.int64)
    assert gain.min() >= 0 and gain.max() <= 1 << 16
    return (np.asarray(w, dtype=np.int64) * gain + (1 << 15)) >> 16


def process(lo, up, raw=False, offset=True, h=None, stats=None, gain=1 << 16):
    """lo, up: the DAC words of frames 0 ... K - 1 (int arrays). Returns (L words, R words), the volume applied"""
    wl, wu = process_unity(lo, up, raw, offset, h, stats)
    return volume(wl, gain), volume(wu, gain)


def process_unity(lo, up, raw=False, offset=True, h=None, stats=None):
    lo = np.asarray(lo, dtype=np.int64); up = np.asarray(up, dtype=np.int64)
    assert lo.min(initial=0) >= -(1 << 19) and lo.max(initial=0) < (1 << 19)
    assert up.min(initial=0) >= -(1 << 19) and up.max(initial=0) < (1 << 19)
    K = len(lo)
    if raw:
        return np.concatenate([[0], lo << 4]), np.concatenate([[0], up << 4])
    h = load_coef() if h is None else h
    nout = 3 * K // 2
    wl, sl, bl = interp(highpass(lo), h, 0, nout)
    wu, su, bu = interp(highpass(up), h, 1 if offset else 0, nout)
    if stats is not None:
        stats['saturated'] = sl + su; stats['acc_max'] = max(bl, bu)
    return wl, wu


def read_pairs(path):
    if path.lower().endswith('.wav'):
        w = wave.open(path)
        n, ch, sw = w.getnframes(), w.getnchannels(), w.getsampwidth()
        b = np.frombuffer(w.readframes(n), dtype=np.uint8)
        if sw == 2: s = b.view('<i2').astype(np.int64) << 4
        elif sw == 3:
            s = (b.reshape(-1, 3).astype(np.int64) * [1, 256, 65536]).sum(1)
            s = np.where(s >= 1 << 23, s - (1 << 24), s) >> 4
        else: sys.exit(f'{path}: {sw}-byte samples')
        s = s.reshape(-1, ch)
        return s[:, 0], s[:, 1 if ch > 1 else 0]
    a = np.loadtxt(path, dtype=np.int64, ndmin=2)
    return a[:, 0], a[:, 1]


def write_pairs(path, l, r):
    with open(path, 'w') as f:
        f.write('\n'.join(f'{a} {b}' for a, b in zip(l.tolist(), r.tolist())) + '\n')


# ---- the model's own checks (gate 1) -------------------------------------------------------------------------------
sys.path.insert(0, os.path.join(ROOT, 'hdl', 'audio_out', 'tools'))


def tone(f, K, amp, fade=6400):
    """a 20-bit sine of frequency f at 32 kHz with a raised-cosine fade-in over the first `fade` words (0.2 s), so that
    the steady state, not the switch-on transient through the high pass, is what is measured (stimulus only)"""
    n = np.arange(K)
    env = np.where(n < fade, 0.5 - 0.5 * np.cos(np.pi * np.minimum(n, fade) / max(fade, 1)), 1.0)
    return np.round(amp * env * np.sin(2 * np.pi * f * n / 32000)).astype(np.int64)


def level(w, f, fs=48000):
    """the amplitude of the component at f in w (whole periods, least squares on sine and cosine)"""
    t = np.arange(len(w)) / fs
    A = np.stack([np.sin(2 * np.pi * f * t), np.cos(2 * np.pi * f * t), np.ones(len(t))], 1)
    c, *_ = np.linalg.lstsq(A, w.astype(float), rcond=None)
    return float(np.hypot(c[0], c[1]))


def checks():
    import gen_coef as gc
    ok = True
    h = load_coef()

    def report(name, val, cond, tol):
        nonlocal ok
        ok &= bool(cond)
        print(f'  {name}: {val} ({tol}) {"ok" if cond else "FAIL"}')

    print('1. response from an impulse (both channels, offset on and off, the 48 kHz output\'s spectrum)')
    K = 32000 * 2
    imp = np.zeros(K, dtype=np.int64); imp[1000] = 1 << 18
    for off in (True, False):
        wl, wu = process(imp, imp, offset=off, h=h)
        for name, w in (('LOWER', wl), ('UPPER', wu)):
            y = w.astype(float) / 16 / (1 << 18)                      # back to input units
            Y = np.fft.rfft(y, 1 << 20); fr = np.fft.rfftfreq(1 << 20, 1 / 48000)
            g = 20 * np.log10(np.abs(Y) / 1.5 + 1e-30)                  # 1.5 = 48 / 32 outputs per input word
            worst = 0.0; lines = []
            for f0, f1, tol in gc.PASS_SPEC:
                sel = (fr >= f0) & (fr <= f1)
                e = g[sel] - gc.target_db(fr[sel])
                worst = max(worst, np.abs(e).max() / tol)
                lines.append(f'{f0}-{f1} Hz {e.min():+.3f}..{e.max():+.3f} dB (+-{tol})')
            report(f'{name} offset {"on " if off else "off"}', '; '.join(lines), worst <= 1, 'within the specification')
    print('2. sines (full scale 2^19 - 1 at 32 kHz after a 0.2 s fade-in; measured over 0.5 s from 0.25 s): gain against the specification,'
          ' the alias at 16 - f and the image at 32 - f (folded)')
    K = 32000
    for f in (100, 1000, 5000, 10000, 12000, 15000, 15500):
        x = tone(f, K, (1 << 19) - 1)
        st = {}
        wl, wu = process(x, x, h=h, stats=st)
        w = wl[12000:36000] / 16
        g = 20 * np.log10(level(w, f) / ((1 << 19) - 1))
        tgt = gc.target_db(f)
        tol = gc.spec_tol(f)
        al = 16000 - f; im = 32000 - f
        im = im if im <= 24000 else 48000 - im
        a_db = 20 * np.log10(max(level(w, al), 1e-9) / ((1 << 19) - 1)) if al > 0 else float('nan')
        i_db = 20 * np.log10(max(level(w, im), 1e-9) / ((1 << 19) - 1))
        report(f'{f:5d} Hz', f'gain {g:+.3f} dB (target {tgt:+.3f}), alias at {al} Hz {a_db:.1f} dB, image at '
               f'{im} Hz {i_db:.1f} dB, saturated {st["saturated"]}',
               abs(g - tgt) <= tol and st['saturated'] == 0 and a_db <= -90 and (f > 14500 or i_db <= -60),
               f'+-{tol} dB, alias <= -90 dB, image <= -60 dB where 32 - f >= 17.5 kHz, no saturation')
    print('3. DC removed: a constant input (+300000 and -524288) goes to exactly 0')
    for dc in (300000, -(1 << 19)):
        x = np.full(32000, dc, dtype=np.int64)
        wl, _ = process(x, x, h=h)
        nz = np.nonzero(wl)[0]
        last = int(nz[-1]) if len(nz) else -1
        report(f'DC {dc}', f'last nonzero output word {last} ({(last + 1) / 48000 * 1000:.1f} ms), '
               f'then {len(wl) - last - 1} zero words', last < len(wl) - 1000, 'exactly 0 for the last 1000 words')
    print('4. full scale: a sine neither overflows nor saturates; a square saturates and never wraps')
    fpk = int(round(gc.peak(h / 2 ** 17)[1]))                    # the response's maximum (gen_coef.py check)
    for f in (1000, fpk, 10000, 15000):
        x = tone(f, 32000, (1 << 19) - 1)
        st = {}
        wl, wu = process(x, -x - 1, h=h, stats=st)
        report(f'sine {f} Hz', f'peak |w| {max(np.abs(wl).max(), np.abs(wu).max())}, saturated {st["saturated"]}, '
               f'|acc| max 2^{np.log2(st["acc_max"]):.2f}', st['saturated'] == 0, 'no saturation, peak < 2^23')
    for f in (50, 1000, 5000):
        per = 32000 // f
        x = np.where((np.arange(32000) // (per // 2)) % 2 == 0, (1 << 19) - 1, -(1 << 19)).astype(np.int64)
        st = {}
        wl, _ = process(x, x, h=h, stats=st)
        sat_hi = int((wl == (1 << 23) - 1).sum()); sat_lo = int((wl == -(1 << 23)).sum())
        report(f'square {f} Hz', f'saturated {st["saturated"]} words ({sat_hi} at +2^23 - 1, {sat_lo} at -2^23), '
               f'|acc| max 2^{np.log2(st["acc_max"]):.2f} < 2^47', st['acc_max'] < (1 << 47) and sat_hi > 0 and sat_lo > 0,
               'accumulator inside 48 bits (no wrap), saturates at both ends')
    print('5. delay: the same noise on both channels; UPPER against LOWER from the cross spectrum\'s phase (1-14 kHz)')
    rng = np.random.default_rng(1)
    x = rng.integers(-(1 << 18), 1 << 18, 32000 * 4).astype(np.int64)
    for off, want in ((False, 0.0), (True, 15.625)):
        wl, wu = process(x, x, offset=off, h=h)
        a = wl[48000:].astype(float); b = wu[48000:].astype(float)
        A = np.fft.rfft(a); B = np.fft.rfft(b); fr = np.fft.rfftfreq(len(a), 1 / 48000)
        sel = (fr >= 1000) & (fr <= 14000)
        ph = np.unwrap(np.angle(B[sel] * np.conj(A[sel])))
        slope = np.polyfit(2 * np.pi * fr[sel], ph, 1)[0]
        d = -slope * 1e6
        report(f'offset {"on " if off else "off"}', f'UPPER later than LOWER by {d:+.3f} us', abs(d - want) < 0.05,
               f'{want} us +- 0.05')
    print('6. the volume (README 4.5): unity leaves every word; the rounding; mute; the extremes')
    rng = np.random.default_rng(5)
    w = np.concatenate([rng.integers(-(1 << 23), 1 << 23, 100000), [-(1 << 23), (1 << 23) - 1, 0, 1, -1]])
    report('unity', 'gain 65536 on 100 005 words', np.array_equal(volume(w, 1 << 16), w), 'every word unchanged')
    report('mute', 'gain 0', not volume(w, 0).any(), 'every word 0')
    ok_r = True
    for g in (1, 66, 23170, 32768, 65535):
        exact = w * g / 65536.0
        v = volume(w, g)
        ok_r &= bool(np.all((v - exact > -0.5) & (v - exact <= 0.5)))
        ok_r &= bool(v.max() <= (1 << 23) - 1 and v.min() >= -(1 << 23))
    report('rounding', 'gains 1, 66, 23170, 32768, 65535', ok_r, 'round half up, within 24 bits without saturation')
    print(f'model checks: {"pass" if ok else "FAIL"}')
    return ok


def main(argv):
    if len(argv) >= 2 and argv[1] == 'checks':
        return 0 if checks() else 1
    if len(argv) >= 4 and argv[1] == 'run':
        lo, up = read_pairs(argv[2])
        g = int(argv[argv.index('--gain') + 1]) if '--gain' in argv else 1 << 16
        l, r = process(lo, up, raw='--raw' in argv, offset='--no-offset' not in argv, gain=g)
        write_pairs(argv[3], l, r)
        return 0
    sys.exit(__doc__)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
