-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The LA32 core's types: the four output words and the debug record (the fields of the reference's LA32_DUMP lines
-- S / R / F, docs/la32_registers.md "The scheduled reference"). Nothing in synthesis reads the debug record.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_gen_pkg.all;

package la32_pkg is
  -- la_word(k): k = la_slot 0-3 = out2-B (lower partial 2), out0-A (lower 1), out2-A (upper 2), out0-B (upper 1)
  type la32_words_t is array (0 to 3) of signed(15 downto 0);
  type dbg_regs_t is array (0 to NT - 1) of std_logic_vector(31 downto 0);
  type dbg_acc_t is array (0 to 7) of signed(20 downto 0);
  type dbg_st_t is array (0 to 2) of std_logic_vector(25 downto 0);
  type la32_dbg_t is record
    r        : dbg_regs_t;                    -- every temporary of the reference as last written (R line, 32-bit values)
    st       : dbg_st_t;                      -- the slot's state words as written (ramp 0, ramp 1, phase)
    ring     : std_logic;                     -- the slot ran the ring stage (S line's oo = OOR, else PRE)
    acc      : dbg_acc_t;                     -- the 8 accumulators at the frame end (F line, before the clear)
    pcm_late : std_logic;                     -- a PCM answer came after its deadline (clock 80 / 81)
    w46      : unsigned(7 downto 0);          -- the persistent registers (S line)
    sm0, sm1, sm2 : unsigned(14 downto 0);
    intf     : std_logic;
    intv     : unsigned(7 downto 0);
    slot     : unsigned(4 downto 0);
    clk_n    : unsigned(6 downto 0);
    run      : std_logic;
  end record;
end package;
