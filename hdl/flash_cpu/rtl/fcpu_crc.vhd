-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_crc: the flash CPU's CRC32 unit (docs/system.md 7.4.1: "the zlib CRC32 of the SPI master's CRC unit, one
-- definition for the flash CPU, the host tools and mkflash.py"; fw/flash/hw.h R_CRC, R_CRC_IN8, R_CRC_IN32): CRC-32
-- reflected, polynomial EDB88320H, FFFFFFFFH in, the value read is the complement (zlib's crc32()).
-- One byte a clock (an 8-bit step of the shift register: a few XOR levels). A byte comes from `in8` (a SPI data read's
-- byte or an R_CRC_IN8 write) and is taken at once; `in32` takes four bytes, bits 7-0 first: the first in its clock,
-- the other three in the next three clocks, during which `busy` is 1 (fcpu_io makes the next access to the unit or
-- to the SPI data register wait for it). `restart` (an R_CRC write) sets FFFFFFFFH.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_crc is
  port (
    clk, rst : in  std_logic;
    restart  : in  std_logic;
    in8      : in  std_logic;
    in32     : in  std_logic;
    din      : in  std_logic_vector(31 downto 0);      -- in8: bits 7-0
    busy     : out std_logic;
    crc      : out std_logic_vector(31 downto 0)
  );
end entity;

architecture rtl of fcpu_crc is
  signal c : std_logic_vector(31 downto 0) := (others => '1');
  signal q : std_logic_vector(23 downto 0) := (others => '0');
  signal n : unsigned(1 downto 0) := "00";              -- bytes left in q

  function step(cv : std_logic_vector(31 downto 0); b : std_logic_vector(7 downto 0)) return std_logic_vector is
    variable r : std_logic_vector(31 downto 0);
  begin
    r := cv xor (x"000000" & b);
    for i in 0 to 7 loop
      if r(0) = '1' then r := ('0' & r(31 downto 1)) xor x"EDB88320"; else r := '0' & r(31 downto 1); end if;
    end loop;
    return r;
  end function;
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if restart = '1' then
        c <= (others => '1'); n <= "00";
      elsif n /= 0 then
        c <= step(c, q(7 downto 0));
        q <= x"00" & q(23 downto 8);
        n <= n - 1;
      elsif in32 = '1' then
        c <= step(c, din(7 downto 0));
        q <= din(31 downto 8);
        n <= "11";
      elsif in8 = '1' then
        c <= step(c, din(7 downto 0));
      end if;
      if rst = '1' then
        c <= (others => '1'); n <= "00";
      end if;
    end if;
  end process;
  busy <= '1' when n /= 0 else '0';
  crc  <= not c;
end architecture;
