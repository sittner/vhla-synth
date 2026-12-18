#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reverb type programs of the D-550 (MB87126 reverb chip), from the firmware EPROM and a bulk dump.

Types 1-16: EPROM table at 0x9668, 188 bytes (94 little-endian words) per type.
Types 17-32: RAM, sent in a D-50 bulk dump after the 64 patches (address 0x00F000 in the 7-bit-packed
address space, 16 x 376 bytes, each byte as two nibbles, low nibble first).

A record holds word1 (14-bit memory address, relative to the chip's moving pointer) of 39 program steps, then
word2 (coefficient: bits 13-12 exponent e, bits 11-0 signed mantissa m, value m * 4^(e-1) / 2048) of 55 steps.
The other 34 of the 128 steps are the dry path (partial levels, volume, EQ, dry level after the chorus).
See docs/mb87126.md ("Reverb programs").

  reverbprog.py --eprom EPROM.bin [--dump BANK.syx] [--type N] [--raw]

EPROM.bin: the D-550 EPROM v1.02 (your own dump; not in git); BANK.syx: a bulk dump of a patch bank.
"""
import argparse

W1_STEPS = [0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x09, 0x0A, 0x0B, 0x0C, 0x0E, 0x10, 0x15, 0x17, 0x1B, 0x26,
            0x28, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3D, 0x41, 0x42, 0x44, 0x48, 0x4A, 0x4B, 0x4E, 0x51, 0x52,
            0x54, 0x59, 0x60, 0x77, 0x78]
W2_STEPS = [0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x12, 0x13, 0x16,
            0x19, 0x1D, 0x2D, 0x2F, 0x38, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x42, 0x43, 0x44, 0x45, 0x46,
            0x47, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x5A,
            0x5B, 0x5E, 0x7A, 0x7D]
ROM_TABLE, REC = 0x9668, 188


def coef(w):
    e = (w >> 12) & 3
    m = w & 0xfff
    m = m - 4096 if m & 0x800 else m
    return m * 4 ** (e - 1) / 2048


def records(eprom, dump=None):
    rom = open(eprom, 'rb').read()
    recs = [rom[ROM_TABLE + REC * t:ROM_TABLE + REC * (t + 1)] for t in range(16)]
    if dump:
        d = open(dump, 'rb').read()
        mem, i = {}, 0
        while (s := d.find(b'\xf0', i)) >= 0:
            e = d.find(b'\xf7', s)
            m = d[s:e + 1]
            i = e + 1
            if len(m) > 10 and m[1] == 0x41 and m[3] == 0x14 and m[4] == 0x12:
                a = m[5] << 14 | m[6] << 7 | m[7]
                for k, b in enumerate(m[8:-2]):
                    mem[a + k] = b
        if all(a in mem for a in range(0x00F000, 0x010780)):
            raw = bytes(mem[a] for a in range(0x00F000, 0x010780))
            dec = bytes((raw[2 * j + 1] << 4 | raw[2 * j]) & 0xff for j in range(len(raw) // 2))
            recs += [dec[REC * t:REC * (t + 1)] for t in range(16)]
    return recs


def program(rec):
    """step -> (word1 or None, word2 or None) for the type-dependent steps"""
    w = [rec[2 * k] | rec[2 * k + 1] << 8 for k in range(94)]
    p = {}
    for k, s in enumerate(W1_STEPS):
        p.setdefault(s, [None, None])[0] = w[k] & 0x3fff
    for k, s in enumerate(W2_STEPS):
        p.setdefault(s, [None, None])[1] = w[39 + k] & 0x3fff
    return p


def layout(p):
    a = lambda s: p[s][0]
    c = lambda s: coef(p[s][1])
    ends = [a(s) for s in (0x41, 0x42, 0x44, 0x4B, 0x4E, 0x01)]
    starts = [a(0x3D)] + ends[:-1]
    mids = [a(s) for s in (0x52, 0x3A, 0x39, 0x3B, 0x38, 0x77)]
    ap_b = [a(s) for s in (0x03, 0x06, 0x0A, 0x0E, 0x15)]
    w_in = a(0x02)
    in_taps = sorted({(w_in - a(s)) % 16384 if w_in >= a(s) else -((a(s) - w_in) % 16384)
                      for s in (0x36, 0x28, 0x26, 0x17, 0x0B, 0x07, 0x04, 0x78)})
    return dict(
        combs=[e - b for b, e in zip(starts, ends)],
        mid=all(abs((m - b) - (e - m)) <= 1 for b, e, m in zip(starts, ends, mids)),
        allpass=[y - x for x, y in zip(ap_b[:-1], ap_b[1:])],
        input_write=w_in, input_taps=in_taps,
        feedback=[round(c(s), 4) for s in (0x3B, 0x3C, 0x3D, 0x3E, 0x47, 0x4B, 0x4C, 0x55, 0x56, 0x7A)],
        damping=[round(c(s), 4) for s in (0x43, 0x44, 0x4A, 0x4E, 0x53, 0x5B)],
        allpass_g=round(c(0x0A), 4))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--eprom', required=True)
    ap.add_argument('--dump', help='bulk dump with the reverb data of types 17-32')
    ap.add_argument('--type', type=int, help='1-32')
    ap.add_argument('--raw', action='store_true', help='print all steps of the record')
    a = ap.parse_args()
    recs = records(a.eprom, a.dump)
    sel = [a.type - 1] if a.type else range(len(recs))
    for t in sel:
        p = program(recs[t])
        if a.raw:
            print(f'type {t + 1}:')
            for s in sorted(p):
                w1, w2 = p[s]
                print(f'  step {s:02X}: ' + (f'addr {w1:5d} ({w1:04X})  ' if w1 is not None else ' ' * 21) +
                      (f'coef {coef(w2):+9.4f} ({w2:04X})' if w2 is not None else ''))
            continue
        L = layout(p)
        print(f'type {t + 1:2d}: combs {L["combs"]} {"(mid taps)" if L["mid"] else ""} allpass {L["allpass"]} '
              f'g {L["allpass_g"]}\n          input write {L["input_write"]}, taps {L["input_taps"]}\n'
              f'          feedback {L["feedback"]}\n          damping {L["damping"]}')


if __name__ == '__main__':
    main()
