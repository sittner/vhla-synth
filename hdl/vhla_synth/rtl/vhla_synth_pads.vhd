-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vhla_synth_pads: the top level's pad side (docs/system.md 7.2 `pads`; shared with hdl/stage1). Every input
-- pin that is asynchronous to clk goes through two flip-flops on clk before anything reads it: here that is
-- RxD (MIDI IN, J2-1) and the key returns R0-R7 (stage 1 has no key pins and leaves them at 1). The outputs are
-- registers of the blocks already (vhla_synth_lcd's pins, the serial unit's TxD pin register), so nothing is added on
-- that side.
library ieee;
use ieee.std_logic_1164.all;

entity vhla_synth_pads is
  port (
    clk     : in  std_logic;
    rxd_pin : in  std_logic;
    rxd     : out std_logic;
    key_pin : in  std_logic_vector(7 downto 0) := (others => '1');
    key_ret : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of vhla_synth_pads is
  signal s1, s2 : std_logic := '1';                    -- idle high (the line's level with nothing sending)
  signal k1, k2 : std_logic_vector(7 downto 0) := (others => '1');   -- no key
  attribute ASYNC_REG : string;
  attribute ASYNC_REG of s1, s2, k1, k2 : signal is "TRUE";
begin
  process (clk)
  begin
    if rising_edge(clk) then
      s1 <= rxd_pin;
      s2 <= s1;
      k1 <= key_pin;
      k2 <= k1;
    end if;
  end process;
  rxd     <= s2;
  key_ret <= k2;
end architecture;
