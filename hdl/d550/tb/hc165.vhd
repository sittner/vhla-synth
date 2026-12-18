-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hc165: the carrier's 74HC165 for the testbench (hdl/d550/README.md 1.4), wired as there: A-H = R0-R7, SER = 1,
-- CLK INH = 0. Time is counted in system clocks (the testbench's clock is not real time, and it skips idle gaps):
-- the pins are looked at on the falling edge of clk, i.e. as the FPGA's registers drive them in that clock; a change
-- reaches the part T_CO behind the edge. Behaviour (the family's function table): SH/LD low loads A-H (transparent,
-- QH = H); CLK rising with SH/LD high shifts towards QH, SER into A. QH is 'X' from a change of the register until
-- T_CO + T_PD + T_IN behind it, so that a sample taken by the FPGA inside that window gives 'X'.
-- Assertions (each counted in viol and reported): SH/LD low shorter than T_W; CLK high or low shorter than T_W; CLK
-- rising while SH/LD is low or less than T_SU behind SH/LD rising; A-H changing less than T_SU before or T_H after SH/LD
-- rising. The figures: README 1.4 (74HC at 3.3 V interpolated, 25 degC, [O]).
library ieee;
use ieee.std_logic_1164.all;

entity hc165 is
  generic (
    T_CLK : real := 1000.0 / 98.304;   -- ns per system clock
    T_CO  : real := 6.0;               -- FPGA output register to the part's pin
    T_IN  : real := 2.0;               -- the part's QH to the FPGA's input register (set-up included)
    T_PD  : real := 88.0;              -- CLK -> QH, SH/LD -> QH, H -> QH (max)
    T_W   : real := 47.0;              -- SH/LD low, CLK high, CLK low (min)
    T_SU  : real := 44.0;              -- SH/LD high before CLK rising; A-H before SH/LD rising (min)
    T_H   : real := 5.0                -- A-H after SH/LD rising (min)
  );
  port (
    clk  : in  std_logic;
    ld_n : in  std_logic;
    ck   : in  std_logic;
    d    : in  std_logic_vector(7 downto 0);
    q    : out std_logic;
    viol : out natural
  );
end entity;

architecture model of hc165 is
begin
  process (clk)
    variable n : natural := 0;                         -- falling edges seen
    variable reg : std_logic_vector(7 downto 0) := (others => '1');
    variable ld_l, ck_l : std_logic := '1';
    variable d_l : std_logic_vector(7 downto 0) := (others => '1');
    variable t_ld_f, t_ld_r, t_ck_r, t_ck_f, t_d, t_q : integer := -1000000;
    variable nv : natural := 0;
    variable first : boolean := true;
    procedure bad(s : string) is
    begin
      nv := nv + 1;
      report "74HC165: " & s severity error;
    end procedure;
    function ns(k : integer) return real is
    begin
      return real(k) * T_CLK;
    end function;
  begin
    if falling_edge(clk) then
      n := n + 1;
      if first then
        ld_l := ld_n; ck_l := ck; d_l := d; first := false;
      end if;
      if d /= d_l then
        if ld_l = '1' and ld_n = '1' and ns(n - t_ld_r) < T_H then
          bad("A-H changed " & real'image(ns(n - t_ld_r)) & " ns behind SH/LD rising (t_h)");
        end if;
        t_d := n;
      end if;
      if ld_n = '0' and ld_l = '1' then
        t_ld_f := n;
      elsif ld_n = '1' and ld_l = '0' then
        if ns(n - t_ld_f) < T_W then
          bad("SH/LD low for " & real'image(ns(n - t_ld_f)) & " ns (t_w)");
        end if;
        if ns(n - t_d) < T_SU then
          bad("A-H changed " & real'image(ns(n - t_d)) & " ns before SH/LD rising (t_su)");
        end if;
        t_ld_r := n;
      end if;
      if ck = '1' and ck_l = '0' then
        if ns(n - t_ck_f) < T_W then
          bad("CLK low for " & real'image(ns(n - t_ck_f)) & " ns (t_w)");
        end if;
        if ld_n = '0' then
          bad("CLK rising while SH/LD is low");
        elsif ns(n - t_ld_r) < T_SU then
          bad("CLK rising " & real'image(ns(n - t_ld_r)) & " ns behind SH/LD rising (t_su)");
        end if;
        t_ck_r := n;
        if ld_n = '1' then
          reg := reg(6 downto 0) & '1';              -- SER = 1
          t_q := n;
        end if;
      elsif ck = '0' and ck_l = '1' then
        if ns(n - t_ck_r) < T_W then
          bad("CLK high for " & real'image(ns(n - t_ck_r)) & " ns (t_w)");
        end if;
        t_ck_f := n;
      end if;
      if ld_n = '0' then
        if ld_l = '1' or d(7) /= reg(7) then
          t_q := n;
        end if;
        reg := d;
      end if;
      ld_l := ld_n; ck_l := ck; d_l := d;
      -- QH for the FPGA's sample at the next rising edge, (n + 1 - t_q) clocks behind the change
      if ns(n + 1 - t_q) < T_CO + T_PD + T_IN then
        q <= 'X';
      else
        q <= reg(7);
      end if;
      viol <= nv;
    end if;
  end process;
end architecture;
