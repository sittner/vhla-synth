-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_fcpu_io: fcpu_io's registers from both sides (hdl/flash_cpu/README.md 7.1): the core's requests as fcpu_dbus makes
-- them (io_req one clock, the operands held to the answer), the main CPU's side as d550_bus makes it (mc_wr / mc_rd one
-- clock behind the cycle; mc_rdata taken before the read strobe).
--   channel   the protocol (ARG / buffer / CMD; BUSY at once from the CMD write; the flash CPU reads CMD, ARG0-4 and
--             the buffer, writes RESULT, the buffer, STATUS, DONE; the main CPU reads STATUS, RESULT, the buffer);
--             a CMD while BUSY: not taken, OVERRUN, cleared by the next command taken; STATUS bits 6 4 3 0 as written;
--             "loader requested": set by a 1, a read strobe within 63 clocks of the set leaves it (the read's byte
--             was taken before it), the next read returns it and clears it, the read after returns 0; the failure
--             output = bit 4; the buffer pointer moved by both a read and a write; a main CPU buffer write in the
--             clock of a flash CPU buffer write: both land (on the same byte the flash CPU's, a clock later, stays);
--             a read in the clock after the other side's write sees it (both directions)
--   counters  every strobe counted, the card's only while the card register is 11; the timer counts clocks
--   card, settings, main  the values out, the hold and the reboot pulse (which clears the
--             hold), `boot` in R_MAIN bit 2
--   filter    R_PFAIL reads low after rst; the input high for 1 ms reads high; a low pulse of 1 ms - 2 clocks does
--             not pass, one of 1 ms + 3 clocks does (both edges)
--   mark      R_MARK's write on `mark`
-- CFAULT / IFAULT are passed to fcpu_io (planted faults); "IO PASS" or the failures and "IO FAIL n".
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.env.all;

entity tb_fcpu_io is
  generic (CFAULT : natural := 0; IFAULT : natural := 0);
end entity;

architecture sim of tb_fcpu_io is
  constant FILT : positive := 98304;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal io_req, io_we, io_ack : std_logic := '0';
  signal io_be : std_logic_vector(3 downto 0) := "1111";
  signal io_addr, io_wdata, io_rdata : std_logic_vector(31 downto 0) := (others => '0');
  signal boot : std_logic := '1';
  signal sck, csn, mosi : std_logic;
  signal st_tone, st_card : std_logic := '0';
  signal card_base : unsigned(5 downto 0);
  signal card_mnt, card_wrt, main_hold, main_reboot, failure, mark : std_logic;
  signal settings : std_logic_vector(7 downto 0);
  signal mark_val : std_logic_vector(31 downto 0);
  signal pfail_n : std_logic := '1';
  signal mc_a : unsigned(3 downto 0) := x"0";
  signal mc_wr, mc_rd : std_logic := '0';
  signal mc_wdata, mc_rdata : std_logic_vector(7 downto 0) := x"00";
  signal nv_ack, nv_valid : std_logic := '0';
  signal reboot_n : natural := 0;
begin
  clk <= not clk after 5.086 ns;

  dut : entity work.fcpu_io
    generic map (FILT => FILT, PRE => 2, CFAULT => CFAULT, IFAULT => IFAULT)
    port map (clk => clk, rst => rst, io_req => io_req, io_we => io_we, io_be => io_be, io_addr => io_addr,
              io_wdata => io_wdata, io_ack => io_ack, io_rdata => io_rdata, boot => boot,
              spi_sck => sck, spi_cs_n => csn, spi_mosi => mosi, spi_miso => '1',
              nv_req => open, nv_we => open, nv_n2 => open, nv_addr => open, nv_wdata => open, nv_be => open,
              nv_ack => nv_ack, nv_valid => nv_valid, nv_rdata => x"0000", hy_ready => '1',
              mrom_we => open, mrom_wa => open, mrom_wd => open, mrom_ra => open, mrom_rq => x"0000", mrom_h => '0',
              ep_we => open, ep_a => open, ep_wd => open, ep_q => x"00",
              st_tone => st_tone, st_card => st_card, card_base => card_base, card_mnt => card_mnt,
              card_wrt => card_wrt, settings => settings, main_hold => main_hold,
              main_reboot => main_reboot, pfail_n => pfail_n, mc_a => mc_a, mc_wr => mc_wr, mc_rd => mc_rd,
              mc_wdata => mc_wdata, mc_rdata => mc_rdata, failure => failure, mark => mark, mark_val => mark_val,
              cnt_rd => open);

  process (clk)
  begin
    if rising_edge(clk) then
      if main_reboot = '1' then reboot_n <= reboot_n + 1; end if;
    end if;
  end process;

  process
    variable e : natural := 0;
    variable v : std_logic_vector(31 downto 0);
    variable b : std_logic_vector(7 downto 0);
    variable t0 : unsigned(31 downto 0);

    procedure tick(n : natural := 1) is
    begin
      for i in 1 to n loop wait until rising_edge(clk); end loop;
      wait for 1 ns;
    end procedure;
    procedure fail(s : string) is
    begin
      e := e + 1;
      if e <= 20 then report "IO: " & s severity error; end if;
    end procedure;
    procedure expect(got, want : std_logic_vector; s : string) is
    begin
      if got /= want then fail(s & ": " & to_hstring(got) & " not " & to_hstring(want)); end if;
    end procedure;
    -- the flash CPU's side
    procedure rd(o : natural; vo : out std_logic_vector(31 downto 0)) is
    begin
      io_addr <= x"FFFFF" & std_logic_vector(to_unsigned(16#800# + o, 12)); io_we <= '0'; io_be <= "1111";
      io_req <= '1'; tick; io_req <= '0';
      for i in 1 to 100 loop
        exit when io_ack = '1';
        tick;
      end loop;
      vo := io_rdata;
      tick;
    end procedure;
    procedure wr(o : natural; d : std_logic_vector(31 downto 0); be : std_logic_vector(3 downto 0) := "1111") is
    begin
      io_addr <= x"FFFFF" & std_logic_vector(to_unsigned(16#800# + o, 12)); io_we <= '1'; io_be <= be;
      io_wdata <= d; io_req <= '1'; tick; io_req <= '0';
      for i in 1 to 100 loop
        exit when io_ack = '1';
        tick;
      end loop;
      tick;
    end procedure;
    -- the main CPU's side
    procedure mwr(a : natural; d : std_logic_vector(7 downto 0)) is
    begin
      mc_a <= to_unsigned(a, 4); mc_wdata <= d; mc_wr <= '1'; tick; mc_wr <= '0'; tick;
    end procedure;
    procedure mrd(a : natural; d : out std_logic_vector(7 downto 0)) is
    begin
      mc_a <= to_unsigned(a, 4); tick; d := mc_rdata; mc_rd <= '1'; tick; mc_rd <= '0'; tick;
    end procedure;
  begin
    tick(4); rst <= '0'; tick(4);
    -- the channel: a command with arguments and a buffer
    mrd(1, b); expect(b, x"00", "STATUS after rst");
    for i in 0 to 4 loop mwr(3 + i, std_logic_vector(to_unsigned(16#A0# + i, 8))); end loop;
    mwr(8, x"FE"); mwr(9, x"11"); mwr(9, x"22"); mwr(9, x"33");        -- FE, FF, then 00 (the pointer wraps)
    mrd(8, b); expect(b, x"01", "BUFPTR after three writes from FE");
    mc_a <= x"0"; mc_wdata <= x"15"; mc_wr <= '1'; tick; mc_wr <= '0';
    mc_a <= x"1"; tick; expect(mc_rdata, x"80", "STATUS: BUSY right behind the CMD write");
    rd(16#044#, v); expect(v(7 downto 0), x"80", "R_CH_STATUS busy");
    rd(16#040#, v); expect(v(7 downto 0), x"15", "R_CH_CMD");
    rd(16#04C#, v); expect(v, x"A3A2A1A0", "R_CH_ARG");
    rd(16#050#, v); expect(v(7 downto 0), x"A4", "R_CH_ARG4");
    rd(16#7FC#, v); expect(v(31 downto 16), x"2211", "the buffer's word FC");
    rd(16#700#, v); expect(v(7 downto 0), x"33", "the buffer's word 00");
    -- a CMD while BUSY: not taken, OVERRUN
    mwr(0, x"99");
    mrd(1, b); expect(b, x"A0", "STATUS: busy and overrun");
    rd(16#040#, v); expect(v(7 downto 0), x"15", "R_CH_CMD kept");
    -- the flash CPU answers: buffer, RESULT, STATUS (6 4 3 0, loader), DONE
    wr(16#704#, x"DDCCBBAA"); wr(16#708#, x"00EE0000", "0100");
    wr(16#048#, x"00000042"); wr(16#054#, x"00000077");
    wr(16#044#, x"0000005B");                                    -- bits 6 4 3 1 0
    if failure /= '1' then fail("failure output not set by STATUS bit 4"); end if;
    wr(16#058#, x"00000001");
    mrd(1, b);                                                   -- the strobe within 63 clocks: loader kept
    expect(b, x"7B", "STATUS after DONE (overrun stands until the next command)");
    mrd(1, b); expect(b, x"7B", "STATUS: loader kept by a read strobe right behind its set");
    tick(70);
    mrd(1, b); expect(b, x"7B", "STATUS: loader returned");
    mrd(1, b); expect(b, x"79", "STATUS: loader cleared by the read that returned it");
    mrd(2, b); expect(b, x"42", "RESULT");
    mrd(10, b); expect(b, x"77", "PROGRESS");
    mwr(8, x"04"); mrd(9, b); expect(b, x"AA", "buffer 04");
    mrd(9, b); expect(b, x"BB", "buffer 05"); mrd(9, b); expect(b, x"CC", "buffer 06"); mrd(9, b); expect(b, x"DD", "buffer 07");
    mrd(9, b); expect(b, x"00", "buffer 08"); mrd(9, b); expect(b, x"00", "buffer 09"); mrd(9, b); expect(b, x"EE", "buffer 0A");
    mrd(11, b); expect(b, x"FF", "FC1B reads FFH");
    mwr(2, x"55"); mrd(2, b); expect(b, x"42", "RESULT not written by the main CPU");
    -- the next command clears OVERRUN
    mwr(0, x"16"); mrd(1, b); expect(b, x"D9", "STATUS: the next command taken, overrun cleared");
    wr(16#044#, x"00000000"); wr(16#058#, x"00000001");
    mrd(1, b); expect(b, x"00", "STATUS after clear");
    if failure /= '0' then fail("failure output not cleared"); end if;
    -- a main CPU buffer write in the clock of a flash CPU buffer write
    mwr(8, x"10");
    io_addr <= x"FFFFFF14"; io_we <= '1'; io_be <= "1111"; io_wdata <= x"44332211"; io_req <= '1';
    mc_a <= x"9"; mc_wdata <= x"5A"; mc_wr <= '1';
    tick; io_req <= '0'; mc_wr <= '0';
    for i in 1 to 10 loop exit when io_ack = '1'; tick; end loop;
    tick;
    rd(16#710#, v); expect(v, x"0000005A", "buffer 10-13: the main CPU's byte");
    rd(16#714#, v); expect(v, x"44332211", "buffer 14-17: the flash CPU's word");
    -- the same, both on byte 18 (the main CPU's write first, the flash CPU's a clock later: its byte stays)
    mwr(8, x"18");
    io_addr <= x"FFFFFF18"; io_we <= '1'; io_be <= "0001"; io_wdata <= x"000000C3"; io_req <= '1';
    mc_a <= x"9"; mc_wdata <= x"3C"; mc_wr <= '1';
    tick; io_req <= '0'; mc_wr <= '0';
    for i in 1 to 10 loop exit when io_ack = '1'; tick; end loop;
    tick;
    rd(16#718#, v); expect(v(7 downto 0), x"C3", "buffer 18 after a collision: the flash CPU's byte (written last)");
    mrd(8, b); expect(b, x"19", "BUFPTR moved by the colliding write");
    -- a read in the clock after the other side's write: the flash CPU writes word 20, the main CPU looks at FC19
    mwr(8, x"21"); mc_a <= x"9"; tick;
    io_addr <= x"FFFFFF20"; io_we <= '1'; io_be <= "1111"; io_wdata <= x"D4C3B2A1"; io_req <= '1';
    tick; io_req <= '0';
    for i in 1 to 10 loop
      exit when io_ack = '1';
      expect(mc_rdata, x"00", "FC19 before the flash CPU's write");
      tick;
    end loop;
    expect(mc_rdata, x"B2", "FC19 in the clock after the flash CPU's write");
    tick;
    -- the main CPU writes byte 24, the flash CPU reads word 24 in the next clock
    mwr(8, x"24");
    mc_a <= x"9"; mc_wdata <= x"E7"; mc_wr <= '1'; tick; mc_wr <= '0';
    io_addr <= x"FFFFFF24"; io_we <= '0'; io_be <= "1111"; io_req <= '1'; tick; io_req <= '0';
    for i in 1 to 10 loop exit when io_ack = '1'; tick; end loop;
    expect(io_rdata(7 downto 0), x"E7", "word 24 read in the clock after the main CPU's write");
    tick;
    -- counters, timer
    rd(16#01C#, v); expect(v, x"00000000", "CNT_TONE after rst");
    for i in 1 to 5 loop st_tone <= '1'; st_card <= '1'; tick; st_tone <= '0'; st_card <= '0'; tick; end loop;
    rd(16#01C#, v); expect(v, x"00000005", "CNT_TONE");
    rd(16#020#, v); expect(v, x"00000000", "CNT_CARD: the card register 00 lets no store through");
    wr(16#024#, x"0000002A"); wr(16#028#, x"00000002");
    for i in 1 to 3 loop st_card <= '1'; tick; st_card <= '0'; tick; end loop;
    rd(16#020#, v); expect(v, x"00000000", "CNT_CARD: mounted, read-only");
    wr(16#028#, x"00000003");
    for i in 1 to 3 loop st_card <= '1'; tick; st_card <= '0'; tick; end loop;
    rd(16#020#, v); expect(v, x"00000003", "CNT_CARD: mounted, writable");
    if card_base /= 42 or card_mnt /= '1' or card_wrt /= '1' then fail("card_base / card register out"); end if;
    rd(16#014#, v); t0 := unsigned(v); tick(10); rd(16#014#, v);
    -- (the two reads are answered 10 + 2 clocks apart: rd takes the answer clock and one more)
    if unsigned(v) - t0 /= 12 then fail("TIMER: " & integer'image(to_integer(unsigned(v) - t0)) & " clocks, not 12"); end if;
    wr(16#02C#, x"000000A5"); expect(settings, x"A5", "settings");
    -- the main CPU
    rd(16#030#, v); expect(v(2 downto 0), "100", "R_MAIN: boot");
    boot <= '0'; tick; rd(16#030#, v); expect(v(2 downto 0), "000", "R_MAIN: boot 0");
    wr(16#030#, x"00000001"); if main_hold /= '1' then fail("hold"); end if;
    wr(16#030#, x"00000002"); if main_hold /= '0' then fail("the reboot does not clear the hold"); end if;
    if reboot_n /= 1 then fail("reboot pulses: " & integer'image(reboot_n)); end if;
    -- the mark
    wr(16#0FC#, x"12345678"); expect(mark_val, x"12345678", "mark");
    -- the filter: low after rst; high after 1 ms of a high input
    rst <= '1'; tick; rst <= '0'; tick;
    rd(16#034#, v); expect(v(0 downto 0), "1", "R_PFAIL after rst (low)");
    tick(FILT - 30); rd(16#034#, v); expect(v(0 downto 0), "1", "R_PFAIL before 1 ms");
    tick(40); rd(16#034#, v); expect(v(0 downto 0), "0", "R_PFAIL after 1 ms high");
    pfail_n <= '0'; tick(FILT - 12);
    rd(16#034#, v); expect(v(0 downto 0), "0", "a low of 1 ms - 10 clocks passed the filter");
    tick(8); pfail_n <= '1'; tick(10);                           -- the pulse: 1 ms - 2 clocks
    rd(16#034#, v); expect(v(0 downto 0), "0", "a low pulse of 1 ms - 2 clocks passed the filter");
    pfail_n <= '0'; tick(FILT + 3); pfail_n <= '1'; tick(4);
    rd(16#034#, v); expect(v(0 downto 0), "1", "a low of 1 ms + 3 clocks did not pass");
    tick(FILT - 20); rd(16#034#, v); expect(v(0 downto 0), "1", "high again before 1 ms");
    tick(40); rd(16#034#, v); expect(v(0 downto 0), "0", "high again after 1 ms");
    tick;
    if e = 0 then report "IO PASS" severity note; else report "IO FAIL " & integer'image(e) severity note; end if;
    finish;
  end process;
end architecture;
