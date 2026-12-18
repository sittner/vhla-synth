#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes the MIDI scripts of the coverage runs (fw/cov/*.txt, the emulator's --midi-in format) next to this file.

The scripts are stored; run this only to change them. Times are emulated seconds; the play screen is up after 7 s.
The patches p<N>.syx are made by fwcov.py run from the factory patch bank (need.py --path sysex; d50syx.py temp), which is not in git.
The tone RAM images take the firmware's defaults of the system settings and of the edit programs' records from your
own EPROM image v1.02 (fw/ann/README.md; its SHA-256 is in fw/ann/profile.json), by default the one the coverage
runs use (fwcov.py's EPROM); without it the tool ends with a SKIP line (model/tools/need.py):

    python3 fw/cov/mkscripts.py [EPROM]
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
from need import need                                       # noqa: E402


def hx(b):
    return ' '.join('%02X' % x for x in b)


def eprom_bytes(path, at, n):
    """n bytes at the CPU address `at` (L view 2000-7FFF = the EPROM's own offset) of the v1.02 EPROM image."""
    data = open(path, 'rb').read()
    want = json.load(open(os.path.join(ROOT, 'fw', 'ann', 'profile.json')))['images']['eprom']['sha256']
    if hashlib.sha256(data).hexdigest() != want:
        sys.exit('mkscripts: %s is not the EPROM v1.02 (SHA-256 of fw/ann/profile.json)' % path)
    return list(data[at:at + n])


EPROM = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
need([EPROM])
DEFSET = eprom_bytes(EPROM, 0x23BA, 19)                    # settings_default_tab: the 19 system settings
RECS = hx(eprom_bytes(EPROM, 0x23F5, 32))                  # edit_program_defaults: the eight records of T1:BF40


def rol(cmd, body=b'', dev=0):
    """Roland exclusive message, model 14H (D-50); with address / size / data the checksum is added."""
    return bytes([0xf0, 0x41, dev, 0x14, cmd]) + bytes(body) + (bytes([-sum(body) & 0x7f]) if body else b'') + b'\xf7'


def a3(a):
    return bytes([a >> 14 & 0x7f, a >> 7 & 0x7f, a & 0x7f])


def write(name, head, lines):
    with open(os.path.join(HERE, name + '.txt'), 'w') as f:
        f.write('# ' + head + '\n# written by fw/cov/mkscripts.py\n')
        for t, what in lines:
            f.write('%.3f %s\n' % (t, what if isinstance(what, str) else hx(what)))


def notes(t, keys, vel=100, ln=0.4, step=0.15, ch=0):
    out = []
    for i, k in enumerate(keys):
        out.append((t + i * step, bytes([0x90 | ch, k, vel])))
        out.append((t + i * step + ln, bytes([0x80 | ch, k, 0])))
    return out


# ---- play: five patches of the factory bank in the temporary area, notes and every channel message ----------------
L = []
t = 8.0
for n, p in enumerate((0, 9, 20, 37, 63)):
    L.append((t, '@build/fw-cov/p%d.syx 50' % p))
    t += 1.5
    L += notes(t, (36, 48, 60, 72, 84, 96), vel=(30, 64, 100, 127, 90)[n])
    L += notes(t + 1.2, range(40, 62), vel=110, ln=1.5, step=0.03)          # 22 keys held: more than 16 voices
    t += 4.0
    L.append((t, bytes([0xb0, 0x40, 0x7f])))                                 # hold on
    L += notes(t + 0.1, (50, 54, 57), ln=0.2)
    L.append((t + 1.0, bytes([0xb0, 0x40, 0x00])))
    L.append((t + 1.1, bytes([0x90, 60, 100])))
    for i in range(16):                                                      # bender up and down, key held
        v = (0x2000 + int(0x1fff * (1 if i < 8 else -1) * (i % 8) / 7))
        L.append((t + 1.2 + i * 0.03, bytes([0xe0, v & 0x7f, v >> 7])))
    L.append((t + 1.8, bytes([0xe0, 0, 0x40])))
    for i in range(8):                                                       # modulation, aftertouch, volume
        L.append((t + 1.9 + i * 0.03, bytes([0xb0, 0x01, i * 18])))
        L.append((t + 1.9 + i * 0.03 + 0.01, bytes([0xd0, i * 18])))
        L.append((t + 1.9 + i * 0.03 + 0.02, bytes([0xb0, 0x07, 127 - i * 10])))
    L.append((t + 2.3, bytes([0xb0, 0x01, 0, 0xd0, 0, 0xb0, 0x07, 127])))
    L.append((t + 2.4, bytes([0x80, 60, 0])))
    t += 3.0
# running status, note on with velocity 0, portamento, mono / poly / omni, all notes off, other channels, real time
L.append((t, bytes([0x90, 60, 100, 64, 100, 67, 100])))
L.append((t + 0.5, bytes([60, 0, 64, 0, 67, 0])))
L.append((t + 0.7, bytes([0xb0, 0x41, 0x7f, 0x05, 0x40])))
L += notes(t + 0.8, (48, 60, 55, 67), ln=0.3, step=0.2)
L.append((t + 1.8, bytes([0xb0, 0x41, 0x00])))
for i, cc in enumerate((0x7e, 0x7f, 0x7c, 0x7d, 0x7b, 0x79, 0x06, 0x26, 0x64, 0x65, 0x0a, 0x0b, 0x02, 0x42, 0x43)):
    L.append((t + 2.0 + i * 0.1, bytes([0x90, 62, 100])))
    L.append((t + 2.03 + i * 0.1, bytes([0xb0, cc, 1 if cc == 0x7e else 0])))
    L.append((t + 2.06 + i * 0.1, bytes([0x80, 62, 0])))
t += 3.6
L.append((t, bytes([0x91, 60, 100, 0x95, 64, 100, 0x9f, 67, 100])))
L.append((t + 0.3, bytes([0x81, 60, 0, 0x85, 64, 0, 0x8f, 67, 0])))
L.append((t + 0.4, bytes([0xa0, 60, 50, 0xf8, 0xfa, 0xfc, 0xf2, 0, 0, 0xf3, 0, 0xf6, 0xf1, 0])))
for i in range(8):
    L.append((t + 0.5 + i * 0.25, bytes([0xfe])))                            # active sensing, then silence: time-out
L.append((t + 3.5, bytes([0x90, 60, 100])))
L.append((t + 3.8, bytes([0x80, 60, 0])))
L.append((t + 4.0, bytes([0xff])))
write('play', 'play: factory patches 1-1, 2-2, 3-5, 5-6, 8-8 in the temporary area; notes, hold, bender, modulation, '
      'aftertouch, volume, portamento, mode messages, other channels, real time (run to %d s)' % (t + 6), L)
print('play: %d s' % (t + 6))

# ---- pchange: program changes through the internal memory, notes on each -----------------------------------------
L = []
t = 8.0
for i, pc in enumerate((1, 8, 17, 33, 63, 64, 100, 127, 0)):
    L.append((t, bytes([0xc0, pc])))
    L += notes(t + 0.6, (48, 60, 72), ln=0.3)
    t += 1.6
L.append((t, bytes([0xc0, 5, 0xc0, 6, 0xc0, 7])))                            # changes in a row, and during a note
L.append((t + 0.8, bytes([0x90, 60, 100])))
L.append((t + 1.0, bytes([0xc0, 9])))
L.append((t + 1.6, bytes([0x80, 60, 0])))
write('pchange', 'patch change: program changes over the internal memory with notes (run to %d s)' % (t + 4), L)
print('pchange: %d s' % (t + 4))

# ---- params: parameter edit and data requests over exclusive messages ------------------------------------------
L = []
t = 8.0
L.append((t, '@build/fw-cov/p0.syx 50'))
t += 1.5
L.append((t, bytes([0x90, 60, 100])))
t += 0.2
# one byte to every 8th parameter of the temporary area (00 00 00 - 00 03 3F), values 0, mid, max; key held
for i, off in enumerate(range(0, 448, 8)):
    for j, val in enumerate((0, 40, 127)):
        L.append((t, rol(0x12, a3(off) + bytes([val]))))
        t += 0.04
L.append((t, bytes([0x80, 60, 0])))
t += 0.5
L.append((t, '@build/fw-cov/p0.syx 50'))
t += 1.5
# requests: the whole temporary area, parts of it, the address above it, the memory area (02 00 00), odd sizes
for addr, size in ((0, 448), (0, 64), (384, 64), (100, 1), (448, 64), (0x8000, 448), (0x8000 + 64 * 448, 256), (0x8000 + 64 * 448 + 376, 100),
                   (0x7fff, 2), (0x10000, 16), (0x1ffff0, 32)):
    L.append((t, rol(0x11, a3(addr) + a3(size))))
    t += 1.2
# data to the memory area in play mode (dropped, firmware.md), with a wrong checksum, to another device, another model
L.append((t, rol(0x12, a3(0x8000) + bytes(range(64)))))
L.append((t + 0.3, rol(0x12, a3(0) + bytes([1, 2, 3]))[:-2] + b'\x00\xf7'))
L.append((t + 0.5, rol(0x12, a3(0) + bytes([1]), dev=5)))
L.append((t + 0.7, bytes([0xf0, 0x41, 0x00, 0x16, 0x12, 0, 0, 0, 1, 0x7f, 0xf7])))
L.append((t + 0.9, bytes([0xf0, 0x7e, 0x7f, 0x06, 0x01, 0xf7])))
L.append((t + 1.1, bytes([0xf0, 0x41, 0x00, 0x14, 0x12, 0, 0, 0x90, 60, 100, 0x80, 60, 0])))   # exclusive cut off by a status
t += 2.0
# handshake messages outside a transfer: WSD, RQD, DAT, ACK, EOD, ERR, RJC
for cmd, body in ((0x40, a3(0x8000) + a3(448)), (0x41, a3(0x8000) + a3(448)), (0x42, a3(0x8000) + bytes(range(100))),
                  (0x43, b''), (0x45, b''), (0x4e, b''), (0x4f, b''), (0x41, a3(0) + a3(448)), (0x43, b''), (0x43, b''), (0x4f, b'')):
    L.append((t, rol(cmd, body)))
    t += 1.0
write('params', 'parameter edit over exclusive messages: DT1 to the temporary area, RQ1 for temporary and memory area, '
      'faulty messages, the handshake messages (run to %d s)' % (t + 3), L)
print('params: %d s' % (t + 3))

# ---- envelopes: the paths of the sound engine that the notes of the factory patches do not take ----------------------
# (what make fw-routines listed as "in no run" in the mask ROM's code)
def dt1(off, vals):
    return rol(0x12, a3(off) + bytes(vals))


U1, U2, UC, L1, PT = 0, 0x40, 0x80, 0xc0, 0x180           # blocks of the temporary area: upper partial 1, 2, common ...
L = []
t = 8.0
L.append((t, '@build/fw-cov/p0.syx 50'))
t += 1.5
# the envelopes: a negative TVA velocity range, end levels 100, bender mode NOM with the lever down,
# LFO mode (-), a one-shot PCM wave with end level 100; then every key follow value on a low and a high key, soft and hard
L.append((t, dt1(U1 + 36, [20])))                          # TVA velocity range -30
L.append((t + 0.05, dt1(U1 + 31, [1])))                    # TVF ENV end level 100
L.append((t + 0.10, dt1(U1 + 48, [1])))                    # TVA ENV end level 100
L.append((t + 0.15, dt1(U1 + 3, [2, 1, 2])))               # LFO mode (-), P-ENV mode (+), bender mode NOM
L.append((t + 0.20, dt1(L1 + 48, [1])))                    # lower partial 1 (a one-shot wave): TVA ENV end level 100
L.append((t + 0.25, dt1(U1 + 18, [100, 100])))             # TVF ENV depth 100, velocity range 100
t += 0.5
L.append((t, bytes([0xe0, 0, 0x10])))                      # bender down
L += notes(t + 0.1, (36, 60, 84), vel=100, ln=0.3)
L.append((t + 0.9, bytes([0xe0, 0, 0x40])))
t += 1.2
for kf in (1, 2, 3, 4):
    L.append((t, dt1(U1 + 20, [kf, kf])))                  # TVF ENV depth key follow, time key follow
    L.append((t + 0.05, dt1(U1 + 49, [kf, kf])))           # TVA ENV velocity follow, time key follow
    L.append((t + 0.10, dt1(UC + 12, [kf])))               # P-ENV time key follow
    L += notes(t + 0.2, (36, 96, 108), vel=6, ln=0.15, step=0.2)
    L += notes(t + 0.8, (36, 96, 108), vel=125, ln=0.15, step=0.2)
    t += 1.5
# what moves while a note sounds: P-ENV velocity range 1 and limits of its time, LFO waveforms SAW / SQU /
# RND, sync KEY on a held note, modulation and aftertouch at full with sensitivities 100, a negative TVA aftertouch range
L.append((t, dt1(UC + 11, [1, 4, 50, 1, 20, 20, 70, 30, 60, 50, 40])))    # P-ENV: range 1, key follow 4, times, levels
L.append((t + 0.05, dt1(UC + 25, [1, 72, 0, 2, 2, 50, 0, 0, 3, 80, 0, 0])))   # LFO-1 SAW sync KEY, LFO-2 SQU, LFO-3 RND
L.append((t + 0.10, dt1(UC + 22, [100, 100, 100])))        # pitch modulation: LFO depth, lever, aftertouch
L.append((t + 0.15, dt1(U1 + 53, [3])))                    # TVA modulation aftertouch range -4
t += 0.5
L.append((t, bytes([0x90, 36, 100])))                      # C2 held ...
L.append((t + 0.3, bytes([0x90, 64, 100])))                # ... and a second key: sync KEY
L.append((t + 0.5, bytes([0xb0, 0x01, 0x7f])))
L.append((t + 0.55, bytes([0xd0, 0x7f])))
L.append((t + 1.0, bytes([0x80, 36, 0, 0x80, 64, 0])))
L.append((t + 1.5, bytes([0x90, 96, 100])))                # C7, long enough for segment 2 (time 2 = 1, less the key)
L.append((t + 3.4, bytes([0x80, 96, 0])))
L.append((t + 3.9, bytes([0xb0, 0x01, 0, 0xd0, 0])))
t += 4.5
# key mode Whole: the SMOOTH words of all four groups from the upper tone; portamento on voices 0-7 and 8-15
L.append((t, dt1(PT + 18, [0])))
t += 0.5
L += notes(t, range(48, 58), vel=90, ln=0.8, step=0.05)   # ten voices: both halves
L.append((t + 1.5, bytes([0xb0, 0x41, 0x7f, 0x05, 0x3c])))
L += notes(t + 1.6, (48, 72, 55, 79), ln=0.3, step=0.35)
L.append((t + 3.2, bytes([0xb0, 0x41, 0x00])))
t += 3.5
write('envelopes', 'envelopes and modulation: patch 1-1 with the parameters that the factory notes leave untried '
      '(negative ranges, end levels, key follows 1-4, bender NOM, LFO (-); P-ENV range 1, LFO SAW / SQU / RND, sync KEY, '
      'full controllers, key mode Whole, portamento) (run to %d s)' % (t + 2), L)
print('envelopes: %d s' % (t + 2))

# ---- panel keys (fw/cov/*.keys, the emulator's --keys format: <seconds> <scan line> <return line> [hold s]) ------
# Matrix positions found in the emulator by pressing each one and reading the LCD [E] (not checked on the unit):
# (0,n) patch bank n+1, (1,n) patch number n+1, (2,4) cursor right, (2,5) cursor left, (3,0) Tune / Function, (3,1) MIDI, (3,2) Data
# Transfer, (3,3) Copy, (3,5) Compare, (4,0) Exit, (4,1) Edit, (4,2) Write, (4,3) Enter; the others are pressed blind.
EXIT, EDIT, WRITE, ENTER = (4, 0), (4, 1), (4, 2), (4, 3)
TUNE, MIDI, XFER, COPY, COMPARE, RIGHT, LEFT = (3, 0), (3, 1), (3, 2), (3, 3), (3, 5), (2, 4), (2, 5)
ALL = [(i // 8, i % 8) for i in range(64)]


class Keys:
    def __init__(self, t=8.0):
        self.t, self.lines = t, []

    def press(self, *keys, step=0.6, hold=0.2):
        for k in keys:
            self.lines.append('%.2f %d %d %.2f' % (self.t, k[0], k[1], hold))
            self.t += step
        return self

    def wait(self, s):
        self.t += s
        return self

    def write(self, name, head):
        with open(os.path.join(HERE, name + '.keys'), 'w') as f:
            f.write('# ' + head + '\n# written by fw/cov/mkscripts.py; run to %d s\n' % (self.t + 3) + '\n'.join(self.lines) + '\n')
        print('%s: %d s' % (name, self.t + 3))


k = Keys()
k.press(*ALL)                                               # every key on the play screen (opens and leaves the menus)
k.press(EXIT, EXIT, EDIT, ENTER).press(*ALL).press(EXIT, EXIT, EXIT)                    # patch edit menu
for part in ((0, 0), (0, 2), (0, 4), (0, 5)):                                           # tone edit: partial and common menus
    k.press(EXIT, EXIT, EDIT, part)
    for i in range(5):
        k.press(ENTER, *[(2, n) for n in range(8)], RIGHT, RIGHT, (2, 0), (2, 1), (2, 2), (2, 3), (2, 6), (2, 7), EXIT, RIGHT)
    k.press(EXIT, EXIT, EXIT)
for menu in (TUNE, MIDI, COPY, COMPARE):
    k.press(EXIT, EXIT, menu)
    for i in range(6):
        k.press(*[(2, n) for n in range(8)], RIGHT)
    k.press(ENTER, ENTER, EXIT)
k.press(EXIT, EXIT, WRITE, ENTER, WRITE, ENTER, EXIT, (0, 3), (1, 4), WRITE, ENTER, WRITE, EXIT)   # patch write, protect prompt
k.write('panel', 'panel: every key on the play screen, the edit menus, Tune, MIDI, Copy, Compare, patch write')

k = Keys().press(XFER, ENTER, ENTER)
t0 = k.t
k.wait(40).press(EXIT, EXIT)
k.write('bulkdump', 'bulk dump from the panel: Data Transfer, Enter, Enter; the dump goes to MIDI OUT')
# the dump is a handshake transfer: the unit sends WSD and waits for ACK before the first and after every DAT
write('bulkdump', 'ACK (F0 41 00 14 43 F7) every 0.2 s while the unit dumps: it sends WSD, then one DAT per ACK, then EOD',
      [(t0 + 0.3 + i * 0.2, rol(0x43)) for i in range(190)])

# Bulk load (the D-550 Owner's Manual p. 108 / 109, MIDI implementation 7.2 / 8):
#   handshake: Data Transfer, cursor to B.Load, Enter; "Int Memory Protected / Turn Protect off once ?": Write;
#              "[ Bulk Load ] Are you sure ?": Enter -> "Waiting .", the unit sends RQD (02 00 00, size 02 0F 00) and
#              waits for DAT; it answers every DAT and the EOD with ACK, then shows "Complete .".
#   one way:   the same with Data Transfer held while Enter selects B.Load ("[ Bulk Load.O ]"); the unit waits for DT1
#              until 34 688 bytes have arrived.
# The messages come from the factory patch bank at run time (DT1; fwcov.py run writes build/fw-cov/bank-dat.syx,
# the same messages as DAT with an EOD). The sender does not wait for the ACK: 100 ms between messages is enough.
# Only Exit, key 1CH, RJC / ERR or a faulty message end the unit's wait: no other key is pressed while it waits.
for name, oneway in (('bulkload', False), ('bulkload1', True)):
    k = Keys().press(XFER, RIGHT, step=1.1)
    if oneway:
        k.lines.append('%.2f %d %d 1.20' % ((k.t - 0.5,) + XFER))       # Data Transfer held across the Enter
    k.press(ENTER).wait(2.5).press(WRITE, step=1.5).press(ENTER, step=1.5)
    t0 = k.t
    k.wait(36).press(EXIT, EXIT, step=1.0)
    L = [(t0, '@assets/sysex/PN-D50-00.syx 100' if oneway else '@build/fw-cov/bank-dat.syx 100')]
    t = k.t + 1
    for pc in (0, 9, 20, 37, 63, 12, 45):                   # the loaded patches by program change, with notes
        L.append((t, bytes([0xc0, pc])))
        L += notes(t + 0.8, (40, 52, 64, 76, 88), ln=0.5)
        L += notes(t + 1.8, range(48, 60), ln=0.8, step=0.03)
        t += 3.2
    k.t = t
    how = 'one way (Data Transfer held with Enter: "Bulk Load.O"), the factory bank as DT1' if oneway else \
        'handshake: the unit sends RQD, the factory bank comes as DAT ... EOD'
    k.write(name, 'bulk load from the panel, ' + how + '; then the loaded patches played')
    write(name, 'bulk load, ' + how + ', while the unit waits; then program changes and notes', L)

k = Keys()
for n in (2, 3):                                            # Int~Crd and Crd~Int without a card
    k.press(EXIT, EXIT, XFER, *[RIGHT] * n, ENTER, ENTER, ENTER, WRITE, ENTER).wait(3)
k.press(EXIT, EXIT, (2, 0), (2, 1), (2, 2), (2, 3), (0, 0), (1, 0))
k.write('card', 'card: Data Transfer Int~Crd and Crd~Int with no card inserted (the emulator has none: the window reads FF)')

# ---- the routines of L:2E08-3207 that no run entered ---------------------------------------------------
# chase: the chase function. The key CASE (4,5) switches it on only in key mode Whole or Dual (else "Set key mode
# WHOLE or DUAL"), so a factory patch with key mode Dual is loaded first; its notes then go through the queue
# (L:2E14 puts them in, L:2E08 takes them out). In the same run: an after bend range below and above the middle
# with pressure and bender at full, so that the sum of the two bend terms passes both limits (L:30ED / L:30F7) and
# the negative range is taken (L:3000, L:300E).
SHIFT, CHASE = (4, 4), (4, 5)
patch = lambda ofs, *data: rol(0x12, a3(0x180 + ofs) + bytes(data))     # DT1 into the temporary area's patch block
L = [(8.0, '@build/fw-cov/p0.syx 50'), (9.5, patch(26, 12, 0))]         # bender range 12, after bend range -12
L += notes(10.6, (60, 64, 67, 72), ln=0.5, step=0.2)
L += [(12.0, bytes([0x90, 60, 100])), (12.1, bytes([0xd0, 0x7f])), (12.2, bytes([0xe0, 0x00, 0x00])),
      (12.4, patch(27, 24)), (12.5, bytes([0xd0, 0x7e])), (12.6, bytes([0xe0, 0x7f, 0x7f])),
      (12.8, bytes([0xd0, 0x00, 0xe0, 0x00, 0x40])), (12.9, bytes([0x80, 60, 0]))]
L += notes(14.2, (48, 55), ln=0.3, step=0.2)
write('chase', 'chase on (key mode Dual), notes through the chase queue; after bend range -12 and +12 with pressure '
      'and bender at full: both limits of the bend word (run to 18 s)', L)
k = Keys(10.0).press(CHASE).wait(3.4).press(CHASE)
k.write('chase', 'chase: the key CASE at 10 s (on) and at 14 s (off)')

# edit: Copy with a source in the lower tone and a partial as source and destination ("Complete ."), Copy with a
# pair that does not fit ("Data Mismatch"), a partial's Init with its "Are you sure ?" (upper partial 1: the key
# BNK3 in the edit menu; lower partial 2: BNK2; after the second the firmware shows partial 1's menu: findings B4),
# Compare on and off (the
# way back to the page before: L:319C; 2.5 s between the two presses: the first one loads the patch again, and
# with the emulator's empty battery that shows a message during which no key is read), Shift + Edit and Exit, and
# a parameter received over MIDI while its page is open with the blinking field (the refresh L:3168 with L:318D).
UP, DOWN = (2, 6), (2, 7)
k = Keys()
k.press(COPY, UP, RIGHT, UP, UP, UP, RIGHT, UP, RIGHT, UP, UP, ENTER).wait(2)
k.press(COPY, RIGHT, UP, UP, ENTER).wait(2)
k.press(EXIT, EXIT, EDIT, (0, 2), RIGHT, RIGHT, RIGHT, RIGHT, ENTER, ENTER).wait(2)
k.press(EXIT, EXIT, EDIT, (0, 1), RIGHT, RIGHT, RIGHT, RIGHT, ENTER, ENTER).wait(2)      # the lower tone's partial 2
k.press(EXIT, EXIT, COMPARE).wait(2.5).press(COMPARE).wait(2.5)
k.lines.append('%.2f %d %d 1.00' % ((k.t,) + SHIFT))                    # Shift held across Edit
k.wait(0.3).press(EDIT).wait(1).press(EXIT).wait(1)
k.press(EXIT, EXIT, EDIT, (0, 2), ENTER)
tm = k.t + 0.5
k.wait(2.5).press(EXIT, EXIT)
k.write('edit', 'edit functions: Copy (lower tone, partial to partial; a pair that does not fit), partial Init, '
        'Compare on / off, Shift + Edit, a parameter page open while a parameter arrives')
write('edit', 'two parameter messages for the temporary area (upper partial 1, WG pitch coarse) while that page is open',
      [(tm, rol(0x12, a3(0) + bytes([30]))), (tm + 0.6, rol(0x12, a3(0) + bytes([31])))])

# ---- the parser and the channel messages (L:4BE8-51F8) ---------------------------------------------------
def rol(cmd, body=b'', dev=0, bad=0):
    """as above, with a device ID and, for bad != 0, a checksum that is wrong by that much"""
    return bytes([0xf0, 0x41, dev, 0x14, cmd]) + bytes(body) + (bytes([(-sum(body) + bad) & 0x7f]) if body else b'') + b'\xf7'


patch = lambda ofs, *data, dev=0: rol(0x12, a3(0x180 + ofs) + bytes(data), dev)
B = lambda *x: bytes(x)


def add(*msgs, step=0.05):
    global t
    for m in msgs:
        L.append((t, m))
        t += step


# ---- channels: default settings (basic channel 1, omni off, Control B.CH) ----
L = [(8.0, '@build/fw-cov/p0.syx 50')]
t = 9.5
# messages on another channel: dropped, each with its status
add(B(0x91, 60, 100), B(0x81, 60, 0), B(0xc1, 5), B(0xd1, 0x40), B(0xe1, 0, 0x50), B(0xb1, 1, 0x40), B(0xa0, 60, 50, 61, 50))
# NRPN selects: data entry ignored; RPC 0 bender range 7, then 24 -> 12; RPC 1: MSB alone, then LSB; ends; RPC 2 ignored
add(B(0xb0, 0x63, 0, 0x62, 0, 0x06, 5, 0x26, 5), B(0xb0, 0x65, 0, 0x64, 0, 0x06, 7), B(0xb0, 0x06, 24, 0x26, 3),
    B(0xb0, 0x64, 1, 0x06, 0x40), B(0xb0, 0x26, 0), B(0xb0, 0x06, 0, 0x06, 0x1f, 0x06, 0x20, 0x06, 0x60, 0x06, 0x7f, 0x26, 0x7f),
    B(0xb0, 0x06, 0x40, 0x26, 0), B(0xb0, 0x64, 2, 0x06, 0x10, 0x26, 0x10), B(0xb0, 0x64, 0, 0x06, 2))
# all notes off with a note sounding; with a value
add(B(0x90, 60, 100), B(0xb0, 0x7b, 0), B(0x90, 62, 100), B(0xb0, 0x7b, 1), B(0x80, 62, 0), B(0xb0, 0x7a, 0, 0x7a, 0x7f), step=0.2)
# poly twice; mono 0 (8 channels): notes and benders per channel, outside the range, control change on the basic channel
add(B(0xb0, 0x7f, 0), B(0xb0, 0x7f, 0), B(0xb0, 0x7f, 1), B(0xb0, 0x7e, 0), step=0.2)
add(B(0x90, 60, 100), B(0x93, 64, 100), B(0x97, 67, 100), B(0x98, 72, 100), B(0xe3, 0, 0x60), B(0xe0, 0, 0x20), B(0xe9, 0, 0x7f),
    B(0xb0, 1, 0x30), B(0xd0, 0x20), B(0xc0, 9), B(0xb3, 1, 0x7f), B(0xb0, 0x7b, 0), step=0.1)
t += 1.5
add(B(0x80, 60, 0), B(0x83, 64, 0), B(0x87, 67, 0), B(0xe3, 0, 0x40), B(0xe0, 0, 0x40))
add(B(0xb0, 0x7e, 9), B(0xb0, 0x7e, 0x11), B(0xb0, 0x7e, 4), B(0xb0, 0x7e, 0x10), step=0.2)
# omni on in mono, mono again with omni on, all notes off with omni on, omni on twice, omni off in mono, omni off twice, poly
add(B(0xb0, 0x7d, 0), B(0xb0, 0x7d, 0), B(0xb0, 0x7d, 1), B(0xb0, 0x7e, 2), B(0x95, 60, 100), B(0xb0, 0x7b, 0), B(0x85, 60, 0),
    B(0xb0, 0x7c, 0), B(0xb0, 0x7c, 0), B(0xb0, 0x7c, 5), B(0xb0, 0x7d, 0), B(0xb0, 0x7f, 0), B(0xb0, 0x7c, 0), B(0xb0, 0x7f, 0), step=0.2)
# key mode Separate: the basic channel is the lower tone; bender up, then a mode message (L_5036 / L_5071 with the flag set)
add(patch(18, 3), step=0.5)
add(B(0x90, 60, 100), B(0xe0, 0x7f, 0x7f), B(0xd0, 0x50), B(0xb0, 1, 0x50), B(0xb0, 0x7b, 0), B(0xb0, 0x7f, 0), B(0xb0, 0x7e, 3), B(0xb0, 0x7f, 0), B(0xb0, 0x7d, 0), B(0xb0, 0x7c, 0),
    B(0x80, 60, 0), B(0xe0, 0, 0x40), step=0.3)
# exclusive: a data set with a wrong sum; a request with a size of 10000H; a request with a wrong sum; another model, device, maker
add(rol(0x12, a3(0) + B(0x11), bad=1), rol(0x11, a3(0) + B(4, 0, 0)), rol(0x11, a3(0) + B(0, 0, 4), bad=5), rol(0x11, a3(0) + B(0, 0, 4)),
    B(0xf0, 0x41, 0, 0x16, 0x12, 0, 0, 0, 0, 0, 0xf7), B(0xf0, 0x41, 3, 0x14, 0x12, 0, 0, 0, 0, 0, 0xf7), B(0xf0, 0x43, 0, 0x14, 0xf7),
    rol(0x13, a3(0) + B(1)), rol(0x12, a3(0x8000) + B(1)), B(0xf0, 0x41, 0, 0x14, 0x12, 0, 0, 0x90, 60, 100), B(0x80, 60, 0), B(0xf7), step=0.3)
write('channels', 'the channel messages the run play leaves out: other channels, 62H / 63H, RPC 0 / 1 with data entry, '
      'all notes off, every mode message in every state, mono mode with a bender per voice, key mode Separate, '
      'exclusive messages that are not taken (run to 28 s)', L)

# ---- control: an nvram image with settings: basic channel 10, Control G.CH, Chase = controller 66, Tone Balance = controller 8
# The settings come from fw/cov/control.nvram (fwcov.py makes the tone RAM image): the 19 settings at T1:BF00 as
# settings_default_tab with byte 11 = 9, byte 12 = 1, byte 14 = 1, byte 15 = 5, and the eight default records of
# T1:BF40 (L:23F5), without which settings_load takes the defaults.
L = []; t = 8.0
D9 = 9
add(patch(18, 1, dev=D9), step=0.5)                      # key mode Dual (the chase function needs Whole or Dual)
add(B(0x99, 60, 100), B(0xb9, 8, 0x40), B(0xb9, 8, 0x7f), B(0xb9, 9, 0x7f), B(0xb9, 0x42, 0x7f), B(0xb9, 0x43, 0x7f), step=0.2)
add(B(0x99, 64, 100), B(0x89, 64, 0), B(0xb9, 0x7b, 0), B(0xb9, 0x42, 0x00), B(0x89, 60, 0), step=0.3)
# mono with 8 channels from channel 10: the range ends at channel 16 (7 channels)
add(B(0xb9, 0x7e, 8), B(0x9f, 60, 100), B(0x90, 62, 100), B(0xef, 0, 0x60), step=0.2)
# Control = G.CH: control change, pressure, program change on the global channel 9 are taken, on the basic channel not
add(B(0xb8, 1, 0x40), B(0xb9, 1, 0x7f), B(0xd8, 0x30), B(0xd9, 0x7f), B(0xc8, 3), B(0xc9, 4), B(0xb8, 0x7f, 0), B(0xb9, 0x7f, 0), B(0x8f, 60, 0), step=0.3)
write('control', 'settings from control.nvram (basic channel 10, Control G.CH, Chase = controller 66, Tone Balance = '
      'controller 8): the two assignable controllers, mono from channel 10 (7 channels), the global channel 9 (run to 16 s)', L)

# ---- rxerror: reception errors
L = [(0.230, B(0x90, 60, 100)), (8.0, '@build/fw-cov/p0.syx 50')]
L += [(9.5, B(0x90, 60, 100)), (9.7, '90 40! 64'), (10.5, B(0x90, 67, 100)), (11.0, 'F0 41 00 14 12 00 00 00! 10 70 F7'), (11.5, B(0x80, 67, 0))]
write('rxerror', 'reception errors: three bytes while the init has interrupts off (two overruns), a note with a '
      'framing error (XX!), an exclusive message with one (run to 13 s)', L)

# ---- bulkerr: faulty answers on the Bulk Load page (handshake); each ends the transfer with "MIDI Communication Error"
keys = []; L = []
faults = [
    [B(0x90, 60, 100), rol(0x44), B(0xf0, 0x41, 0, 0x14, 0x42, 2, 0, 0x90, 60, 100)],   # a channel message; an unknown command; a status byte inside a message
    [rol(0x11, a3(0) + B(0, 0, 1))],                                                    # a request
    [rol(0x42, B(1, 0, 0) + B(1, 2, 3))],                                               # a data set below the memory area
    [rol(0x42, B(2, 1, 0) + B(1, 2, 3))],                                               # a data set with another address than asked for
    [rol(0x42, B(2, 0, 0) + B(1, 2, 3), bad=1)],                                        # a data set with a wrong sum
    [rol(0x42, B(5, 0, 0) + B(1, 2, 3)), rol(0x43) + B(0x55)],                          # an address above the memory area; ACK with a byte behind
]
t0 = 8.0
for i, fs in enumerate(faults):
    if i:
        keys.append('%.2f 4 0 0.20' % t0); t0 += 1.0                                   # Exit
    for k, dt in (((3, 2), 1.1), ((2, 4), 1.1), ((4, 3), 3.1), ((4, 2), 1.5), ((4, 3), 1.5)):
        keys.append('%.2f %d %d 0.20' % (t0, k[0], k[1])); t0 += dt
    for j, m in enumerate(fs):
        L.append((t0 + 0.3 * j, m))
    t0 += 2.7
with open(os.path.join(HERE, 'bulkerr.keys'), 'w') as f:
    f.write('# Data Transfer, B.Load, Enter, Write, Enter six times (Exit in between): each wait is ended by a faulty answer\n'
            '# written by fw/cov/mkscripts.py; run to 82 s\n' + '\n'.join(keys) + '\n')
write('bulkerr', 'faulty answers to the unit\'s RQD on the Bulk Load page: a channel message, an unknown command and a '
      'status byte inside a message; RQ1; a DAT below the memory area; a DAT with another address; a DAT with a wrong '
      'sum; an address above the memory area and an ACK nobody asked for', L)

# ---- exclusive bodies, bulk transfer, transmit, the second channel (L:51F9-5816, L:5B9D-5D04, L:5EF2-604B) ----
def nvram(name, head, **bytes_):
    s = list(DEFSET)
    for k, v in bytes_.items():
        s[int(k[1:])] = v
    with open(os.path.join(HERE, name + '.nvram'), 'w') as f:
        f.write('# tone RAM image of the run %s (fwcov.py): OFFSET in the 32 KiB image, hex bytes; the rest is FF\n# %s\n'
                '7F00 %s\n# T1:BF40, the eight default records (L:23F5): settings_load checks them with the settings\n7F40 %s\n'
                % (name, head, hx(s), RECS))


def sepmsgs():
    """the messages of the second receive channel (channel 3) and what part D does not take"""
    add(patch(18, 3), patch(38, 3), step=0.5)                # key mode Separate; Separate Rcv Channel 3
    add(B(0x92, 60, 100), B(0x82, 60, 64), B(0x92, 62, 100, 64, 100), B(0x92, 62, 0, 64, 0), step=0.2)
    add(B(0x92, 67, 100), B(0xd2, 0x50), B(0xd2, 0x7f, 0x00), B(0xe2, 0x00, 0x60), B(0xe2, 0x7f, 0x7f), B(0xe2, 0x00, 0x40), step=0.1)
    add(B(0xb2, 1, 0x40), B(0xb2, 5, 0x30), B(0xb2, 6, 5), B(0xb2, 0x64, 0, 0x65, 0, 6, 7), B(0xb2, 6, 0x20), B(0xb2, 0x62, 1, 6, 3),
        B(0xb2, 0x63, 1), B(0xb2, 0x64, 1, 6, 3), B(0xb2, 7, 0x50), B(0xb2, 0x26, 1), B(0xb2, 0x0a, 1), step=0.1)
    add(B(0xb2, 0x40, 0x7f), B(0x82, 67, 0), B(0xb2, 0x40, 0), B(0xb2, 0x41, 0x7f), B(0x92, 60, 100, 72, 100), B(0xb2, 0x41, 0),
        B(0xb2, 0x7b, 1), B(0xb2, 0x7b, 0), step=0.2)
    add(B(0xc2, 5), B(0x3c, 0x40), B(0xa2, 60, 50), B(0x93, 60, 100), B(0x83, 60, 0), B(0x92, 60), B(0x90, 48, 100), B(0x80, 48, 0), step=0.1)
    add(patch(38, 0), B(0x91, 60, 100), B(0x81, 60, 0), patch(38, 5), B(0x94, 60, 100), B(0x84, 60, 0), patch(37, 6), patch(37, 0), step=0.3)


L = [(8.0, '@build/fw-cov/p0.syx 50')]
t = 9.5
sepmsgs()
add(patch(18, 0), step=0.5)
# exclusive bodies outside a transfer: a value above its limit (not stored, the address goes on); a data set across the
# blocks' borders; 256 data bytes; 257 and 258 (an error after the 256th); behind the temporary area; the address 00-40-00;
# the system area: patch memory write (00 00), a first byte that is not 0, a second that is not 0
add(rol(0x12, a3(0) + B(0x7f, 0x20)), rol(0x12, a3(0x7e) + B(1, 2, 3, 4)), rol(0x12, a3(0x17e) + B(1, 2, 3, 4)), step=0.2)
add(rol(0x12, a3(0x80) + bytes([1] * 256)), rol(0x12, a3(0x80) + bytes([2] * 257)), rol(0x12, a3(0x80) + bytes([3] * 258)), step=0.4)
add(rol(0x12, a3(0x1c0) + B(1, 2)), rol(0x12, a3(0x2000) + B(1, 2)), rol(0x12, a3(0x1001) + B(0)), rol(0x12, a3(0x1000) + B(1, 0)),
    rol(0x12, a3(0x1000) + B(0, 1)), rol(0x12, a3(0x1002) + B(0)), step=0.2)
add(rol(0x12, a3(0x1000) + B(0, 0)), step=2.5)
# requests: the whole temporary area (two data sets); across its end; behind it; the system area; a size of 0
add(rol(0x11, a3(0) + a3(0x1c0)), step=0.6)
add(rol(0x11, a3(0x1b0) + a3(0x40)), rol(0x11, a3(0x1c0) + a3(4)), rol(0x11, a3(0x1000) + a3(2)), rol(0x11, a3(0) + a3(0)), step=0.3)
# a body behind a command that has none in normal mode cannot be: RQ1 with two bytes behind the size
add(B(0xf0, 0x41, 0, 0x14, 0x11, 0, 0, 0, 0, 0, 4, 0x7c, 0x00, 0xf7), step=0.3)
# the reverb work area 00-40-00 (in neither document): taken only while the patch's Output Mode Edit page (C4H) is shown
# (Edit, Enter = Patch Edit Menu, cursor right, Enter): five data bytes (the sum becomes half a cell), a set that
# begins behind the area, one that runs across its end; then the same address on another page
k = Keys(t).press(EDIT, ENTER, step=0.6).press(RIGHT, ENTER, step=0.3)
t = k.t + 0.5
add(rol(0x12, a3(0x2000) + B(1, 2, 3, 4, 5)), rol(0x12, a3(0x2300) + B(1, 2)), rol(0x12, a3(0x22ff) + B(1, 2, 3, 4)), step=0.3)
k.t = t
k.press(EXIT, EXIT)
t = k.t + 0.3
add(rol(0x12, a3(0x2000) + B(1, 2)), step=0.3)
k.write('separate', 'the patch\'s Output Mode Edit page for the data sets to 00-40-00, then back')
write('separate', 'key mode Separate with the second channel 3: every message part D takes and the ones it does '
      'not; then exclusive bodies outside a transfer: limits, the 256 bytes, the end of the temporary area, the system '
      'area (patch memory write), requests, the reverb work area on the page C4H (run to %d s)' % (t + 2), L)
print('separate', t + 2)

nvram('sepoff', 'T1:BF00, the 19 settings: the defaults with After Touch, Bender, Modulation, Volume, Hold, Portamento off (bytes 2-7)',
      b2=0, b3=0, b4=0, b5=0, b6=0, b7=0)
L = []; t = 8.0
sepmsgs()
add(B(0xd0, 0x40), B(0xe0, 0, 0x60), B(0xb0, 1, 0x40, 5, 0x40, 7, 0x40, 0x40, 0x7f, 0x41, 0x7f), step=0.1)
write('sepoff', 'the same messages of the second channel with the six function switches off (sepoff.nvram) (run to %d s)' % (t + 2), L)
print('sepoff', t + 2)

# bulkdump1: Bulk Dump one way (Data Transfer held while Enter selects), the whole memory as DT1; a second dump ended by Exit
k = Keys().press(XFER, step=1.1)
k.lines.append('%.2f %d %d 1.20' % ((k.t - 0.5,) + XFER))
k.press(ENTER, step=1.5).press(ENTER).wait(24).press(EXIT, EXIT, step=1.0)
k.press(XFER, step=1.1)
k.lines.append('%.2f %d %d 1.20' % ((k.t - 0.5,) + XFER))
k.press(ENTER, step=1.5).press(ENTER).wait(2.5).press(EXIT).wait(2).press(EXIT)
k.write('bulkdump1', 'Bulk Dump one way ("Bulk Dump.O"): the whole memory as DT1; again, ended by Exit after 3 s')

# bulkhs: the handshake transfers with the other side's messages the runs bulkdump / bulkload do not send
DUMP = ((XFER, 0.6), (ENTER, 0.6), (ENTER, 0.6))
LOAD = ((XFER, 1.1), (RIGHT, 1.1), (ENTER, 3.1), (WRITE, 1.5), (ENTER, 1.5))
mem = lambda a: bytes([2 + (a >> 14), a >> 7 & 0x7f, a & 0x7f])
ACK, EOD, ERR, RJC = rol(0x43), rol(0x45), rol(0x4e), rol(0x4f)
dat = lambda a, n, v=0x11, bad=0: rol(0x42, mem(a) + bytes([v] * n), bad=bad)
scen = [
    # the dump page: an RQD for 385 bytes in place of the ACK: two DAT, EOD
    (DUMP, [(0.3, rol(0x41, mem(0x100) + a3(0x181))), (0.6, ACK), (0.9, ACK), (1.2, ACK)], None),
    # an RQD whose size has a low byte of 00 (512 bytes): no answer; then ACK: the dump starts; ERR ends it
    (DUMP, [(0.3, rol(0x41, mem(0) + a3(0x200))), (0.8, ACK), (1.1, ACK), (1.4, ERR)], None),
    # RJC from the other side
    (DUMP, [(0.3, ACK), (0.6, ACK), (0.9, RJC)], None),
    # Exit while the dump waits for an ACK
    (DUMP, [(0.3, ACK), (0.6, ACK)], 1.2),
    # an RQD with a wrong sum; a second RQD; an RQD behind the memory; EOD and WSD on the dump page
    (DUMP, [(0.3, rol(0x41, mem(0) + a3(0x181), bad=1))], None),
    (DUMP, [(0.3, rol(0x41, mem(0) + a3(0x181))), (0.6, rol(0x41, mem(0) + a3(0x181)))], None),
    (DUMP, [(0.3, EOD)], None),
    (DUMP, [(0.3, rol(0x40, mem(0) + a3(0x181)))], None),
    # an RQD for the first address behind the memory (04-0F-00): no answer, the page waits on; Exit
    (DUMP, [(0.3, rol(0x41, mem(0x8780) + a3(0x181)))], 1.2),
    # the load page: a WSD for 385 bytes at 02-02-00: ACK; two DAT; EOD
    (LOAD, [(0.3, rol(0x40, mem(0x100) + a3(0x181))), (0.6, dat(0x100, 256, 0x21)), (0.9, dat(0x200, 129, 0x22)), (1.2, EOD)], None),
    # a WSD for reverb data (nibbles): 04-0C-08, 8 bytes; EOD before the size is used up
    (LOAD, [(0.3, rol(0x40, mem(0x8608) + a3(8))), (0.6, dat(0x8608, 4, 0x05)), (0.9, EOD)], None),
    # a DAT with more bytes than the size left; a DAT of 257 and of 258 data bytes (256 is the most); RQD and ACK on the load page
    (LOAD, [(0.3, rol(0x40, mem(0) + a3(4))), (0.6, dat(0, 6))], None),
    (LOAD, [(0.3, dat(0, 257, 0x23))], None),
    (LOAD, [(0.3, dat(0, 258, 0x24))], None),
    (LOAD, [(0.3, rol(0x41, mem(0) + a3(0x181)))], None),
    (LOAD, [(0.3, ACK)], None),
    # RJC while the load waits; Exit while it waits
    (LOAD, [(0.3, RJC)], None),
    (LOAD, [], 1.0),
]


def scenario(name, scen, head_keys, head):
    keys = []; LL = []
    t0 = 8.0
    for i, (page, msgs, exit_at) in enumerate(scen):
        if i:
            keys.append('%.2f 4 0 0.20' % t0); t0 += 1.0
        for kk, dt in page:
            if kk == 'hold':
                keys.append('%.2f %d %d 1.20' % ((t0 - 0.5,) + XFER))
            else:
                keys.append('%.2f %d %d 0.20' % (t0, kk[0], kk[1])); t0 += dt
        for dt, m in msgs:
            LL.append((t0 + dt, m))
        if exit_at:
            keys.append('%.2f 4 0 0.20' % (t0 + exit_at))
        t0 += 3.0
    with open(os.path.join(HERE, name + '.keys'), 'w') as f:
        f.write('# %s\n# written by fw/cov/mkscripts.py; run to %d s\n' % (head_keys, t0 + 2) + '\n'.join(keys) + '\n')
    write(name, head, LL)
    print(name, t0 + 2)


scenario('bulkhs', scen, 'the Bulk Dump page nine times, the Bulk Load page nine times (Exit in between)',
         'handshake transfers: RQD on the dump page (a part of the memory; a size with a low byte of 00; a wrong sum; '
         'twice; EOD; WSD; behind the memory), ERR, RJC, Exit; WSD on the load page (bytes; reverb nibbles), EOD too early, a DAT too long, 257 and 258 '
         'bytes, RQD and ACK on the load page, RJC, Exit')

# bulk1err: the one way load (Bulk Load.O) with faulty data sets; each ends in "MIDI Communication Error" without an answer
LOAD1 = ((XFER, 1.1), (RIGHT, 1.1), ('hold', 0), (ENTER, 3.1), (WRITE, 1.5), (ENTER, 1.5))
dt1 = lambda a, n, v=0x31, bad=0, dev=0: rol(0x12, mem(a) + bytes([v] * n), dev=dev, bad=bad)
scen = [
    (LOAD1, [(0.3, dt1(0, 4)), (0.6, dt1(4, 4)), (0.9, dt1(0x10, 4))], None),                   # a gap in the addresses
    (LOAD1, [(0.3, dt1(0, 4, bad=1))], None),                                                      # a wrong sum
    (LOAD1, [(0.3, B(0x90, 60, 100)), (0.5, B(0xf0, 0x41, 0, 0x14, 0x12, 2, 0, 0x90))], None),     # a status byte inside a message
    (LOAD1, [(0.3, B(0xf0, 0x43, 0, 0x14, 0x12, 2, 0, 0, 1, 0x7d, 0xf7)), (0.5, dt1(0, 4, dev=3)),
             (0.7, B(0xf0, 0x41, 0, 0x16, 0x12, 2, 0, 0, 1, 0x7d, 0xf7)), (0.9, rol(0x42, mem(0) + B(1)))], None),   # maker, device, model: ignored; DAT: error
    (LOAD1, [(0.3, rol(0x12, a3(0) + B(1)))], None),                                               # an address below 02
    (LOAD1, [(0.3, rol(0x12, B(5, 0, 0, 1)))], None),                                              # above 04
    (LOAD1, [(0.3, dt1(0, 258))], None),                                                           # 258 bytes
    (LOAD1, [(0.3, B(0xf2, 0, 0)), (0.5, dt1(0, 2)), (0.7, B(0xf7)), (0.9, B(0xf0, 0x41, 0, 0x14, 0x12, 2, 0, 2, 0xf7)), (1.2, '90 40! 64')], None),   # FDH; F7 alone; F7 without a body; a framing error
    (LOAD1, [(0.3, dt1(0, 2)), (0.5, RJC)], None),                                                 # RJC is another command: error
    (LOAD1, [(0.3, dt1(0, 2))], 1.0),                                                              # Exit
]
scenario('bulk1err', scen, 'the Bulk Load.O page ten times (Data Transfer held with Enter; Exit in between)',
         'one way load with faulty data sets: a gap in the addresses, a wrong sum, a status byte inside, another '
         'maker / device / model and a DAT, an address below and above the memory, 258 bytes, the marks, RJC, Exit')

# pdump: Exclusive = P-Dump: a patch selected by a key is sent; by a program change it is not; another transmit channel
nvram('pdump', 'T1:BF00, the 19 settings: the defaults with Exclusive = P-Dump (byte 9 = 2)', b9=2)
k = Keys(8.5).press((1, 2)).wait(1.5).press((0, 1)).wait(4.5).press((1, 3))
k.write('pdump', 'patch number 3, bank 2 (each sends the temporary area); number 4 after the transmit channel was set to 6')
write('pdump', 'Exclusive = P-Dump (pdump.nvram): a program change (no dump), then the patch\'s transmit channel 6 '
      '(offset 37) before the third key', [(12.0, B(0xc0, 5)), (13.5, patch(37, 6))])

# exoff: Exclusive = Off: no data set, no request; the handshake load, the handshake dump, the one way load
nvram('exoff', 'T1:BF00, the 19 settings: the defaults with Exclusive = Off (byte 9 = 0)', b9=0)
scen = [
    (LOAD, [(0.3, dat(0, 4, 0x41)), (0.8, dat(4, 4, 0x41)), (1.3, EOD)], 2.0),
    (DUMP, [(0.3, ACK), (0.6, ACK), (0.9, ACK)], 1.5),
    (LOAD1, [(0.3, dt1(0, 4, 0x42)), (0.8, dt1(4, 4, 0x42))], 1.5),
    (DUMP, [(0.3, rol(0x41, mem(0) + a3(0x181))), (0.9, ACK)], 1.5),
]
scenario('exoff', scen, 'Exclusive = Off: Bulk Load, Bulk Dump, Bulk Load.O, Bulk Dump (Exit after each)',
         'Exclusive = Off (exoff.nvram): the handshake load gets two DAT and EOD, the dump three ACK, the one way load '
         'two DT1, the dump an RQD')

# service modes: one key of scan line 4 held through power-on (the init code reads that line and goes through the
# keyed table 2192: Exit FE, Edit FD, Write FB, Enter F7), then every key.
# Write (FB -> 21A5: P0.4 = /EA low, BR !0080H) enters the EPROM's own low 8 KiB, the service notes' "L.A. Chip Test
# Mode" (p. 10: Compare = D/A adjustment); its own key scan takes every key.
for name, held, head in (('test-edit', EDIT, 'Edit'), ('test-exit', EXIT, 'Exit'), ('test-enter', ENTER, 'Enter'),
                         ('test-write', WRITE, 'Write')):
    k = Keys(0.0)
    for h in ((0, 1), (1, 5), held):
        k.lines.append('0.00 %d %d 5.00' % h)
    k.t = 9.0
    k.press(*ALL, step=0.8).press(ENTER, ENTER, EXIT, EXIT)
    k.write(name, 'service mode: PATCH BANK 2 + PATCH NUMBER 6 + ' + head + ' held through power-on, then every key')

# the set-up of an effect chip fails. The keys are the test mode's (Exit held with PATCH BANK 2 and PATCH
# NUMBER 6), because only the test mode shows reverb_error / chorus_error; the fault itself is an emulator option of
# the run's line in runs.txt (--ga-fx-resend, --chorus-busy)
for name, head in (('fxrev', 'the reverb port answers the configuration word with "again" 256 times: "Reverb Error !!"'),
                   ('fxcho', 'the chorus chip stays busy for 256 reads of F007, once in each of the four loops of the '
                             'update: "Chorus Error !!"')):
    k = Keys(0.0)
    for h in ((0, 1), (1, 5), EXIT):
        k.lines.append('0.00 %d %d 5.00' % h)
    k.t = 9.0
    k.write(name, 'PATCH BANK 2 + PATCH NUMBER 6 + Exit held through power-on (the test mode); ' + head)

# ---- every effect parameter (the parameter half of the effect code, B4:B0F9-BABA, L:604C-66DD) --------
# One run that enters what no run entered (the output mode's change, the setting "Reverb" at 2, 1 and OFF, an EQ
# machine started while the tone's other one runs, Tremolo with separate outputs, the depth's limit, a tone balance
# below 37, a small volume) and that sets every effect parameter to several values in the key modes Dual and Whole.
# fxparam.chk lists the times at which every machine is at rest: `make check-fw-fxparam` compares the work areas at
# each with what model/tools/fxparam.py makes of the parameters (docs/firmware.md, "The effect parameters").
FX_UC, FX_LC, FX_PT = 0x80, 0x140, 0x180


def fxdt1(off, vals):
    return rol(0x12, a3(off) + bytes(vals))


L = [(8.0, '@build/fw-cov/p0.syx 50')]                      # Fantasia: key mode Dual, output mode 1
CHK = [9.8]
t = 10.0


def put(*msgs, rest=0.35, gap=0.02, check=True):
    """messages `gap` apart, then `rest` for the machines to end; a check point in front of the next ones"""
    global t
    for m in msgs:
        L.append((t, m))
        t += gap
    t += rest
    if check:
        CHK.append(round(t - 0.05, 3))


for mode in (1, 2, 3):                                      # output modes 2-4 in Dual; the last stays
    put(fxdt1(FX_PT + 29, [mode]))
put(fxdt1(FX_UC + 43, [100, 100]), fxdt1(FX_LC + 43, [100, 100]))     # chorus rate and depth 100: the depth's limit on Tremolo
for ct in range(8):                                         # every chorus type with separate outputs (5 = Tremolo)
    put(fxdt1(FX_UC + 42, [ct]), fxdt1(FX_LC + 42, [7 - ct]))
put(fxdt1(FX_PT + 29, [0]))                                      # output mode 1 again
for ct, bal in zip(range(8), (0, 30, 50, 70, 100, 49, 51, 25)):
    put(fxdt1(FX_UC + 42, [ct, 10 * ct, 100 - 10 * ct, bal]), fxdt1(FX_LC + 42, [7 - ct, 5 * ct, 40 + ct, 100 - bal]))
for tb, pbu, pbl, mu, ml in ((20, 0, 100, 3, 3), (80, 30, 70, 1, 2), (36, 50, 49, 2, 0), (64, 51, 75, 0, 1), (50, 100, 0, 3, 3)):
    put(fxdt1(FX_PT + 33, [tb]), fxdt1(FX_UC + 46, [mu, pbu]), fxdt1(FX_LC + 46, [ml, pbl]))
for tv, vol in ((5, 127), (60, 64), (100, 20), (100, 127), (92, 100)):
    put(fxdt1(FX_PT + 32, [tv]), bytes([0xb0, 0x07, vol]))
for rb in (0, 49, 50, 75, 100, 38):
    put(fxdt1(FX_PT + 31, [rb]))
# the EQ: a low change 25 ms behind a high change and the reverse (one machine started while the other runs),
# for both tones; then every frequency, Q and gain once
put(fxdt1(FX_UC + 39, [5, 3, 20]), gap=0.025, check=False, rest=0)
put(fxdt1(FX_UC + 37, [9, 3]))
put(fxdt1(FX_UC + 37, [2, 24]), gap=0.025, check=False, rest=0)
put(fxdt1(FX_UC + 39, [7, 8, 0]))
put(fxdt1(FX_LC + 39, [15, 1, 6]), gap=0.025, check=False, rest=0)
put(fxdt1(FX_LC + 37, [12, 0]))
put(fxdt1(FX_LC + 37, [1, 13]), gap=0.025, check=False, rest=0)
put(fxdt1(FX_LC + 39, [21, 5, 24]))
for i in range(22):
    put(fxdt1(FX_UC + 37, [i % 16, (7 * i + 3) % 25, i, i % 9, (5 * i + 1) % 25]),
        fxdt1(FX_LC + 37, [(i + 5) % 16, (3 * i) % 25, 21 - i, (i + 4) % 9, (11 * i) % 25]), rest=0.2)
# key mode Whole with output mode 3: the lower voices take the upper tone's values
put(fxdt1(FX_PT + 29, [2]))
put(fxdt1(FX_PT + 18, [0]), rest=0.6)
for ct in range(8):
    put(fxdt1(FX_UC + 42, [ct, 30 + 5 * ct, 20 + 10 * ct, 12 * ct]))
put(fxdt1(FX_UC + 39, [3, 2, 18]), gap=0.025, check=False, rest=0)
put(fxdt1(FX_UC + 37, [4, 6]))
put(fxdt1(FX_UC + 37, [14, 20]), gap=0.025, check=False, rest=0)
put(fxdt1(FX_UC + 39, [18, 6, 3]))
put(fxdt1(FX_UC + 46, [1, 35]), fxdt1(FX_PT + 33, [10]), fxdt1(FX_PT + 31, [80]))
put(fxdt1(FX_PT + 29, [0]))
put(fxdt1(FX_PT + 18, [4]), rest=0.6)                             # Whole-S
put(fxdt1(FX_PT + 18, [2]), fxdt1(FX_PT + 29, [1]), rest=0.6)          # Split, output mode 2
put(fxdt1(FX_PT + 18, [1]), fxdt1(FX_PT + 29, [0]), rest=0.6)          # Dual, output mode 1
for rt in (0, 15, 16, 31, 7):                               # reverb types; 17 and 32 are records of the tone RAM
    put(fxdt1(FX_PT + 30, [rt]), rest=0.7)
put(fxdt1(FX_PT + 30, [3]), check=False, rest=0.15)               # a second change while the first waits (state 4) ...
put(fxdt1(FX_PT + 30, [9]), check=False, rest=0.42)               # ... and a third while the second fades in (state 6)
put(fxdt1(FX_PT + 30, [1]), rest=0.7)
# the setting "Reverb" from the Tune page (value down three times: 2, 1, OFF; then up), a type change and a balance
# change at each
k = Keys(t)
k.press(TUNE, RIGHT, RIGHT, step=0.4)
t = k.t
for i, key in enumerate((DOWN, DOWN, DOWN, UP, UP, UP)):
    k.t = t
    k.press(key)
    t += 0.5
    CHK.append(round(t - 0.05, 3))
    put(fxdt1(FX_PT + 30, [10 + i]), rest=0.7)
    put(fxdt1(FX_PT + 31, [90 - 10 * i]))
k.t = t
k.press(EXIT)
t += 1.0
write('fxparam', 'every effect parameter: output modes, chorus types with separate outputs and in Whole, '
      'balances, mutes, volume, the EQ with one machine started while the other runs, reverb types with a second and '
      'a third change inside the first, the setting "Reverb" by the Tune page\'s keys (run to %d s)' % (t + 2), L)
k.write('fxparam', 'Tune, cursor to "Reverb", value down three times and up three times (with fxparam.txt)')
with open(os.path.join(HERE, 'fxparam.chk'), 'w') as f:
    f.write('# times (s) of fxparam.txt at which every effect machine is at rest: make check-fw-fxparam\n'
            + '\n'.join('%.3f' % c for c in CHK) + '\n')

# ---- the panel (key scan, dispatch, pages, test mode; L:3208-36FF, L:3C05-4B8D) ----------------------------
# The positions are the service notes' panel schematic (PDF 14) and the firmware's own table of key names (L:6AF5):
# docs/firmware.md, "The key matrix". (scan line S, return line R), key code = 8 x S + R.
BANK = [(0, n) for n in range(8)]
NUMBER = [(1, n) for n in range(8)]
INT, CARD, SCR_R, SCR_L, UNDO, SHIFT, CHASE = (2, 0), (2, 1), (2, 2), (2, 3), (3, 4), (4, 4), (4, 5)
SWITCHES = BANK + NUMBER + [INT, CARD, SCR_R, SCR_L, RIGHT, LEFT, UP, DOWN, TUNE, MIDI, XFER, COPY, UNDO, COMPARE,
                            EXIT, EDIT, WRITE, ENTER, SHIFT, CHASE]


class Keys13(Keys):
    def combo(self, held, *keys, step=0.3, hold=0.12):
        """keys pressed one after the other while `held` (a list) is down"""
        n = len(keys)
        for i, h in enumerate(held):                        # one after the other: the scan reports the higher code first
            self.lines.append('%.2f %d %d %.2f' % (self.t, h[0], h[1], 0.3 + n * step + 0.2 * (len(held) - i)))
            self.t += 0.2
        self.t += 0.05
        self.press(*keys, step=step, hold=hold)
        self.t += 0.35
        return self

    def tap(self, *keys):
        return self.press(*keys, step=0.3, hold=0.12)


# uikeys: every position of the matrix once on the play page, the 36 switches each followed by Exit twice (back to
# the play page whatever the key opened; 2 s first: a message keeps the scan off for 1.5 s), the 28 positions
# without a switch as they are: a return line pulled low where the board has no key. `make check-fw-keys` runs
# this script again with a mark on every handler and compares the routine reached with the table of the document.
k = Keys13(8.0)
CHK = []
for i in range(64):
    pos = (i // 8, i % 8)
    CHK.append('%.2f %d %d' % (k.t, pos[0], pos[1]))
    k.press(pos, step=0.5)
    if pos in SWITCHES:
        k.wait(1.5).press(EXIT, step=0.5).press(EXIT, step=2.0)
with open(os.path.join(HERE, 'uikeys.chk'), 'w') as f:
    f.write('# the 64 presses of uikeys.keys that make check-fw-keys looks at: seconds, scan line, return line\n'
            + '\n'.join(CHK) + '\n')
k.write('uikeys', 'every position of the key matrix on the play page (docs/firmware.md, "The key matrix")')

# uitest: the test mode (PATCH BANK 2 + PATCH NUMBER 6 + Exit held through power-on). The LCD test (>> blank, <<
# all dots), the panel test with every position of the matrix (the display names the key; Chase, Enter and Shift
# turn the three LEDs over), its end (> held, Exit), the item Card (the emulator's card window reads FFH: present,
# not the test pattern), the memory test twice (Enter runs it again).
k = Keys13(0.0)
for h in ((0, 1), (1, 5), EXIT):
    k.lines.append('0.00 %d %d 5.00' % h)
k.t = 9.0
k.press(SCR_R, step=2.2).press(SCR_L, step=2.2)
k.tap(RIGHT, ENTER)
for i in range(64):
    k.press((i // 8, i % 8), step=0.25, hold=0.1)
k.tap(CHASE, ENTER, SHIFT)                                  # the LEDs off again
k.combo([RIGHT], EXIT)                                      # the held cursor key repeats once in the menu: the cursor is on Panel
k.tap(RIGHT).press(ENTER, step=2.5)                         # Card: the card test, a message, the menu again
k.press(ENTER, step=4.0).press(ENTER, step=4.0).press(EXIT, step=1.0)   # Memory, and once more
k.tap(NUMBER[0], UP, TUNE)                                  # keys the menu ignores
k.write('uitest', 'the test mode: LCD test, panel test with every matrix position, Card, memory test')

# uiedit: the pages and key combinations no run opened. VALUE on the play page with no field chosen (a note A4);
# the three patch menus walked with >> (every page: on each of the five fields value down, up, cursor right);
# a held VALUE key (repeat), both VALUE keys; the name pages; Tone Copy; partial mute by PATCH NUMBER; Shift +
# VALUE (partial balance); Tone / Partial Balance (Shift + Edit) with all six keys and a held >>; the programmed
# edit displays (Edit + Write + Number, Edit + Number); Patch Write and Reverb Write with INT / CARD / bank /
# number; Compare with a patch change and Shift + Compare; Shift + Exit; Undo.
k = Keys13(8.0)
k.press(UP, DOWN, step=0.5, hold=0.25)                      # no field chosen: a note on, off


def walk(k, pages):
    for p in range(pages):
        for f in range(5):
            k.tap(DOWN, UP, RIGHT)
        k.tap(SCR_R)


k.tap(LEFT, EXIT, EDIT, ENTER, ENTER)                       # Edit Menu -> Patch Edit Menu -> Control Edit
walk(k, 6)
k.tap(SCR_L, SCR_L, SCR_L)                                  # Tone Tune: LKey ...
k.tap(RIGHT, RIGHT)                                         # LTun: 0-100 shown as -50 ... +50
k.press(DOWN, step=3.2, hold=3.0)                           # held: the repeat, down through the centre
k.press(UP, step=2.0, hold=1.8)
k.combo([UP], DOWN, DOWN)                                   # one side held, the other pressed
k.tap(UNDO)
k.combo([SHIFT], EXIT)                                      # straight to the play page
k.tap(EDIT, RIGHT, ENTER, ENTER, ENTER)                     # L-Tone -> Common -> Structure
walk(k, 10)
k.tap(EXIT, EXIT, RIGHT, ENTER, ENTER)                      # Part-1 -> WG Pitch
walk(k, 14)
k.tap(*NUMBER[:5])                                          # partial mute: lower 1, 2, upper 1, 2; number 5 does nothing
k.tap(NUMBER[1], NUMBER[3])                                 # lower partial 2 and upper partial 2 stay muted for the bars
k.combo([SHIFT], UP, UP, DOWN)                              # the partial balance
k.combo([EDIT, WRITE], NUMBER[2]).wait(1.8)                 # this display stored as edit program 3
k.combo([SHIFT], EDIT)                                      # Tone / Partial Balance
k.tap(SCR_R, SCR_L, RIGHT, LEFT, UP, DOWN, UNDO)
k.press(SCR_R, step=1.6, hold=1.4).press(SCR_L, step=1.6, hold=1.4)
k.press(RIGHT, step=1.6, hold=1.4).press(LEFT, step=1.6, hold=1.4)
k.tap(EXIT)
k.tap(NUMBER[0], NUMBER[1], NUMBER[2], NUMBER[3])           # all four partials on again, the other two muted ...
k.combo([SHIFT], EDIT).tap(EXIT)                            # ... and the bars drawn so
k.combo([SHIFT], EXIT)
k.combo([EDIT], NUMBER[2])                                  # edit program 3 called
k.combo([SHIFT], EXIT)
k.combo([EDIT], NUMBER[6]).wait(1.8)                        # one that was never stored
k.combo([SHIFT], EXIT)
k.tap(EDIT, RIGHT, RIGHT, RIGHT, ENTER)                     # P-Name
k.tap(*([RIGHT] * 19), LEFT, LEFT, UP, UP, DOWN)
k.press(UP, step=1.6, hold=1.4)
k.press(DOWN, step=7.5, hold=7.3)                           # held down to the first character, the blank: a block marks it
k.tap(EXIT, RIGHT, RIGHT, ENTER, RIGHT, RIGHT, RIGHT, ENTER)   # U-Tone -> T-Name
k.tap(*([RIGHT] * 11), LEFT, UP, DOWN, DOWN)
k.tap(EXIT, RIGHT, RIGHT, RIGHT, RIGHT, ENTER)              # T-Copy
k.tap(BANK[2], NUMBER[3], INT, UP, DOWN, RIGHT, UP, UP, DOWN, LEFT, INT)
k.press(CARD, step=2.2).tap(INT).press(UP, step=2.2).tap(ENTER)   # the card as the source: "Illegal Card"
k.tap(EXIT, EXIT, RIGHT, ENTER, RIGHT, RIGHT, RIGHT, RIGHT, ENTER, RIGHT, UP, DOWN)   # the same from the lower tone (the source's tone)
k.combo([SHIFT], EXIT)
k.tap(EDIT, RIGHT, ENTER, RIGHT, RIGHT, ENTER, ENTER, DOWN, UP, RIGHT, DOWN, EXIT, EXIT)   # L-Tone -> Part-2 -> WG Pitch; Exit to its menu
k.combo([SHIFT], EXIT)
k.tap(WRITE).press(ENTER, step=1.0).tap(WRITE).press(EXIT, step=2.2)   # Patch Write with Protect on: the question, "off once", cancelled
k.tap(XFER, RIGHT, RIGHT, RIGHT)                            # Data Transfer: Crd~Int ...
k.combo([CARD], ENTER).tap(EXIT).wait(1.8)                  # ... with CARD held: "[ Verify Card ]"; cancelled
for i in range(8):                                          # the eight other key modes, the balance page in each
    k.tap(RIGHT, DOWN)
    k.combo([SHIFT], EDIT).tap(SCR_R, RIGHT, UP, EXIT, EXIT)
k.tap(WRITE, BANK[1], NUMBER[2]).press(CARD, step=2.2).tap(INT, UP, DOWN).press(EXIT, step=2.2)   # Patch Write
k.combo([SHIFT], WRITE)                                     # Reverb Write
k.press(CARD, step=2.2).tap(INT, UP, UP, DOWN).press(EXIT, step=2.2)
k.tap(COMPARE, BANK[1], NUMBER[1])                          # Compare, another patch ...
k.combo([SHIFT], COMPARE)                                   # ... and the edited data called there
k.tap(MIDI, SCR_R, SCR_R, SCR_R, RIGHT, RIGHT, RIGHT, UP, UP, DOWN, DOWN, RIGHT, UP, DOWN, EXIT)   # MIDI-4
k.tap(RIGHT, UP, DOWN, RIGHT, UP, DOWN, RIGHT, UP, DOWN, DOWN, EXIT)   # the play page's three fields
k.write('uiedit', 'every edit page with its fields, held keys, the name pages, Tone Copy, mute, the balances, '
        'edit programs, the write pages, Shift + Compare')

# ---- the memory card, the write paths, stores that do not take (L:3700-3A65, L:2800-2843) ----------------
# The card is the emulator's model of the firmware's side (d550emu --card ...: docs/firmware.md, "Emulator"); the
# runs show what the firmware does when the model answers so, not what a card does. The images: fw/cov/NAME.nvram
# and NAME.card (fwcov.py image_file), named by the run's options in runs.txt. Keys: INT, CARD = (2,0), (2,1) [E];
# Shift + Write on the page Output Mode Edit is "Reverb Write"; Enter with CARD held on Crd~Int is "Verify Card".
INT, CARD = (2, 0), (2, 1)
BANK = lambda n: (0, n - 1)
NUM = lambda n: (1, n - 1)
MEMSET = '7F00 %s\n7F40 %s\n'


class Mem(Keys):
    """Keys with a MIDI script on the same clock."""
    def __init__(self, t=6.0):
        Keys.__init__(self, t)
        self.msgs = []

    def held(self, h, k, step=0.6):                         # key k pressed while h is held
        self.lines.append('%.2f %d %d 0.90' % (self.t - 0.3, h[0], h[1]))
        return self.press(k, step=step)

    def midi(self, m, rest=0.4):
        self.msgs.append((self.t, m))
        self.t += rest
        return self

    def dt1(self, off, vals, rest=1.2):
        return self.midi(rol(0x12, a3(off) + bytes(vals)), rest)

    def out(self, name, head, nv=None, card=None):
        t = self.t
        self.write(name, head)
        write(name, head + ' (with %s.keys; run to %d s)' % (name, t + 3), self.msgs)
        for ext, text, what in (('.nvram', nv, 'tone RAM'), ('.card', card, 'memory card')):
            if text:
                with open(os.path.join(HERE, name + ext), 'w') as f:
                    f.write('# %s image of the run %s (fwcov.py image_file): "factory" = the factory bank in the memory\'s\n'
                            '# layout, "header" = the card\'s 32 header bytes, "fill XX", or OFFSET in the 32 KiB image and hex bytes\n%s'
                            % (what, name, text))


FACSET = 'factory\n' + MEMSET % (hx(DEFSET), RECS)          # the factory bank with valid settings: no message at power-on
REVW = (EDIT, ENTER, RIGHT, ENTER)                          # to the page Output Mode Edit
# (Exit on a write page shows "Cancel ..." for 1.5 s, in which no key is read: 1.6 s behind such an Exit)

r = Mem()
r.press(CARD, BANK(3), NUM(5)).wait(0.6)                    # C-35
r.midi(bytes([0xc0, 64]), 1.0)                              # program change 65 = C-11
r.dt1(PT + 30, [16]).dt1(PT + 30, [19])                     # reverb types 17, 20: records of the card
r.press(WRITE, ENTER).wait(2.2)                             # the patch back onto the card
r.press(XFER, RIGHT, RIGHT, ENTER, ENTER).wait(2.6)         # Int~Crd
r.press(XFER, RIGHT, RIGHT, RIGHT, ENTER, WRITE, ENTER).wait(2.6)       # Crd~Int: the protect off once
r.press(XFER, RIGHT, RIGHT, RIGHT).held(CARD, ENTER).press(ENTER).wait(2.6)     # Verify Card
r.press(*REVW).held(SHIFT, WRITE).press(INT, UP, ENTER, WRITE, ENTER).wait(2.6)  # the card's type 20 -> I-21
r.press(EXIT, EXIT, INT, BANK(1), NUM(1)).wait(0.6).dt1(PT + 30, [17])
r.press(*REVW).held(SHIFT, WRITE).press(CARD, ENTER).wait(2.6)          # the memory's type 18 -> C-18
r.dt1(PT + 30, [1]).held(SHIFT, WRITE).press(ENTER, WRITE, ENTER).wait(2.6)     # a ROM type as the source (findings B10)
r.press(EXIT, EXIT)
# an edit program: on the page Output Mode Edit, Edit held, Write held, number 3 (the record at T1:BF48); then the
# same page called back by Edit and number 3 from the play page
r.press(*REVW).wait(0.6)
r.lines += ['%.2f %d %d 2.00' % ((r.t,) + EDIT), '%.2f %d %d 1.40' % ((r.t + 0.4,) + WRITE), '%.2f %d %d 0.20' % ((r.t + 1.0,) + NUM(3))]
r.wait(3.5).press(EXIT, EXIT, EXIT).press(EDIT, NUM(3), EXIT, EXIT, EXIT)
r.out('memcard', 'a card with the factory bank: a card patch by key and by program change, its reverb types, '
      'a patch written onto the card, Int~Crd, Crd~Int, Verify Card, a reverb type copied card -> memory, memory -> card, '
      'ROM -> memory; an edit program written and called', nv=FACSET, card='factory\nheader\n')

r = Mem()
r.press(CARD, BANK(2), NUM(2)).wait(0.6)
r.press(WRITE, ENTER).wait(2.4).press(EXIT).wait(1.6)                 # "Card Memory Protected"
r.press(XFER, RIGHT, RIGHT, ENTER).wait(2.4).press(EXIT).wait(1.6)    # Int~Crd is refused
r.press(INT, BANK(1), NUM(1)).wait(0.6).dt1(PT + 30, [20])
r.press(*REVW).held(SHIFT, WRITE).press(CARD, ENTER).wait(2.4)          # a reverb type onto the protected card
r.press(EXIT, EXIT, EXIT)
r.press(XFER, RIGHT, RIGHT, RIGHT, ENTER, WRITE, ENTER).wait(2.6)       # Crd~Int reads it
r.out('memprot', 'the same card with --card-protect (C3:BFFF bit 0 = 0): every write onto it is refused '
      'with "Card Memory Protected"; reading goes on', nv=FACSET, card='factory\nheader\n')

r = Mem()
r.press(CARD, BANK(1), NUM(2)).wait(2.2)                    # "Card Not Ready"
r.midi(bytes([0xc0, 70]), 2.2)
r.press(WRITE, CARD, ENTER).wait(2.4).press(EXIT).wait(1.6)
r.press(XFER, RIGHT, RIGHT, ENTER).wait(2.4)
r.press(RIGHT, ENTER).wait(2.4)
r.lines.append('%.2f %d %d 3.20' % ((r.t,) + CARD))       # CARD held: its own "Card Not Ready" runs out, then Enter with
r.wait(2.4).press(ENTER, step=1.2).press(ENTER).wait(2.4).press(EXIT).wait(1.6)   # it held = Verify Card: the job itself finds no card
r.dt1(PT + 30, [16])
r.press(*REVW).held(SHIFT, WRITE).press(CARD, ENTER).wait(2.4).press(EXIT, EXIT, EXIT)
s = list(DEFSET)
s[16] = 0x40                                                # the settings remember the card's patch C-11
r.out('memnone', 'no card, --card-status 0xFD (C3:BFFF bit 1 = 0): "Card Not Ready" for a card patch by key and '
      'by program change, for every job, for a reverb type onto the card; at power-on the remembered card patch falls '
      'back to I-11', nv='factory\n' + MEMSET % (hx(s), RECS))

r = Mem()
r.press(CARD, BANK(1), NUM(2)).wait(2.2)                    # "Illegal Card"
r.press(WRITE, CARD, ENTER).wait(2.4).press(EXIT).wait(1.6)           # a patch onto it: refused
r.press(XFER, RIGHT, RIGHT, RIGHT, ENTER).wait(2.4).press(EXIT).wait(1.6)         # Crd~Int: refused
r.press(XFER, RIGHT, RIGHT, ENTER).wait(2.2).press(ENTER).wait(2.6)     # Int~Crd: the message, then the job: it writes the header
r.press(CARD, BANK(1), NUM(2)).wait(1.0)                    # now the card has patches
r.out('memnew', 'a card of zeros (a new card): "Illegal Card" for a card patch, for a patch write and for '
      'Crd~Int; Int~Crd shows it and goes on, writes the header and the memory; then a card patch is taken', nv=FACSET,
      card='fill 00\n')

r = Mem()
r.dt1(PT + 32, [50], 0.6).midi(rol(0x12, a3(0x1000) + bytes([0, 0])), 2.4)      # the MIDI patch write: "Verify Error"
r.press(XFER, RIGHT, RIGHT, RIGHT, ENTER, WRITE, ENTER).wait(3.5).press(EXIT).wait(1.6)   # Crd~Int: four tries
r.dt1(PT + 30, [1])
r.press(*REVW).held(SHIFT, WRITE).press(ENTER, WRITE, ENTER).wait(2.6).press(EXIT, EXIT, EXIT)  # a reverb type into the memory
r.press(XFER, RIGHT, RIGHT, RIGHT).held(CARD, ENTER).press(ENTER).wait(2.6).press(EXIT).wait(1.6)         # Verify Card: one byte differs
r.press(CARD, BANK(1), NUM(1)).wait(0.6).dt1(PT + 32, [50], 0.6)
r.press(WRITE, ENTER).wait(2.6).press(EXIT).wait(1.6)                 # a patch onto the card: four tries
r.press(XFER, RIGHT, RIGHT, ENTER, ENTER).wait(3.5).press(EXIT).wait(1.6)         # Int~Crd: four tries
r.dt1(PT + 30, [16])
r.press(*REVW).held(SHIFT, WRITE).press(ENTER).wait(2.6).press(EXIT, EXIT, EXIT)        # a reverb type onto the card
r.press(WRITE, ENTER).wait(2.6)                             # and a write that takes
r.out('memfail', 'stores that do not take (--nv-drop 2-127173 --card-drop 1-128644): "Verify Error" for the MIDI '
      'patch write (448 stores, one try), Crd~Int (4 x 31680), a reverb copy into the memory (4 x 1); Verify Card on a '
      'card that differs in one byte; a patch onto the card (4 x 448), Int~Crd (4 x 31712), a reverb copy onto the card '
      '(4 x 1); then a patch write that takes', nv=FACSET, card='factory\nheader\n0040 19\n')

# ---- the words of a reverb type 17-32 (make check-fw-fxparam, the second run) ----------
# Not a coverage run: fw/cov/extra/fxram.txt with a tone RAM image (the factory bank) and a card whose types 17 and 18
# are swapped, so that a record taken from the wrong memory shows. Every type 17-32 of an internal patch, then of a
# card patch (program change 65), each with a check point when the type's machine is at rest (0.7 s).
XDIR = os.path.join(HERE, 'extra')
L, CHK, t = [], [], 8.0


def xput(m, rest=0.7):
    global t
    L.append((t, m))
    t += rest
    CHK.append(round(t - 0.05, 3))


xput(bytes([0xc0, 0]), 1.0)                                     # I-11
for rt in range(16, 32):
    xput(fxdt1(FX_PT + 30, [rt]))
xput(bytes([0xc0, 64]), 1.0)                                    # C-11: the card's patch, the card's types
for rt in (16, 17, 19, 31):
    xput(fxdt1(FX_PT + 30, [rt]))
xput(bytes([0xc0, 0]), 1.0)
xput(fxdt1(FX_PT + 30, [16]))                                   # the memory's type 17 again
with open(os.path.join(XDIR, 'fxram.txt'), 'w') as f:
    f.write('# reverb types 17-32 of the tone RAM and of the card, with fxram.nvram / fxram.card (make '
            'check-fw-fxparam; run to %d s)\n# written by fw/cov/mkscripts.py\n' % (t + 2))
    for tt, m in L:
        f.write('%.3f %s\n' % (tt, hx(m)))
with open(os.path.join(XDIR, 'fxram.chk'), 'w') as f:
    f.write('# times (s) of fxram.txt at which the reverb type\'s machine is at rest: make check-fw-fxparam\n'
            + '\n'.join('%.3f' % c for c in CHK) + '\n')
with open(os.path.join(XDIR, 'fxram.nvram'), 'w') as f:
    f.write('# tone RAM of the check run fxram (fwcov.py image): the factory bank with valid settings\n' + FACSET)
with open(os.path.join(XDIR, 'fxram.card'), 'w') as f:
    f.write('# card of the check run fxram (fwcov.py image): the factory bank with its header, types 17 and 18 swapped\n'
            '# (through 7CC0, a place nothing uses)\nfactory\nheader\ncopy 7100 7CC0 BC\ncopy 71BC 7100 BC\ncopy 7CC0 71BC BC\n')
print('fxram: %d s, %d check points' % (t + 2, len(CHK)))

# ---- the voices (L:2844-2E07, L:5817-595F, L:5991-5A0C, L:5A4B-5B9C, L:5D05-5EF1) ----------------------
# Factory patch 1-1 (Dual, split point C4, chase mode and time as stored), its key mode changed by DT1 (offset 18):
# every key mode with notes in the three assignment tables (no mode message, Poly, Mono with omni off: L:69E6 /
# L:69B0 / L:6A1C with the index 0 / 18 / 9 of L_2A0B); 16 keys held and a 17th; a key twice; hold and all notes off
# in Whole; portamento with every voice held; a split point change in Split; the chase function with mono mode and
# with notes of the VALUE keys; the MIDI settings on the panel (MIDICH, Control, SepCH, Omni, Hold: L:583C).
v = Mem(9.5)
v.msgs.append((8.0, '@build/fw-cov/p0.syx 50'))
KM = lambda m: v.dt1(PT + 18, [m], rest=0.3)                # key mode 0-8


def vn(k, vel=100, ch=0, rest=0.03, off=False):
    return v.midi(bytes([(0x80 if off else 0x90) | ch, k, 0 if off else vel]), rest)


def vcc(c, x, ch=0, rest=0.2):
    return v.midi(bytes([0xb0 | ch, c, x]), rest)


KM(0)                                                       # Whole: 16 voices of the upper tone
for k in range(0x30, 0x40):
    vn(k, 80, rest=0.02)
vn(0x48, 112, rest=0.1)                        # a 17th key: no voice is free
vn(0x48, off=True, rest=0.1)
vn(0x30, 90, rest=0.1)                                      # a key that sounds, once more
vcc(0x7B, 0, rest=0.4)                                      # all notes off in Whole (L:5D3B)
vn(0x3C, rest=0.1); vn(0x3C, rest=0.2); vn(0x3C, off=True, rest=0.1); vn(0x3C, off=True, rest=0.3)   # a key twice
vcc(0x40, 0x7F); vn(0x40, rest=0.2); vn(0x40, off=True, rest=0.2)        # hold in Whole
vn(0x43, rest=0.1); vcc(0x7B, 0); vcc(0x40, 0, rest=0.4)                # all notes off under hold, then the pedal up
vn(0x43, off=True, rest=0.2)
vcc(0x41, 0x7F)                                             # portamento on: the voice search L_2BE6, no stealing
for k in range(0x30, 0x40):
    vn(k, 80, rest=0.02)
vn(0x48, rest=0.1); vn(0x48, off=True, rest=0.1)
vcc(0x7B, 0, rest=0.4); vcc(0x41, 0, rest=0.3)
for m in (2, 4, 5, 6, 7):                                   # Split, Whole-S, Dual-S, Split-US, Split-LS: no mode message
    KM(m)
    for k in (0x30, 0x3C, 0x48, 0x4C):                      # below, on and above the split point C4
        vn(k, rest=0.05)
    for k in (0x30, 0x3C, 0x48, 0x4C):
        vn(k, off=True, rest=0.05)
    v.t += 0.2
KM(2)
v.dt1(PT + 19, [30], rest=0.3)                              # the split point in Split (F#4): the voices reset (L:5941)
vcc(0x7F, 0, rest=0.4)                                      # Poly: the table at index 18
for m in (4, 5, 6, 7, 8):
    KM(m)
    for k in (0x30, 0x48):
        vn(k, rest=0.05)
    for k in (0x30, 0x48):
        vn(k, off=True, rest=0.05)
    v.t += 0.2
vcc(0x7E, 0, rest=0.4)                                      # Mono with omni off (the default): index 9, P0.1
for m in (0, 1, 2, 3, 4, 6, 7):
    KM(m)
    for ch in (0, 1):
        vn(0x30 + 0x18 * ch, ch=ch, rest=0.05)
    for ch in (0, 1):
        vn(0x30 + 0x18 * ch, ch=ch, off=True, rest=0.05)
    v.t += 0.2
KM(1)                                                       # Dual with the chase function, still in mono mode
v.dt1(PT + 40, [1], rest=0.3)                               # chase switch on (L_5848: chase_from_patch)
v.dt1(PT + 34, [1], rest=0.3)                               # chase mode ULL (L_5848: L_5D17)
vn(0x3C, rest=0.1); vn(0x40, rest=0.3)                      # two keys on one channel: the first one's off into the queue
vn(0x45, ch=7, rest=0.05)                                   # channel 8 = voice 7, then the VALUE keys' note on voice 7
v.press(UP, DOWN, step=0.3, hold=0.15)
vn(0x3C, off=True, rest=0.05); vn(0x40, off=True, rest=0.05); vn(0x45, ch=7, off=True, rest=2.0)
vcc(0x7F, 0, rest=0.3)                                      # Poly: L_5036 empties the queue
vn(0x3C, rest=1.0); vcc(0x7F, 0, rest=0.5)                  # Poly again: L_5071 with entries the chase clock has passed
vn(0x3C, off=True, rest=0.3)
vn(0x3C, rest=0.05)                                         # a key and the VALUE keys' note in the queue, then Poly (L_2DB9)
v.press(UP, step=0.1, hold=0.15)
vcc(0x7F, 0, rest=0.3); vn(0x3C, off=True, rest=0.5)
vn(0x3C, rest=0.05)                                         # the same, then a cursor key (L_2DDB)
v.press(UP, step=0.1, hold=0.15).press(RIGHT, step=0.5).press(EXIT, step=0.4)
vn(0x3C, off=True, rest=2.0)
v.dt1(PT + 34, [0], rest=0.3)                               # chase mode UL (L_2D34's other way)
vn(0x3C, rest=0.2); vn(0x3C, off=True, rest=2.0)
v.dt1(PT + 40, [0], rest=0.3)                               # chase off
KM(0)                                                       # Whole: a cursor key with IR_FE38.0 set (L:5D7B)
vn(0x3C, rest=0.2); v.press(RIGHT, step=0.5).press(EXIT, step=0.4); vn(0x3C, off=True, rest=0.3)
v.lines.append('%.2f %d %d 1.00' % ((v.t,) + UP))           # VALUE held while the cursor key comes (L:5E13)
v.t += 0.4
v.press(RIGHT, step=1.0).press(EXIT, step=0.4)
KM(3)                                                       # Separate: a held key, then Mono (L_5036 -> L_5D69: L:5E13)
vn(0x3C, rest=0.3); vcc(0x7E, 0, rest=0.4); vn(0x3C, off=True, rest=0.3)
KM(1)
v.press(MIDI, RIGHT, RIGHT, RIGHT, UP, DOWN)                # Omni on and off in mono mode
v.press(LEFT, LEFT, UP, UP, DOWN, DOWN)                     # Control G.CH, MdeOFF (in mono mode), back
v.press(LEFT, UP, DOWN, RIGHT, RIGHT, UP, DOWN, RIGHT, UP, DOWN)   # MIDICH (the controller resets), SepCH, Omni
v.press(SCR_R, SCR_R, DOWN, UP, EXIT, EXIT)                 # MIDI-3: Hold off and on
v.out('voices', 'every key mode in the three assignment tables, 17 keys, a key twice, hold and all notes off '
      'in Whole, portamento with every voice held, the split point, chase with mono mode and the VALUE keys\' note, '
      'the MIDI settings')
