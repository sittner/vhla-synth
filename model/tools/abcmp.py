#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The A/B bench: the real D-550 against the FPGA clone, the same MIDI to both (the clone behind the
D-550's THRU), all four outputs in one recording of `fwbench.py play --ab` (channels 0, 1 = the D-550's left / right,
2, 3 = the clone's).

  abcmp.py cal TAKE [-o CAL.json] [--swapped CAL.json]
        TAKE (base name of .wav / .json) is the calibration script (model/tools/ab/cal.py: one steady
        SAW partial, dry, mono on all four inputs).  Per note the harmonics' levels; the gain clone / D-550 per side
        from the harmonics below 2 kHz, its spread over the notes, and the response difference in bands.  The last
        line is the verdict on the treble: the largest band difference up to 14 kHz.
        --swapped CAL.json: TAKE was played with the clone's two cables swapped (its left output on input 4), CAL.json
        is the calibration with the cables straight: how much of the difference between the sides is the clone's
        board and how much the inputs (the gain knobs)
  abcmp.py lines TAKE [TAKE2 ...] --cal CAL.json [--labels L.json] [--thr DB] [--cent C] [--json OUT.json] [--all]
        Line by line (the dry walk, the single partials).  Per gesture and side: every spectral peak of the D-550's
        channel within 40 dB of the gesture's strongest and 25 dB above both channels' idle floor, in the hold part
        (from 0.13 s behind each unit's own onset, or the label's "from" / "taper", to the last note-off; Hann window, 2 x zero
        padding or more), measured on both units in every take.  Removed first: the calibration's gain, its treble
        curve (the bands of CAL.json), and the gesture's pitch difference (the clone's line is looked for at the
        D-550's frequency times the gesture's pitch ratio, so a detuned note is one pitch finding, not a list of
        line findings).  Printed per gesture:
          lines   how many were compared (both sides)
          differ  lines whose clone less D-550 is beyond --thr (default 1 dB) with the same sign in every take
          moved   lines whose level on one unit alone differs by more than 0.3 dB between the takes: the stimulus
                  did not repeat there, such a line is not judged
          level   the hold's rms level, clone less D-550, dB (mean over the takes and sides)
          pitch   clone less D-550 in cent: the median over the gesture's lines of the ratio of the two units'
                  interpolated peak frequencies (see RESOLUTION below); "unclear" where the lines do not agree on
                  one ratio (one-shots, noise-like waves).  A gesture is marked where it is more than
                  --cent (default 0.5) off the median of all gestures (that median is the two crystals and the
                  master tune).  A pitch difference above 10 cent is outside the search window: the gesture's
                  lines then all differ
          f       the D-550's lowest line within 20 dB of its strongest, Hz (a single note's fundamental, where
                  the fundamental is that strong)
        Then per group of the labels (a patch) one verdict line, and the totals: how well each unit repeats
        against itself (the test of the stimulus: 95 % of the lines within 0.3 dB, else the takes cannot answer),
        the lines that differ, the gestures off in level or pitch.  With one take there is no repeat test: a line
        differs where it is beyond the threshold.  --all: every gesture's row (default: only those with a finding)
  abcmp.py dbg TAKE
        TAKE.dbg, the clone's debug stream of `fwbench.py play --ab --dbg` (hdl/vhla_synth/tools/s5dbg.py's records):
        decode errors, blocks whose byte CRC differs (the link), overflows; the MIDI bytes the clone received
        against the bytes sent (TAKE.json), in order; the longest pause between two LA32 writes (the firmware
        writes the LA32 in every pass of its main loop: a pause of a second is a hang).  The last line is the verdict
  abcmp.py cmp TAKE [TAKE2 ...] --cal CAL.json [--json OUT.json] [--worst N] [--rounds N]
        --rounds N: one take that plays the same thing N times (the song): its N equal parts are the takes.
        Every gesture of the script (from the first note-on until the last note-off of the notes then held, taken
        from TAKE.json's sent times) is one row.  The clone's channels are scaled by the calibration's gain first.
        Per gesture and side:
          on      the onset (the 5 ms rms first above 10 % of the gesture's peak rms), clone less D-550, ms
          hold    the rms level from 50 ms behind the first note-on to the last note-off, clone less D-550, dB
          rel     the same over the second behind the last note-off
          bands   third-octave power over hold + release: the largest |clone less D-550| over the bands within 40 dB
                  of the D-550's strongest band, and that band's centre frequency
          env     the 50 ms rms envelope over hold + release where the D-550 is within 30 dB of its peak: the rms
                  of clone less D-550 in dB, the clone's envelope shifted by its onset difference.  With several
                  takes: the rms of the takes' mean difference curve (what repeats), its range the rms of the
                  curves' range frame by frame (two independent scatters give a range twice the mean's rms)
        A level is compared only where both units are 15 dB above their own idle floor (the take's quietest second,
        per channel as rms and per third octave): a release in the noise is `nan`, such bands and envelope frames
        are left out.
        Two units that free-run (LFOs, the chorus, the main loop's phase) never repeat exactly.  With two takes or more
        each number is the mean over the takes of clone less D-550, and its range over the takes is printed: how
        well the difference itself repeats (both units' channels come from the same recording, so the takes' clocks
        play no part).  A row is marked `*` where a number is more than three times its range and above a floor
        (0.5 dB, 3 ms); with one take there is no range and nothing is marked.  Two takes give a weak range: a mark is
        a candidate to look at, not a verdict.
        At the end: the median over all rows of the band differences (the systematic response difference) and the rows
        ordered by their largest marked excess (--worst N, default 15).

Nothing here judges pass or fail: the numbers and the spread are printed.
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwbench  # noqa: E402

CENTRES = [1000.0 * 2 ** (k / 3) for k in range(-13, 13)]          # 50 Hz ... 16 kHz
FLOOR_DB, FLOOR_MS, FACTOR = 0.5, 3.0, 3.0


def db(v):
    return 20 * np.log10(np.maximum(v, 1e-12))


def peaks(x):
    """the take's highest sample per channel, as a line; an input at full scale has clipped"""
    pk = db(np.abs(x).max(0))
    return ('peak, dBFS: ' + ' '.join('%.1f' % v for v in pk)
            + ('   *** AN INPUT IS AT FULL SCALE: clipped, turn its gain down and calibrate again ***' if pk.max() > -0.1 else ''))


def calibrate(base):
    rate, x = fwbench.channels(base + '.wav')
    n0 = int(0.2 * rate)
    x = x - x[:n0].mean(0)
    e = np.sqrt(np.convolve((x ** 2).sum(1), np.ones(480) / 480, 'same'))
    on = np.flatnonzero(e > 30 * np.median(e[:n0]))
    br = np.flatnonzero(np.diff(on) > rate // 4)
    starts = np.r_[on[0], on[br + 1]]
    N = 1 << 20
    rows = []
    for a in starts:
        seg = x[a + int(0.4 * rate):a + int(1.8 * rate)]
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg))[:, None], N, axis=0))
        lo, hi = int(50 * N / rate), int(1200 * N / rate)
        k = lo + int(np.argmax(sp[lo:hi, 0]))
        m = max(1, int(5000 * N / rate / k))                        # refine the fundamental on a high harmonic
        c = k * m
        w = max(20, m * 8)
        f0b = (c - w + int(np.argmax(sp[c - w:c + w, 0]))) / m
        H = np.array([[sp[int(round(f0b * h)) - 30:int(round(f0b * h)) + 31, ch].max() for ch in range(4)]
                      for h in range(1, int(15500 * N / rate / f0b) + 1)])
        rows.append((a / rate, f0b * rate / N, H))
    return rate, x, rows


def cmd_cal(base, out, swapped=None):
    rate, x, rows = calibrate(base)
    gl, gr, bands = [], [], {}
    edges = [0, 500, 1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000, 11000, 12000, 13000, 14000, 15000]
    # a harmonic counts where it is 30 dB above the noise in its bin on all four channels (white noise of the first
    # 0.2 s under the 1.4 s Hann window): weaker ones read the noise (found on a fake take: the
    # band 12 - 13 kHz, where the saw's harmonics are weakest, read + 0.4 dB with nothing planted)
    nbin = x[:int(0.2 * rate)].std(0) * np.sqrt(0.375 * int(1.4 * rate))
    used = 0
    for t, f0, H in rows:
        hz = np.arange(1, len(H) + 1) * f0
        L, R = db(H[:, 2]) - db(H[:, 0]), db(H[:, 3]) - db(H[:, 1])
        ok = (H > nbin * 10 ** (30 / 20)).all(1)
        used += ok.sum()
        s = (hz < 2000) & ok
        gl.append(L[s].mean()); gr.append(R[s].mean())
        print(f'{t:7.2f} s  f0 {f0:8.3f} Hz  clone less D-550 below 2 kHz: L {gl[-1]:+.3f} dB  R {gr[-1]:+.3f} dB')
        for a, b in zip(edges, edges[1:]):
            s = (hz >= a) & (hz < b) & ok
            if s.sum() >= 3:
                bands.setdefault((a, b), []).append((L[s].mean() - gl[-1], R[s].mean() - gr[-1]))
    g = (float(np.mean(gl)), float(np.mean(gr)))
    print(f'gain clone less D-550: L {g[0]:+.3f} dB (spread {np.ptp(gl):.3f}), R {g[1]:+.3f} dB (spread {np.ptp(gr):.3f}), '
          f'{len(rows)} notes')
    print('response clone less D-550, less the gain (mean over the notes with three harmonics or more in the band that are 30 dB '
          f'above the noise: {used} of {sum(len(H) for _, _, H in rows)} harmonics; spread):')
    tab = []
    for (a, b), v in sorted(bands.items()):
        v = np.array(v)
        tab.append(dict(lo=a, hi=b, L=round(float(v[:, 0].mean()), 3), R=round(float(v[:, 1].mean()), 3)))
        print(f'  {a:5d}-{b:5d} Hz  L {v[:, 0].mean():+6.2f}  R {v[:, 1].mean():+6.2f} dB   spread {np.ptp(v[:, 0]):.2f} {np.ptp(v[:, 1]):.2f}')
    n0 = int(0.2 * rate)
    noise = [round(float(db(x[:n0, i].std())), 1) for i in range(4)]
    print('noise of the first 0.2 s, dBFS rms:', noise)
    print(peaks(x))
    w = max((t for t in tab if t['hi'] <= 14000), key=lambda t: max(abs(t['L']), abs(t['R'])))
    sp = max(np.ptp(gl), np.ptp(gr))
    print(f'VERDICT cal: gain L {g[0]:+.3f} dB, R {g[1]:+.3f} dB, spread over the notes {sp:.3f} dB '
          f'({"steady" if sp < 0.1 else "NOT STEADY: look at the notes above"}); treble up to 14 kHz: largest clone less '
          f'D-550 {max(w["L"], w["R"], key=abs):+.2f} dB at {w["lo"]}-{w["hi"]} Hz (before the refit: -1.45 dB at '
          f'8 kHz; the refit\'s aim: within 0.2 dB)')
    if swapped:
        c = json.load(open(swapped))['gain_db']
        # straight: L = in3 + cloneL - (in1 + d550L), R = in4 + cloneR - (in2 + d550R); swapped: input 3 has the
        # clone's right output: L' = in3 + cloneR - ..., R' = in4 + cloneL - ...; so L - L' = cloneL - cloneR = R' - R
        e = (c['L'] - g[0], g[1] - c['R'])
        board = (e[0] + e[1]) / 2
        print(f'cables swapped against {swapped}: the clone\'s left output less its right {board:+.3f} dB (the two estimates '
              f'{e[0]:+.3f} / {e[1]:+.3f}); the rest of the sides\' difference there, {c["L"] - c["R"] - board:+.3f} dB, is the '
              f'inputs (3 less 4, less the D-550\'s 1 less 2)')
    if out:
        json.dump(dict(take=os.path.basename(base), gain_db=dict(L=round(g[0], 3), R=round(g[1], 3)),
                       spread_db=dict(L=round(float(np.ptp(gl)), 3), R=round(float(np.ptp(gr)), 3)), bands=tab,
                       noise_dbfs=noise), open(out, 'w'), indent=1)


def gestures(sent):
    """[(t of the first note-on, t of the last note-off, label)] from OUT.json's sent list; label: the last patch file's
    DT1 count is not known here, so the gesture's index and its keys"""
    out, held, t_on, keys = [], set(), None, []
    for t, h in sent:
        b = bytes.fromhex(h)
        i = 0
        while i + 2 < len(b) and b[0] != 0xf0:
            st, k, v = b[i], b[i + 1], b[i + 2]
            i += 3
            if st & 0xf0 == 0x90 and v:
                if not held:
                    t_on, keys = t, []
                held.add(k); keys.append(k)
            elif st & 0xe0 == 0x80:
                held.discard(k)
                if not held and t_on is not None:
                    out.append((t_on, t, keys)); t_on = None
    return out


def on_audio_clock(rate, x, G, name):
    """the gestures' times in the recording's time.  The sent times are the bench host's clock, the samples the
    interface's (found on the bench: about 230 ppm apart, 170 ms over a 12 minute take): the D-550's onsets (left
    channel, within 0.5 s of the sent time) against the sent times give a straight line; a lost block of samples
    shows as a step in its residuals, which are printed"""
    ts, ta = [], []
    w = rate // 1000
    for t0, t1, keys in G:
        a = max(int((t0 - 0.5) * rate), 0)
        seg = x[a:int((t0 + 0.5) * rate), 0]
        e = np.sqrt(np.convolve(seg ** 2, np.ones(w) / w, 'same'))
        floor = e[:rate // 5].max()                         # the 0.2 s before: the last gesture's tail and the noise
        hit = np.flatnonzero(e[rate // 5:] > max(4 * floor, 1e-4))
        if len(hit):
            ts.append(t0); ta.append((a + rate // 5 + hit[0]) / rate)
    ts, ta = np.array(ts), np.array(ta)
    b, a0 = np.polyfit(ts, ta, 1)
    for _ in range(4):                                      # the fast attacks are the line: the earlier ones, +- 8 ms
        r = ta - (a0 + b * ts)
        keep = np.abs(r - np.quantile(r, 0.3)) < 0.008
        b, a0 = np.polyfit(ts[keep], ta[keep], 1)
    r = (ta - (a0 + b * ts))[keep]
    print(f'{os.path.basename(name)}: recording time = {a0 * 1000:+.1f} ms + sent time x (1 {(b - 1) * 1e6:+.0f} ppm); '
          f'{keep.sum()} of {len(G)} onsets on the line, residual rms {r.std() * 1000:.1f} ms, largest step between '
          f'neighbours {np.abs(np.diff(r)).max() * 1000:.1f} ms')
    return [(a0 + b * t0 - 0.02, a0 + b * t1 - 0.02, keys) for t0, t1, keys in G]


def third_octaves(rate, seg):
    """power per third octave and channel, as a mean power (independent of the segment's length)"""
    n = 1 << int(np.ceil(np.log2(len(seg))))
    win = np.hanning(len(seg))
    p = np.abs(np.fft.rfft(seg * win[:, None], n, axis=0)) ** 2 / (win ** 2).sum() / n * 2
    fr = np.fft.rfftfreq(n, 1 / rate)
    return np.array([p[(fr >= c * 2 ** (-1 / 6)) & (fr < c * 2 ** (1 / 6))].sum(0) for c in CENTRES])


def floors(rate, x):
    """the take's idle floor per channel: (rms in dB, third-octave powers in dB) of the quietest second"""
    f = rate // 10
    n = len(x) // f
    e = (x[:n * f].reshape(n, f, -1) ** 2).mean(1).sum(1)
    e1 = np.convolve(e, np.ones(10), 'valid')
    k = int(np.argmin(e1)) * f
    seg = x[k:k + rate] - x[k:k + rate].mean(0)
    return db(seg.std(0)), 10 * np.log10(np.maximum(third_octaves(rate, seg), 1e-30))


def measure(rate, x, t_on, t_off, fl):
    """per channel of x [frames, channels]: onset (s after t_on), hold level, release level, band powers, envelope;
    fl = floors(): a release within GUARD dB of the channel's floor is not a number (nan), bands and envelope
    frames carry the floor along for diff() to leave out"""
    a, b, c = int((t_on - 0.02) * rate), int(t_off * rate), int((t_off + 1.0) * rate)
    seg = x[a:c]
    w = rate // 200
    e5 = np.sqrt(np.maximum(np.apply_along_axis(lambda v: np.convolve(v ** 2, np.ones(w) / w, 'same'), 0, seg), 1e-24))
    onset = np.array([np.argmax(e5[:, ch] > 0.1 * e5[:, ch].max()) / rate - 0.02 for ch in range(x.shape[1])])
    hold = db(x[a + int(0.07 * rate):b].std(0))
    rel = db(x[b:c].std(0))
    rel = np.where(rel > fl[0] + GUARD, rel, np.nan)
    bands = 10 * np.log10(np.maximum(third_octaves(rate, seg), 1e-30))
    f = rate // 20
    nfr = len(seg) // f
    env = db(np.sqrt((seg[:nfr * f].reshape(nfr, f, -1) ** 2).mean(1)))
    return dict(onset=onset, hold=hold, rel=rel, bands=bands, env=env, fl=fl)


GUARD = 15.0        # dB above a channel's idle floor (rms, or the band's own floor) before a level is compared


def diff(m, i, j):
    """the numbers of measurement m's channel i (the clone) less its channel j (the D-550)"""
    bi, bj = m['bands'][:, i], m['bands'][:, j]
    s = (bj > bj.max() - 40) & (bj > m['fl'][1][:, j] + GUARD) & (bi > m['fl'][1][:, i] + GUARD)
    d = np.where(s, bi - bj, 0)
    k = int(np.argmax(np.abs(d)))
    on = m['onset'][i] - m['onset'][j]
    ei, ej = m['env'][:, i], m['env'][:, j]
    sh = int(round(on / 0.05))                              # the clone's envelope shifted by its onset difference
    if sh > 0:
        ei = np.r_[ei[sh:], np.full(sh, ei[-1])]
    elif sh < 0:
        ei = np.r_[np.full(-sh, ei[0]), ei[:sh]]
    se = (ej > ej.max() - 30) & (ej > m['fl'][0][j] + GUARD) & (ei > m['fl'][0][i] + GUARD)
    return dict(on=on * 1000, hold=m['hold'][i] - m['hold'][j], rel=m['rel'][i] - m['rel'][j],
                band=d[k], band_hz=CENTRES[k], env=float(np.sqrt(np.mean((ei[se] - ej[se]) ** 2))) if se.any() else np.nan,
                bands=np.where(s, bi - bj, np.nan), curve=np.where(se, ei - ej, np.nan))


KEYS = (('on', FLOOR_MS), ('hold', FLOOR_DB), ('rel', FLOOR_DB), ('band', FLOOR_DB), ('env', FLOOR_DB))


def cmd_cmp(bases, cal, out, worst, rounds=1):
    cal = json.load(open(cal))
    g = 10 ** (-np.array([cal['gain_db']['L'], cal['gain_db']['R']]) / 20)
    takes = []
    for base in bases:
        rate, x = fwbench.channels(base + '.wav')
        print(os.path.basename(base) + ': ' + peaks(x))
        x = x - x[:int(0.1 * rate)].mean(0)
        x[:, 2:] *= g
        fl = floors(rate, x)
        print(f'{os.path.basename(base)}: idle floor (the quietest second, dBFS rms, the clone after the calibration): '
              + ' '.join('%.1f' % v for v in fl[0]))
        G = gestures(json.load(open(base + '.json'))['sent'])
        G = on_audio_clock(rate, x, G, base)
        takes.append([(t0, t1, keys, measure(rate, x, t0, t1, fl)) for t0, t1, keys in G])
        del x
    if rounds > 1:
        if len(takes) != 1 or len(takes[0]) % rounds:
            sys.exit(f'abcmp cmp --rounds {rounds}: one take whose gesture count ({len(takes[0])}) divides by it')
        k = len(takes[0]) // rounds
        takes = [takes[0][i * k:(i + 1) * k] for i in range(rounds)]
        if any([g[2] for g in t] != [g[2] for g in takes[0]] for t in takes):
            sys.exit('abcmp cmp --rounds: the rounds do not play the same keys')
    n = len(takes[0])
    if any(len(t) != n for t in takes):
        sys.exit('abcmp: the takes have different gesture counts')
    multi = len(takes) > 1
    print(f'{n} gestures, {len(takes)} take(s); clone scaled by L {-cal["gain_db"]["L"]:+.3f} dB, R {-cal["gain_db"]["R"]:+.3f} dB')
    print('   # t/s     keys        side   on/ms  hold/dB  rel/dB  band/dB at Hz    env/dB'
          + ('   (range over the takes: on hold rel band env)' if multi else ''))
    rows, allb = [], []
    for i in range(n):
        t0, t1, keys, _ = takes[0][i]
        for side, (a, b) in enumerate(((0, 2), (1, 3))):
            ds = [diff(t[i][3], b, a) for t in takes]
            bands = np.nanmean(np.array([d['bands'] for d in ds]), axis=0) if any(
                (~np.isnan(d['bands'])).any() for d in ds) else np.full(len(CENTRES), np.nan)
            allb.append(bands)
            d = {k: float(np.nanmean([x[k] for x in ds])) if not all(np.isnan(x[k]) for x in ds) else np.nan for k, _ in KEYS}
            # the band column: the band with the largest mean difference over the takes
            if (~np.isnan(bands)).any():
                kb = int(np.nanargmax(np.abs(bands)))
                d['band'], band_hz = float(bands[kb]), CENTRES[kb]
            else:
                d['band'], band_hz = np.nan, 0.0
            sp = None
            if multi:                                       # env: the curve that repeats (the takes' mean) and what does not
                nc = min(len(x['curve']) for x in ds)       # rounds of one take: the same gesture's holds differ by a block
                c = np.array([np.asarray(x['curve'])[:nc] for x in ds])
                ok = ~np.isnan(c).any(0)
                d['env'] = float(np.sqrt(np.mean(c[:, ok].mean(0) ** 2))) if ok.sum() >= 4 else np.nan
                sp = {k: float(np.ptp([x[k] for x in ds])) for k, _ in KEYS if k != 'band'}
                sp['env'] = float(np.sqrt(np.mean(np.ptp(c[:, ok], axis=0) ** 2))) if ok.sum() >= 4 else np.nan
                v = [x['bands'][kb] for x in ds] if band_hz else [np.nan]
                sp['band'] = float(np.ptp(v))
            marks, excess = '', 0.0
            if sp:
                for k, fl_ in KEYS:
                    if not np.isnan(d[k]) and not np.isnan(sp[k]) and abs(d[k]) > max(FACTOR * sp[k], fl_):
                        marks += k[0]
                        excess = max(excess, abs(d[k]) / max(sp[k], fl_ / FACTOR))
            line = (f'{i:4d} {t0:7.2f} {" ".join("%02X" % k for k in keys):11s} {"LR"[side]}  {d["on"]:+7.1f} {d["hold"]:+7.2f} '
                    f'{d["rel"]:+7.2f}  {d["band"]:+6.2f} at {band_hz:6.0f}  {d["env"]:6.2f}')
            if sp:
                line += f'   ({sp["on"]:.1f} {sp["hold"]:.2f} {sp["rel"]:.2f} {sp["band"]:.2f} {sp["env"]:.2f}) {"* " + marks if marks else ""}'
            print(line)
            rows.append(dict(i=i, t=t0, keys=keys, side='LR'[side], excess=excess, marks=marks, line=line,
                             **d, band_hz=band_hz, spread=sp))
    allb = np.array(allb)
    med = np.array([np.nanmedian(c) if (~np.isnan(c)).any() else np.nan for c in allb.T])
    cnt = np.sum(~np.isnan(allb), axis=0)
    print('\nmedian over all rows of clone less D-550 per third octave (rows where the band is within 40 dB of the D-550\'s '
          f'strongest and {GUARD:.0f} dB above both floors):')
    print('  ' + '  '.join(f'{c:.0f}: {m:+.2f} ({k})' for c, m, k in zip(CENTRES, med, cnt) if k))
    if multi:
        ranked = sorted((r for r in rows if r['marks']), key=lambda r: -r['excess'])
        print(f'\n{len(ranked)} of {len(rows)} rows marked; the {min(worst, len(ranked))} with the largest excess over the takes\' range:')
        for r in ranked[:worst]:
            print(r['line'])
    q = lambda k: np.array([r[k] for r in rows if not np.isnan(r[k])])
    h, e, o = q('hold'), q('env'), q('on')
    print(f'\nVERDICT cmp: {len(rows)} rows ({n} gestures x 2 sides, {len(takes)} take(s)); hold level clone less D-550 median '
          f'{np.median(h):+.2f} dB, 10 ... 90 % {np.quantile(h, .1):+.2f} ... {np.quantile(h, .9):+.2f} dB; envelope difference '
          f'median {np.median(e):.2f} dB rms; onset median {np.median(o):+.1f} ms'
          + (f'; {sum(1 for r in rows if r["marks"])} rows marked (a difference three times the takes\' range)' if multi
             else '; one take: no range, nothing marked')
          + '  [the stored takes, stored patches: hold median +0.01 dB, 10 ... 90 % -0.98 ... +0.96; envelope 1.3 dB rms; onset +0.6 ms]')
    if out:
        for r in rows:
            del r['line']
        clean = lambda v: None if isinstance(v, float) and np.isnan(v) else v
        for r in rows:
            for k in list(r):
                r[k] = clean(r[k])
            if r['spread']:
                r['spread'] = {k: clean(v) for k, v in r['spread'].items()}
        json.dump(dict(takes=[os.path.basename(b) for b in bases], cal=cal, rows=rows,
                       median_bands=dict(zip(['%.0f' % c for c in CENTRES], [None if np.isnan(m) else round(float(m), 3) for m in med]))),
                  open(out, 'w'), indent=1)


# --- line by line -----------------------------------------------------------------------------------------------------
LINE_RANGE, REPEAT_DB, LEVEL_DB, FMIN, FMAX = 40.0, 0.3, 0.5, 12.0, 15000.0     # FMIN: the lowest key is 16.4 Hz
# a line counts 25 dB above the idle floor's highest point near it (the noise then moves it by less than 0.5 dB; with
# 15 dB the one-shot PCM waves of the fake take showed 38 differences above 1 dB with nothing planted), a gesture's
# level 20 dB above the idle rms (a note at -73 dBFS read + 2.65 dB there: the clone's noise)
LINE_GUARD, LEVEL_GUARD = 25.0, 20.0
# a gesture has a pitch number only where its lines agree on it: the median distance of the lines' ratios from their
# median, in cent, and four lines or more (a gesture of one to three lines just above the floor read + 0.7 and
# + 1.3 cent between two renders).  Else it reads "unclear" (a one-shot, a noise-like wave: two renders of the emulator
# "differed" by 22 cent in a one-shot's tail) and its lines are compared at the D-550's own frequencies
PITCH_SCATTER = 0.25
# RESOLUTION of the pitch column: a line's frequency is the parabola through the three highest points of its peak in
# dB (Hann window, zero padding 2 x or more: bins of 0.37 Hz at 48 kHz); for a line 40 dB above the noise that is
# good to a few mHz, i.e. 0.01 cent at 1 kHz and 0.1 cent at 100 Hz.  The gesture's number is the median over its
# lines above 200 Hz (all lines where fewer than three are): on the fake takes (ab/fake.py) the gestures
# without a planted difference scatter by less than 0.05 cent around the truth.  Both units are in one recording, so
# the interface's clock plays no part


def load(path):
    """as fwbench.channels, in float32 and read in parts (a 12 minute take of four channels is 0.6 GB)"""
    import wave
    with wave.open(path) as w:
        n, ch, width, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        x = np.empty((n, ch), np.float32)
        i = 0
        while i < n:
            raw = np.frombuffer(w.readframes(1 << 20), np.uint8).reshape(-1, width)
            v = np.zeros(len(raw), np.int32)
            for k in range(width):
                v |= raw[:, k].astype(np.int32) << (8 * k + 32 - 8 * width)
            v = v.reshape(-1, ch)
            x[i:i + len(v)] = v / 2 ** 31
            i += len(v)
    return rate, x


def spectrum(seg, taper=None):
    """the amplitude spectrum in dB (a sine of amplitude 1 reads 0 with the Hann window) of seg [n, channels], zero
    padded to 2 x or more; taper: seconds x rate of a cosine edge on a flat window instead (one-shots)"""
    n = len(seg)
    N = 2 << int(np.ceil(np.log2(n)))
    if taper:
        win = np.ones(n)
        e = 0.5 - 0.5 * np.cos(np.pi * np.arange(taper) / taper)
        win[:taper], win[-taper:] = e, e[::-1]
    else:
        win = np.hanning(n)
    sp = np.abs(np.fft.rfft(seg * win[:, None], N, axis=0)) * (2 / win.sum())
    return (20 * np.log10(sp + 1e-12)).astype(np.float32), N


def line_floor(rate, x):
    """the idle floor as lines see it: the spectrum of the take's quietest second, its highest point per 100 Hz
    (hum lines count), per channel, in dB for a window of one second"""
    f = rate // 10
    n = len(x) // f
    e = (x[:n * f].reshape(n, f, -1).astype(np.float64) ** 2).mean(1).sum(1)
    k = int(np.argmin(np.convolve(e, np.ones(10), 'valid'))) * f
    seg = x[k:k + rate].astype(np.float64)
    sp, N = spectrum(seg - seg.mean(0))
    per = int(100 * N / rate)
    nb = len(sp) // per
    return sp[:nb * per].reshape(nb, per, -1).max(1)


def peak_at(v, i, w):
    """(position in bins, level) of the highest point of v within w bins of i, by the parabola through its three points"""
    i = min(max(i, w + 1), len(v) - w - 2)
    lo = i - w
    k = lo + int(np.argmax(v[lo:i + w + 1]))
    a, b, c = float(v[k - 1]), float(v[k]), float(v[k + 1])
    den = a - 2 * b + c
    d = 0.5 * (a - c) / den if den < 0 else 0.0
    d = min(max(d, -0.5), 0.5)
    return k + d, b - 0.25 * (a - c) * d


def own_onset(rate, x, t0, t1, ch):
    """one unit's onset (channels ch) near the fitted time t0 of a gesture that ends at t1: where its 1 ms rms first
    passes 10 % of the gesture's highest, looked for from 30 ms before t0 to 250 ms behind; None where the unit is
    already sounding there (the last gesture's release) or nothing passes"""
    a = max(int((t0 - 0.03) * rate), 0)
    w = rate // 1000
    p = (x[a:int(t1 * rate), ch[0]:ch[1] + 1].astype(np.float64) ** 2).sum(1)
    if len(p) < 4 * w:
        return None
    e = np.convolve(p, np.ones(w) / w, 'same')
    hit = np.flatnonzero(e[:int(0.28 * rate)] > 0.01 * e.max())
    if len(hit) == 0 or hit[0] < w:
        return None
    return (a + hit[0]) / rate


def treble_curve(cal):
    """f -> (L, R) of the calibration's band table, interpolated between the bands' centres"""
    hz = np.array([(b['lo'] + b['hi']) / 2 for b in cal['bands']])
    L, R = np.array([b['L'] for b in cal['bands']]), np.array([b['R'] for b in cal['bands']])
    return lambda f: (float(np.interp(f, hz, L)), float(np.interp(f, hz, R)))


def cmd_lines(bases, cal_fn, labels_fn, out, thr, cent_thr, every):
    cal = json.load(open(cal_fn))
    gain = 10 ** (-np.array([cal['gain_db']['L'], cal['gain_db']['R']]) / 20)
    treble = treble_curve(cal)
    labels = json.load(open(labels_fn)) if labels_fn else None
    T = len(bases)
    segs, flo, rfl = [], [], []                                # per take: per gesture (hold part, level part); the floors
    for base in bases:
        rate, x = load(base + '.wav')
        print(os.path.basename(base) + ': ' + peaks(x))
        x -= x[:int(0.1 * rate)].mean(0)
        x[:, 2:] *= gain
        G = gestures(json.load(open(base + '.json'))['sent'])
        if labels and len(labels) != len(G):
            sys.exit(f'abcmp lines: {labels_fn} has {len(labels)} labels, {base} has {len(G)} gestures')
        Ga = on_audio_clock(rate, x, G, base)
        flo.append(line_floor(rate, x))
        rfl.append(floors(rate, x)[0])
        row = []
        for g, (t0, t1, keys) in enumerate(Ga):
            frm = (labels[g].get('from', 0.13) if labels else 0.13)
            # each unit's window starts at its own onset (the main loop's phase moves a note by some ms, and a
            # decaying sound read at a fixed time then differs in every line alike) and ends before the note-off
            part = []
            on = [own_onset(rate, x, t0 + 0.02, t1, ch) for ch in ((0, 1), (2, 3))]
            if None in on:                              # one unit has no clear onset: both at the fitted time
                on = [t0 + 0.02, t0 + 0.02]
            for ch, o in zip(((0, 1), (2, 3)), on):
                a = int((o + frm) * rate)
                part.append(x[max(a, 0):min(a + int((t1 - t0 - 0.05 - frm) * rate), int(t1 * rate)), ch[0]:ch[1] + 1])
            k = min(len(part[0]), len(part[1]))
            row.append((np.hstack([part[0][:k], part[1][:k]]).astype(np.float64), keys))
        segs.append(row)
        del x
    n = len(segs[0])
    if any(len(s) != n for s in segs):
        sys.exit('abcmp lines: the takes have different gesture counts')
    print(f'{n} gestures, {T} take(s); clone scaled by L {-cal["gain_db"]["L"]:+.3f} dB, R {-cal["gain_db"]["R"]:+.3f} dB, '
          f'treble curve of {os.path.basename(cal_fn)} removed; a line differs beyond {thr:g} dB'
          + (f' in all {T} takes' if T > 1 else ' (one take: no repeat test)'))
    L, rows = [], []                                    # every line; per gesture
    for g in range(n):
        lab = labels[g] if labels else dict(group='gesture %d' % g, name=' '.join('%02X' % k for k in segs[0][g][1]))
        m = min(len(s[g][0]) for s in segs)
        row = dict(g=g, group=lab['group'], name=lab['name'], lines=0, differ=[], moved=0, level=np.nan,
                   level_rng=0.0, cent=np.nan, cent_rng=0.0, f=np.nan)
        rows.append(row)
        if m < rate // 10:
            continue
        taper = int(lab['taper'] * rate) if 'taper' in lab else None
        sp = []
        for t in range(T):
            s, N = spectrum(segs[t][g][0][:m], taper)
            sp.append(s[:int(FMAX * N / rate)])
        fr = rate / N
        per = flo[0].shape[0]
        fl = np.max([f for f in flo], axis=0) - 10 * np.log10(m / rate)          # [band of 100 Hz, channel]
        flb = lambda i, ch: fl[min(int(i * fr / 100), per - 1), ch]
        lv = np.array([[20 * np.log10(segs[t][g][0][int(0.0 * rate):m, ch].std() + 1e-12) for ch in range(4)]
                       for t in range(T)])
        cents, found, lev = [[] for _ in range(T)], [], []
        for side in (0, 1):
            d, c = side, side + 2
            ref = np.mean([s[:, d] for s in sp], axis=0)
            i0 = int(FMIN / fr) + 1
            top = ref[i0:].max()
            win = np.lib.stride_tricks.sliding_window_view(ref, 7).max(1)        # win[k] = max(ref[k:k + 7])
            pk = [i for i in range(max(i0, 3), len(ref) - 4) if ref[i] >= win[i - 3] and ref[i] > top - LINE_RANGE
                  and ref[i] > max(flb(i, d), flb(i, c)) + LINE_GUARD]
            if not pk:
                continue
            lev.append(side)
            f_low = peak_at(ref, next(i for i in pk if ref[i] > top - 20.01), 2)[0] * fr
            row['f'] = f_low if np.isnan(row['f']) else min(row['f'], f_low)
            # the pitch ratio, per take: the strongest lines, the clone's peak within 10 cent (and inside the gap to
            # the next line)
            order = sorted(pk, key=lambda i: -ref[i])[:16]
            pks = np.array(pk)
            for t in range(T):
                for i in order:
                    gap = np.abs(pks[pks != i] - i).min() if len(pk) > 1 else 10 ** 9
                    w = int(min(max(2, 0.0058 * i), max(2, 0.4 * gap)))
                    pd, _ = peak_at(sp[t][:, d], i, 2)
                    pc, _ = peak_at(sp[t][:, c], int(round(pd)), w)
                    cents[t].append((pd * fr, 1200 * np.log2(pc / pd)))
            found.append((side, pk, ref, top))
        if not found:
            continue
        ratio, scatter, few = [], [], False
        for t in range(T):
            hi = [c for f, c in cents[t] if f > 200]
            v = np.array(hi if len(hi) >= 3 else [c for f, c in cents[t]])
            ratio.append(float(np.median(v)))
            few |= len(v) < 4
            scatter.append(float(np.median(np.abs(v - ratio[-1]))))
        if few or max(scatter) > PITCH_SCATTER:         # under four lines, or they do not agree: no pitch number
            ratio = [0.0] * T
        else:
            row['cent'], row['cent_rng'] = float(np.mean(ratio)), float(np.ptp(ratio))
        idle = np.max(rfl, axis=0)
        dl = [lv[:, s + 2] - lv[:, s] for s in lev if lv[:, s].min() > max(idle[s], idle[s + 2]) + LEVEL_GUARD]
        if dl:
            row['level'], row['level_rng'] = float(np.mean(dl)), float(np.max([np.ptp(v) for v in dl]))
            row['level_takes'] = np.mean(dl, axis=0)
        for side, pk, ref, top in found:
            d, c = side, side + 2
            for i in pk:
                ld, lc = [], []
                for t in range(T):
                    pd, a = peak_at(sp[t][:, d], i, 2)
                    _, b = peak_at(sp[t][:, c], int(round(pd * 2 ** (ratio[t] / 1200))), 2)
                    ld.append(a); lc.append(b)
                ld, lc = np.array(ld), np.array(lc)
                dif = lc - ld - treble(i * fr)[side]
                differs = bool(np.all(np.abs(dif) > thr) and (np.all(dif > 0) or np.all(dif < 0)))
                moved = bool(T > 1 and not differs and max(np.ptp(ld), np.ptp(lc)) > REPEAT_DB)
                line = dict(g=g, side='LR'[side], hz=round(i * fr, 2), dbfs=round(float(ld.mean()), 2),
                            re=round(float(ref[i] - top), 2), d=round(float(dif.mean()), 3), takes=[round(float(v), 3) for v in dif],
                            rng_d550=round(float(np.ptp(ld)), 3), rng_clone=round(float(np.ptp(lc)), 3),
                            differs=differs, moved=moved)
                L.append(line)
                row['lines'] += 1
                row['moved'] += moved
                if differs:
                    row['differ'].append(line)
    # --- the report
    cm = float(np.nanmedian([r['cent'] for r in rows])) if any(not np.isnan(r['cent']) for r in rows) else 0.0
    for r in rows:
        r['pitch_off'] = bool(not np.isnan(r['cent']) and abs(r['cent'] - cm) > cent_thr and r['cent_rng'] < abs(r['cent'] - cm))
        lt = r.get('level_takes')
        r['level_off'] = bool(lt is not None and np.all(np.abs(lt) > LEVEL_DB) and (np.all(lt > 0) or np.all(lt < 0)))
        r['uniq'] = len({round(l['hz']) for l in r['differ']})

    def show(r):
        if r['lines'] == 0:
            print(f'{r["g"]:4d} {r["group"]}, {r["name"]}: no line above the floor')
            return
        print(f'{r["g"]:4d} {r["group"]}, {r["name"]}: {r["lines"]} lines, {r["uniq"]} differ, {r["moved"]} moved; level '
              + ('in the noise' if np.isnan(r['level']) else f'{r["level"]:+.2f} dB{" *" if r["level_off"] else ""}') + '; pitch '
              + ('unclear' if np.isnan(r['cent']) else f'{r["cent"]:+.3f} cent{" *" if r["pitch_off"] else ""}') + f'; f {r["f"]:.2f} Hz')
        for l in sorted(r['differ'], key=lambda l: (l['hz'], l['side'])):
            print(f'        {l["side"]} {l["hz"]:9.2f} Hz  {l["dbfs"]:6.1f} dBFS ({l["re"]:+.1f} re the strongest)  clone less D-550 '
                  f'{l["d"]:+.2f} dB' + (' (takes ' + ' '.join('%+.2f' % v for v in l['takes']) + ')' if T > 1 else ''))
    print('\ngestures' + ('' if every else ' with a finding (--all: every gesture)') + ':')
    for r in rows:
        if every or r['differ'] or r['pitch_off'] or r['level_off']:
            show(r)
    over = f'repeatable over {T} takes' if T > 1 else 'one take'
    print('\nper group:')
    groups = []
    for r in rows:
        if not groups or groups[-1][0] != r['group']:
            groups.append((r['group'], []))
        groups[-1][1].append(r)
    bad_groups = 0
    for name, rs in groups:
        nl, nd, nm = sum(r['lines'] for r in rs), sum(r['uniq'] for r in rs), sum(r['moved'] for r in rs)
        extra = ''.join(f'; pitch {r["cent"] - cm:+.2f} cent off in {r["name"]}' for r in rs if r['pitch_off'])
        extra += ''.join(f'; level {r["level"]:+.2f} dB in {r["name"]}' for r in rs if r['level_off'])
        silent = sum(r['lines'] == 0 for r in rs)
        if silent:
            extra += f'; {silent} gesture(s) without a line above the floor'
        if nd:
            w = max((l for r in rs for l in r['differ']), key=lambda l: abs(l['d']))
            wn = next(r['name'] for r in rs if r['g'] == w['g'])
            print(f'{name}: {nd} line{"s" if nd > 1 else ""} differ{"" if nd > 1 else "s"} by more than {thr:g} dB, {over} '
                  f'(largest {w["d"]:+.2f} dB at {w["hz"]:.1f} Hz in {wn}); {nl} lines, {nm} moved{extra}')
        elif len(groups) <= 80 or extra or every:
            print(f'{name}: equal ({nl} lines within {thr:g} dB' + (f', {nm} moved' if nm else '') + f'){extra}')
        bad_groups += bool(nd or any(r['pitch_off'] or r['level_off'] for r in rs))
    d = np.array([l['d'] for l in L]) if L else np.zeros(1)
    print(f'\nTOTAL: {len(L)} lines (both sides) in {sum(r["lines"] > 0 for r in rows)} of {n} gestures; clone less D-550 per line: median '
          f'{np.median(d):+.2f} dB, 10 ... 90 % {np.quantile(d, .1):+.2f} ... {np.quantile(d, .9):+.2f} dB')
    ok = True
    if T > 1 and L:
        ra, rb = np.array([l['rng_d550'] for l in L]), np.array([l['rng_clone'] for l in L])
        pa, pb = 100 * (ra <= REPEAT_DB).mean(), 100 * (rb <= REPEAT_DB).mean()
        ok = min(pa, pb) >= 95
        print(f'REPEAT: each unit against itself over the takes: D-550 median range {np.median(ra):.2f} dB, {pa:.1f} % of its lines '
              f'within {REPEAT_DB} dB; clone {np.median(rb):.2f} dB, {pb:.1f} %: ' +
              ('the stimulus repeats' if ok else 'THE STIMULUS DOES NOT REPEAT (95 % asked): the takes cannot answer line by line'))
        worst = sorted(groups, key=lambda kv: -sum(r['moved'] for r in kv[1]))[:8]
        if any(sum(r['moved'] for r in rs) for _, rs in worst):
            print('        most moved lines: ' + '; '.join(f'{name}: {sum(r["moved"] for r in rs)} of {sum(r["lines"] for r in rs)}'
                                                         for name, rs in worst if sum(r['moved'] for r in rs)))
    nd = sum(r['uniq'] for r in rows)
    gd = [r for r in rows if r['differ']]
    print(f'LINES: {nd} differ by more than {thr:g} dB ({over}), in {len(gd)} gestures')
    po = [r for r in rows if r['pitch_off']]
    cs = np.array([r['cent'] for r in rows if not np.isnan(r['cent'])])
    print(f'PITCH: clone less D-550 median {cm:+.3f} cent (the crystals and the master tune), 10 ... 90 % '
          f'{np.quantile(cs, .1) if len(cs) else 0:+.3f} ... {np.quantile(cs, .9) if len(cs) else 0:+.3f}; {len(po)} gestures more than '
          f'{cent_thr:g} cent off it' + ''.join(f'; {r["group"]}, {r["name"]}: {r["cent"] - cm:+.2f}' for r in po[:12]))
    lo = [r for r in rows if r['level_off']]
    ls = np.array([r['level'] for r in rows if not np.isnan(r['level'])])
    print(f'LEVEL: clone less D-550 over the gestures: median {np.median(ls) if len(ls) else 0:+.2f} dB; {len(lo)} gestures beyond '
          f'{LEVEL_DB} dB' + ''.join(f'; {r["group"]}, {r["name"]}: {r["level"]:+.2f}' for r in lo[:12]))
    print(f'VERDICT lines: {bad_groups} of {len(groups)} groups with a finding ({nd} lines, {len(po)} pitches, {len(lo)} levels)'
          + ('' if ok else '; BUT the stimulus does not repeat'))
    if out:
        for r in rows:
            r.pop('level_takes', None)
            for k, v in list(r.items()):
                if isinstance(v, float) and np.isnan(v):
                    r[k] = None
        json.dump(dict(takes=[os.path.basename(b) for b in bases], cal=cal, thr=thr, gestures=rows, lines=L),
                  open(out, 'w'))


def cmd_dbg(base):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'hdl', 'vhla_synth', 'tools'))
    import zlib
    import s5dbg
    data = open(base + '.dbg', 'rb').read()
    recs, errs = s5dbg.decode(data)
    blk = [r for r in recs if r.kind == 'BLK']
    if len(blk) < 2:
        sys.exit('abcmp dbg: fewer than two block records: not a debug stream (the adapter, its port, the wiring to J2-19)')
    # the recording starts and ends inside the stream: what is cut off there is not the link's damage
    errs = [e for e in errs if blk[0].pos < e[0] < blk[-1].pos]
    crc = sum(zlib.crc32(data[a.pos:b.pos]) != b.crc_s for a, b in zip(blk, blk[1:]))
    ovf = sum(r.ovf for r in blk) + sum(r.kind == 'OVF' for r in recs)
    starts = sum(r.kind == 'START' for r in recs)
    print(f'{os.path.basename(base)}.dbg: {len(data)} bytes, {len(recs)} records, {len(blk)} blocks; between the first and the '
          f'last block: {len(errs)} decode errors, {crc} blocks whose byte CRC differs, {ovf} overflows; {starts} START records '
          f'(a START inside a take is a reset)')
    got = bytes(r.data for r in recs if r.kind == 'MRX')
    ferr = sum(r.ferr for r in recs if r.kind == 'MRX')
    sent = b''.join(bytes.fromhex(h) for _, h in json.load(open(base + '.json'))['sent'])
    k = next((i for i, (a, b) in enumerate(zip(got, sent)) if a != b), min(len(got), len(sent)))
    same = got == sent
    print(f'MIDI: {len(sent)} bytes sent, {len(got)} received by the clone, {ferr} framing errors; '
          + ('equal, in order' if same else f'the first difference at byte {k}: sent {sent[k:k + 8].hex(" ")}, received {got[k:k + 8].hex(" ")}'))
    # LA32 writes: their frame (1 / 32000 s) is known from the first EPOCH record on; the count is 24 bits wide (524 s)
    la, epoch, last, behind = [], False, None, 0
    for r in recs:
        if r.kind == 'EPOCH':
            epoch = True
        elif r.kind == 'LA32':
            if epoch:
                la.append(r.frame)
            behind = 0
        elif r.kind == 'BLK':
            behind += 1
    la = np.array(la, np.int64)
    rate_blk = len(blk) / max((np.diff(la) % (1 << 24)).sum() / 32000, 1e-9) if len(la) > 1 else 0.0
    gap, at = (0.0, 0.0)
    if len(la) > 1:
        dfr = np.diff(la) % (1 << 24)
        i = int(np.argmax(dfr))
        gap, at = dfr[i] / 32000, dfr[:i].sum() / 32000
    tail = behind / rate_blk if rate_blk else float('inf')
    print(f'LA32 writes: {len(la)} over {(np.diff(la) % (1 << 24)).sum() / 32000 if len(la) > 1 else 0:.1f} s, the longest pause '
          f'{gap * 1000:.1f} ms (at {at:.1f} s behind the first), {behind} blocks = {tail:.2f} s of stream behind the last one; a main '
          f'loop pass is 7.8 - 12.8 ms, a pause of 1 s is a hang')
    clean = not errs and not crc and not ovf
    hang = len(la) < 2 or gap >= 1.0 or tail >= 1.0 or starts > 0
    print('VERDICT dbg: the link is ' + ('clean' if clean else 'DAMAGED (the take\'s stream is void)') + '; MIDI '
          + ('complete' if same else 'DIFFERS') + '; ' + ('HANG OR RESET' if hang else 'no hang'))


def main():
    a = sys.argv[1:]
    def opt(name, default=None):
        if name in a:
            v = a[a.index(name) + 1]
            del a[a.index(name):a.index(name) + 2]
            return v
        return default
    if len(a) >= 2 and a[0] == 'cal':
        out, swapped = opt('-o'), opt('--swapped')
        return cmd_cal(a[1], out, swapped)
    if len(a) >= 2 and a[0] == 'lines':
        cal, labels, out = opt('--cal'), opt('--labels'), opt('--json')
        if out and any(os.path.abspath(out) == os.path.abspath(x + '.json') for x in a[1:] if not x.startswith('--')):
            sys.exit('--json %s is a take\'s own event file: choose another name (it would be overwritten)' % out)
        thr, cent = float(opt('--thr', 1.0)), float(opt('--cent', 0.5))
        every = '--all' in a
        if every:
            a.remove('--all')
        if not cal:
            sys.exit('abcmp lines: --cal CAL.json')
        return cmd_lines(a[1:], cal, labels, out, thr, cent, every)
    if len(a) == 2 and a[0] == 'dbg':
        return cmd_dbg(a[1])
    if len(a) >= 2 and a[0] == 'cmp':
        cal, out, worst, rounds = opt('--cal'), opt('--json'), int(opt('--worst', 15)), int(opt('--rounds', 1))
        if out and any(os.path.abspath(out) == os.path.abspath(x + '.json') for x in a[1:] if not x.startswith('--')):
            sys.exit('--json %s is a take\'s own event file: choose another name (it would be overwritten)' % out)
        if not cal:
            sys.exit('abcmp cmp: --cal CAL.json')
        return cmd_cmp(a[1:], cal, out, worst, rounds)
    sys.exit(__doc__)


if __name__ == '__main__':
    main()
