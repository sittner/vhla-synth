#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Play a two-part song on the full design's board (the D-550's firmware on the FPGA) over MIDI: not a gate, a listening test.

The D-550 is monotimbral, so two parts of a Standard MIDI File share the one tone by program changes: the lead part
(default: channel 5 of the --smf file, whose default is a song file outside the public tree, on
patch I-72 Syn Marimba) has priority, the pad part (default:
channel 1 on patch I-55 Stereo Polysynth) plays in between. Around every lead phrase:

    pad notes off -> program change to the lead patch -> (lead time) -> the phrase -> (tail) ->
    program change to the pad patch -> (lead time) -> the pad notes that are held at that moment start again

Pad notes that would start inside a lead window are not played at their own time; those of them still held when the
window ends start at its end (--no-retrigger: they are dropped). Only notes are sent (no controllers, no pitch bend).

    python3 hdl/vhla_synth/tools/s5song.py --port /dev/ttyUSB0                 # the whole song from its first note
    python3 hdl/vhla_synth/tools/s5song.py --port /dev/ttyUSB0 --start 10 --length 60
    python3 hdl/vhla_synth/tools/s5song.py --dry                               # the schedule only, no board
    python3 hdl/vhla_synth/tools/s5song.py --port /dev/ttyUSB0 --only lead     # one part alone (lead | pad)
    python3 hdl/vhla_synth/tools/s5song.py --port /dev/ttyUSB0 --dbg /dev/ttyUSB1 --capture song.dbg \
        --stop-on-hang                                                      # the song with the debug stream recorded

With --dbg the debug stream (J9-5, 921 600 baud) is recorded into --capture (raw bytes, as s5dbg.py reads them) from
before the first message until the end; the player then prints whether the firmware kept writing. The firmware writes
the LA32 in every pass of its main loop (the voice update rewrites the 32 PITCH words: one pass is 7.8 - 12.8 ms,
docs/firmware.md "The main loop"), so a second without any firmware write record (LA32, RVW, CHO, LCD, P0, NV, MTX) is
about a hundred passes missed: "hung". --stop-on-hang ends the song there and keeps the file; the last line then says
"s5song: HUNG at ... s" (else "s5song: SURVIVED: the firmware wrote until the end"). The verdict counts record headers
in the raw bytes (a damaged byte can at most move it by a record); judge the file with s5dbg.py / s5board.py.

Patches are the firmware's internal patch numbers 0-63 as the program change byte (bank * 8 + number, both from 0:
I-55 = 36, I-72 = 49); the tone RAM is the flash's factory image. Ctrl-C stops and sends all notes off.
"""
import argparse
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import smf  # noqa: E402


def notes(ev, ch):
    """[(on, off, key, velocity)] of one channel (1-16), sorted by on"""
    on, out = {}, []
    for t, _, b in ev:
        if b[0] & 0x0F != ch - 1:
            continue
        k = b[0] & 0xF0
        if k == 0x90 and b[2]:
            if b[1] in on:                               # the same key again: the first one ends here
                out.append((on[b[1]][0], t, b[1], on[b[1]][1]))
            on[b[1]] = (t, b[2])
        elif k in (0x80, 0x90) and b[1] in on:
            o = on.pop(b[1])
            out.append((o[0], t, b[1], o[1]))
    return sorted(out)


def phrases(ns, gap):
    out = []
    for a, b, _, _ in ns:
        if out and a - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def schedule(lead, pad, a):
    """[(time, bytes, text)]: the two parts on channel 1 with the program changes"""
    ev = []
    def pc(t, p, what):
        ev.append((t, 1, bytes([0xC0, p]), f'program change {p} ({what})'))
    def on(t, k, v):
        ev.append((t, 2, bytes([0x90, k, v]), ''))
    def off(t, k):
        ev.append((t, 0, bytes([0x80, k, 0x40]), ''))
    wins = []                                            # the lead's windows: [pad off, lead patch ... pad patch, pad on]
    if a.only != 'pad':
        for x, y in phrases(lead, a.gap):
            w = [x - a.lead, y + a.tail + a.lead]
            if wins and w[0] < wins[-1][1] + a.min_pad:  # too little room for the pad in between: one window
                wins[-1][1] = w[1]
            else:
                wins.append(w)
    first = min([n[0] for n in lead + pad] or [0.0])
    if a.only == 'lead':
        pc(first - a.lead, a.lead_patch, 'lead')
    else:
        pc(first - a.lead - 0.01, a.pad_patch, 'pad')
    if a.only != 'pad':
        for x, y, k, v in lead:
            on(x, k, v); off(y, k)
    if a.only != 'lead':
        for w0, w1 in wins:
            pc(w0, a.lead_patch, 'lead')
            pc(w1 - a.lead, a.pad_patch, 'pad')
        for x, y, k, v in pad:
            w = next((w for w in wins if x < w[1] and y > w[0]), None)
            if w is None:
                on(x, k, v); off(y, k)
            elif x < w[0]:                               # sounding when the window starts: ends there
                on(x, k, v); off(w[0] - 0.005, k)
                if y > w[1] + a.min_note and not a.no_retrigger:
                    on(w[1], k, v); off(y, k)
            elif y > w[1] + a.min_note and not a.no_retrigger:
                on(w[1], k, v); off(y, k)                # started inside: starts at the window's end
    ev.sort(key=lambda e: (e[0], e[1]))
    return [(t, b, s) for t, _, b, s in ev], wins


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--smf', default=os.path.join(ROOT, 'assets', 'midi', 'toto-africa.mid'))
    ap.add_argument('--port', help='the MIDI adapter (31 250 baud); without it or with --dry only the schedule')
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--lead-channel', type=int, default=5)
    ap.add_argument('--pad-channel', type=int, default=1)
    ap.add_argument('--lead-patch', type=int, default=49, help='program change byte, I-72 Syn Marimba')
    ap.add_argument('--pad-patch', type=int, default=36, help='program change byte, I-55 Stereo Polysynth')
    ap.add_argument('--only', choices=('lead', 'pad'))
    ap.add_argument('--start', type=float, help='seconds into the file (default: its first note of the two parts)')
    ap.add_argument('--length', type=float)
    ap.add_argument('--lead', type=float, default=0.35, help='seconds between a program change and the next note')
    ap.add_argument('--tail', type=float, default=0.30, help="seconds of the lead's release before the pad's patch")
    ap.add_argument('--gap', type=float, default=1.0, help='lead notes closer than this are one phrase')
    ap.add_argument('--min-pad', type=float, default=1.0, help='windows with less pad time between them are joined')
    ap.add_argument('--min-note', type=float, default=0.15, help='a pad note shorter than this behind a window is dropped')
    ap.add_argument('--no-retrigger', action='store_true')
    ap.add_argument('--dbg', help='the debug adapter (J9-5, 921 600 baud): record the stream')
    ap.add_argument('--capture', help='the file the debug stream is written to (with --dbg)')
    ap.add_argument('--stop-on-hang', action='store_true', help='end the song when the firmware has written nothing for 1 s')
    a = ap.parse_args()
    _, div, tracks = smf.read(a.smf)
    ev = smf.timed(div, tracks)
    lead, pad = notes(ev, a.lead_channel), notes(ev, a.pad_channel)
    t0 = a.start if a.start is not None else min([n[0] for n in lead + pad] or [0.0])
    t1 = t0 + a.length if a.length else float('inf')
    cut = lambda ns: [(x, min(y, t1), k, v) for x, y, k, v in ns if t0 <= x < t1]
    lead, pad = cut(lead), cut(pad)
    sch, wins = schedule(lead, pad, a)
    if not sch:
        sys.exit('s5song: no notes in that range')
    base = sch[0][0]
    n_on = sum(1 for _, b, _ in sch if b[0] == 0x90)
    print(f's5song: {os.path.basename(a.smf)} from {t0:.1f} s: lead channel {a.lead_channel} {len(lead)} notes on patch '
          f'{a.lead_patch}, pad channel {a.pad_channel} {len(pad)} notes on patch {a.pad_patch}; {len(wins)} lead windows, '
          f'{n_on} note-ons sent, {sch[-1][0] - base:.1f} s')
    for w0, w1 in wins:
        print(f'  lead window {w0 - base:6.1f} - {w1 - base:6.1f} s')
    if a.dry or not a.port:
        return 0
    import serial
    if a.dbg and not a.capture:
        sys.exit('s5song: --dbg needs --capture FILE')
    rec = Recorder(a.dbg, a.capture) if a.dbg else None
    m = serial.Serial(a.port, 31250)
    start = time.time()
    hung = None
    try:
        for t, b, s in sch:
            d = (t - base) - (time.time() - start)
            while d > 0:
                time.sleep(min(d, 0.1))
                if rec and rec.silent() >= HANG_S and hung is None:
                    hung = time.time() - start - rec.silent()
                    print(f's5song: no firmware write for {HANG_S:.0f} s (the last {hung:.2f} s into the song)', flush=True)
                if hung is not None and a.stop_on_hang:
                    break
                d = (t - base) - (time.time() - start)
            if hung is not None and a.stop_on_hang:
                break
            m.write(b)
            if s:
                print(f'  {t - base:6.1f} s {s}', flush=True)
        time.sleep(2.0)
    except KeyboardInterrupt:
        print('s5song: stopped')
    finally:
        m.write(bytes([0xB0, 0x7B, 0x00]))               # all notes off
        m.flush(); m.close()
        if rec:
            time.sleep(0.5)
            if hung is None and rec.silent() >= HANG_S:
                hung = time.time() - start - rec.silent()
            n = rec.stop()
            print(f's5song: {n} debug bytes in {a.capture}')
            if hung is not None:
                print(f's5song: HUNG at {hung:.2f} s into the song (no firmware write record since)')
            elif rec.writes == 0:
                print('s5song: no firmware write record at all: the debug adapter, its port or the wiring to J9-5')
            else:
                print('s5song: SURVIVED: the firmware wrote until the end')
    return 0 if hung is None else 3


HANG_S = 1.0                                             # the hang detector's time (the module docstring)
FW_KINDS = {2, 3, 4, 5, 6, 7, 9}                        # s5dbg.TYPES: LA32, RVW, CHO, LCD, P0, NV, MTX


class Recorder:
    """the debug stream into a file, and the time of the last firmware write record (a header byte: bit 7 set,
    the type in bits 6-3)"""
    def __init__(self, port, path):
        import serial
        import threading
        self.f = open(path, 'wb')
        self.s = serial.Serial(port, 921600, timeout=0.05)
        self.s.reset_input_buffer()
        self.last = time.time()
        self.writes = 0
        self.n = 0
        self.run = True
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def loop(self):
        while self.run:
            b = self.s.read(65536)
            if not b:
                continue
            self.f.write(b)
            self.n += len(b)
            k = sum(1 for x in b if x & 0x80 and (x >> 3) & 15 in FW_KINDS)
            if k:
                self.writes += k
                self.last = time.time()

    def silent(self):
        return time.time() - self.last

    def stop(self):
        self.run = False
        self.th.join()
        self.s.close()
        self.f.close()
        return self.n


if __name__ == '__main__':
    sys.exit(main())
