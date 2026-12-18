-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The chorus delay memory (IC7 HM6264 on the board): 4 lines x 1024 words x 16 bits, one synchronous port as the core
-- uses it (address and enable in one clock, read data in the next; a write does not read). Inferred block RAM.
-- Initial content zero, the reference's start state.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity mb87137_lines is
  port (
    clk   : in  std_logic;
    en    : in  std_logic;
    we    : in  std_logic;
    addr  : in  unsigned(11 downto 0);
    wdata : in  std_logic_vector(15 downto 0);
    rdata : out std_logic_vector(15 downto 0)
  );
end entity;

architecture rtl of mb87137_lines is
  type mem_t is array (0 to 4095) of std_logic_vector(15 downto 0);
  signal mem : mem_t := (others => (others => '0'));
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if en = '1' then
        if we = '1' then
          mem(to_integer(addr)) <= wdata;
        else
          rdata <= mem(to_integer(addr));
        end if;
      end if;
    end if;
  end process;
end architecture;
