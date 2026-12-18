-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Testbench of vol_pot (hdl/vol_pot/README.md 2): the pot's comparator output as segments of fixed high / low clock
-- counts (a stop = a steady level), and at each segment's end the checks:
--   pos  = floor(1024 h / (h + l)) exactly (the windows hold whole periods), 0 / 1023 at a stop
--   held = pos when the segment moved it by HYST or more (every segment below does, except the jitter segment)
--   idx  = held / 8 after the glide; gain = VOL_TABLE(idx)
-- and along the way: gain = unity from the first clock until the first window closes; idx moves by one step at a time,
-- never two within GSTEP clocks; in the jitter segment (high time alternating by +-JIT clocks between periods) held
-- never changes.
-- REAL = 1: the clone's generics (WIN 2^21, TMO 2^22, GSTEP 2048) on three segments at the carrier circuit's frequencies.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.vol_pot_table_pkg.all;

entity tb_vol_pot is
  generic (REAL : natural := 0);
end entity;

architecture sim of tb_vol_pot is
  function sel(c : boolean; a, b : positive) return positive is
  begin
    if c then return a; else return b; end if;
  end function;
  constant WIN   : positive := sel(REAL = 1, 2 ** 21, 4096);
  constant TMO   : positive := sel(REAL = 1, 2 ** 22, 8192);
  constant GSTEP : positive := sel(REAL = 1, 2048, 16);
  constant HYST  : positive := 6;
  signal clk, pot : std_logic := '0';
  signal gain : unsigned(16 downto 0);
  signal pos, held : unsigned(9 downto 0);
  signal idx : unsigned(6 downto 0);
  -- a segment: high and low clocks per period (h = 0: steady low, l = 0: steady high), its length in clocks, jitter
  type seg_t is record h, l, len, jit : natural; end record;
  type seg_arr is array (natural range <>) of seg_t;
  -- scaled: windows 4096 ... 8192 clocks; a segment holds 4 windows and the whole glide
  constant LS : natural := 4 * TMO + 130 * GSTEP;
  constant SEGS : seg_arr := (
    (50, 50, LS, 0), (10, 90, LS, 0), (90, 10, LS, 0), (1, 200, LS, 0), (333, 667, LS, 0), (7, 13, LS, 0),
    (0, 1, LS, 0),                   -- the counter-clockwise stop: mute
    (1, 0, LS, 0),                   -- the clockwise stop: unity
    (3, 3000, LS, 0),                -- 0.1 % at a slow rate (3003 clocks per period, under TMO - WIN)
    (2999, 4, LS, 0),                -- 99.9 %
    (101, 99, LS, 0),                -- 50.5 %: then the jitter segment around it
    (101, 99, LS, 1));               -- high time 100 / 102 alternating: pos jitters, held must not move
  -- REAL: the circuit's 16.5 kHz at 50 % (5958 clocks), 650 Hz at 1 % (151 230 clocks), then the stop low
  constant LR : natural := 4 * TMO + 130 * GSTEP;
  constant SEGS_R : seg_arr := ((2979, 2979, LR, 0), (1512, 149718, LR, 0), (0, 1, LR, 0));
begin
  dut : entity work.vol_pot
    generic map (WIN => WIN, TMO => TMO, GSTEP => GSTEP, HYST => HYST)
    port map (clk => clk, pot => pot, gain => gain, pos => pos, held => held, idx => idx);

  tb : process
    variable e, nseg : natural := 0;
    variable s : seg_t;
    variable ph, per, hh, k, last_mv, clkn : natural := 0;
    variable flip : boolean := false;
    variable idx_p : unsigned(6 downto 0);
    variable held_p : unsigned(9 downto 0);
    variable first : boolean := true;
    variable expect : natural;
    impure function segs_n return natural is
    begin
      if REAL = 1 then return SEGS_R'length; else return SEGS'length; end if;
    end function;
    procedure fail(msg : string) is
    begin
      e := e + 1; report "segment " & integer'image(nseg) & ": " & msg severity error;
    end procedure;
  begin
    wait for 1 ns;
    idx_p := idx; held_p := held;
    for i in 0 to segs_n - 1 loop
      nseg := i;
      if REAL = 1 then s := SEGS_R(i); else s := SEGS(i); end if;
      ph := 0; flip := false; hh := s.h;
      for c in 0 to s.len - 1 loop
        -- the pot's level for this clock
        if s.h = 0 then pot <= '0';
        elsif s.l = 0 then pot <= '1';
        else
          if ph < hh then pot <= '1'; else pot <= '0'; end if;
          ph := ph + 1;
          if ph = hh + s.l then
            ph := 0;
            if s.jit > 0 then flip := not flip; if flip then hh := s.h - s.jit; else hh := s.h + s.jit; end if; end if;
          end if;
        end if;
        clk <= '1'; wait for 5 ns; clk <= '0'; wait for 5 ns;
        clkn := clkn + 1;
        -- the checks along the way
        if first and pos = 1023 and gain /= to_unsigned(65536, 17) then fail("gain not unity before the first window"); end if;
        if idx /= idx_p then
          if (idx > idx_p and idx - idx_p /= 1) or (idx < idx_p and idx_p - idx /= 1) then fail("idx jumped"); end if;
          if clkn - last_mv < GSTEP and last_mv > 0 then fail("idx moved twice within GSTEP"); end if;
          last_mv := clkn;
        end if;
        if s.jit > 0 and held /= held_p then fail("held moved in the jitter segment"); end if;
        if pos /= 1023 then first := false; end if;
        idx_p := idx; held_p := held;
      end loop;
      -- the checks at the segment's end
      if s.h = 0 then expect := 0;
      elsif s.l = 0 then expect := 1023;
      else expect := (1024 * s.h) / (s.h + s.l); end if;
      if s.jit = 0 then
        if to_integer(pos) /= expect then
          fail("pos " & integer'image(to_integer(pos)) & ", expected " & integer'image(expect));
        end if;
        if to_integer(held) /= expect then
          fail("held " & integer'image(to_integer(held)) & ", expected " & integer'image(expect));
        end if;
      else
        -- the jitter: the windows hold whole periods of 200 +- 2 clocks; pos within 2 of the mean, held unchanged
        if abs (to_integer(pos) - expect) > 2 then fail("pos " & integer'image(to_integer(pos)) & " in the jitter"); end if;
      end if;
      if idx /= held(9 downto 3) then fail("idx " & integer'image(to_integer(idx)) & " did not reach held / 8"); end if;
      if gain /= VOL_TABLE(to_integer(idx)) then fail("gain is not VOL_TABLE(idx)"); end if;
      report "segment " & integer'image(i) & " (h " & integer'image(s.h) & ", l " & integer'image(s.l) & ", jitter " &
             integer'image(s.jit) & "): pos " & integer'image(to_integer(pos)) & ", held " &
             integer'image(to_integer(held)) & ", idx " & integer'image(to_integer(idx)) & ", gain " &
             integer'image(to_integer(gain));
    end loop;
    if e = 0 then report "TB PASS" severity note; else report "TB FAIL " & integer'image(e) severity failure; end if;
    wait;
  end process;
end architecture;
