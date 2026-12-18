#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The flash data image (docs/system.md 7.4.1; hdl/boot/README.md 3): the directory, the fixed images at their offsets
and the slot store's 65 records, the file the flash programming targets write from DATA_BASE (200000H) up and the
flash CPU (fw/flash) loads at power-on.

  mkflash.py OUT.bin --mrom F --eprom F [--pcma F] [--pcmb F] [--tone F] [--card F [--card-writable]
             [--card-label TEXT]] [--settings N] [--fault KIND]
  mkflash.py OUT.bin --blank                 the data area erased: no directory, no slot store
  mkflash.py --dump IN.bin                   print the directory of an image (and check it)
  mkflash.py --check IN.bin [--tone F] [--card F [--card-writable] [--card-label TEXT]] [--ref PROG]
                                             the slot store as the flash CPU's reference reader sees it (fw/flash's
                                             fcpu-ref, default build/flash/host/fcpu-ref, `make -C fw/flash judge`):
                                             the 65 records counted with empty logs and 15 slots clean, the selection
                                             00H, each id's label, flags and image as written

OUT.bin starts at flash address 200000H (DATA_BASE) and ends behind the last record (bytes between the images FFH, as
an erased flash reads). --fault (the flash CPU's failure boots: RESULT 3 - 7 of 7.4.2): magic (the directory's magic
wrong), crc (one byte of the mask ROM image changed after its CRC32 was taken), noeprom (the EPROM's entry absent),
dircrc (the directory's CRC32 wrong), range (the PCM A entry's length beyond its 256 KiB).

The directory at 200000H (all numbers little-endian):
  00  8   magic "D550BOOT"
  08  1   format 01H
  09  1   number of entries (08H)
  0A  1   the settings byte (FC09: bit 0 raw 32 kHz output, bit 1 no half-sample offset: 7.5)
  0B  1   its check: the settings byte xor FFH (otherwise 00H, the defaults)
  0C  4   FFH
  10  16 x 8 entries, entry i for image i (0 mask ROM, 1 EPROM, 2 PCM A, 3 PCM B; 4 - 7 absent, all FFH: the tone
          RAM and the cards are slot-store records):
          +0 i (FFH: absent), +1 flags 00H, +2 FFH FFH, +4 flash offset (32 bits), +8 length (32 bits),
          +12 CRC32 (zlib) of the image's bytes
  90  4   CRC32 (zlib) of 00 ... 8F
  94 ...  FFH
An entry whose offset or length is not a multiple of 100H, whose offset is below 210000H or whose end is beyond
2C0000H, whose length is 0, not the size (mask ROM 8 KiB, EPROM 64 KiB) or above it (PCM 256 KiB) is refused here.

The slot store (7.4.1 "The slot store", "The record header"): the 65 records the flash CPU's format writes, in its
order (fw/flash/store.c: the first clean slot from slot 0): card n (id n, 0 - 63) in slot n with sequence number
n + 1, the tone RAM (id FFFFH) in slot 64 with 65; slots 65 - 79 clean: erased with the clean-erase signature at
+0030 (16 bytes, docs/system.md 7.4.2 "A clean slot" [D]), so the first power-on finds nothing to repair
(the file ends at 800000H). A record: the header at +0000 (48 bytes: magic "D550SLOT", format 01H, flags (bit 0
writable), id, sequence number, length 8000H, the data's CRC32, the label (16 characters, spaces), the tone RAM's
card selection (00H: card 0, the default of 7.4.1) or FFH for a card, 00H 00H 00H, the header's CRC32 over 00 - 2B),
the signature's place cancelled (16 x 00H, as a record of the flash CPU leaves it), the rest of its page and the log
+0100 - 7FFF erased, the image at +8000 - FFFF. Without --tone the tone RAM is all FFH (the firmware's defaults, a
new unit), label "TONE RAM", flags 01H; without --card every card is the empty card (all FFH, flags 01H, label
"CARD nn"); --card puts its image into card 0's record (flags 01H with --card-writable, else 00H: a ROM card; label
--card-label or "CARD 00")."""
import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
DATA_BASE = 0x200000
FIXED_END = 0x2C0000
SLOT_BASE, SLOT, NSLOTS, IMG = 0x300000, 0x10000, 80, 0x8000
TONE = 64                                              # the tone RAM's index (cards 0 - 63)
# image: (offset, size, exactly)  (docs/system.md 7.4.1's layout)
LAYOUT = {0: (0x210000, 0x2000, True), 1: (0x220000, 0x10000, True), 2: (0x240000, 0x40000, False),
          3: (0x280000, 0x40000, False)}
NAMES = ['mask ROM', 'EPROM', 'PCM A', 'PCM B']
MAGIC = b'D550BOOT'
SMAGIC = b'D550SLOT'
SIG_OFF = 0x30                                         # the clean-erase signature (7.4.2 "A clean slot")
SIG = bytes.fromhex('A73C59E21BC6748D36D962B50EF14A9B')


def check_entry(i, off, ln):
    o, size, exact = LAYOUT[i]
    if off % 0x100 or ln % 0x100 or off < 0x210000 or off + ln > FIXED_END or ln == 0:
        return f'{NAMES[i]}: offset {off:06X} / length {ln:X} not allowed'
    if (exact and ln != size) or ln > size:
        return f'{NAMES[i]}: length {ln:X}, the image is {"exactly" if exact else "at most"} {size:X}'
    return None


def label(idx, text=None):
    t = text if text is not None else ('TONE RAM' if idx == TONE else f'CARD {idx:02d}')
    b = t.encode('ascii')
    if len(b) > 16:
        sys.exit(f'mkflash: the label {t!r} is longer than 16 characters')
    return b.ljust(16, b' ')


def record(idx, seq, data, flags, lab, sel):
    """one slot: the header page, the erased log, the image"""
    h = bytearray(48)
    h[0:8] = SMAGIC
    h[8], h[9] = 1, flags & 1
    struct.pack_into('<HII', h, 0x0A, 0xFFFF if idx == TONE else idx, seq, IMG)
    struct.pack_into('<I', h, 0x14, zlib.crc32(data))
    h[0x18:0x28] = lab
    h[0x28] = sel if idx == TONE else 0xFF
    struct.pack_into('<I', h, 0x2C, zlib.crc32(bytes(h[0:0x2C])))
    s = bytearray(b'\xff' * SLOT)
    s[0:48] = h
    s[SIG_OFF:SIG_OFF + 16] = bytes(16)                # cancelled
    s[IMG:IMG + len(data)] = data
    return s


def image32(f, what):
    d = open(f, 'rb').read()
    if len(d) != IMG:
        sys.exit(f'mkflash: the {what} image is {len(d)} bytes, not 32 KiB')
    return d


def want_record(idx, a):
    """(image, flags, label) of id idx as build() writes it"""
    ff = b'\xff' * IMG
    if idx == TONE:
        return (image32(a.tone, 'tone RAM') if a.tone else ff), 1, label(TONE)
    if idx == 0 and a.card:
        return image32(a.card, 'card'), int(a.card_writable), label(0, a.card_label)
    return ff, 1, label(idx)


def build(a):
    imgs = {}
    for i, f in enumerate((a.mrom, a.eprom, a.pcma, a.pcmb)):
        if f:
            imgs[i] = open(f, 'rb').read()
    for i in (0, 1):
        if i not in imgs:
            sys.exit(f'mkflash: the {NAMES[i]} is required')
    d = bytearray(b'\xff' * 0x100)
    d[0:8] = MAGIC if a.fault != 'magic' else b'D550BOO?'
    d[8], d[9] = 1, 8
    d[10], d[11] = a.settings & 0xFF, (a.settings & 0xFF) ^ 0xFF
    out = bytearray(b'\xff' * (SLOT_BASE + NSLOTS * SLOT - DATA_BASE))
    for i, data in imgs.items():
        if i == 1 and a.fault == 'noeprom':
            continue
        off = LAYOUT[i][0]
        ln = len(data)
        crc = zlib.crc32(data)
        if i == 2 and a.fault == 'range':
            ln = 0x40100
        else:
            err = check_entry(i, off, ln)
            if err:
                sys.exit('mkflash: ' + err)
        if i == 0 and a.fault == 'crc':
            data = bytearray(data)
            data[0x1234] ^= 0x10                       # one bit in the flash, the CRC32 of the image as it should be
        d[0x10 + 16 * i:0x20 + 16 * i] = struct.pack('<BBBBIII', i, 0, 0xFF, 0xFF, off, ln, crc)
        out[off - DATA_BASE:off - DATA_BASE + len(data)] = data
    crc = zlib.crc32(bytes(d[0:0x90]))
    if a.fault == 'dircrc':
        crc ^= 1
    d[0x90:0x94] = struct.pack('<I', crc)
    out[0:0x100] = d
    for idx in range(TONE + 1):                        # the format's order: cards 0 - 63, then the tone RAM
        data, fl, lab = want_record(idx, a)
        o = SLOT_BASE + idx * SLOT - DATA_BASE
        out[o:o + SLOT] = record(idx, idx + 1, data, fl, lab, 0x00)
    for sl in range(TONE + 1, NSLOTS):                 # the free slots clean
        o = SLOT_BASE + sl * SLOT - DATA_BASE + SIG_OFF
        out[o:o + 16] = SIG
    return bytes(out)


def dump(path):
    b = open(path, 'rb').read()
    d = b[:0x100]
    if d[0:8] != MAGIC:
        print(f'{path}: no directory (magic {d[0:8]!r}): RESULT 3, the loader')
        return 1
    ok = zlib.crc32(d[0:0x90]) == struct.unpack('<I', d[0x90:0x94])[0]
    print(f'{path}: format {d[8]}, {d[9]} entries, settings {d[10]:02X} (check {d[11]:02X}: '
          f'{"valid" if d[10] ^ d[11] == 0xFF else "invalid: 00H used"}), directory CRC32 {"ok" if ok else "WRONG"}')
    bad = 0 if ok else 1
    for i in range(8):
        e = d[0x10 + 16 * i:0x20 + 16 * i]
        if i >= 4:
            if e != b'\xff' * 16:
                bad += 1
                print(f'  {i} not FFH: entries 4 - 7 are absent (the slot store holds the tone RAM and the cards)')
            continue
        idb, fl, _, _, off, ln, crc = struct.unpack('<BBBBIII', e)
        if idb == 0xFF:
            print(f'  {i} {NAMES[i]:<8} absent')
            continue
        err = check_entry(i, off, ln)
        img = b[off - DATA_BASE:off - DATA_BASE + ln]
        good = len(img) == ln and zlib.crc32(img) == crc
        bad += bool(err) or not good or idb != i
        print(f'  {i} {NAMES[i]:<8} offset {off:06X} length {ln:6X} CRC32 {crc:08x}: '
              f'{err or ("data ok" if good else "DATA DIFFERS")}')
    nrec = sum(b[SLOT_BASE - DATA_BASE + s * SLOT:][:8] == SMAGIC for s in range(NSLOTS))
    print(f'  slot store: {nrec} record headers (checked by --check through fcpu-ref)')
    return 1 if bad else 0


def check(path, a):
    """the slot store through fcpu-ref (the flash CPU's reference reader, fw/flash/judge): a list of findings"""
    data = open(path, 'rb').read()
    full = b'\xff' * DATA_BASE + data
    if len(full) > 0x800000:
        return [f'{path}: {len(data)} bytes, beyond the 8 MiB flash']
    bad = []
    with tempfile.TemporaryDirectory() as t:
        fl = os.path.join(t, 'flash.bin')
        open(fl, 'wb').write(full + b'\xff' * (0x800000 - len(full)))
        r = subprocess.run([a.ref, fl], capture_output=True, text=True)
        if r.returncode != 0:
            return [f'fcpu-ref: exit {r.returncode} ({(r.stdout + r.stderr).strip()[:200]})']
        lines = r.stdout.splitlines()
        if not lines or lines[0].strip() != 'selection 00':
            bad.append(f'fcpu-ref: {lines[0] if lines else "no output"!r}, expected "selection 00"')
        ids = {}
        for ln in lines[1:]:
            f = ln.split()
            if f:
                ids[TONE if f[0] == 'tone' else int(f[0])] = ln
        r2 = subprocess.run([a.ref, fl, '--slots'], capture_output=True, text=True)
        sl = r2.stdout.splitlines()
        counted = [ln for ln in sl if ' valid ' in f' {ln} ' and 'not counted' not in ln and 'counted' in ln]
        clean = [ln for ln in sl if re.fullmatch(r'slot +\d+ +[0-9A-F]{6} +clean', ln.strip())]
        if r2.returncode != 0 or len(counted) != TONE + 1 or len(clean) != NSLOTS - TONE - 1:
            bad.append(f'fcpu-ref --slots: exit {r2.returncode}, {len(counted)} counted records, {len(clean)} clean '
                       f'slots (expected 65, 15)')
        for ln in counted:
            if 'log: 0 valid, 0 failing' not in ln:
                bad.append(f'fcpu-ref --slots: {ln.strip()} (the log must be empty)')
        o = os.path.join(t, 'img.bin')
        for idx in range(TONE + 1):
            img, fw, lab = want_record(idx, a)
            ln = ids.get(idx, '')
            fs = 'w ' if fw else 'ro'
            want = f"slot {idx:2d}  number {idx + 1:08X}  {fs}  '{lab.decode()}'  log    0 / 1016"
            if want not in ln:
                bad.append(f'fcpu-ref: {ln.strip()!r}, expected {want!r}')
            r3 = subprocess.run([a.ref, fl, '--image', 'ffff' if idx == TONE else f'{idx:x}', o],
                                capture_output=True, text=True)
            if r3.returncode != 0 or open(o, 'rb').read() != img:
                bad.append(f'fcpu-ref --image {"ffff" if idx == TONE else idx}: '
                           f'{"exit " + str(r3.returncode) if r3.returncode else "the image differs"}')
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out', nargs='?')
    ap.add_argument('--mrom'), ap.add_argument('--eprom'), ap.add_argument('--pcma'), ap.add_argument('--pcmb')
    ap.add_argument('--tone'), ap.add_argument('--card'), ap.add_argument('--card-label')
    ap.add_argument('--card-writable', action='store_true')
    ap.add_argument('--settings', type=lambda x: int(x, 0), default=0)
    ap.add_argument('--fault', choices=('magic', 'crc', 'noeprom', 'dircrc', 'range'))
    ap.add_argument('--blank', action='store_true')
    ap.add_argument('--dump')
    ap.add_argument('--check')
    ap.add_argument('--ref', default=os.path.join(ROOT, 'build', 'flash', 'host', 'fcpu-ref'))
    a = ap.parse_args()
    if a.dump:
        sys.exit(dump(a.dump))
    if a.check:
        bad = check(a.check, a)
        for b in bad[:20]:
            print(f'mkflash check: {b}')
        print(f'mkflash check: {a.check}: {"PASS" if not bad else "FAIL"} (fcpu-ref: 65 records counted, logs empty, '
              f'15 slots clean, selection 00H, every label, flag and image)')
        sys.exit(1 if bad else 0)
    data = b'\xff' * 0x10000 if a.blank else build(a)
    open(a.out, 'wb').write(data)
    print(f'mkflash: {a.out}: {len(data)} bytes from {DATA_BASE:06X}H' + (' (blank)' if a.blank else '') +
          (f', fault {a.fault}' if a.fault else ''))


if __name__ == '__main__':
    main()
