#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The test song of the full design's board check (`make board-song`: hdl/vhla_synth/tools/s5song.py and its standard MIDI file, your own,
lead = channel 5 on patch I-72, pad = channel 1 on patch I-55) as a script for the A/B bench.

  python3 model/tools/ab/song.py [--length S] [--rounds N]
        writes build/ab2/song.txt, song.labels.json, song/lead.syx, song/pad.syx; the song (or its first S seconds)
        N times in a row (default 3: a 12 minute run), 3 s between the rounds

The schedule is s5song.py's own (its `schedule`), with two differences the A/B bench needs:
  - where s5song.py sends a program change, the patch goes by DT1 to the temporary area of both units (the two
    memories may differ; the patches are the factory bank's 49 and 36, as stored: chorus, reverb, LFOs on);
  - the time between a patch and the next note is 0.6 s instead of 0.35 s: the four DT1 take 0.25 s on the line.

Question: no hang and no dropped MIDI byte over a musical run (`abcmp.py dbg`, the clone's debug stream), and the
levels and envelopes of both units (`abcmp.py cmp --rounds 3`: the rounds of the one take are its repeats).
"""
import argparse
import os
import sys

import abgen

sys.path.insert(0, os.path.join(abgen.ROOT, 'hdl', 'vhla_synth', 'tools'))
import s5song  # noqa: E402
import smf  # noqa: E402

LEAD, PAD, GAP_MS = 49, 36, 30


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--length', type=float, help='seconds of the song (default: all of it)')
    ap.add_argument('--rounds', type=int, default=3)
    o = ap.parse_args()
    a = argparse.Namespace(lead_patch=LEAD, pad_patch=PAD, only=None, lead=0.6, tail=0.30, gap=1.0, min_pad=1.0,
                           min_note=0.15, no_retrigger=False)
    _, div, tracks = smf.read(os.path.join(abgen.ROOT, 'assets', 'midi', 'toto-africa.mid'))
    ev = smf.timed(div, tracks)
    lead, pad = s5song.notes(ev, 5), s5song.notes(ev, 1)
    t0 = min(n[0] for n in lead + pad)
    t1 = t0 + o.length if o.length else float('inf')
    cut = lambda ns: [(x, min(y, t1), k, v) for x, y, k, v in ns if t0 <= x < t1]
    sch, wins = s5song.schedule(cut(lead), cut(pad), a)
    os.makedirs(os.path.join(abgen.ROOT, abgen.OUT, 'song'), exist_ok=True)
    files = {}
    for n, name in ((LEAD, 'lead'), (PAD, 'pad')):
        files[n] = '%s/song/%s.syx' % (abgen.OUT, name)
        open(os.path.join(abgen.ROOT, files[n]), 'wb').write(abgen.patch_syx(abgen.patch_bytes(n)))
    base = sch[0][0] - 8.5
    L = ['# ab2 song: toto-africa.mid, lead channel 5 on patch 49, pad channel 1 on patch 36, s5song.py\'s schedule',
         '# with the patches by DT1 to the temporary area (model/tools/ab/song.py); %d lead windows' % len(wins)]
    for i, m in enumerate(abgen.PREAMBLE):
        L.append('%.3f %s' % (8.0 + 0.05 * i, m))
    period = sch[-1][0] - sch[0][0] + 3.0
    sch = [(t + r * period, b, s) for r in range(o.rounds) for t, b, s in sch]
    for t, b, text in sch:
        if b[0] == 0xC0:
            L.append('%.4f @%s %d' % (t - base, files[b[1]], GAP_MS))
        else:
            L.append('%.4f %s' % (t - base, ' '.join('%02X' % x for x in b)))
    text = '\n'.join(L) + '\n'
    # the labels: the gestures as abcmp.py finds them, named by their time and the patch then loaded
    import fwbench
    import abcmp
    os.makedirs(os.path.join(abgen.ROOT, abgen.OUT), exist_ok=True)
    tmp = os.path.join(abgen.ROOT, abgen.OUT, 'song.txt')
    open(tmp, 'w').write(text)
    flat = fwbench.flatten(tmp)
    loads = [(t, 'lead' if b in files[LEAD] else 'pad') for t, b, s in
             ((t - base, files[b[1]], s) for t, b, s in sch if b[0] == 0xC0)]
    labels = []
    for g0, g1, keys in abcmp.gestures([(t, b.hex()) for t, b in flat]):
        patch = [p for t, p in loads if t <= g0][-1]
        r = int((g0 - 8.5) // period)
        labels.append(dict(group='round %d %s' % (r + 1, patch),
                           name='%.1f s, %d notes' % (g0 - 8.5 - r * period, len(keys))))
    abgen.write('song', text, labels)


if __name__ == '__main__':
    main()
