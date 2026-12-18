-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- MB87137 (chorus): the debug view of the state after a word, the fields of the reference's per-word dump
-- (docs/mb87137.md, "ROM interpreter in C++"). Only the testbench reads it; synthesis removes it (nothing uses it).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package mb87137_pkg is
  type mb87137_dbg_t is record
    valid : std_logic;                       -- one clock per step, after the commit: the fields are the state after the word
    a     : unsigned(6 downto 0);            -- word address
    n     : unsigned(9 downto 0);            -- frame position (frame number mod 1024)
    acc   : signed(20 downto 0);             -- A
    b     : signed(18 downto 0);             -- B
    d     : std_logic_vector(11 downto 0);   -- D
    pk    : unsigned(1 downto 0);            -- product of the word: 0 none, 1 F(coef, mc), 2 LFO delay form, 3 LFO tremolo form
    coef  : std_logic_vector(11 downto 0);   -- multiplier coefficient (low 12 bits)
    mc    : std_logic_vector(15 downto 0);   -- multiplicand (pk 2 / 3: the phase cell)
    p     : signed(17 downto 0);             -- P
    l, r  : signed(20 downto 0);             -- L, R
    q, wd : std_logic_vector(15 downto 0);   -- Q, WD
    g     : std_logic_vector(10 downto 0);   -- G
    cop   : unsigned(1 downto 0);            -- cell access: 1 read, 2 write, 3 both
    ca    : std_logic_vector(6 downto 0);    -- cell address (row * 16 + column)
    cd    : std_logic_vector(15 downto 0);   -- cell contents after the word
    rop   : unsigned(1 downto 0);            -- RAM access: 1 read, 2 write
    raddr : std_logic_vector(11 downto 0);   -- line * 1024 + address
    rdata : std_logic_vector(15 downto 0);   -- data read or written
    ol, orr : std_logic_vector(15 downto 0); -- output latches
    fv    : std_logic_vector(11 downto 0);   -- the coefficient the word fetched (not in the dump; gate 2 uses it)
  end record;
end package;
