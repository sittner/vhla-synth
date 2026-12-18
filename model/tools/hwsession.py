#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""A hardware session as a job list: the captures behind docs/mb87137.md, docs/mb87126.md and docs/la32_registers.md.

Builds every patch and MIDI script, records with hwcap.py (hardware, or the emulator with --emu) and skips jobs
whose WAV already exists, so an interrupted session can be resumed. Use a persistent, git-ignored output directory,
a capture set's folder (`python3 model/tools/need.py --path captures DATE/NAME`; not /tmp: recordings get lost there).
Each job leaves .syx, .txt, .wav and a .json with the exact command and time.

  hwsession.py --list                                   jobs, groups, estimated time
  hwsession.py --out SETDIR [--group G ...] [--job J ...]   record (hardware) into a capture set's folder
  hwsession.py --out DIR --emu [...]                     the same jobs on build/d550emu (pipeline check)
  hwsession.py --out DIR --reverb-ram                    read the unit's reverb types 17-32 (RQ1, read-only)
  hwsession.py --out DIR --check                         capture check only (lost audio blocks)

Every hardware run starts with the capture check (clicks every 100 ms for 20 s): the recording must contain all
clicks at 9600-sample spacing. In the VM (QEMU USB passthrough) blocks of about 60 ms were lost about every 2 s
without any ALSA overrun; they looked like LFO jumps and phase steps. The run stops if the check fails (--force).

Groups:
  check    capture check (see above)
  ref      dry click and held-tone references
  reverb   reverb impulse responses, one ROM type per class (clicks 4 s apart, reverb balance 50)
  chorus   interpolation (held high tone), LFO start phase, tremolo depth law, lower-tone types
  verify   long held tones that must show no steps (chorus LFO, LA32 phase)
  session2 reverb input with the chorus on, output modes, end-to-end check on four factory patches
  session3 the chorus return path: the chorus output in the reverb's input and in the dry sums
Analysis: clickir.py / clicktaps.py (docs/tools.md).
"""
import argparse
import json
import os
import subprocess
import sys
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
sys.path.insert(0, TOOLS)
import need  # noqa: E402  (the inputs' places, docs/checks.md "Inputs outside the public tree")
BANK = os.path.join(ROOT, need.path('sysex'))

# upper partial 1 alone, synth sawtooth, flat EQ, no LFO/pitch envelope; other partials' TVA level 0
BASE = ('--set 0=12 --set 417=50 --set 99=0 --set 227=0 --set 291=0 --set 52=0 --set 13=100 --set 18=0 --set 3=0 '
        '--set 4=0 --set 150=0 --flat-eq').split()
CLICK = BASE + ('--set 39=0 --set 40=0 --set 41=0 --set 42=0 --set 43=0 --set 44=100 --set 45=0 --set 46=0 '
                '--set 47=0 --set 48=0').split()                          # one ~1 ms sawtooth edge per note
HOLD = BASE + '--set 39=0 --set 40=0 --set 41=0 --set 42=0 --set 44=100 --set 45=100 --set 46=100 --set 47=100'.split()
# the same partial in the lower tone (lower partial 1), upper silenced by tone balance 0
LOWER = ['--copy-upper'] + ('--set 192=12 --set 205=100 --set 210=0 --set 195=0 --set 196=0 --set 244=0 --set 342=0 '
                            '--set 231=0 --set 232=0 --set 233=0 --set 234=0 --set 235=0 --set 236=100 --set 237=0 '
                            '--set 238=0 --set 239=0 --set 240=0 --set 227=100 --set 291=0 --set 417=0').split()

U_CH = dict(type=170, rate=171, depth=172, bal=173)       # upper chorus (tone common +42..45)
L_CH = dict(type=362, rate=363, depth=364, bal=365)
REV_TYPE, REV_BAL = 414, 415                              # patch common +30/+31


def s(**kv):
    """--set arguments from name=value (names: u_type, u_bal, l_depth, rev_type, rev_bal ...)"""
    out = []
    for k, v in kv.items():
        side, name = k.split('_', 1)
        off = {'u': U_CH, 'l': L_CH}.get(side, {}).get(name) or {'rev_type': REV_TYPE, 'rev_bal': REV_BAL}[k]
        out += ['--set', f'{off}={v}']
    return out


def clicks(interval, dur, note=0x48, start=0.5):
    ev, t = [], start
    while t < start + dur:
        ev.append(f'{t:.3f} 90 {note:02X} 64')
        ev.append(f'{t + 0.03:.3f} 80 {note:02X} 00')
        t += interval
    return ev


def hold(dur, note=0x48):
    return [f'0.5 90 {note:02X} 64', f'{0.5 + dur:.3f} 80 {note:02X} 00']


def jobs():
    J = []
    def add(group, name, patch, notes, tail=0.5, dry=True, note='', pnum=0):
        J.append(dict(group=group, name=name, patch=(['--dry'] if dry else []) + patch, notes=notes, tail=tail, note=note,
                      pnum=pnum))
    add('check', 'capture_check', CLICK, clicks(0.1, 20), note='100 ms clicks: every lost audio block shows (check_capture)')
    # --- references
    add('ref', 'dry_click', CLICK, clicks(0.07, 10), note='dry click reference for clickir.py (upper)')
    add('ref', 'dry_click_lower', CLICK + LOWER, clicks(0.07, 10), note='dry click reference (lower tone)')
    add('ref', 'dry_click_slow', CLICK, clicks(4.0, 24), tail=4, note='dry reference for the reverb jobs (same spacing)')
    # --- reverb: one ROM type per class, chorus off, reverb balance 50 (the dry click is the time reference)
    for t, what in ((1, 'hall'), (3, 'large hall'), (6, 'short combs'), (8, 'room'), (11, 'delay'), (12, 'delay 180 ms'),
                    (15, 'gate?'), (16, 'gate?')):
        add('reverb', f'rev{t:02d}', CLICK + s(rev_type=t - 1, rev_bal=50), clicks(4.0, 24), tail=4,
            note=f'reverb type {t} ({what}); clickir.py --win 3900 against dry_click_slow')
    for b in (0, 25, 75, 100):
        add('reverb', f'rev01_bal{b}', CLICK + s(rev_type=0, rev_bal=b), clicks(4.0, 16), tail=4,
            note=f'reverb type 1 at balance {b}: dry/wet law')
    add('reverb', 'rev01_lower', CLICK + LOWER + s(rev_type=0, rev_bal=50), clicks(4.0, 16), tail=4,
        note='reverb type 1, lower tone: input routing and stereo')
    # --- chorus
    for n, note in (('interp_hi', 0x78), ('interp_lo', 0x48)):
        add('chorus', n, HOLD + s(u_bal=100, u_depth=25), hold(40, note),
            note='single moving tap (depth 25), wet only: the level of the moving tap vs. its fractional delay '
                 'shows the interpolation (lo = reference)')
    for k in range(3):
        add('chorus', f'lfo_phase{k + 1}', CLICK + s(u_bal=50), clicks(0.07, 6, start=0.3),
            note='LFO phase right after the patch load (repeat 3x): does a patch load reset the LFOs?')
    for d in (0, 25, 50, 75, 100):
        add('chorus', f'trem_d{d}', CLICK + s(u_type=5, u_bal=50, u_depth=d), clicks(0.07, 10),
            note='tremolo depth law (+4/+5 vs. modulation depth)')
    for t in (1, 2, 3, 6):
        add('chorus', f'lower_s{t}', CLICK + LOWER + s(l_type=t, l_bal=50, l_depth=0), clicks(0.07, 10),
            note=f'lower tone, chorus type index {t}, static (blocks 80/A0, D8/DE)')
    add('chorus', 'lower_mod', CLICK + LOWER + s(l_type=0, l_bal=50), clicks(0.07, 10), note='lower tone, Chorus 1 modulated')
    # --- verification: with a clean capture, long held tones show no steps (chorus LFO flanks, LA32 phase)
    add('verify', 'lfo_hold', HOLD + s(u_bal=50, u_depth=25), hold(60), note='held tone, single chorus LFO: straight flanks, base rate')
    add('verify', 'la32_hold', HOLD, hold(60), note='dry held tone: no phase steps')
    # --- group session2: reverb input with the chorus on, end-to-end check on factory patches
    for cb in (50, 100):
        add('session2', f'rev01_chorus{cb}', CLICK + s(u_type=0, u_bal=cb, u_depth=0, rev_type=0, rev_bal=50), clicks(4.0, 16),
            tail=4, note=f'reverb type 1 with Chorus 1 static at balance {cb}: does the reverb get the dry, the chorus or the sum? '
                         '(against rev01 and dry_click_slow; the emulator assumes dry + (cl + cr)/2)')
    add('session2', 'chorus_rev_static', CLICK + s(u_type=7, u_bal=50, u_depth=0, rev_type=14, rev_bal=50), clicks(4.0, 16),
        tail=4, note='Dimension (one 114-sample tap) into the gate type 15: the tap must appear in the gate pattern if the chorus feeds the reverb')
    for om in (1, 2, 3):
        add('session2', f'rev01_out{om}', CLICK + s(rev_type=0, rev_bal=50) + ['--set', f'413={om}'], clicks(4.0, 8), tail=4,
            note=f'output mode {om} (patch common +29), upper click, reverb type 1: firmware sets 34/75 = 0.954/0.954 (1), '
                 '0.477/0 (2), 0/0.477 (3) and dry 1F=0 5F=1.988 20=2.014 60=0: are 34/75 L/R or upper/lower, where does each dry go')
    add('session2', 'rev01_out1_lower', CLICK + LOWER + s(rev_type=0, rev_bal=50) + ['--set', '413=1'], clicks(4.0, 8), tail=4,
        note='output mode 1, lower click: the lower dry side (20 vs 60)')
    # --- group session3: the chorus return path (seen on the DAC bus): the chorus output enters the dry sums, so it feeds the reverb
    # (visible with a type whose L and R taps differ: Chorus 2) and is scaled by the reverb balance's dry gain (gone at 100)
    add('session3', 'ch2_c100_r50', CLICK + s(u_type=1, u_bal=100, u_depth=0, rev_type=0, rev_bal=50), clicks(4.0, 16), tail=4,
        note='Chorus 2 wet only, reverb type 1 at 50: does the reverb tail contain the chorus? (old emulator: no, new: yes)')
    add('session3', 'ch2_c100_r100', CLICK + s(u_type=1, u_bal=100, u_depth=0, rev_type=0, rev_bal=100), clicks(4.0, 8), tail=4,
        note='Chorus 2 wet only, reverb balance 100: the new routing predicts no chorus in the output')
    add('session3', 'ch2_c100_r0', CLICK + s(u_type=1, u_bal=100, u_depth=0, rev_type=0, rev_bal=0), clicks(4.0, 8), tail=4,
        note='Chorus 2 wet only, reverb balance 0: reference level of the chorus')
    chord = ['0.5 90 3C 64', '0.5 90 40 64', '0.5 90 43 64', '0.5 90 48 64',
             '3.5 80 3C 00', '3.5 80 40 00', '3.5 80 43 00', '3.5 80 48 00']
    for pn in (0, 12, 25, 50):
        add('session2', f'e2e_p{pn:02d}', [], chord, tail=3.0, dry=False, pnum=pn,
            note=f'factory patch {pn} with its own chorus/reverb: end-to-end hardware vs emulator (hwsession --emu, hwcap.py compare)')
    return J


def est(j):
    t = max(float(e.split()[0]) for e in j['notes']) + j['tail']
    return t + 6          # patch send, verify, start-up


def run(a, j):
    gdir = os.path.join(a.out, 'emu' if a.emu else 'hw', j['group'])
    os.makedirs(gdir, exist_ok=True)
    base = os.path.join(gdir, j['name'])
    if os.path.exists(base + '.wav'):
        print(f'skip {j["name"]} (exists)')
        return
    syx, txt = base + '.syx', base + '.txt'
    subprocess.run([sys.executable, os.path.join(TOOLS, 'd50syx.py'), 'temp', BANK, str(j.get('pnum', 0)), *j['patch'], '-o', syx],
                   check=True, stdout=subprocess.DEVNULL)
    open(txt, 'w').write('\n'.join(j['notes']) + '\n')
    cmd = [sys.executable, os.path.join(TOOLS, 'hwcap.py'), 'emu' if a.emu else 'hw', '--patch', syx, txt,
           '--tail', str(j['tail']), '-o', base + '.wav']
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout + r.stderr)
        sys.exit(f'{j["name"]} failed')
    json.dump(dict(j, cmd=cmd, seconds=round(time.time() - t0, 1), time=time.strftime('%Y-%m-%d %H:%M:%S')),
              open(base + '.json', 'w'), indent=1)
    print(f'done {j["group"]}/{j["name"]} ({time.time() - t0:.0f} s)')


def check_capture(wav, interval=0.1, n_clicks=200):
    """Lost audio blocks in a click recording: True if every click is there at the scheduled spacing.
    A block of D seconds (D < interval) shortens one interval by D, or removes a click and leaves 2*interval - D;
    MIDI timing in the VM jitters by a few ms, so only deviations > 15 ms count."""
    sys.path.insert(0, TOOLS)
    import numpy as np
    from hwcap import read_wav
    x, fs = read_wav(wav)
    v = np.abs(x).max(axis=1)
    idx = np.where(v > 0.3 * v.max())[0]
    on = [idx[0]]
    for i in idx[1:]:
        if i - on[-1] > fs * interval / 4:
            on.append(i)
    iv = np.diff(on) / fs
    k = np.ceil(iv / interval - 0.15)                     # lost blocks only remove time
    lost = [(round(on[i] / fs, 2), round((k[i] * interval - iv[i]) * 1000, 1)) for i in np.where(np.abs(iv - k * interval) > 0.015)[0]]
    miss = n_clicks - len(on)
    print(f'capture check: {len(on)} of {n_clicks} clicks, {len(lost)} lost blocks' +
          (': ' + ', '.join(f'{t} s ({d} ms)' for t, d in lost[:12]) if lost else ''))
    return not lost and miss == 0


def reverb_ram(a):
    sys.path.insert(0, TOOLS)
    import hwcap
    m = hwcap.Midi(a.midi)
    m.drain_input()
    m.send(hwcap.rq1(0, 0x00F000, 6016))
    msgs = m.read_sysex(1.5)
    mem = hwcap.temp_bytes(msgs)
    n = sum(1 for k in range(0x00F000, 0x010780) if k in mem)
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, 'reverb_ram.syx')
    open(path, 'wb').write(b''.join(msgs))
    print(f'reverb RAM: {n} of 6016 bytes received -> {path}')
    if n:
        print(f'decode: reverbprog.py --eprom {need.path("eprom")} --dump {path}')
    else:
        print('no answer: the unit may only answer RQ1 for the temp area; try a bulk dump from the panel (WSD) instead')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out')
    ap.add_argument('--group', nargs='*')
    ap.add_argument('--job', nargs='*')
    ap.add_argument('--emu', action='store_true')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--reverb-ram', action='store_true')
    ap.add_argument('--check', action='store_true', help='capture check only')
    ap.add_argument('--force', action='store_true', help='record even if the capture check fails')
    ap.add_argument('--midi', default='/dev/snd/midiC1D0')
    a = ap.parse_args()
    J = jobs()
    if a.group:
        J = [j for j in J if j['group'] in a.group]
    if a.job:
        J = [j for j in J if j['name'] in a.job]
    if a.list:
        tot = {}
        for j in J:
            tot[j['group']] = tot.get(j['group'], 0) + est(j)
            print(f'{j["group"]:7s} {j["name"]:18s} {est(j):5.0f} s  {j["note"]}')
        print('estimated: ' + ', '.join(f'{g} {v / 60:.1f} min' for g, v in tot.items()) + f', total {sum(tot.values()) / 60:.0f} min')
        return
    if not a.out:
        sys.exit('--out DIR required')
    if a.reverb_ram:
        reverb_ram(a)
        return
    if not a.emu:
        chk = [j for j in jobs() if j['group'] == 'check']
        for j in chk:
            run(a, j)
        wav = os.path.join(a.out, 'hw', 'check', 'capture_check.wav')
        ok = check_capture(wav)
        os.rename(wav, wav[:-4] + time.strftime('-%H%M%S.wav'))     # re-check on every run
        if a.check:
            return
        if not ok and not a.force:
            sys.exit('capture check failed: audio blocks are lost, the recordings would contain false jumps (--force)')
    for j in J:
        if j['group'] != 'check':
            run(a, j)


if __name__ == '__main__':
    main()
