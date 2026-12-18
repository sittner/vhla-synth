-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage1_pads: the first-stage top level's pad side (docs/system.md 7.2 `pads`; hdl/stage1/README.md 5). Every input
-- pin that is asynchronous to clk goes through two flip-flops on clk before anything reads it: in stage 1 that is
-- RxD (MIDI IN, J2-1) only (the key returns R0-R7 have no pins yet: 6.0.4 (c)). The outputs are registers of the
-- blocks already (the gate array's LCD pins, the serial unit's TxD pin register), so nothing is added on that side.
library ieee;
use ieee.std_logic_1164.all;

entity stage1_pads is
  port (
    clk     : in  std_logic;
    rxd_pin : in  std_logic;
    rxd     : out std_logic
  );
end entity;

architecture rtl of stage1_pads is
  signal s1, s2 : std_logic := '1';                    -- idle high (the line's level with nothing sending)
  attribute ASYNC_REG : string;
  attribute ASYNC_REG of s1, s2 : signal is "TRUE";
begin
  process (clk)
  begin
    if rising_edge(clk) then
      s1 <= rxd_pin;
      s2 <= s1;
    end if;
  end process;
  rxd <= s2;
end architecture;
