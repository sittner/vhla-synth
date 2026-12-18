#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The chorus program ROM as a VHDL package, from model/tools/ramprog/mb87137_rom.txt (the 160 words read out of the
chip), and the checks on the words that the VHDL's timing rests on (hdl/mb87137/README.md 4.2 items 1, 4, 7).
  python3 gen_rom.py ROM.txt OUT.vhd
A word in the VHDL = control word (bits 39-8) & last byte (bit 7 = lower cell column bit, bits 6-0 = fetch field);
addresses A0-FF read all ones (the chip's read port gives FF there)."""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import headers  # noqa: E402  (the licence header the generated file starts with)


def load(path):
    rom = {}
    for l in open(path):
        if l.startswith('#') or not l.strip(): continue
        a, w, f = (int(x, 16) for x in l.split())
        rom[a] = (w, f)
    return rom


def check(rom):
    """the cases in which 'commit everything at the end of the step' differs from the interpreter's order, and the
    bit-26 rule; returns a list of violations (empty = the VHDL's timing is exact for this ROM)"""
    bad = []
    for a in range(0x80):
        w, fb = rom[a]
        f = fb & 0x7F; n7 = w >> 28; n5 = w >> 20 & 15; c = w & 31; rc = c >> 1 & 7
        cyc = w >> 6 & 1; k26 = w >> 26 & 1
        ram_rd = n7 == 0b0010 and cyc; ram_wr = cyc and (w >> 8 & 1)
        cell_rd_p = n7 in (0b1010, 0b1011, 0b0100); cell_rd_a = n5 in (0b1001, 0b1010); cell_wr = c >> 4 & 1
        if (w >> 14 & 1) and n7 == 0b0111: bad.append(f'{a:02X}: G loaded and used by the product')
        if cell_wr and cell_rd_p: bad.append(f'{a:02X}: cell written and read by the product')
        if ram_rd and ram_wr: bad.append(f'{a:02X}: RAM read and write')
        if a == 0x7F and ((w >> 16 & 15) == 1 or (w >> 15 & 1)): bad.append('7F: L / R store in the output latch word')
        if (w >> 10 & 3) == 3 and (rc == 2 or (f >> 1) & 0x30 == 0x20):
            bad.append(f'{a:02X}: block counter reset with a block-relative access')
        if (cell_rd_p or cell_rd_a or cell_wr) and rc not in (1, 2, 6, 7): bad.append(f'{a:02X}: cell access without a row')
        # bit 26 = the fetched register goes to the multiplier: the interpreter's rule is 'the word fetches'
        mc_fetch = n7 in (0b1110, 0b1100, 0b1010, 0b1000, 0b0110) or (n7 == 0 and k26)
        if mc_fetch and bool(f) != bool(k26): bad.append(f'{a:02X}: bit 26 = {k26} but fetch field {f:02X}')
        if n7 == 0b0100 and not f: bad.append(f'{a:02X}: LFO product without a fetch')
        if n5 in (0b0010, 0b1010) and not f: bad.append(f'{a:02X}: adder takes the fetch, no fetch')
        if f and 0 < (f >> 1) < 0x10: bad.append(f'{a:02X}: fetch code {f:02X} outside the three kinds')
    return bad


def main(src, out):
    rom = load(src)
    if sorted(rom) != list(range(0xA0)): sys.exit(f'{src}: expected the addresses 00-9F')
    bad = check(rom)
    if bad: sys.exit('the ROM breaks a rule the VHDL rests on:\n  ' + '\n  '.join(bad))
    lines = []
    for a in range(256):
        w, fb = rom.get(a, (0xFFFFFFFF, 0xFF))
        lines.append(f'    16#{a:02X}# => x"{w:08X}{fb:02X}"')
    with open(out, 'w') as f:
        f.write(headers.text('--') + f'''-- The MB87137 program ROM: the 160 words read out of the chip (docs/mb87137.md "Read port and program ROM");
-- A0-FF read FF. A source of the design (committed), written by hdl/mb87137/tools/gen_rom.py from
-- {os.path.relpath(os.path.abspath(src), ROOT)}; make check-mb87137-pkg requires this file to be what the generator gives,
-- byte for byte. Do not edit it: change the source, then make write-chip-pkgs.
library ieee;
use ieee.std_logic_1164.all;

package mb87137_rom_pkg is
  type rom_t is array (0 to 255) of std_logic_vector(39 downto 0);
  constant PROG_ROM : rom_t := (
{(","+chr(10)).join(lines)}
  );
end package;
''')
    print(f'{out}: 160 words; the checks of the commit timing and the bit-26 rule pass')


if __name__ == '__main__':
    main(*sys.argv[1:3])
