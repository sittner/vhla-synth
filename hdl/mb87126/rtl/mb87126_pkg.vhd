-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- MB87126 (reverb): the debug view of the state after a step, the fields of the reference's per-step dump
-- (docs/mb87126.md, "Per-step dump", REVERB_DUMP). Only the testbench reads it; synthesis removes it (nothing uses it).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package mb87126_pkg is
  type acc_t is array (0 to 4) of signed(31 downto 0);
  type opr_t is array (0 to 5) of signed(23 downto 0);
  type mb87126_dbg_t is record
    valid : std_logic;                       -- the step's work is done (ph = 6): the fields are the state after the step
    s     : unsigned(6 downto 0);            -- step
    n     : unsigned(13 downto 0);           -- frame counter (mod 16384)
    acc   : acc_t;                           -- accumulators
    opr   : opr_t;                           -- operand registers as the step used them (before the loads at its end)
    p     : signed(31 downto 0);             -- the product formed in this step, with the +1 of a negative one; 0 if none
    mop   : unsigned(1 downto 0);            -- the step's slot: 0 refresh, 1 read, 2 write, 3 outside word
    cell  : unsigned(13 downto 0);           -- memory cell (word 1 + n)
    data  : std_logic_vector(23 downto 0);   -- the word read, written or on the bus in an X slot
    dc    : std_logic_vector(15 downto 0);   -- DAC bus output register
    dacl  : std_logic_vector(19 downto 0);   -- LOWER DAC value
    dacu  : std_logic_vector(19 downto 0);   -- UPPER DAC value
    cw    : std_logic_vector(27 downto 0);   -- the step's word as read at its boundary (register CW: address, coefficient)
  end record;
end package;
