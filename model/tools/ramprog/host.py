# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""run on the host via ssh: send a patch (verified) and/or raw MIDI events; args: [patch.syx|-] [hex bytes ...]"""
import sys, time, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model', 'tools'))   # on the bench host: DIR/model/tools beside it (benchhost.py)
import hwcap
m = hwcap.Midi('/dev/snd/midiC1D0')
if len(sys.argv) > 1 and sys.argv[1] != '-':
    hwcap.send_patch(m, sys.argv[1])
for ev in sys.argv[2:]:
    m.send(bytes.fromhex(ev)); time.sleep(0.01)
print('ok')
