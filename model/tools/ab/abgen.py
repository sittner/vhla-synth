# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the generators of the A/B bench's scripts share.

Every generator writes into build/ab2/ (from the repository's root):
  NAME.txt           the MIDI script (`fwbench.py play` / `d550emu --midi-in` format)
  NAME.labels.json   one entry per gesture of the script, in the order `abcmp.py` finds them (a gesture = from the
                     first note-on until the last note-off of the notes then held): {"group", "name"} and, for a
                     one-shot PCM wave, "from" (the window's start in seconds behind the onset, default 0.13) and
                     "taper" (a flat window with edges of that many seconds instead of the Hann window).
                     `abcmp.py lines --labels` prints its verdicts by these names
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import need  # noqa: E402
OUT = 'build/ab2'                                   # relative to ROOT: the scripts name their .syx files by such paths
BANK = need.path('sysex')                           # the factory patch bank (your own copy: need.py)
P0 = 'build/fw-cov/p0.syx'                          # the patch tonecheck.Script loads first: factory patch 1-1

# sent once in front of every new script (not the calibration script, which stays as the stored calibration take was played):
# bender centre, modulation 0, channel pressure 0, hold off.  No-ops on two units fresh from power-on; they make the
# take independent of what was played before.  Volume (Bn 07) is left alone on purpose: the calibration take does
# not send it, so every take must run at the volume the calibration ran at
PREAMBLE = ('E0 00 40', 'B0 01 00', 'D0 00', 'B0 40 00')


def need_p0():
    """build/fw-cov/p0.syx exists in a checkout that ran the firmware coverage; make it where it does not (the same
    bytes: `d50syx.py temp PN-D50-00.syx 0`)"""
    import d50syx
    p = os.path.join(ROOT, P0)
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'wb').write(patch_syx(patch_bytes(0)))


def patch_bytes(n):
    """the 448 bytes of patch N (0-63) of the factory bank"""
    import d50syx
    mem = d50syx.bulk_memory(os.path.join(ROOT, BANK))
    return [mem.get(n * d50syx.PATCH + i, 0) for i in range(d50syx.PATCH)]


def patch_syx(data, dev=0):
    """the patch as four DT1 to the temporary area (as `d50syx.py temp` writes them)"""
    import d50syx
    return b''.join(d50syx.dt1(dev, o, data[o:o + 128]) for o in range(0, d50syx.PATCH, 128))


def patch_name(data):
    """the patch's name: the D-50's character set is 0 space, 1-26 A-Z, 27-52 a-z, 53-62 1-9 0, 63 '-'"""
    cs = ' ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz1234567890-'
    return ''.join(cs[b] if b < len(cs) else '?' for b in data[384:402]).strip()


def write(name, text, labels):
    os.makedirs(os.path.join(ROOT, OUT), exist_ok=True)
    open(os.path.join(ROOT, OUT, name + '.txt'), 'w').write(text)
    json.dump(labels, open(os.path.join(ROOT, OUT, name + '.labels.json'), 'w'), indent=0)
    t = [float(l.split()[0]) for l in text.splitlines() if l and l[0] not in '#']
    print(f'{OUT}/{name}.txt: {len(labels)} gestures, {max(t) - min(t) + 2.5:.0f} s on the bench '
          f'({(max(t) - min(t) + 2.5) / 60:.1f} min); {OUT}/{name}.labels.json')
