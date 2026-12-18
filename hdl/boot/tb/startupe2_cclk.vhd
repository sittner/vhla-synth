-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- startupe2_cclk: the path from STARTUPE2's USRCCLKO to the CCLK pin for simulation (hdl/boot/README.md 2): the first
-- three USRCCLKO cycles after the end of the configuration are not passed to CCLK (they switch the clock source:
-- Xilinx UG470 v1.17, PDF p. 89, "USRCCLKO"), every later one is. A
-- fixed delay DLY stands for the primitive's and the pad's (no figure in the documents here: [O]).
library ieee;
use ieee.std_logic_1164.all;

entity startupe2_cclk is
  generic (SKIP : natural := 3; DLY : time := 3 ns);
  port (usrcclko : in std_logic; cclk : out std_logic);
end entity;

architecture sim of startupe2_cclk is
  signal n : natural := 0;
  signal pass : std_logic;
begin
  process (usrcclko)
  begin
    if rising_edge(usrcclko) and n <= SKIP then n <= n + 1; end if;
  end process;
  pass <= usrcclko when n > SKIP else '0';
  cclk <= transport pass after DLY;
end architecture;
