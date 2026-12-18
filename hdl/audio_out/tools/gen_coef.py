#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The interpolator's coefficients (hdl/audio_out/README.md 4.2).

  python3 gen_coef.py design [COEF]       design the 287-tap prototype on the 192 kHz grid (weighted least squares +
                                          Lawson's reweighting), quantise to Q1.17, write COEF (default ../coef.txt)
  python3 gen_coef.py check [COEF] [PKG]  read COEF, print the achieved total response (high pass x interpolator)
                                          against every row of the specification, fail outside it; write the VHDL
                                          package PKG (the coefficient ROM, address = 48 p + j holds h[p + 6 j])

The design runs once (numpy floating point, only here); the committed integer words in coef.txt are what the model
and the VHDL use, so a numpy version cannot change the bits. The check evaluates the integer words exactly as the
hardware uses them (the high pass with its pole 1 - 1/256, the prototype with its 6 phases).

The target (README 4.2): the total response of the set before the A/B measurement (REF_OLD, the words before
the refit, kept as a file) less the measured difference clone less D-550 (model/tools/audio_out/
ab_treble_2026-12-07.json to 15 375 Hz and its continuation ab_treble_2026-12-07_top.json to 15 875 Hz: the mean of
both sides, linear between the 250 Hz bins, held below the first bin and above the last), scaled by GAIN_DB: the
clone then equals the instrument up to one gain. The rule as a test (`rule`, part of `check`): per measured bin,
(new achieved - old achieved) + the measured difference, less its mean over the bins below 2 kHz (the data's own
normalisation: the gain below 2 kHz removed), within RULE's tolerance; the reference words must fail it (its plant,
checked at every run)."""
import json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
COEF = os.path.join(HERE, '..', 'coef.txt')
REF_OLD = os.path.join(HERE, '..', 'ref', 'coef_2026-11-30.txt')    # the set before the A/B measurement
AB = [os.path.join(ROOT, 'model', 'tools', 'audio_out', n)
      for n in ('ab_treble_2026-12-07.json', 'ab_treble_2026-12-07_top.json')]
FS = 192000.0           # the grid: 6 x 32 kHz = 4 x 48 kHz
L = 48                  # taps per phase
N = 6 * L - 1           # 287 taps, linear phase (h[287] = 0)
Q = 17                  # Q1.17: 18-bit signed words
GAIN_DB = -1.45         # the whole set's scale against the old set: the highest total gain stays <= HEADROOM_DB
HEADROOM_DB = -0.1      # no full-scale sine saturates (README 4.2)
F_TOP = 15875           # the last measured bin (ab_treble_2026-12-07_top.json)
# the specification (README 4.2): the total response against target_db on a dense grid, (from Hz, to Hz, tolerance dB)
PASS_SPEC = [(20, 11000, 0.1), (11000, 14000, 0.3), (14000, 15375, 0.5), (15375, F_TOP, 1.0)]
# the rule per measured bin, (from Hz, to Hz, tolerance dB): to 14 kHz as the treble refit set it,
# above it README 4.2's choice from the bins' scatter
RULE = [(250, 11000, 0.1), (11000, 14000, 0.3), (14000, 15400, 0.5), (15400, 16000, 1.0)]
RULE_GAIN_TOL = 0.05    # the rule's normalisation (the change's mean below 2 kHz) must be GAIN_DB within this
STOP_SPEC = [(17500, 32000, 60.0), (32000, 96000, 90.0)]
C_HP = 1 / 256          # high-pass pole a = 1 - c


def read(path):
    return [int(l.split('#')[0]) for l in open(path) if l.split('#')[0].strip()]


def ab_points():
    """the measured bins of both files in order: hz, clone less D-550 (the mean of both sides) in dB"""
    pts = [p for path in AB for p in json.load(open(path))['points']]
    hz = np.array([p['hz'] for p in pts], float)
    if not np.all(np.diff(hz) > 0): sys.exit('gen_coef: the A/B bins must ascend across both files')
    return hz, np.array([(p['L'] + p['R']) / 2 for p in pts])


AB_HZ, AB_DB = ab_points()
OLD = np.array(read(REF_OLD)) / 2 ** Q


def measured_db(f):
    return np.interp(f, AB_HZ, AB_DB)


def hp_mag(f):
    z = np.exp(-2j * np.pi * np.asarray(f, float) / 32000)
    return np.abs((1 - z) / (1 - (1 - C_HP) * z))


def proto_mag(h, f):
    """|H(f)| / 6 of the prototype h (in units of 1): the interpolator's gain for an input component at f"""
    n = np.arange(len(h))
    return np.abs(np.exp(-2j * np.pi * np.outer(np.asarray(f, float), n) / FS) @ h) / 6


def total_db(h, f):
    """the total response (high pass x interpolator) of the prototype h, dB"""
    return 20 * np.log10(proto_mag(h, f) * hp_mag(f))


def target_db(f):
    """the total target: the old set's achieved total less the measured difference, scaled (valid up to F_TOP); a
    number for a number, an array for an array"""
    t = total_db(OLD, np.atleast_1d(f)) - measured_db(np.atleast_1d(f)) + GAIN_DB
    return float(t[0]) if np.ndim(f) == 0 else t


def spec_tol(f):
    """the pass band's tolerance at f (PASS_SPEC), None above F_TOP"""
    return next((tol for f0, f1, tol in PASS_SPEC if f0 <= f <= f1), None)


def design():
    M = (N - 1) // 2
    fp = [np.linspace(1, 11000, 1100), np.linspace(11000, 14000, 600), np.linspace(14000, 15375, 300),
          np.linspace(15375, F_TOP, 100)]
    tp = [0.004, 0.01, 0.01, 0.02]            # each pass band's weight as a tolerance (units of 1)
    fs1 = np.linspace(17500, 32000, 1000); fs2 = np.linspace(32000, 96000, 3000)
    fpa = np.concatenate(fp)
    f = np.concatenate([fpa, fs1, fs2])
    # the prototype's target: the old prototype times the change (the high pass is the same before and after)
    D = np.concatenate([6 * proto_mag(OLD, fpa) * 10 ** ((GAIN_DB - measured_db(fpa)) / 20),
                        np.zeros(len(fs1) + len(fs2))])
    tol = np.concatenate([np.full(len(a), 6 * t) for a, t in zip(fp, tp)] +
                         [np.full(len(fs1), 6 * 10 ** (-66 / 20)), np.full(len(fs2), 6 * 10 ** (-100 / 20))])
    W = 1 / tol
    k = np.arange(M + 1)
    C = np.cos(2 * np.pi * np.outer(f, k) / FS); C[:, 1:] *= 2
    lw = np.ones(len(f))
    for _ in range(10):                       # Lawson: weight each point by its error, toward equal ripple
        s = W * np.sqrt(lw)
        x, *_ = np.linalg.lstsq(C * s[:, None], D * s, rcond=None)
        e = np.abs(C @ x - D) * W
        lw = lw * e; lw /= lw.mean()
    h = np.concatenate([x[:0:-1], x])
    return [int(round(v * 2 ** Q)) for v in h] + [0]


def rule(h):
    """the rule as a test: per measured bin, (new achieved - old achieved) + measured, less its mean below 2 kHz.
    Returns (ok, lines)"""
    r = total_db(h, AB_HZ) - total_db(OLD, AB_HZ) + AB_DB
    g = r[AB_HZ < 2000].mean()
    r = r - g
    ok, out = True, []
    for f0, f1, tol in RULE:
        s = (AB_HZ >= f0) & (AB_HZ <= f1)
        worst = AB_HZ[s][np.argmax(np.abs(r[s]))]
        bad = np.abs(r[s]).max() > tol
        ok &= not bad
        out.append(f'rule {f0:5d} - {f1:5d} Hz ({s.sum():2d} bins): {r[s].min():+.3f} .. {r[s].max():+.3f} dB, worst at '
                   f'{worst:.0f} Hz (tolerance +-{tol}){"  FAIL" if bad else ""}')
    bad = abs(g - GAIN_DB) > RULE_GAIN_TOL
    ok &= not bad
    out.append(f'rule: the change below 2 kHz {g:+.3f} dB (GAIN_DB {GAIN_DB:+.2f} +- {RULE_GAIN_TOL})'
               f'{"  FAIL" if bad else ""}')
    return ok, out


def peak(h):
    """the highest total gain below 16 kHz and its frequency (a full-scale sine there is the worst case)"""
    f = np.linspace(10, 16000, 8000)
    g = proto_mag(h, f) * hp_mag(f)
    return 20 * np.log10(g.max()), float(f[g.argmax()])


def check(words, verbose=True):
    """the achieved response of the integer words against the specification; returns (ok, lines)"""
    out, ok = [], True
    w = np.array(words, dtype=np.int64)
    if len(w) != 6 * L: return False, [f'{len(w)} words, expected {6 * L}']
    lim = 2 ** Q
    if w.max() >= lim or w.min() < -lim:
        ok = False; out.append(f'FAIL: a word outside Q1.17 ({w.min()} .. {w.max()})')
    if w[-1] != 0: ok = False; out.append('FAIL: h[287] must be 0')
    if not np.array_equal(w[:N], w[:N][::-1]): out.append('note: the prototype is not symmetric')
    h = w / lim
    out.append(f'{N} taps on the 192 kHz grid, {L} per phase, Q1.17, largest |h| = {np.abs(w).max()} '
               f'({np.abs(h).max():.4f})')
    l1 = [np.abs(w[p::6]).sum() / lim for p in range(6)]
    dc = [w[p::6].sum() / lim for p in range(6)]
    out.append('per phase p: DC gain ' + ' '.join(f'{v:.5f}' for v in dc) + '; sum |h| ' +
               ' '.join(f'{v:.3f}' for v in l1))
    if max(l1) > 3.0: ok = False; out.append(f'FAIL: sum |h| of a phase {max(l1):.3f} > 3 (README 4.1: the accumulator range)')
    # the rule, and its plant: the reference words (the set before the measurement) must fail it
    rok, rl = rule(h)
    ok &= rok
    out += rl
    pok, pl = rule(OLD)
    ok &= not pok
    caught = [l[:l.index(' dB') + 3] for l in pl if l.endswith('FAIL')]
    out.append(f'rule plant (the reference words {os.path.basename(REF_OLD)}): ' +
               ('fails as it must: ' + '; '.join(caught) if not pok else 'passes: the rule catches nothing  FAIL'))
    # pass band, against the target on a dense grid (high pass included)
    for f0, f1, tol in PASS_SPEC:
        f = np.linspace(f0, f1, 2000)
        err = total_db(h, f) - target_db(f)
        bad = np.abs(err).max() > tol
        ok &= not bad
        out.append(f'pass {f0:5d} - {f1:5d} Hz: error {err.min():+.3f} .. {err.max():+.3f} dB (tolerance '
                   f'+-{tol}){"  FAIL" if bad else ""}')
    out.append('  f/Hz    target  achieved   old set  measured (clone less D-550; target = old set - measured + gain)')
    for f in [20, 25, 100, 1000, 3000, 5000, 8000, 10000, 11000, 12000, 13000, 14000, 14500, 15000, 15375, 15500, 15625,
              15875, 16000, 16500, 17000, 17500]:
        t, m = (target_db(f), measured_db(f)) if f <= F_TOP else (float('nan'), float('nan'))
        out.append(f'  {f:5d}  {t:8.2f}  {total_db(h, [f])[0]:8.2f}  {total_db(OLD, [f])[0]:8.2f}  {m:+8.2f}')
    # transition: below the level of the last measured bin
    ft = np.linspace(F_TOP, 17500, 400)
    tr = total_db(h, ft)
    lvl = total_db(h, [F_TOP])[0]
    bad = tr.max() > lvl + 1e-9
    ok &= not bad
    out.append(f'transition {F_TOP} - 17500 Hz: highest {tr.max():.2f} dB (at most the {F_TOP} Hz level {lvl:.2f})'
               f'{"  FAIL" if bad else ""}')
    for f0, f1, att in STOP_SPEC:
        f = np.linspace(f0, f1, int((f1 - f0) / 4))
        a = -20 * np.log10(proto_mag(h, f).max())
        bad = a < att
        ok &= not bad
        out.append(f'stop {f0:5d} - {f1:5d} Hz: attenuation {a:.2f} dB (required >= {att}){"  FAIL" if bad else ""}')
    # the highest total gain below 16 kHz: a full-scale sine must not saturate
    g, fg = peak(h)
    bad = g > HEADROOM_DB
    ok &= not bad
    out.append(f'highest total gain below 16 kHz: {g:+.4f} dB at {fg:.0f} Hz (<= {HEADROOM_DB}){"  FAIL" if bad else ""}')
    gd = (N - 1) / 2 / FS
    out.append(f'latency: group delay {gd * 1e6:.1f} us + 10 grid units {10 / FS * 1e6:.1f} us = '
               f'{(gd + 10 / FS) * 1e6:.1f} us')
    return ok, out


def vhdl(words):
    rows = []
    for p in range(6):
        for j in range(L):
            rows.append(words[p + 6 * j])
    body = ',\n'.join('    ' + ', '.join(f'{v:7d}' for v in rows[i:i + 8]) for i in range(0, len(rows), 8))
    return f"""-- generated by hdl/audio_out/tools/gen_coef.py from hdl/audio_out/coef.txt: do not edit
-- the interpolator's coefficient ROM: address 48 p + j holds h[p + 6 j] (p = phase 0-5, j = tap 0-47), Q1.17
library ieee;
use ieee.numeric_std.all;
package audio_out_coef_pkg is
  constant COEF_TAPS : natural := {L};
  type coef_int_t is array (0 to {6 * L - 1}) of integer range -{2 ** Q} to {2 ** Q - 1};
  constant COEF_INT : coef_int_t := (
{body});
  type coef_rom_t is array (0 to {6 * L - 1}) of signed({Q} downto 0);
  function to_rom(c : coef_int_t) return coef_rom_t;
  constant COEF_ROM : coef_rom_t;
end package;

package body audio_out_coef_pkg is
  function to_rom(c : coef_int_t) return coef_rom_t is
    variable r : coef_rom_t;
  begin
    for i in c'range loop r(i) := to_signed(c(i), {Q + 1}); end loop;
    return r;
  end function;
  constant COEF_ROM : coef_rom_t := to_rom(COEF_INT);
end package body;
"""


def main(argv):
    cmd = argv[1] if len(argv) > 1 else 'check'
    path = argv[2] if len(argv) > 2 else COEF
    if cmd == 'design':
        words = design()
        ok, lines = check(words)
        print('\n'.join(lines))
        with open(path, 'w') as f:
            f.write('# hdl/audio_out coefficients: h[n], n = 0 ... 287 of the 192 kHz prototype, Q1.17 '
                    '(gen_coef.py design; README 4.2)\n')
            f.write('\n'.join(str(v) for v in words) + '\n')
        print(f'wrote {path}' + ('' if ok else ' (the check FAILS)'))
        return 0 if ok else 1
    if cmd == 'check':
        words = read(path)
        ok, lines = check(words)
        print('\n'.join(lines))
        if len(argv) > 3:
            os.makedirs(os.path.dirname(os.path.abspath(argv[3])), exist_ok=True)
            open(argv[3], 'w').write(vhdl(words))
        print(f'coefficient check: {"pass" if ok else "FAIL"}')
        return 0 if ok else 1
    sys.exit(__doc__)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
