#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The scope (an Agilent/Keysight MSO-X 3000, scope.py) on the D-550's chips: logic-bus decoding of the chorus delay RAM
(IC7 HM6264, docs/mb87137.md "Delay memory bus") and of the reverb DRAM.

`MSO()` is scope.py's Scope (the bench host's scope through its relay; `MSO('/dev/usbtmc0')` a device of this machine)
with the set-up and the capture of the chorus bus.

Probe setup (chorus RAM): D0 = /WE (pin 27), D1 = /OE (22), D2 = /CS1 (20), D3-D15 = A0-A12 (10 9 8 7 6 5 4 3 25 24 21 23 2),
CH1 = IC9 pin 20 (32 kHz sample sync), TTL thresholds.

  mso.py idn | err                the scope's identity / the oldest entry of its error queue (as scope.py)
  mso.py relay                    (on the bench host) scope.py's relay
  mso.py setup                    configure channels, thresholds, trigger (the sync channel, MSO_TRIG, default CH2, rising), 20 us/div
  mso.py slots [--json out]       capture and print the per-frame slot table (op, line, byte, delay)
  mso.py reverb [--json out]      reverb DRAM (IC1 MB81416: D0 /RAS (5), D1 /CAS (16), D2 /WE (4), D3 /OE (1), D4-D11 A0-A7
                                  (14 13 12 11 8 7 6 10), D12-D15 DQ1-4 (2 3 15 17)): memory op and cell per program step
                                  (step = slot - 2; cell = (column >> 1 & 0x3F) << 8 | row; the row counts up by one per frame)
  mso.py lines                    data probing (D4-D15 = DQ of three chips): toggle count and identical-line check per channel
  mso.py activity [--json out]    reverb DRAM, same probes: per step the share of negative values (top nibble < 8) and the number
                                  of distinct nibbles over 6 captures of 10 ms; a step "carries signal" when 0.05 < share < 0.95
                                  (play a loud held chord first; docs/mb87126.md "Custom programs in RAM")
"""
import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.append(cpuroot.cpu('model', 'tools'))         # scope.py, the CPU side's
from scope import Scope, relay  # noqa: F401,E402  (relay: `mso.py relay` is scope.py's)


class MSO(Scope):
    """the scope with the chorus bus's set-up and capture"""

    def setup(self, scale=20e-6, pos=90e-6, trig=None):
        """trig = the analog channel with the 32 kHz sync (IC9 pin 20; default MSO_TRIG, else 2, the channel the sync is wired to);
        the other analog channels are switched off"""
        if trig is None: trig = int(os.environ.get('MSO_TRIG', 2))
        for i in range(16):
            self.w(f':DIGital{i}:DISPlay ON')
        for c in (':POD1:THReshold TTL', ':POD2:THReshold TTL', f':CHANnel{trig}:DISPlay ON', f':CHANnel{trig}:SCALe 2',
                  f':CHANnel{trig}:OFFSet 5', ':TRIGger:MODE EDGE', f':TRIGger:EDGE:SOURce CHANnel{trig}', ':TRIGger:EDGE:LEVel 1.5',
                  ':TRIGger:EDGE:SLOPe POSitive', f':TIMebase:SCALe {scale}', f':TIMebase:POSition {pos}'):
            self.w(c)
        for c in (1, 2, 3, 4):
            if c != trig: self.w(f':CHANnel{c}:DISPlay OFF')

    def capture(self, period=31.248e-6):
        """digitize once: 16-bit logic word per sample, its time base, and the sync edge times (s). Only the logic pods are
        downloaded: the trigger (the 32 kHz sync rising) is t = 0 and the edges follow every period. Downloading the analog
        record as well hung the USB link (protocol error, only a scope reboot recovers)."""
        self.w(':SINGle')
        time.sleep(0.5)
        while int(self.q(':OPERegister:CONDition?')) & 8:
            time.sleep(0.2)
        p1, xi, xo, _ = self.wave('POD1')
        time.sleep(0.3)
        p2, _, _, _ = self.wave('POD2')
        sync = np.arange(0.0, xo + len(p1) * xi, period)
        return p1.astype(np.uint32) | (p2.astype(np.uint32) << 8), xi, xo, sync


def cycles(v, xi, xo):
    """one entry per /CS1 low interval: (time s, op 'R'/'W'/'-', address from the middle half)"""
    we, oe, cs, addr = v & 1, (v >> 1) & 1, (v >> 2) & 1, (v >> 3) & 0x1fff
    d = np.diff(cs.astype(int))
    lo, hi = np.flatnonzero(d == -1) + 1, np.flatnonzero(d == 1) + 1
    out = []
    for a in lo:
        b = hi[hi > a]
        if not len(b):
            break
        b = b[0]
        seg = addr[a + (b - a) // 4:b - (b - a) // 4] if b - a > 4 else addr[a:b]
        vals, cnt = np.unique(seg, return_counts=True)
        op = 'W' if we[a:b].min() == 0 else 'R' if oe[a:b].min() == 0 else '-'
        out.append((a * xi + xo, op, int(vals[np.argmax(cnt)])))
    return out


def slots(m):
    v, xi, xo, sync = m.capture()
    cy = cycles(v, xi, xo)
    frames = []
    for k in range(len(sync) - 1):
        fr = [c for c in cy if sync[k] <= c[0] < sync[k + 1]]
        if len(fr) != 40:
            continue
        wg = min(c[2] for c in fr if c[1] == 'W') & ~7          # write group of this frame (8 bytes, moves down by 8)
        frames.append([dict(slot=i, t_us=round((c[0] - sync[k]) * 1e6, 2), op=c[1], addr=c[2], line=(c[2] >> 1) & 3,
                            byte=c[2] & 1, delay=((c[2] & ~7) - wg) % 8192 // 8) for i, c in enumerate(fr)])
    return frames


def dram_steps(m):
    """one frame of the reverb DRAM: {step: (op, cell)}; slot = 31.25 us / 128 after the sync edge, step = slot - 2"""
    m.w(':ACQuire:MODE RTIMe'); m.w(':TIMebase:SCALe 20E-6'); m.w(':TIMebase:POSition 90E-6')   # 1 ns resolution
    v, xi, xo, sync = m.capture()
    lat = max(1, int(round(3e-9 / xi)))                  # sample the address 3 ns after the strobe edge
    ras, cas, we = v & 1, (v >> 1) & 1, (v >> 2) & 1
    adr = (v >> 4) & 0xff
    rf = np.flatnonzero(np.diff(ras.astype(int)) == -1) + 1
    cf = np.flatnonzero(np.diff(cas.astype(int)) == -1) + 1
    out = {}
    for i in cf:
        r = rf[rf < i]
        if not len(r) or ras[r[-1]:i].max() == 1:
            continue
        t = i * xi + xo
        if not sync[0] <= t < sync[1]:
            continue
        slot = int(round((t - sync[0]) / (31.25e-6 / 128)))
        if i + lat >= len(v):
            break
        out[(slot - 2) % 128] = ('W' if we[i + lat] == 0 else 'R', ((int(adr[i + lat]) >> 1) & 0x3f) << 8 | int(adr[r[-1] + lat]))
    return out


def dram_cycles(v, xi, xo, lat=3):
    """reverb DRAM: per /CAS falling edge (time s, op W/R/-, row, column, data nibble, RAS index); lat = samples after the strobe"""
    ras, cas, we, oe = v & 1, (v >> 1) & 1, (v >> 2) & 1, (v >> 3) & 1
    adr, dq = (v >> 4) & 0xff, (v >> 12) & 0xf
    rf = np.flatnonzero(np.diff(ras.astype(int)) == -1) + 1
    cf = np.flatnonzero(np.diff(cas.astype(int)) == -1) + 1
    cr = np.flatnonzero(np.diff(cas.astype(int)) == 1) + 1
    out = []
    for i in cf:
        if i + lat >= len(v) - 1:
            break
        r = rf[rf < i]
        if not len(r):
            continue
        r = r[-1]
        if ras[r:i].max() == 1:                  # RAS went high in between: refresh
            continue
        e = cr[cr > i]
        e = e[0] if len(e) else min(i + 20, len(v) - 1)
        op = 'W' if we[i + lat] == 0 else ('R' if oe[i:e].min() == 0 else '-')
        d = int(dq[e - 2]) if op == 'R' else int(dq[i + lat])
        out.append((i * xi + xo, op, int(adr[r + lat]), int(adr[i + lat]), d, len(rf[rf <= r])))
    return out


def dram_data(v, xi, xo, sync, lat=3):
    """reverb DRAM data probing (D0-D3 = IC1 /RAS /CAS /WE /OE, D4-D15 = the DQ1-4 of three chips): per access
    (step, op W/R, [nibble D4-D7, nibble D8-D11, nibble D12-D15]); a write is sampled lat samples after /CAS falls, a read just
    before /CAS rises. The step comes from the slot after the sync edge (31.25 us / 128 per slot, step = slot - 2)."""
    ras, cas, we, oe = v & 1, (v >> 1) & 1, (v >> 2) & 1, (v >> 3) & 1
    rf = np.flatnonzero(np.diff(ras.astype(int)) == -1) + 1
    cf = np.flatnonzero(np.diff(cas.astype(int)) == -1) + 1
    cr = np.flatnonzero(np.diff(cas.astype(int)) == 1) + 1
    slot = 31.25e-6 / 128
    out = []
    for i in cf:
        r = rf[rf < i]
        if not len(r) or ras[r[-1]:i].max() == 1 or i + lat >= len(v) - 1:
            continue
        e = cr[cr > i]
        if not len(e):
            break
        e = e[0]
        w = we[i + lat] == 0
        if not w and oe[i:e].min() != 0:
            continue
        d = int(v[i + lat] if w else v[e - 2])
        t = i * xi + xo
        k = np.searchsorted(sync, t) - 1
        if k < 0 or k >= len(sync) - 1:
            continue
        st = (int(round((t - sync[k]) / slot)) - 2) % 128
        out.append((k, st, 'W' if w else 'R', [(d >> 4) & 15, (d >> 8) & 15, (d >> 12) & 15]))
    return out


STEP_TIMING = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'reverb_step_timing.json')   # {step: (/CAS fall s, op)}


def dram_data_sf(v, xi, xo, sync, shift=0.0, table=STEP_TIMING, drift=0.26e-9, wr=48e-9, rd=64e-9):
    """strobe-free decoding of the reverb DRAM data (all 16 channels on DQ lines): {(frame, step): 16-bit word D15..D0} sampled at
    fixed offsets after the sync: the /CAS fall of each step (reverb_step_timing.json, measured with the strobes 2026-11-12) + 48 ns for a
    write, + 64 ns for a read (/CAS is low for 96 ns), the frame drift (0.26 ns per frame against the 31.248 us period) and a global
    shift. Matched the strobe-based decode in every access, also with the sampling point moved by +-16 ns."""
    tab = {int(k, 16): (off, op) for k, (off, op) in json.load(open(table)).items()}
    out = {}
    for k in range(len(sync) - 1):
        for st, (off, op) in tab.items():
            i = int(round((sync[k] + k * drift + off + shift + (wr if op == 'W' else rd) - xo) / xi))
            if 0 <= i < len(v):
                out[(k, st)] = int(v[i])
    return out


def dram_word(x):
    """final probing (D0-D3 = IC3, D4-D7 = IC4, D8-D11 = IC5, D12-D15 = IC6, DQ1..DQ4 each): the low 16 bits of the 21-bit word,
    two's complement-like with bit 15 = sign when the level is low enough (IC1/IC2 then hold only sign copies; docs/mb87126.md)"""
    return ((x & 15) << 12) | (((x >> 4) & 15) << 8) | (((x >> 8) & 15) << 4) | ((x >> 12) & 15)


def dram_activity(m, grabs=6):
    """{step: (share of negative values, number of distinct nibbles)} over several 2 ms captures (200 us/div)"""
    slot = 31.25e-6 / 128
    vals = {}
    for g in range(grabs):
        m.w(':ACQuire:MODE RTIMe'); m.w(':TIMebase:SCALe 200E-6'); m.w(':TIMebase:POSition 990E-6')
        v, xi, xo, sync = m.capture()
        for c in dram_cycles(v, xi, xo):
            k = np.searchsorted(sync, c[0]) - 1
            if k < 0 or k >= len(sync) - 1:
                continue
            st = (int(round((c[0] - sync[k]) / slot)) - 2) % 128
            vals.setdefault(st, []).append(c[4])
    return {st: (float(np.mean(np.array(x) < 8)), len(set(x))) for st, x in vals.items()}


def main():
    if sys.argv[1:] == ['relay']:
        return relay()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['idn', 'err', 'setup', 'slots', 'reverb', 'activity', 'lines'])
    ap.add_argument('--json')
    ap.add_argument('--dev', help='a USBTMC device of this machine (default: the bench host\'s scope)')
    a = ap.parse_args()
    m = MSO(a.dev)
    if a.cmd in ('idn', 'err'):
        print(m.q('*IDN?' if a.cmd == 'idn' else ':SYSTem:ERRor?'))
        return
    if a.cmd == 'setup':
        m.setup()
        print(m.q(':SYSTem:ERRor?'))
        return
    if a.cmd == 'lines':
        m.w(':ACQuire:MODE RTIMe'); m.w(':TIMebase:SCALe 200E-6'); m.w(':TIMebase:POSition 990E-6')
        v, xi, xo, sync = m.capture()
        acc = dram_data(v, xi, xo, sync)
        print(f'{len(v)} samples, {xi * 1e9:.2f} ns; {len(acc)} accesses decoded ({sum(1 for a in acc if a[2] == "W")} writes)')
        bits = np.array([[(a[3][b // 4] >> (b % 4)) & 1 for b in range(12)] for a in acc])
        for ch in range(16):
            x = (v >> ch) & 1
            extra = ''
            if ch >= 4 and len(bits):
                col = bits[:, ch - 4]
                same = [c2 for c2 in range(4, 16) if c2 != ch and np.array_equal(col, bits[:, c2 - 4])]
                extra = f'  sampled ones {col.mean():.2f}' + (f'  IDENTICAL to D{same}' if same else '')
            print(f'D{ch:<2d} edges {int(np.sum(np.diff(x.astype(int)) != 0)):6d}  high {x.mean():.2f}{extra}')
        return
    if a.cmd == 'activity':
        act = dram_activity(m)
        print('steps with signal:', ' '.join(f'{k:02X}' for k, (neg, nv) in sorted(act.items()) if 0.05 < neg < 0.95))
        if a.json:
            json.dump({f'{k:02X}': v for k, v in act.items()}, open(a.json, 'w'))
        return
    if a.cmd == 'reverb':
        st = dram_steps(m)
        for k in sorted(st):
            print(f'step {k:02X}: {st[k][0]} cell {st[k][1]:5d}')
        if a.json:
            json.dump(st, open(a.json, 'w'))
        return
    frames = slots(m)
    if not frames:
        sys.exit('no complete frame (40 cycles) found')
    for s in frames[0]:
        print(f'{s["slot"]:3d} {s["t_us"]:6.2f} us  {s["op"]}  line {s["line"]} byte {s["byte"]}  delay ' +
              ' '.join(f'{f[s["slot"]]["delay"]:4d}' for f in frames[:6]))
    if a.json:
        json.dump(frames, open(a.json, 'w'))


if __name__ == '__main__':
    main()
