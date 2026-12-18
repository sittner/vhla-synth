#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""D-50/D-550 SysEx helpers.

  d50syx.py temp BANK.syx N -o out.syx [--dev 0]
      Extract patch N (0-63, i.e. 1-1 = 0) from a bulk dump (DT1 to 02 00 00 ...) and write it
      as DT1 messages to the temporary area 00 00 00 (accepted in play mode, unlike bulk addresses).
      --dry: chorus balance 0 (upper/lower common) and reverb balance 0 (patch common), for comparisons
      with the emulator, which has no chorus/reverb model yet.
      --flat-eq: low and high EQ gain 0 dB in both tones (the emulator has no EQ model yet).
      --set OFF=VAL (repeatable): set byte OFF (0-447, decimal) of the patch, e.g. partial mute
      (tone common +46: bit 0 = partial 1 on, bit 1 = partial 2 on) at 174 (upper) / 366 (lower).

Patch layout (448 bytes): upper partial 1, upper partial 2, upper common, lower partial 1,
lower partial 2, lower common, patch common (64 bytes each). Bulk memory starts at 02 00 00
with patch 1-1; 7-bit addresses, so byte offset o -> (o >> 14, (o >> 7) & 7F, o & 7F).
"""
import argparse
import sys

PATCH = 448
# offsets inside the 448-byte patch (MIDI implementation *4-4..*4-6)
UPPER_COMMON, LOWER_COMMON, PATCH_COMMON = 128, 320, 384
PARTIAL_MUTE = 46          # in a tone common block: bit 0 = partial 1 on, bit 1 = partial 2 on
LOW_EQ_GAIN, HIGH_EQ_GAIN = 38, 41   # in a tone common block, 12 = 0 dB
CHORUS_BALANCE = 45        # in a tone common block
REVERB_BALANCE = 31        # in the patch common block


def make_dry(data):
    data[UPPER_COMMON + CHORUS_BALANCE] = 0
    data[LOWER_COMMON + CHORUS_BALANCE] = 0
    data[PATCH_COMMON + REVERB_BALANCE] = 0


def messages(data):
    i = 0
    while (s := data.find(b'\xf0', i)) >= 0:
        e = data.find(b'\xf7', s)
        if e < 0:
            return
        yield data[s:e + 1]
        i = e + 1


def addr7(a):
    return a[0] << 14 | a[1] << 7 | a[2]


def bulk_memory(path):
    """Return {offset: byte} of DT1 data relative to 02 00 00."""
    mem = {}
    base = addr7(b'\x02\x00\x00')
    for m in messages(open(path, 'rb').read()):
        if len(m) < 10 or m[1] != 0x41 or m[3] != 0x14 or m[4] != 0x12:
            continue
        a = addr7(m[5:8]) - base
        body = m[8:-2]
        if (sum(m[5:-2]) + m[-2]) & 0x7f:
            sys.exit(f'checksum error in message at {m[5:8].hex()}')
        for i, b in enumerate(body):
            mem[a + i] = b
    return mem


def dt1(dev, address, body):
    a = bytes([address >> 14 & 0x7f, address >> 7 & 0x7f, address & 0x7f])
    payload = a + bytes(body)
    return bytes([0xf0, 0x41, dev, 0x14, 0x12]) + payload + bytes([-sum(payload) & 0x7f, 0xf7])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('temp')
    t.add_argument('bank')
    t.add_argument('n', type=int)
    t.add_argument('-o', '--out', required=True)
    t.add_argument('--dev', type=lambda x: int(x, 0), default=0)
    t.add_argument('--dry', action='store_true', help='chorus and reverb balance 0')
    t.add_argument('--flat-eq', action='store_true', help='EQ gains 0 dB in both tones')
    t.add_argument('--copy-upper', action='store_true',
                   help='copy the upper tone (partials and common, bytes 0-191) to the lower tone first')
    t.add_argument('--set', action='append', default=[], metavar='OFF=VAL', help='set patch byte OFF to VAL')
    a = ap.parse_args()
    mem = bulk_memory(a.bank)
    data = [mem.get(a.n * PATCH + i, 0) for i in range(PATCH)]
    if a.copy_upper:
        data[192:384] = data[0:192]
    if a.dry:
        make_dry(data)
    if a.flat_eq:
        for c in (UPPER_COMMON, LOWER_COMMON):
            data[c + LOW_EQ_GAIN] = data[c + HIGH_EQ_GAIN] = 12
    for kv in a.set:
        o, v = (int(x, 0) for x in kv.split('='))
        data[o] = v
    out = b''
    for o in range(0, PATCH, 128):
        out += dt1(a.dev, o, data[o:o + 128])
    open(a.out, 'wb').write(out)
    name = bytes(data[384:402])
    print(f'patch {a.n // 8 + 1}-{a.n % 8 + 1}: {len(out)} bytes of SysEx, raw name bytes {name.hex(" ")}')


if __name__ == '__main__':
    main()
