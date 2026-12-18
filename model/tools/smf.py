#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal Standard MIDI File reader (formats 0/1, tempo map) and converter to the emulator's --midi-in script.

  smf.py info FILE.mid                      tracks, channels, programs, note counts, length
  smf.py script FILE.mid -o out.txt [--channels 1,2] [--to 1] [--start T] [--offset S] [--transpose N] [--patch P.syx]
      events of the selected channels (1-16, default all), remapped to channel --to (the D-550's basic channel), note/
      controller/pitch-bend/aftertouch only, times shifted by --offset seconds (boot time of the emulator), from --start s
"""
import argparse, struct, sys

def read(path):
    d = open(path, 'rb').read()
    if d[:4] != b'MThd': sys.exit('not a MIDI file')
    fmt, ntr, div = struct.unpack('>HHH', d[8:14])
    if div & 0x8000: sys.exit('SMPTE time division not supported')
    pos = 8 + struct.unpack('>I', d[4:8])[0]
    tracks = []
    for _ in range(ntr):
        assert d[pos:pos + 4] == b'MTrk'
        n = struct.unpack('>I', d[pos + 4:pos + 8])[0]; t = d[pos + 8:pos + 8 + n]; pos += 8 + n
        ev, i, tick, run = [], 0, 0, 0
        def vlq():
            nonlocal i
            v = 0
            while True:
                b = t[i]; i += 1; v = v << 7 | b & 0x7f
                if not b & 0x80: return v
        while i < len(t):
            tick += vlq(); st = t[i]
            if st == 0xff:
                typ = t[i + 1]; i += 2; ln = vlq(); data = t[i:i + ln]; i += ln
                ev.append((tick, 'meta', typ, data))
                if typ == 0x2f: break
            elif st in (0xf0, 0xf7):
                i += 1; ln = vlq(); i += ln               # sysex dropped (GM resets etc. are not for the D-550)
            else:
                if st & 0x80: run = st; i += 1
                n = 1 if run & 0xf0 in (0xc0, 0xd0) else 2
                ev.append((tick, 'msg', run, bytes(t[i:i + n]))); i += n
        tracks.append(ev)
    return fmt, div, tracks

def timed(div, tracks):
    """all channel messages as (seconds, track, bytes), using the tempo map"""
    tempos = sorted((tk, int.from_bytes(dt, 'big')) for tr in tracks for tk, k, typ, dt in tr if k == 'meta' and typ == 0x51)
    def sec(tick):
        s, last, us = 0.0, 0, 500000
        for tk, t in tempos:
            if tk >= tick: break
            s += (tk - last) * us / div / 1e6; last, us = tk, t
        return s + (tick - last) * us / div / 1e6
    out = [(sec(tk), n, bytes([st]) + dt) for n, tr in enumerate(tracks) for tk, k, st, dt in tr if k == 'msg']
    return sorted(out, key=lambda e: e[0])

def names(tracks):
    return [next((dt.decode('latin1') for _, k, typ, dt in tr if k == 'meta' and typ == 3), '') for tr in tracks]

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest='cmd', required=True)
    i = sp.add_parser('info'); i.add_argument('file')
    s = sp.add_parser('script'); s.add_argument('file'); s.add_argument('-o', required=True)
    s.add_argument('--channels', default=''); s.add_argument('--to', type=int, default=1); s.add_argument('--start', type=float, default=0)
    s.add_argument('--length', type=float, default=1e9); s.add_argument('--offset', type=float, default=3.0)
    s.add_argument('--transpose', type=int, default=0); s.add_argument('--patch', default='')
    a = ap.parse_args()
    fmt, div, tracks = read(a.file); ev = timed(div, tracks)
    if a.cmd == 'info':
        nm = names(tracks); print(f'format {fmt}, {len(tracks)} tracks, length {ev[-1][0]:.1f} s')
        st = {}
        for t, n, b in ev:
            c = (b[0] & 15) + 1; d = st.setdefault(c, {'notes': 0, 'prog': set(), 'tracks': set(), 'lo': 127, 'hi': 0})
            d['tracks'].add(n)
            if b[0] & 0xf0 == 0x90 and b[2]: d['notes'] += 1; d['lo'] = min(d['lo'], b[1]); d['hi'] = max(d['hi'], b[1])
            if b[0] & 0xf0 == 0xc0: d['prog'].add(b[1] + 1)
        for c, d in sorted(st.items()):
            print(f'  ch {c:2d}: {d["notes"]:5d} notes, range {d["lo"]}-{d["hi"]}, GM programs {sorted(d["prog"])}, tracks {[f"{k} {nm[k]!r}" for k in sorted(d["tracks"])]}')
    else:
        chans = {int(c) for c in a.channels.split(',') if c} or set(range(1, 17))
        with open(a.o, 'w') as f:
            f.write(f'{a.offset - 1.5:.6f} b{a.to - 1:x} 7b 00\n')
            if a.patch: f.write(f'{a.offset - 1.0:.6f} @{a.patch} 50\n')
            for t, n, b in ev:
                if not (a.start <= t < a.start + a.length) or (b[0] & 15) + 1 not in chans: continue
                k = b[0] & 0xf0
                if k not in (0x80, 0x90, 0xa0, 0xb0, 0xd0, 0xe0): continue    # no program changes (the patch is fixed)
                if k == 0xb0 and b[1] not in (1, 7, 11, 64, 0x7b): continue     # mod, volume, expression, hold, all off
                b = bytearray(b); b[0] = k | (a.to - 1)
                if k in (0x80, 0x90, 0xa0): b[1] = max(0, min(127, b[1] + a.transpose))
                f.write(f'{t - a.start + a.offset:.6f} {bytes(b).hex(" ")}\n')
            f.write(f'{a.offset + min(a.length, ev[-1][0] - a.start) + 0.01:.6f} b{a.to - 1:x} 7b 00\n')
