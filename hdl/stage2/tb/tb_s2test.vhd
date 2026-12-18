-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_s2test: stage2_test alone (hdl/stage2/README.md 7.4), the quick check of the LA32 control and the capture: a frame
-- start every FRAME clocks, a stand-in of the LA32's words (latched in the clock of a frame start in which its ce is
-- high: the words of the frame that ends there, a known function of the frames it ran), the CPU's bus cycles as the core
-- makes them (the address, bus_wr / bus_rd for some clocks, the strobe at their fall). It prints what the host would read
-- (lines "R name value"); tools/s2unit.py computes what the registers must hold and judges.
--   stepped mode: no frame runs before a count is written; a count of N runs exactly N frames (FD04 bit 3 while
--   pending / running, bit 6 = ce), the frames captured, their CRC32 (zlib) and the buffer's words; a second count
--   continues; free run: ce high from the next frame start; the LA32's reset bit; the /INT count
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.la32_pkg.all;

entity tb_s2test is
  generic (STALE : boolean := false; FRAME : positive := 200);
end entity;

architecture sim of tb_s2test is
  signal clk : std_logic := '0';
  signal done : boolean := false;
  signal rst : std_logic := '1';
  signal fs : std_logic := '0';
  signal bus_a : unsigned(15 downto 0) := (others => '0');
  signal bus_as, bus_we, bus_rd, bus_wr : std_logic := '0';
  signal bus_dout : std_logic_vector(7 downto 0) := (others => '0');
  signal sel, la_ce, la_rst, ok : std_logic;
  signal dout : std_logic_vector(7 downto 0);
  signal la_word : la32_words_t := (others => (others => '0'));
  signal la_int_n : std_logic := '1';
  signal ran : natural := 0;                           -- frames the stand-in ran
  signal cnt : natural := 0;
begin
  clk <= not clk after 5 ns when not done;

  dut : entity work.stage2_test
    generic map (BUILD_ID => x"A1B2C3D4", STALE => STALE)
    port map (clk => clk, rst => rst, fs => fs, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we, bus_rd => bus_rd,
              bus_wr => bus_wr, bus_wait => '0', state_ce => '1', bus_dout => bus_dout, sel => sel, dout => dout,
              c_req => '0', c_we => '0', hy_valid => '0', pcm_req => '0', pcm_valid => '0', la_ce => la_ce,
              la_rst => la_rst, la_word => la_word, la_int_n => la_int_n, hy_ready => '1', hy_err => '0',
              id0 => x"0C83", cr0rb => x"8FFF", boot => '0', b_status => x"6", b_settings => x"02", b_card => "00",
              card_stb => open, card_mnt => open, card_wrt => open, ok => ok);

  -- the frame starts and the stand-in of the LA32: in a frame start's clock with ce high its frame ends, the words
  -- latch at the clock's end: frame n (n = 1, 2, ...) gives (3n + 1, -5n, 7n - 100, 1000 - n); held in reset: 0
  process (clk)
  begin
    if rising_edge(clk) then
      fs <= '0';
      if cnt = FRAME - 2 then fs <= '1'; end if;
      if cnt = FRAME - 1 then cnt <= 0; else cnt <= cnt + 1; end if;
      if fs = '1' and la_ce = '1' and la_rst = '0' then
        la_word(0) <= to_signed(3 * (ran + 1) + 1, 16); la_word(1) <= to_signed(-5 * (ran + 1), 16);
        la_word(2) <= to_signed(7 * (ran + 1) - 100, 16); la_word(3) <= to_signed(1000 - (ran + 1), 16);
        ran <= ran + 1;
      end if;
    end if;
  end process;

  main : process
    variable o : line;
    variable v : std_logic_vector(7 downto 0);
    procedure tick(n : natural := 1) is
    begin
      for i in 1 to n loop wait until rising_edge(clk); end loop;
      wait for 1 ns;
    end procedure;
    procedure wr(a : natural; d : natural) is            -- a write cycle: T2 address strobe, /WR three clocks
    begin
      bus_a <= to_unsigned(a, 16); bus_we <= '1'; bus_as <= '1'; tick; bus_as <= '0';
      bus_dout <= std_logic_vector(to_unsigned(d, 8)); bus_wr <= '1'; tick(3); bus_wr <= '0'; bus_we <= '0'; tick(3);
    end procedure;
    procedure rd(a : natural; r : out std_logic_vector(7 downto 0)) is
    begin
      bus_a <= to_unsigned(a, 16); bus_we <= '0'; bus_as <= '1'; tick; bus_as <= '0';
      bus_rd <= '1'; tick(3); r := dout; bus_rd <= '0'; tick(3);
    end procedure;
    procedure show(name : string; a : natural; n : natural) is
    begin
      write(o, "R " & name);
      for i in 0 to n - 1 loop rd(a + i, v); write(o, " " & to_hstring(v)); end loop;
      writeline(output, o);
    end procedure;
    procedure wait_idle is                               -- FD04 bit 3 clear (at most 40 frames)
    begin
      for i in 1 to 40 * FRAME / 10 loop
        rd(16#FD04#, v);
        exit when v(3) = '0';
      end loop;
    end procedure;
  begin
    tick(5); rst <= '0'; tick(3 * FRAME);
    show("free", 16#FD04#, 1);                           -- free run after reset: ce high
    wr(16#FD02#, 16#05#); tick(2 * FRAME);               -- stepped, the LA32 in reset
    show("stepped_reset", 16#FD04#, 1);
    wr(16#FD02#, 16#03#); wr(16#FD03#, 16#03#);          -- released, capture on; clear
    tick(3 * FRAME);
    show("idle", 16#FD04#, 1);
    show("before", 16#FD28#, 9);                         -- nothing ran
    write(o, "M ran " & integer'image(ran)); writeline(output, o);
    wr(16#FD2F#, 5); wr(16#FD30#, 0);
    show("pending", 16#FD04#, 1);
    wait_idle;
    show("after5", 16#FD28#, 9);
    write(o, "M ran " & integer'image(ran)); writeline(output, o);
    wr(16#FD2F#, 3); wr(16#FD30#, 0);
    wait_idle;
    tick(2 * FRAME);
    show("after8", 16#FD28#, 9);
    write(o, "M ran " & integer'image(ran)); writeline(output, o);
    wr(16#FD31#, 0); wr(16#FD32#, 0);
    write(o, string'("R buf"));
    for i in 0 to 31 loop rd(16#FD33#, v); write(o, " " & to_hstring(v)); rd(16#FD34#, v); write(o, " " & to_hstring(v)); end loop;
    writeline(output, o);
    show("id", 16#FD35#, 4);
    la_int_n <= '0'; tick(3); la_int_n <= '1'; tick(3); la_int_n <= '0'; tick(3);
    show("ints", 16#FD39#, 1);
    wr(16#FD02#, 16#02#); tick(2 * FRAME);               -- free run, capture on: frames captured on and on
    show("freerun", 16#FD04#, 1);
    write(o, string'("END")); writeline(output, o);
    done <= true;
    wait;
  end process;
end architecture;
