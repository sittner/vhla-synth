#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""No Roland code in the full design's bitstream (hdl/vhla_synth/README.md 8.3): hdl/boot/tools/romcheck.py (imported) with stage
4's tables among "ours" (the LA32's cells u_core/u_snd/u_la/, the chorus's program ROM u_core/u_snd/u_ch/,
audio_out's coefficient ROM u_core/u_au/) and the flash CPU's program RAM ours BY CONTENT: the cells
u_core/g_fcpu.u_fcpu/u_core/u_mem/g[n].u/ram_reg must hold exactly bank n of the program FCPU_BIN as
hdl/flash_cpu/tools/bin2pkg.py lays it out (1 024 words of 32 bits a bank, little-endian words, zero beyond the
program; the parity bits zero); anything else in them fails, by name alone nothing passes. The debug port's FIFO
(u_core/u_dbg/) has no initial contents and must be zero like every other cell. The images probed include the
D-550's own EPROM image v1.02 (outside the repository), the program the full design runs: no 16-byte run of it may be in any
cell or the bit file.

  romcheck5.py --fcpu FCPU_BIN BRAMS.txt BITFILE IMAGE ...      (exit 1 on a finding)
  romcheck5.py selftest [FCPU_BIN]     the program check on made-up cell dumps: the right contents pass; one byte
                                       changed, a bank shifted, a parity bit set, or the program in a cell of
                                       another name fail (make check-romcheck5)"""
import os
import re
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'hdl', 'boot', 'tools'))
import romcheck  # noqa: E402

romcheck.OURS = romcheck.OURS + ('u_core/u_snd/u_la/', 'u_core/u_snd/u_ch/', 'u_core/u_au/')
FCPU_CELL = 'u_core/g_fcpu.u_fcpu/u_core/u_mem/g['
BANK = 4096                                             # bytes a bank (fcpu_mem: 1 024 x 32)


def fcpu_check(prog):
    prog = prog + b'\0' * (-len(prog) % 4)

    def chk(cell, data, vals):
        m = re.match(re.escape(FCPU_CELL) + r'(\d+)\]\.u/ram_reg$', cell)
        if not m:
            return 'a cell of the flash CPU\'s program RAM not named as its banks are'
        n = int(m.group(1))
        want = prog[n * BANK:(n + 1) * BANK].ljust(BANK, b'\0')
        if any(v for k, v in vals.items() if k.startswith('INITP')):
            return 'its parity INIT is not zero (the program RAM has no parity contents)'
        if data[:BANK] != want or any(data[BANK:]):
            diff = next((i for i in range(min(len(data), BANK)) if data[i] != want[i]), len(want))
            return 'its INIT is not bank %d of the flash CPU\'s program (first difference at byte %X)' % (n, diff)
        return None
    return chk


def install(fcpu_bin):
    romcheck.KNOWN = [(FCPU_CELL, fcpu_check(open(fcpu_bin, 'rb').read()))]


def dump_line(cell, ref, data, parity=0):
    """one brams.txt line for a RAMB36 holding data (INIT_00 ... 7F, INITP_00 ... 0F)"""
    data = data.ljust(4096, b'\0')
    kv = ['INIT_%02X=256\'h%064X' % (k, int.from_bytes(data[32 * k:32 * k + 32], 'little')) for k in range(128)]
    kv += ['INITP_%02X=256\'h%064X' % (k, parity if k == 0 else 0) for k in range(16)]
    return '%s %s %s\n' % (cell, ref, ' '.join(kv))


def selftest(fcpu_bin):
    prog = open(fcpu_bin, 'rb').read()
    p4 = prog + b'\0' * (-len(prog) % 4)
    banks = [p4[n * BANK:(n + 1) * BANK] for n in range(3)]
    name = lambda n: '%s%d].u/ram_reg' % (FCPU_CELL, n)
    cases = [
        ('the right contents', lambda: [dump_line(name(n), 'RAMB36E1', banks[n]) for n in range(3)], 0),
        ('one byte changed in bank 1', lambda: [dump_line(name(n), 'RAMB36E1', banks[n] if n != 1 else
                                                          bytes([banks[1][0] ^ 1]) + banks[1][1:]) for n in range(3)], 1),
        ('banks 0 and 1 swapped', lambda: [dump_line(name(n), 'RAMB36E1', banks[[1, 0, 2][n]]) for n in range(3)], 1),
        ('a parity bit set', lambda: [dump_line(name(n), 'RAMB36E1', banks[n], parity=1 if n == 2 else 0)
                                      for n in range(3)], 1),
        ('the program in a cell of another name (the EPROM\'s)', lambda: [
            dump_line(name(n), 'RAMB36E1', banks[n]) for n in range(3)] +
            [dump_line('u_core/u_rom/g_hi.ram_reg', 'RAMB36E1', banks[0])], 1),
    ]
    ok = True
    with tempfile.TemporaryDirectory() as td:
        bit = os.path.join(td, 'empty.bit')
        open(bit, 'wb').write(b'\0' * 64)
        install(fcpu_bin)
        for what, mk, want in cases:
            f = os.path.join(td, 'brams.txt')
            open(f, 'w').write(''.join(mk()) + dump_line('u_core/u_dbg/mem_reg', 'RAMB36E1', b''))
            so = sys.stdout
            sys.stdout = open(os.devnull, 'w')
            try:
                r = romcheck.main([f, bit])
            finally:
                sys.stdout.close()
                sys.stdout = so
            good = r == want
            print('romcheck5 selftest: %s: %s' % (what, ('passes' if r == 0 else 'fails') +
                                                  (', as it must' if good else ': WRONG')))
            ok &= good
    print('romcheck5 selftest: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


def main(a):
    if a and a[0] == 'selftest':
        return selftest(a[1] if len(a) > 1 else os.path.join(ROOT, 'build', 'flash', 'gcc-rv32ic', 'fcpu.bin'))
    if len(a) < 2 or a[0] != '--fcpu':
        print(__doc__)
        return 2
    install(a[1])
    return romcheck.main(a[2:])


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
