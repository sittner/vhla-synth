-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The reverb working memory (the DRAM IC1-IC4 on the board, 16 K words of 24 bits): one synchronous port as the core
-- uses it (address, enable and write data in one clock; the read data registered and held while en is low; a write does
-- not change the read register). Inferred block RAM (24 RAMB18). Initial content zero, the reference's start state.
-- The array is a variable of the process (the same block RAM for synthesis; as a signal GHDL keeps 393 216 signals).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity mb87126_mem is
  port (
    clk   : in  std_logic;
    en    : in  std_logic;
    we    : in  std_logic;
    addr  : in  unsigned(13 downto 0);
    wdata : in  std_logic_vector(23 downto 0);
    rdata : out std_logic_vector(23 downto 0)
  );
end entity;

architecture rtl of mb87126_mem is
  type mem_t is array (0 to 16383) of std_logic_vector(23 downto 0);
begin
  process (clk)
    variable mem : mem_t := (others => (others => '0'));
  begin
    if rising_edge(clk) then
      if en = '1' then
        if we = '1' then
          mem(to_integer(addr)) := wdata;
        else
          rdata <= mem(to_integer(addr));
        end if;
      end if;
    end if;
  end process;
end architecture;
