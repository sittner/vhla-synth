# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""on the host: send every SysEx message of a file (paced, no verify)"""
import sys, os, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model', 'tools'))   # on the bench host: DIR/model/tools beside it (benchhost.py)
import hwcap
m = hwcap.Midi('/dev/snd/midiC1D0')
n = 0
for msg in hwcap.sysex_messages(open(sys.argv[1], 'rb').read()):
    m.send(msg); time.sleep(len(msg) * 320e-6 + 0.05); n += 1
print('sent', n)
