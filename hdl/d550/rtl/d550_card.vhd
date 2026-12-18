-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- d550_card: what IC27 does for the firmware (docs/system.md 4.2, 7.7): the card window's status byte at bank 3 BFFF
-- and the write protection, for the card the flash CPU has mounted. No timing: the firmware waits for nothing (4.2).
--
-- The card register (mounted, writable: FC0A's bits) and the card base (the mounted card's index 0-63, 6.2) are the
-- flash CPU's registers (7.4.2 "The cards"; fw/flash/hw.h R_CARD_REG, R_CARD_BASE): this block takes them as levels.
-- They are not cleared by the main CPU's reset (the flash CPU is not reset by "done"); their power-on value is "no
-- card", the instrument's empty slot. "No card": every store to the window is dropped and it reads as the empty slot.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity d550_card is
  port (
    mounted      : in  std_logic;                       -- the flash CPU's card register, bit 1
    writable     : in  std_logic;                       -- bit 0
    base_in      : in  unsigned(5 downto 0);            -- the flash CPU's card base
    -- the decode of one access in the window 8000-BFFF with bank 2 / 3 (from d550_bus)
    bank         : in  unsigned(2 downto 0);
    a            : in  unsigned(15 downto 0);
    is_status    : out std_logic;                       -- bank 3, BFFF: the status byte, not memory
    hy_rd        : out std_logic;                       -- a read goes to the HyperRAM (a card is mounted)
    hy_wr        : out std_logic;                       -- a write is stored (mounted, writable, not the status byte)
    base         : out unsigned(5 downto 0);            -- to d550_bus: the card window's place in the HyperRAM
    status       : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of d550_card is
  signal st_adr : std_logic;
begin
  st_adr    <= '1' when bank = 3 and a = x"BFFF" else '0';
  is_status <= st_adr;
  hy_rd     <= mounted and not st_adr;
  hy_wr     <= mounted and writable and not st_adr;
  base      <= base_in;
  -- F8H with no card (measured 2026-11-28, T1); FCH | ready | writable otherwise (the emulator's FFH / FEH)
  status    <= x"F8" when mounted = '0' else "111111" & '1' & writable;
end architecture;
