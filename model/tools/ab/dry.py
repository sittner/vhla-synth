#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The dry patch walk of the second A/B bench session: the 64 patches of PN-D50-00 (the factory's internal bank), each
made dry and static in its 448 bytes and sent to the temporary area of both units; per patch the gestures of the first
walk (C4 velocity 100 1.5 s, C2 1 s, the chord C3 E4 G5 velocity 80 1.5 s).

  python3 model/tools/ab/dry.py [--report]     writes build/ab2/dry.txt, dry.labels.json, dry/p<N>.syx
                                               --report: per patch the bytes that were not 0 already

Question: do the clone's spectral lines equal the D-550's, line by line, per patch (`abcmp.py lines`, three takes).

What is set to 0 (offsets in the patch's 448 bytes; the names are the firmware annotation's, fw/ann):
  each of the four partials (blocks at 0, 64, 192, 256)
    + 11  PP_WG_PW_LFO_DEPTH        the LFO on the pulse width
    + 33  PP_TVF_MOD_LFO_DEPTH      the LFO on the cutoff
    + 52  PP_TVA_MOD_LFO_DEPTH      the LFO on the level
  each of the two tones' common blocks (at 128, 320)
    + 22  CP_PMOD_LFO_DEPTH         the LFO on the pitch
    + 23  CP_PMOD_LEVER             the modulation lever's share of it (0 with the lever at rest; set all the same)
    + 24  CP_PMOD_AFTER             the aftertouch's share of it (the same)
    + 45  CP_CHORUS_BALANCE
  the patch block (at 384)
    + 31  PT_REVERB_BALANCE
    + 40  PT_CHASE_SWITCH           (0 in all 64 already)
With these depths 0 the three smooth words and the pitch's LFO term no longer depend on an LFO (tonecheck.py: pw_mod,
tvf_mod, tva_mod, tick_lfo: every LFO term is a product with the depth, pmod_depth_tab[0] = 0).

What is left as stored, on purpose:
  the envelopes (pitch, TVF, TVA): they start with the note and repeat with it
  the aftertouch ranges (partial + 12, + 34, + 53): no pressure is sent; tva_mod's range term is a constant then, and
    setting the range to 0 would change the level
  the LFOs' own parameters, the LFO mode of the pitch (partial + 3): without a depth they reach nothing
  portamento (off in all 64), key mode, structure, EQ, output mode, the chorus's and the reverb's other parameters
  the PCM waves' loops: a loop starts with the note
"""
import os
import sys

import abgen

PARTIALS, COMMONS, PATCH = (0, 64, 192, 256), (128, 320), 384
ZERO = ([(p + o, 'partial') for p in PARTIALS for o in (11, 33, 52)] +
        [(c + o, 'common') for c in COMMONS for o in (22, 23, 24, 45)] + [(PATCH + 31, 'patch'), (PATCH + 40, 'patch')])
GEST = (('C4', (60,), 100, 1.0, 2.5), ('C2', (36,), 100, 5.0, 6.0), ('C3 E4 G5', (48, 64, 79), 80, 7.5, 9.0))
STEP = 11.5


def dry(data):
    """the patch's bytes made dry and static; the offsets that were not 0"""
    was = [o for o, _ in ZERO if data[o]]
    for o, _ in ZERO:
        data[o] = 0
    return was


def main():
    report = '--report' in sys.argv
    L = ['# ab2 dry: PN-D50-00 patches 0-63, made dry and static (model/tools/ab/dry.py), to the temporary area;',
         '# per patch C4, C2, chord C3 E4 G5.  Step N starts at 8.5 + %.1f N seconds: patch, +1.0 C4 on, +2.5 off,' % STEP,
         '# +5.0 C2 on, +6.0 off, +7.5 chord on, +9.0 off']
    for i, m in enumerate(abgen.PREAMBLE):
        L.append('%.3f %s' % (8.0 + 0.05 * i, m))
    os.makedirs(os.path.join(abgen.ROOT, abgen.OUT, 'dry'), exist_ok=True)
    labels, count = [], {}
    for n in range(64):
        data = abgen.patch_bytes(n)
        name = abgen.patch_name(data)
        was = dry(data)
        for o in was:
            count[o] = count.get(o, 0) + 1
        if report:
            print('patch %2d %-18s  bytes set to 0: %s' % (n, name, ' '.join(map(str, was)) or '-'))
        fn = '%s/dry/p%d.syx' % (abgen.OUT, n)
        open(os.path.join(abgen.ROOT, fn), 'wb').write(abgen.patch_syx(data))
        t = 8.5 + STEP * n
        L.append('%.3f @%s 50' % (t, fn))
        for gname, keys, vel, on, off in GEST:
            for i, k in enumerate(keys):
                L.append('%.3f 90 %02X %02X' % (t + on + 0.01 * i, k, vel))
            for i, k in enumerate(keys):
                L.append('%.3f 80 %02X 00' % (t + off + 0.01 * i, k))
            labels.append(dict(group='patch %d (%d-%d %s)' % (n, n // 8 + 1, n % 8 + 1, name), name=gname))
    L.sort(key=lambda l: float(l.split()[0]) if l[0] != '#' else -1)
    abgen.write('dry', '\n'.join(L) + '\n', labels)
    print('bytes that were not 0, patches having them: ' + ', '.join('%d: %d' % kv for kv in sorted(count.items())))


if __name__ == '__main__':
    main()
