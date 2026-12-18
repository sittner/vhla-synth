-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- d550_pkg: the target codes of the bus block and the gate array block's debug record (hdl/d550/README.md).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package d550_pkg is
  -- the target of an external cycle (docs/system.md 7.6); the testbench compares them with the board model's
  subtype target_t is unsigned(3 downto 0);
  constant T_NONE   : target_t := x"0";  -- no device: reads FFH, writes dropped
  constant T_EPROM  : target_t := x"1";  -- mem_eprom 2000-FFFF (2000-7FFF and the banks 4-7)
  constant T_BOOT   : target_t := x"2";  -- boot ROM (boot mode, /EA low, 0000-1FFF)
  constant T_WORK   : target_t := x"3";  -- work RAM C000-DFFF
  constant T_LA32   : target_t := x"4";  -- LA32 E000-E7FF
  constant T_CHORUS : target_t := x"5";  -- chorus F000-F007
  constant T_GA     : target_t := x"6";  -- gate array F800-F804, F840-F87F, F93F, F97F, F9BF
  constant T_CARDST : target_t := x"7";  -- the card's status byte (bank 3, BFFF)
  constant T_HYPER  : target_t := x"8";  -- HyperRAM: tone RAM, a mounted card, the EPROM's 0000-1FFF with /EA low
                                         -- (x"9": the load window of the boot before the flash CPU, gone)
  constant T_BDEV   : target_t := x"A";  -- boot devices FC00-FC0F (boot mode)
  constant T_EXT    : target_t := x"B";  -- a device outside the decode claimed the cycle (xt_sel: stage 1's test
                                         -- registers, dbg_if); only where the decode finds none
  constant T_CHAN   : target_t := x"C";  -- the command channel FC10-FC1F (both modes; docs/system.md 7.4.2)

  -- the gate array block's state for the testbench (not used by synthesis)
  type d550_ga_dbg_t is record
    idle     : std_logic;              -- no answer armed or counting, no word held, no send, no copy, no T_REL count,
                                       -- no key read waiting or running
    ans_arm  : std_logic;
    ans_run  : std_logic;
    hold_v   : std_logic;
    ip_r     : std_logic;
    ip_l     : std_logic;
    lcd_busy : std_logic;
    lcd_k    : unsigned(5 downto 0);
    send_end : unsigned(5 downto 0);
    scan     : std_logic_vector(7 downto 0);
    cp_run   : std_logic;
  end record;
end package;
