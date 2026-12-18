#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The reverb core's control ROM as a VHDL package, generated from rvprog.py's control table (the one source the C++
reference's table model/emu/mb87126_step_table.h is emitted from), and the checks of every property the core's
schedule rests on (hdl/mb87126/README.md 4.3 and 4.5).

  python3 gen_rom.py OUT.vhd [--no-table-check]

The C++ row describes a step's product and leaves the add of that product and the loads of its read to the next steps
(pipeline structs). The VHDL row describes what happens in its own step: the add fields of row s - 1 and the load of
the bus word of step s - 1 move into row s. Nothing else changes. RVPROG_FAULT (rvprog.py's planted faults) changes the
table; the check against the C++ table then fails unless --no-table-check."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools', 'ramprog'))
import rvprog
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import headers  # noqa: E402  (the licence header the generated file starts with)

# field: (high bit, low bit) of the 33-bit row; README 4.3
FIELDS = [('MEM', 32, 31), ('XSEL', 30, 28), ('LDR', 27, 25), ('LX', 24, 24), ('LDW', 23, 21), ('SRCK', 20, 19),
          ('SRC', 18, 16), ('AEN', 15, 15), ('ADST', 14, 12), ('AXK', 11, 10), ('AXI', 9, 7), ('ST', 6, 4),
          ('SAT', 3, 3), ('DCD', 2, 0)]
WIDTH = 33
NONE = 7                                   # register field: no register
MEMC = {'-': 0, 'R': 1, 'W': 2, 'X': 3}
# outside words of the X slots (rvprog.LA32_STEPS order, then the chorus outputs); undriven = 7
XSEL = {s: i for i, s in enumerate(rvprog.LA32_STEPS)}
XSEL.update({rvprog.CHORUS_STEPS[0]: 4, rvprog.CHORUS_STEPS[1]: 5})
# where a DAC-bus store goes (the formula keys of rvprog.FORMULAS: D39 = Y3a, D3B = nibble UPPER, D43 = word UPPER,
# D79 = Y3b, D7B = nibble LOWER, D03 = word LOWER), the same steps mb87126_step.h decodes by number
DCD = {0x39: 1, 0x3B: 2, 0x43: 3, 0x79: 4, 0x7B: 5, 0x03: 6}
NIBBLE = {2, 5}


def rows(cp):
    """the VHDL rows: one dict of field values per step"""
    R = cp.rows; out = []
    for s in range(128):
        r, p = R[s], R[(s - 1) % 128]
        f = {k: 0 for k, _, _ in FIELDS}
        f['MEM'] = MEMC[r.mem]
        f['XSEL'] = XSEL.get(s, 7) if r.mem == 'X' else 0
        f['LDR'] = p.ld if p.mem in 'RX' and p.ld is not None else NONE
        f['LX'] = int(p.mem == 'X' and p.ld is not None)
        f['LDW'] = r.ld if r.mem == 'W' and r.ld is not None else NONE
        if r.src is not None:
            f['SRCK'] = 1 if r.src[0] == 'o' else 2
            f['SRC'] = r.src[1]
        if p.src is not None:                                  # the add of the product of step s - 1
            f['AEN'] = 1; f['ADST'] = p.dst
            if p.mode == 'add': f['AXK'], f['AXI'] = 1, p.dst
            elif p.mode == 'set': f['AXK'], f['AXI'] = 0, 0
            elif p.mode[0] == 'o': f['AXK'], f['AXI'] = 2, p.mode[1]
            else: f['AXK'], f['AXI'] = 3, p.mode[1]
        f['ST'] = r.st if r.st is not None else NONE
        f['SAT'] = int(r.sat) if r.st is not None else 0
        f['DCD'] = DCD.get(s, 0) if r.dc else 0
        out.append(f)
    return out


def check(cp, hw):
    """the properties the core's schedule rests on (README 4.3, 4.5); returns the violations"""
    bad = []
    if cp.err: bad += ['rvprog.py: ' + e for e in cp.err]
    if cp.nacc > 5 or cp.nopr > 6: bad.append(f'{cp.nacc} accumulators, {cp.nopr} operand registers: the core has 5 / 6')
    R = cp.rows
    for s, (r, f) in enumerate(zip(R, hw)):
        h = f'{s:02X}'
        for k, hi, lo in FIELDS:
            if not 0 <= f[k] < 1 << (hi - lo + 1): bad.append(f'{h}: field {k} = {f[k]} does not fit')
        if f['SRCK'] == 1 and f['SRC'] >= 6 or f['SRCK'] == 2 and f['SRC'] >= 5: bad.append(f'{h}: operand {f["SRC"]}')
        if f['ST'] != NONE and f['ST'] >= 5: bad.append(f'{h}: store of accumulator {f["ST"]}')
        for k in ('LDR', 'LDW'):
            if f[k] != NONE and f[k] >= 6: bad.append(f'{h}: {k} = {f[k]}')
        if f['AEN']:
            if f['ADST'] >= 5: bad.append(f'{h}: add into accumulator {f["ADST"]}')
            if f['AXK'] == 1 and f['AXI'] != f['ADST']: bad.append(f'{h}: += with another accumulator')
            if f['AXK'] == 2 and f['AXI'] >= 6 or f['AXK'] == 3 and f['AXI'] >= 5: bad.append(f'{h}: adder input {f["AXI"]}')
        # a memory write stores an accumulator to memory, a DAC-bus store is not a memory step
        if r.mem == 'W' and (r.st is None or r.dc): bad.append(f'{h}: memory write without a memory store')
        if r.dc and (r.mem == 'W' or s not in DCD): bad.append(f'{h}: DAC-bus store at an unknown step or a write step')
        if r.dc and (f['DCD'] in NIBBLE) == bool(r.sat): bad.append(f'{h}: saturation flag does not fit the store kind')
        if not r.dc and r.st is not None and not r.sat: bad.append(f'{h}: unsaturated memory store')
        if r.mem == 'X' and s not in XSEL and s not in rvprog.BUS_IN: bad.append(f'{h}: X step without a source')
        if r.mem != 'X' and s in XSEL: bad.append(f'{h}: an outside word in a non-X step')
        if r.ld is not None and r.mem not in 'RXW': bad.append(f'{h}: a load from a refresh step')
        # the memory output register is the pipeline register of a read (README 4.5): only the read steps enable it
        # for reading, so the word of step s - 1 is still there at ph 4 of step s; xw only changes in X steps
        p = R[(s - 1) % 128]
        if f['LDR'] != NONE and p.mem not in 'RX': bad.append(f'{h}: load of a bus word the step before did not read')
    return bad


def main(out, table_check=True):
    cp = rvprog.Compiled()
    hw = rows(cp)
    bad = check(cp, hw)
    if table_check:
        cur = open(rvprog.TABLE_H).read() if os.path.exists(rvprog.TABLE_H) else ''
        if rvprog.emit(cp) != cur:
            bad.append('rvprog.py\'s table differs from model/emu/mb87126_step_table.h (the reference would run other rows)')
    if bad: sys.exit('the control table breaks a rule the VHDL rests on:\n  ' + '\n  '.join(bad))
    both = sum(f['LDR'] != NONE and f['LDW'] != NONE for f in hw)
    same = sum(f['LDR'] != NONE and f['LDR'] == f['LDW'] for f in hw)
    lines = []
    for s, f in enumerate(hw):
        v = 0
        for k, hi, lo in FIELDS: v |= f[k] << lo
        b = format(v, f'0{WIDTH}b')
        lines.append(f'    16#{s:02X}# => "{b}"')
    consts = '\n'.join(f'  constant F_{k}_H : natural := {hi}; constant F_{k}_L : natural := {lo};' for k, hi, lo in FIELDS)
    with open(out, 'w') as fo:
        fo.write(headers.text('--') + f'''-- The MB87126 control ROM, 128 rows x {WIDTH} bits (hdl/mb87126/README.md 4.3): what happens in each step.
-- A source of the design (committed), written by hdl/mb87126/tools/gen_rom.py from model/tools/ramprog/rvprog.py's
-- control table (checked against model/emu/mb87126_step_table.h); make check-mb87126-pkg requires this file to be what
-- the generator gives, byte for byte. Do not edit it: change the source, then make write-chip-pkgs.
library ieee;
use ieee.std_logic_1164.all;

package mb87126_rom_pkg is
  constant ROW_W : natural := {WIDTH};
{consts}
  type rom_t is array (0 to 127) of std_logic_vector(ROW_W - 1 downto 0);
  constant CTRL_ROM : rom_t := (
{(","+chr(10)).join(lines)}
  );
end package;
''')
    print(f'{out}: 128 rows x {WIDTH} bits; {cp.nacc} accumulators, {cp.nopr} operand registers; the checks pass '
          f'({both} steps load a read and a store, {same} into one register)'
          + ('' if table_check else '; NOT checked against the C++ table (--no-table-check)'))


if __name__ == '__main__':
    main(sys.argv[1], '--no-table-check' not in sys.argv[2:])
