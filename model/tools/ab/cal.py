#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The A/B bench's calibration script, as the stored calibration take was played: one steady synth partial, the same on
all four inputs.

  python3 model/tools/ab/cal.py        writes build/ab2/cal.txt, build/ab2/cal.labels.json

Question: the channel gains (clone less D-550 per side) and the treble curve.  `abcmp.py cal` reads the take.
"""
import abgen
import tonecheck as T

abgen.need_p0()
s = T.Script(['ab-cal: one synth partial (upper 1, SAW, cutoff 100, resonance 0), every modulation 0, TVA sustain 100,',
              'key mode Whole, output mode 1, reverb and chorus balance 0, EQ gains 0 dB: the dry output is mono, so',
              'all four inputs carry the same signal; C2 ... C6, 2 s each, three rounds'])
s.set(T.PAT + T.PT_KEY_MODE, 0, note='Whole'); s.set(T.PAT + 29, 0, note='output mode 1')
s.set(T.PAT + 31, 0, note='reverb balance 0'); s.set(T.PAT + 40, 0, note='chase off')
s.set(T.UCOM + 38, 12, note='EQ gains 0, chorus balance 0'); s.set(T.UCOM + 41, 12); s.set(T.UCOM + 45, 0)
s.set(T.UCOM + T.CP_STRUCT, 0); s.set(T.UCOM + T.CP_PMOD_DEPTH, 0, 0, 0)
s.set(T.UP1 + T.WAVEFORM, 1); s.set(T.UP1 + T.PW_DEPTH, 0, 7)
s.set(T.UP1 + T.CUTOFF, 100, 0); s.set(T.UP1 + T.TVF_BLVL, 7); s.set(T.UP1 + T.TVF_DEPTH, 0)
s.set(T.UP1 + T.TVF_MDEPTH, 0); s.set(T.UP1 + T.TVA_T1, 0, 0, 0, 0, 0, 100, 100, 100, 100)
s.set(T.UP1 + T.TVA_MDEPTH, 0, 7); s.set(T.UP2 + T.TVA_LEVEL, 0)
s.t += 0.5
labels = []
for rnd in range(3):
    for key, name in ((36, 'C2'), (48, 'C3'), (60, 'C4'), (72, 'C5'), (84, 'C6')):
        s.note(key, 100, 2.0, 1.0)
        labels.append(dict(group='round %d' % (rnd + 1), name=name))
abgen.write('cal', s.text(), labels)
