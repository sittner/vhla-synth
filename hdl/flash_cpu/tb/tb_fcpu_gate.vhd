-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_fcpu_gate: the address gate of docs/system.md 7.4.1 in fcpu_spi, judged at the pins (hdl/flash_cpu/README.md 7.1).
-- A monitor takes every bit the flash would take (MOSI at a rising SCK while S# is low) and counts the selections. The
-- cases, each a selection as the program makes it (select, the bytes, deselect):
--   1 every first byte 00-FF: 03 05 06 04 9F 70 50 02 D8 reach the flash (S# low for them), every other byte never
--     does (S# stays high for the whole selection) and sets `refused`; a byte that passes leaves it clear
--   2 PP (02) and SE (D8) with every second byte 00-FF, `boot` 0 and 1: 30-7F pass, 20-2B pass only with `boot`; a
--     pass gives the flash all four bytes; a refusal gives it the command byte only, S# rising behind its 8th bit and
--     before the first SCK of the refused byte (no SCK rise with S# low after it), `refused` set
--   3 a READ in auto mode: the stream of reads goes out under S# low, no byte decided, the bytes in from MISO
--   4 busy from the write on: a status look in the clock behind a decided byte's write shows busy
--   5 the next selection clears `refused`
-- FAULT is passed to fcpu_spi (planted faults: 1 no address check, 2 a refused address byte under S# low, 3 `boot`
-- ignored); the bench prints "GATE PASS" or the first failures and "GATE FAIL n".
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.env.all;

entity tb_fcpu_gate is
  generic (FAULT : natural := 0);
end entity;

architecture sim of tb_fcpu_gate is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal boot, wr_data, rd_data, wr_ctrl : std_logic := '0';
  signal wdata, rxd : std_logic_vector(7 downto 0) := x"00";
  signal busy, ovr, refused, sel, auto, sck, cs_n, mosi, miso : std_logic;
  -- the monitor
  type bytes_t is array (0 to 15) of std_logic_vector(7 downto 0);
  signal mon_b    : bytes_t;
  signal mon_n    : natural := 0;                      -- whole bytes taken under S# low in this selection
  signal mon_bits : natural := 0;                      -- bits taken under S# low in this selection
  signal mon_sel  : natural := 0;                      -- S# falls
  signal clr      : std_logic := '0';
  signal errs     : natural := 0;
begin
  clk <= not clk after 5.086 ns;
  miso <= mosi;                                        -- a loop back: the byte in is the byte out

  dut : entity work.fcpu_spi
    generic map (PRE => 2, FAULT => FAULT)
    port map (clk => clk, rst => rst, boot => boot, wr_data => wr_data, rd_data => rd_data, wr_ctrl => wr_ctrl,
              wdata => wdata, rxd => rxd, busy => busy, ovr => ovr, refused => refused, sel => sel, auto => auto,
              sck => sck, cs_n => cs_n, mosi => mosi, miso => miso);

  mon : process (sck, cs_n, clr)
    variable sr : std_logic_vector(7 downto 0);
    variable nb, n : natural;
  begin
    if clr'event and clr = '1' then
      nb := 0; n := 0; mon_n <= 0; mon_bits <= 0;
    end if;
    if cs_n'event and cs_n = '0' then mon_sel <= mon_sel + 1; end if;
    if sck'event and sck = '1' and cs_n = '0' then
      sr := sr(6 downto 0) & mosi;
      nb := nb + 1; mon_bits <= nb;
      if nb mod 8 = 0 then mon_b(n) <= sr; n := n + 1; mon_n <= n; end if;
    end if;
  end process;

  process
    variable e : natural := 0;
    variable s0 : natural;

    procedure tick(n : natural := 1) is
    begin
      for i in 1 to n loop wait until rising_edge(clk); end loop;
      wait for 1 ns;                                   -- the registers of this edge settled
    end procedure;
    procedure fail(s : string) is
    begin
      e := e + 1;
      if e <= 20 then report "GATE: " & s severity error; end if;
    end procedure;
    procedure ctrl(v : std_logic_vector(7 downto 0)) is
    begin
      wdata <= v; wr_ctrl <= '1'; tick; wr_ctrl <= '0';
    end procedure;
    procedure wait_idle is
    begin
      tick;
      while busy = '1' loop tick; end loop;
    end procedure;
    -- a byte written; `look`: the status in the clock behind the write must show busy (case 4)
    procedure put(b : std_logic_vector(7 downto 0); look : boolean := false) is
    begin
      wdata <= b; wr_data <= '1'; tick; wr_data <= '0';
      if look and busy /= '1' then fail("busy not shown behind the write of " & to_hstring(b)); end if;
      wait_idle;
    end procedure;
    procedure start_sel is
    begin
      clr <= '1'; tick; clr <= '0';
      ctrl(x"01");
    end procedure;
    procedure end_sel is
    begin
      ctrl(x"00"); tick(3);
    end procedure;
    function in_cmd(b : natural) return boolean is
    begin
      return b = 16#03# or b = 16#05# or b = 16#06# or b = 16#04# or b = 16#9F# or b = 16#70# or b = 16#50#
             or b = 16#02# or b = 16#D8#;
    end function;
  begin
    tick(4); rst <= '0'; tick(20);
    -- 1: every first byte
    for b in 0 to 255 loop
      start_sel;
      s0 := mon_sel;
      put(std_logic_vector(to_unsigned(b, 8)), true);
      if in_cmd(b) then
        if mon_n /= 1 or mon_b(0) /= std_logic_vector(to_unsigned(b, 8)) or mon_bits /= 8 then
          fail("command " & to_hstring(to_unsigned(b, 8)) & " did not reach the flash whole");
        end if;
        if refused = '1' then fail("refused set for command " & to_hstring(to_unsigned(b, 8))); end if;
      else
        if mon_bits /= 0 or mon_sel /= s0 then fail("byte " & to_hstring(to_unsigned(b, 8)) & " reached the flash"); end if;
        if refused /= '1' then fail("refused not set for " & to_hstring(to_unsigned(b, 8))); end if;
        put(x"30");                                     -- nothing behind a refused command reaches the flash either
        if mon_bits /= 0 then fail("a byte behind refused " & to_hstring(to_unsigned(b, 8)) & " reached the flash"); end if;
      end if;
      end_sel;
    end loop;
    -- 2: PP / SE with every second byte, boot 0 and 1
    for bt in 0 to 1 loop
      boot <= '1' when bt = 1 else '0';
      for c in 0 to 1 loop
        for b in 0 to 255 loop
          start_sel;
          if c = 0 then put(x"02"); else put(x"D8"); end if;
          put(std_logic_vector(to_unsigned(b, 8)), true);
          put(x"00"); put(x"00");
          if c = 0 then put(x"5A"); end if;
          if (b >= 16#30# and b <= 16#7F#) or (bt = 1 and b >= 16#20# and b <= 16#2B#) then
            if mon_n /= 4 + (1 - c) or mon_b(1) /= std_logic_vector(to_unsigned(b, 8)) then
              fail("cmd " & integer'image(c) & " addr " & to_hstring(to_unsigned(b, 8)) & " boot " & integer'image(bt) &
                   ": refused (bytes " & integer'image(mon_n) & ")");
            end if;
            if refused = '1' then fail("refused set for a passing address " & to_hstring(to_unsigned(b, 8))); end if;
          else
            if mon_bits /= 8 then
              fail("cmd " & integer'image(c) & " addr " & to_hstring(to_unsigned(b, 8)) & " boot " & integer'image(bt) &
                   ": the flash took " & integer'image(mon_bits) & " bits, not the command's 8 alone");
            end if;
            if refused /= '1' then fail("refused not set for address " & to_hstring(to_unsigned(b, 8))); end if;
          end if;
          end_sel;
        end loop;
      end loop;
    end loop;
    boot <= '0';
    -- 3: a READ in auto mode
    start_sel;
    put(x"03"); put(x"30"); put(x"00"); put(x"00");
    ctrl(x"03");
    rd_data <= '1'; tick; rd_data <= '0'; wait_idle;
    for i in 1 to 6 loop
      rd_data <= '1'; tick; rd_data <= '0'; wait_idle;
      if rxd /= x"FF" then fail("auto mode: the byte in is not the FFH shifted out"); end if;
    end loop;
    if mon_n /= 4 + 7 then fail("auto mode: " & integer'image(mon_n) & " bytes under S# low, not 11"); end if;
    end_sel;
    -- 5: a refusal, then a new selection clears it
    start_sel; put(x"AB"); end_sel;
    if refused /= '1' then fail("refused not set"); end if;
    start_sel; put(x"05");
    if refused /= '0' then fail("refused not cleared by the next selection"); end if;
    end_sel;
    errs <= e;
    tick;
    if e = 0 then report "GATE PASS" severity note; else report "GATE FAIL " & integer'image(e) severity note; end if;
    finish;
  end process;
end architecture;
