#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The dry walk that repeats: the 64 patches of PN-D50-00, dry and static as dry.py makes them, ONE PARTIAL AT A TIME,
single notes.  This is the take that answers "are the clone's lines the D-550's, line by line, per patch".

Why not the whole patch (dry.py, the walk as it was asked for): two partials that sound together are started by two
PITCH writes of the firmware, and the time between the two is not the same from note to note (the main loop's phase
against the note).  Each partial's phase starts at 0 with its own write (docs/la32_registers.md, PITCH), so the
phase between the two differs from take to take, and wherever a line of one falls on a line of the other (the same
pitch, a small detune, harmonics of a chord's notes) the sum's level is another one every time: in the emulator
patch 44's two upper partials alone, C4, gave lines that differ by 8 dB (median) between eight notes, each of the
two partials alone repeats to 0.01 dB.  An LFO was not the only thing that moved.  So:

  - per patch every sounding partial alone (Partial Mute, tone common + 46, of both tones; a partial whose bit is
    clear in the stored patch or whose TVA level is 0 is left out; key mode Whole: the upper tone only);
  - a tone with a ring structure (2, 4, 5, 7) is played as its stored pair: the pair is one LA32 slot pair, released
    by one write (la32_registers.md: "held and released with its leader"), so its phase is fixed;
  - single notes only, C4 then C2 (1 s each, velocity 100); the split patches (10, 26, 42, 50) get C5 and C6 for the
    upper tone, C3 and C2 for the lower one;
  - TVA time 5 (partial + 43, the release) is set to 0 in all four partials: the last note's release would be summed
    with the next note's lines (C4's harmonics are C2's), again with a free phase.  The hold part, which is what is
    compared, does not use time 5;
  - the pitch envelope is switched off (partial + 4, PP_WG_MOD_PENV_MODE = 0, all four partials): its steps come from
    the timer 1 tick (penv_tick), which runs free against the note, so a pitch that still moves in the hold part is
    another one in every take (patch 6's lower partial 1, C4: 23 % of its lines within 0.3 dB between eight notes
    with the envelope, all of them without).  partials.py has the envelope's levels as steady pitches instead;
  - a PCM one-shot (waves 1 ... 47) is over before the hold window starts: such a gesture gets the one-shot window
    of partials.py ("from" / "taper" in the labels).

  python3 model/tools/ab/solo.py     writes build/ab2/solo.txt, solo.labels.json, solo/p<N>.syx

Everything dry.py lists as set to 0 and as left is the same here.
"""
import os

import abgen
import dry

RING = (1, 3, 4, 6)                                  # CP_STRUCTURE values with a ring modulator
SPLIT = (2, 6, 7)                                    # PT_KEY_MODE: Split, Split-US, Split-LS
WHOLE = (0, 4)
NOTE = {36: 'C2', 48: 'C3', 60: 'C4', 72: 'C5', 84: 'C6'}
PCM = ((2, 3, 5, 6), (4, 5, 6))                      # CP_STRUCTURE values where partial 1 / partial 2 is a PCM partial
SHOT = {'from': -0.05, 'taper': 0.02}                # as partials.py
HOLD, GAP = 1.0, 0.45


def variants(d):
    """[(name, tone, its partial mute, keys, a one-shot is among the sounding partials)] of the patch's bytes"""
    km = d[384 + 18]
    out = []
    for tone, (base, com) in enumerate(((0, 128), (192, 320))):
        if tone == 1 and km in WHOLE:
            continue
        keys = (60, 36) if km not in SPLIT else ((72, 84), (48, 36))[tone]
        on = [k for k in (0, 1) if d[com + 46] >> k & 1 and d[base + 64 * k + 35]]
        shot = [d[com + 10] in PCM[k] and d[base + 64 * k + 7] < 47 for k in (0, 1)]
        if d[com + 10] in RING:
            if on:
                out.append(('UL'[tone] + ' pair', tone, d[com + 46], keys, any(shot[k] for k in on)))
        else:
            for k in on:
                out.append(('UL'[tone] + '%d' % (k + 1), tone, 1 << k, keys, shot[k]))
    return out


def main():
    L = ['# ab2 solo: PN-D50-00 patches 0-63, dry and static, one partial at a time (model/tools/ab/solo.py)']
    for i, m in enumerate(abgen.PREAMBLE):
        L.append('%.3f %s' % (8.0 + 0.05 * i, m))
    os.makedirs(os.path.join(abgen.ROOT, abgen.OUT, 'solo'), exist_ok=True)
    import tonecheck as T
    labels = []
    t = 8.5
    for n in range(64):
        d = abgen.patch_bytes(n)
        name = abgen.patch_name(d)
        dry.dry(d)
        for p in dry.PARTIALS:
            d[p + 43] = 0
            d[p + 4] = 0
        V = variants(d)
        if not V:
            continue
        for i, (vname, tone, mute, keys, shot) in enumerate(V):
            mu = (mute, 0) if tone == 0 else (0, mute)
            if i == 0:                               # the first one's mutes go with the patch
                d[128 + 46], d[320 + 46] = mu
                fn = '%s/solo/p%d.syx' % (abgen.OUT, n)
                open(os.path.join(abgen.ROOT, fn), 'wb').write(abgen.patch_syx(d))
                L.append('%.3f @%s 50' % (t, fn))
                t += 0.5
            else:
                L.append('%.3f %s' % (t, T.dt1(128 + 46, mu[0])))
                L.append('%.3f %s' % (t + 0.05, T.dt1(320 + 46, mu[1])))
                t += 0.2
            for k in keys:
                L.append('%.3f 90 %02X 64' % (t, k))
                L.append('%.3f 80 %02X 00' % (t + HOLD, k))
                t += HOLD + GAP
                labels.append(dict(group='patch %d (%d-%d %s)' % (n, n // 8 + 1, n % 8 + 1, name),
                                   name='%s %s' % (vname, NOTE[k]), **(SHOT if shot else {})))
    abgen.write('solo', '\n'.join(L) + '\n', labels)


if __name__ == '__main__':
    main()
