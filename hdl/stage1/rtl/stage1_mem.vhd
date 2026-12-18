-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The first-stage top level's two block RAMs (docs/system.md 7.2 `mem_eprom`, `mem_work`; hdl/stage1/README.md 4):
--   mem_eprom  the EPROM's 2000-FFFF, 56 KiB: all zero at configuration (EP_INIT = false: the flash CPU loads it,
--              docs/system.md 7.4.2) or the package stage1_eprom_pkg (EP_INIT = true), which tools/gen_eprom.py writes
--              into build/ from build/remon/remon.bin. Two ports (7.2's "second port"): port A the CPU's, read only, at
--              d550_bus's eprom_a (a register: valid from the clock behind the cycle's first bus_rd clock), registered
--              read (the byte from the clock behind that); port B the flash CPU's (fw/flash/hw.h EPROM_BASE: byte
--              stores and loads), b_a / b_we / b_d, registered read b_q; a port B write below 2000H is dropped (the
--              8 KiB part would alias it into 2000-3FFF).
--   mem_work   the work RAM C000-DFFF, 8 KiB (IC23): one port, registered read at d550_bus's latched address, the
--              write on d550_bus's write strobe. Content 00H after configuration (the original's SRAM is undefined).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.stage1_eprom_pkg.all;

entity mem_eprom is
  generic (EP_INIT : boolean := false);
  port (
    clk : in  std_logic;
    a    : in  unsigned(15 downto 0);                  -- port A: 2000-FFFF (d550_bus's eprom_a), read only
    q    : out std_logic_vector(7 downto 0);
    b_a  : in  unsigned(15 downto 0) := (others => '0');   -- port B: the flash CPU's
    b_we : in  std_logic := '0';
    b_d  : in  std_logic_vector(7 downto 0) := x"00";
    b_q  : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of mem_eprom is
  -- three power-of-two parts on the address bits (2000-3FFF 8 KiB, 4000-7FFF 16 KiB, 8000-FFFF 32 KiB), so that the
  -- synthesis maps 56 KiB (14 RAMB36 = 28 RAMB18, docs/system.md 6.0.2) and not a 64 KiB array (16 RAMB36)
  type r8_t  is array (0 to 8191) of std_logic_vector(7 downto 0);
  type r16_t is array (0 to 16383) of std_logic_vector(7 downto 0);
  type r32_t is array (0 to 32767) of std_logic_vector(7 downto 0);
  function part8 return r8_t is
    variable r : r8_t := (others => (others => '0'));
  begin
    if EP_INIT then for i in r'range loop r(i) := EPROM(i); end loop; end if;
    return r;
  end function;
  function part16 return r16_t is
    variable r : r16_t := (others => (others => '0'));
  begin
    if EP_INIT then for i in r'range loop r(i) := EPROM(16#2000# + i); end loop; end if;
    return r;
  end function;
  function part32 return r32_t is
    variable r : r32_t := (others => (others => '0'));
  begin
    if EP_INIT then for i in r'range loop r(i) := EPROM(16#6000# + i); end loop; end if;
    return r;
  end function;
  signal ROM8  : r8_t  := part8;
  signal ROM16 : r16_t := part16;
  signal ROM32 : r32_t := part32;
  signal q8, q16, q32, p8, p16, p32 : std_logic_vector(7 downto 0) := (others => '0');
  signal sel, psel : std_logic_vector(1 downto 0) := "00";
begin
  -- (an address below 2000H, the latched address of another target, reads the 8 KiB part: not selected by d550_bus)
  process (clk)
  begin
    if rising_edge(clk) then
      if b_we = '1' and b_a(15 downto 13) /= "000" then
        case b_a(15 downto 14) is
          when "00" => ROM8(to_integer(b_a(12 downto 0))) <= b_d;   -- 2000-3FFF
          when "01" => ROM16(to_integer(b_a(13 downto 0))) <= b_d;
          when others => ROM32(to_integer(b_a(14 downto 0))) <= b_d;
        end case;
      end if;
      q8  <= ROM8(to_integer(a(12 downto 0)));
      q16 <= ROM16(to_integer(a(13 downto 0)));
      q32 <= ROM32(to_integer(a(14 downto 0)));
      sel <= std_logic_vector(a(15 downto 14));
      p8  <= ROM8(to_integer(b_a(12 downto 0)));
      p16 <= ROM16(to_integer(b_a(13 downto 0)));
      p32 <= ROM32(to_integer(b_a(14 downto 0)));
      psel <= std_logic_vector(b_a(15 downto 14));
    end if;
  end process;
  q   <= q32 when sel(1) = '1' else q16 when sel(0) = '1' else q8;
  b_q <= p32 when psel(1) = '1' else p16 when psel(0) = '1' else p8;
end architecture;

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity mem_work is
  port (
    clk : in  std_logic;
    a   : in  unsigned(12 downto 0);
    we  : in  std_logic;
    d   : in  std_logic_vector(7 downto 0);
    q   : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of mem_work is
  type ram_t is array (0 to 8191) of std_logic_vector(7 downto 0);
  signal ram : ram_t := (others => (others => '0'));
  signal q_r : std_logic_vector(7 downto 0) := (others => '0');
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if we = '1' then
        ram(to_integer(a)) <= d;
      end if;
      q_r <= ram(to_integer(a));
    end if;
  end process;
  q <= q_r;
end architecture;
