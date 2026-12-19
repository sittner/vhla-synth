#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""No Roland code in the bitstream (hdl/boot/README.md 8): two checks on a stage 1b build.

  romcheck.py BRAMS.txt BITFILE IMAGE ...       (exit 1 on a finding)

BRAMS.txt is build.tcl's dump of the routed design: one line per block RAM cell, "CELL REF INIT_00=256'h... ...
INITP_00=256'h... ..." (a RAMB36 INIT_00 ... 7F, INITP_00 ... 0F; a RAMB18 INIT_00 ... 3F, INITP_00 ... 07). IMAGE are the files that must not be in the bitstream (the mask ROM, the EPROM image).
  1. Block RAM contents: a cell with any non-zero INIT / INITP must be one of ours: the boot ROM (u_core/u_boot/...)
     or the CPU core's own tables (u_core/u_cpu/mcu/core/seq/...: the micro-ROM, the decode and class ROMs, the former's
     table: the chip's logic as reconstructed, docs/upd78312/, not an image of a ROM); every other cell (the mask ROM
     u_core/u_cpu/mcu/core/mrom..., the EPROM u_core/u_rom/..., the work RAM) must be all zero. And, whatever the cell: no
     16-byte run of an IMAGE (taken at 64 places spread over the whole image, byte-wise, and its even and odd bytes alone, as a 16-bit wide memory
     splits them) in the bytes of a cell's INIT data (address 0 = the INIT value's low byte).
  2. The bit file: none of the IMAGEs' 32-byte runs (64 places each, spread over the whole image, the runs chosen with at least 12 different byte
     values) occurs in it, as bytes or with the bits of each byte reversed.
Prints the counts and the verdict line "romcheck: PASS" / "romcheck: FAIL ...". Run on stage 1a's bitstream (the mask
ROM and the monitor in its block RAMs) check 2 must fail only if the bitstream stores them as plain bytes: it does not
(the block RAM frames interleave the bits), which is why check 1 on the netlist is the proof and check 2 a second look."""
import sys

OURS = ('u_core/u_boot/', 'u_core/u_cpu/mcu/core/seq/')
# cells whose contents are ours BY CONTENT (the full design's flash CPU program RAM): (name prefix, check) with
# check(cell, data, vals) -> None when the INIT is exactly what it must be, else the reason; a cell named so with any
# other contents fails. Empty here: romcheck5.py fills it.
KNOWN = []


def known(cell):
    return next((chk for pre, chk in KNOWN if cell.startswith(pre)), None)


def runs(img, n, count, distinct):
    """COUNT runs of N bytes spread over the whole image: place k = k / COUNT of it, the first run from there (up to
    the next place) with at least DISTINCT byte values; a place without one (a fill) gives none"""
    out, step = [], max(1, (len(img) - n) // count)
    for k in range(count):
        for a in range(k * step, min((k + 1) * step, len(img) - n + 1)):
            r = img[a:a + n]
            if len(set(r)) >= distinct:
                out.append((a, r))
                break
    return out


def rev(b):
    return bytes(int(f'{x:08b}'[::-1], 2) for x in b)


def main(a):
    brams, bitf, imgs = a[0], a[1], [(p, open(p, 'rb').read()) for p in a[2:]]
    bad = []
    cells = []
    for ln in open(brams):
        f = ln.split()
        if len(f) < 3:
            continue
        cell, ref = f[0], f[1]
        kv = dict(x.split('=', 1) for x in f[2:])
        vals = {k: int(v.split("'h")[-1], 16) for k, v in kv.items()}
        nz = any(vals.values())
        data = b''.join(vals[k].to_bytes(32, 'little') for k in sorted(vals) if k.startswith('INIT_'))
        cells.append((cell, ref, nz, data))
        chk = known(cell)
        if nz and chk is not None:
            why = chk(cell, data, vals)
            if why:
                bad.append(f'{cell} ({ref}): {why}')
        elif nz and not cell.startswith(OURS):
            bad.append(f'{cell} ({ref}) has a non-zero INIT and is not ours')
    nimg = 0
    for p, img in imgs:
        probes = []
        for kind, src in (('bytes', img), ('even bytes', img[0::2]), ('odd bytes', img[1::2])):
            probes += [(kind, o, r) for o, r in runs(src, 16, 64, 8)]
        nimg += len(probes)
        for cell, ref, nz, data in cells:
            if not nz:
                continue
            for kind, o, r in probes:
                if r in data:
                    bad.append(f'{cell}: holds 16 {kind} of {p} at {o:X}')
                    break
    bit = open(bitf, 'rb').read()
    nbit = 0
    for p, img in imgs:
        for o, r in runs(img, 32, 64, 12):
            nbit += 1
            if r in bit or rev(r) in bit:
                bad.append(f'{bitf}: holds the 32 bytes of {p} at {o:X}')
    nz = sum(1 for c in cells if c[2])
    print(f'romcheck: {len(cells)} block RAM cells, {nz} with a non-zero INIT (all ours: '
          f'{all(c[0].startswith(OURS) or known(c[0]) for c in cells if c[2])}); {nimg} 16-byte probes of the images in the INIT data; '
          f'{nbit} 32-byte runs searched in {bitf} ({len(bit)} bytes), bytes and bit-reversed')
    for c in cells:
        kind = ('ours by content' if known(c[0]) else 'ours, non-zero') if c[2] else 'all zero      '
        print(f'  {kind} {c[1]:<8} {c[0]}')
    for b in bad[:20]:
        print(f'  FAIL {b}')
    print('romcheck: PASS' if not bad else f'romcheck: FAIL {len(bad)} findings')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
