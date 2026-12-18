#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Single partials for the second A/B bench session: the calibration patch's set-up (upper partial 1 alone, dry, key
mode Whole, output mode 1: mono on all four inputs, every modulation 0, TVA sustain 100), one note per gesture
(1 s, 0.6 s between), walking

  synth     SQU and SAW, each with the pulse widths 0, 25, 50, 75, 100, on C4
  pcm       structure 6 (P + P, partial 2 at level 0): every PCM wave number 1 ... 100 (the byte 0 ... 99), on C4.
            Waves 1 ... 47 are one-shots (pcm_length_tab): their analysis window starts 50 ms before the onset and is flat
            with 20 ms edges ("from" and "taper" in the labels), so the whole shot is in it; 48 ... 100 are loops
  velo      TVA velocity range + 50 (the byte 100): velocities 1, 16, 32, 48, 64, 80, 96, 112, 127 on SAW and on the
            looped PCM wave 48, on C4
  bend      bender range 12; the bender at - 8192, - 6144, - 4096, - 2048, - 1, 0, + 2048, + 4096, + 6144, + 8191, set
            0.2 s before each note (C4): SAW with bend mode Normal, SAW with bend mode Keyfollow, PCM wave 48 Normal
  keys      SAW, pitch key follow 1: the keys 0, 11, 12, 24, 36, 48, 60, 72, 84, 96, 108, 109, 120, 127 (the firmware
            plays 12 ... 108 and folds the keys outside by octaves); PCM wave 48 on 12, 36, 60, 84, 108
  pkf       SAW: each of the 17 pitch key follow values on the keys 12 and 108
  tkf       SAW, cutoff 50: each of the 15 TVF key follow values on the keys 24 and 96
  penv      SAW, C4: the pitch envelope as a steady pitch (all times 0, all levels alike: - 50, - 25, + 25, + 50; no
            velocity), with the partial's envelope mode (+) and (-).  The envelope's motion is not here: its steps
            come from the timer 1 tick and do not repeat between takes (solo.py)

  python3 model/tools/ab/partials.py      writes build/ab2/partials.txt, build/ab2/partials.labels.json

Question: per wave / velocity / bend / key: level, pitch and line levels equal (`abcmp.py lines`, one take is enough:
the stimulus is static, the calibration take's lines repeated to 0.02 dB).
"""
import abgen
import tonecheck as T

PKF = ('-1', '-1/2', '-1/4', '0', '1/8', '1/4', '3/8', '1/2', '5/8', '3/4', '7/8', '1', '5/4', '3/2', '2', 's1', 's2')
TKF = PKF[:15]
VELS = (1, 16, 32, 48, 64, 80, 96, 112, 127)
BENDS = (-8192, -6144, -4096, -2048, -1, 0, 2048, 4096, 6144, 8191)
LOOP = 47                                            # the first looped PCM wave (number 48)
SHOT = {'from': -0.05, 'taper': 0.02}                # a one-shot's window: from 50 ms before the onset, flat, 20 ms edges


def main():
    abgen.need_p0()
    s = T.Script(['ab2 partials: one partial alone (the calibration patch), walking waveforms and pulse widths, the',
                  '100 PCM waves, velocities, the bender, key follow at the ends (model/tools/ab/partials.py)'])
    for m in abgen.PREAMBLE:
        s.at(m, 0.05)
    # the calibration patch (model/tools/ab/cal.py), then what this walk needs fixed
    s.set(T.PAT + T.PT_KEY_MODE, 0, note='Whole'); s.set(T.PAT + 29, 0, note='output mode 1')
    s.set(T.PAT + 31, 0, note='reverb balance 0'); s.set(T.PAT + 40, 0, note='chase off')
    s.set(T.UCOM + 38, 12, note='EQ gains 0, chorus balance 0'); s.set(T.UCOM + 41, 12); s.set(T.UCOM + 45, 0)
    s.set(T.UCOM + T.CP_STRUCT, 0); s.set(T.UCOM + T.CP_PMOD_DEPTH, 0, 0, 0)
    s.set(T.UP1 + T.WAVEFORM, 1); s.set(T.UP1 + T.PW_DEPTH, 0, 7)
    s.set(T.UP1 + T.CUTOFF, 100, 0); s.set(T.UP1 + T.TVF_BLVL, 7); s.set(T.UP1 + T.TVF_DEPTH, 0)
    s.set(T.UP1 + T.TVF_MDEPTH, 0); s.set(T.UP1 + T.TVA_T1, 0, 0, 0, 0, 0, 100, 100, 100, 100)
    s.set(T.UP1 + T.TVA_MDEPTH, 0, 7); s.set(T.UP2 + T.TVA_LEVEL, 0)
    s.set(T.UP1 + T.COARSE, 24, 50, 11, 0, 0, 2,
          note='coarse 24 (the key C4 sounds 262.8 Hz), fine 0, key follow 1, LFO and P-ENV off, bend Normal')
    s.set(T.UP1 + T.PW, 0, 7, note='pulse width 0, no velocity')
    s.set(T.UP1 + T.TVF_KF, 11, note='TVF key follow 1')
    s.set(T.UP1 + T.TVA_VR, 50, note='TVA velocity range 0, no bias')
    s.set(T.UP1 + T.TVA_BLVL, 12)
    s.set(T.PAT + 26, 12, note='bender range 12')
    s.set(T.PAT + T.PT_UKS, 24, 24, 50, 50, note='key shift 0, fine tune 0')
    s.t += 0.5
    labels = []

    def note(group, name, key=60, vel=100, shot=False):
        s.t += 0.1
        s.note(key, vel, 1.0, 0.6)
        labels.append(dict(group=group, name=name, **(dict(SHOT) if shot else {})))

    for wf, wn in ((0, 'SQU'), (1, 'SAW')):
        s.set(T.UP1 + T.WAVEFORM, wf, note='synth: ' + wn)
        for pw in (0, 25, 50, 75, 100):
            s.set(T.UP1 + T.PW, pw)
            note('synth', '%s pulse width %d' % (wn, pw))
    s.set(T.UP1 + T.PW, 0)
    s.set(T.UCOM + T.CP_STRUCT, 5, note='structure 6 (P + P): the PCM waves')
    for w in range(100):
        s.set(T.UP1 + T.PCM_W, w)
        note('pcm', 'wave %d' % (w + 1), shot=w < LOOP)
    s.set(T.UP1 + T.PCM_W, LOOP)
    s.set(T.UP1 + T.TVA_VR, 100, note='TVA velocity range + 50: velocities, PCM wave 48 then SAW')
    for v in VELS:
        note('velo', 'PCM 48 velocity %d' % v, vel=v)
    s.set(T.UCOM + T.CP_STRUCT, 0)
    for v in VELS:
        note('velo', 'SAW velocity %d' % v, vel=v)
    s.set(T.UP1 + T.TVA_VR, 50)

    def bends(name):
        for b in BENDS:
            v = b + 8192
            s.at('E0 %02X %02X' % (v & 0x7F, v >> 7), 0.1)
            note('bend', '%s bender %+d' % (name, b))
        s.at('E0 00 40', 0.1)
    s.set(T.UP1 + T.BEND_MODE, 2, note='the bender, range 12: SAW Normal, SAW Keyfollow, PCM 48 Normal')
    bends('SAW Normal')
    s.set(T.UP1 + T.BEND_MODE, 1)
    bends('SAW Keyfollow')
    s.set(T.UP1 + T.BEND_MODE, 2)
    s.set(T.UCOM + T.CP_STRUCT, 5)
    bends('PCM 48 Normal')
    for k in (12, 36, 60, 84, 108):
        note('keys', 'PCM 48 key %d' % k, key=k)
    s.set(T.UCOM + T.CP_STRUCT, 0, note='SAW: the keys, pitch key follow, TVF key follow')
    for k in (0, 11, 12, 24, 36, 48, 60, 72, 84, 96, 108, 109, 120, 127):
        note('keys', 'SAW key %d' % k, key=k)
    for i, n in enumerate(PKF):
        s.set(T.UP1 + T.PKF, i)
        for k in (12, 108):
            note('pkf', 'SAW pitch key follow %s key %d' % (n, k), key=k)
    s.set(T.UP1 + T.PKF, 11)
    s.set(T.UP1 + T.CUTOFF, 50)
    for i, n in enumerate(TKF):
        s.set(T.UP1 + T.TVF_KF, i)
        for k in (24, 96):
            note('tkf', 'SAW cutoff 50 TVF key follow %s key %d' % (n, k), key=k)
    s.set(T.UP1 + T.TVF_KF, 11)
    s.set(T.UP1 + T.CUTOFF, 100)
    s.set(T.UCOM + T.CP_PENV_VR, 0, 0, 0, 0, 0, 0, note='pitch envelope: no velocity, no key follow, times 0')
    for mode, mn in ((1, '(+)'), (2, '(-)')):
        s.set(T.UP1 + T.PENV_MODE, mode)
        for lv in (0, 25, 75, 100):
            s.set(T.UCOM + T.CP_PENV_L0, lv, lv, lv, lv, lv)
            note('penv', 'SAW pitch envelope %s level %+d' % (mn, lv - 50))
    s.set(T.UP1 + T.PENV_MODE, 0)
    s.set(T.UCOM + T.CP_PENV_L0, 50, 50, 50, 50, 50)
    abgen.write('partials', s.text(), labels)


if __name__ == '__main__':
    main()
