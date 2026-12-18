-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_rx: the read words from the oversampled pins (hdl/hyperram/README.md 3.3). hyperram_io samples RWDS and
-- DQ[7:0] six times per clock (an ISERDESE2 at 3 x the clock, both edges: every 1.695 ns); this block finds RWDS's
-- transitions in the sample stream and takes each byte from the DQ sample one behind the first RWDS sample after the
-- transition (1.695 ... 3.39 ns behind the RWDS edge). Data and RWDS leave the device edge aligned: DQ valid within
-- 0.8 ns of RWDS's edge, invalid at most 0.8 ns before the next (tDSS, tDSH, p. 39 Table 10.3). RWDS rising = byte A,
-- falling = byte B (p. 10 note 4). Armed by the controller in the read's latency (RWDS low there, p. 29 Table 8.1)
-- for one or two words; it ignores RWDS outside (the refresh indication during CA, writes).
-- No vendor primitive.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.hyperram_pkg.all;

entity hyperram_rx is
  generic (FAULT : natural := 0);          -- 7: the byte from the first sample after the edge, not the second
  port (
    clk, rst : in  std_logic;
    s_rwds   : in  std_logic_vector(5 downto 0);    -- one clock's samples, 0 the earliest
    s_dq     : in  std_logic_vector(47 downto 0);   -- sample k = bits 8 k + 7 .. 8 k
    arm      : in  std_logic;                       -- from the next clock on: take 1 or 2 words
    arm_n2   : in  std_logic;
    valid    : out std_logic;
    word     : out std_logic_vector(15 downto 0)    -- bus order: 15-8 byte A
  );
end entity;

architecture rtl of hyperram_rx is
  constant OFS : natural := 1 - b2n(FAULT = 7);
  signal pr   : std_logic_vector(5 downto 0) := (others => '0');
  signal pd   : std_logic_vector(47 downto 0) := (others => '0');
  signal rb   : std_logic := '0';
  signal left : natural range 0 to 4 := 0;            -- transitions still to take
  signal ba   : std_logic_vector(7 downto 0) := (others => '0');
  signal v    : std_logic := '0';
  signal w    : std_logic_vector(15 downto 0) := (others => '0');
begin
  process (clk)
    variable r    : std_logic_vector(12 downto 0);      -- r(0) the sample before the window, r(1 .. 12) samples 0 .. 11
    variable d    : std_logic_vector(95 downto 0);
    variable n    : natural range 0 to 4;
    variable a    : std_logic_vector(7 downto 0);
    variable byte : std_logic_vector(7 downto 0);
  begin
    if rising_edge(clk) then
      r := s_rwds & pr & rb;
      d := s_dq & pd;
      n := left; a := ba;
      v <= '0';
      for kk in 0 to 5 loop
        if n > 0 and r(kk + 1) /= r(kk) then
          byte := d(8 * (kk + OFS) + 7 downto 8 * (kk + OFS));
          if r(kk + 1) = '1' then
            if n mod 2 = 0 then a := byte; n := n - 1; end if;         -- byte A on the rise
          elsif n mod 2 = 1 then
            v <= '1'; w <= a & byte; n := n - 1;                       -- byte B on the fall: the word
          end if;
        end if;
      end loop;
      left <= n; ba <= a;
      rb <= pr(5); pr <= s_rwds; pd <= s_dq;
      if arm = '1' then
        left <= 4 when arm_n2 = '1' else 2;
      end if;
      if rst = '1' then
        left <= 0; v <= '0';
      end if;
    end if;
  end process;
  valid <= v;
  word  <= w;
end architecture;
