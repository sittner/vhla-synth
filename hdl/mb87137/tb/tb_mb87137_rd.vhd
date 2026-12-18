-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The CPU read port while the program runs (24 clocks per step): F007 reads 7FH after reset; every ROM address
-- 00-FF read back through the port as docs/mb87137.md "Read port and program ROM" describes it (select with F007, then
-- each read of F000-F006 returns what the read before it selected: F002 .. F006, F000 give the five bytes); a register
-- written and read back (F000 / F001 = high / low byte), and an address above DF (0FFFH).
-- EXPECT (hdl/mb87137/tools/tbrun.py readport): 256 lines 'AA WWWWWWWWWW' (hex), the words of mb87137_rom.txt and
-- all ones above 9F.
-- Then the port's collisions (hdl/mb87137/README.md 4.4: of two commits / read requests before their take / completion
-- the later wins): two F001 commits 1-3 clocks apart at 48 phases (the later value must be in the register; some pairs
-- must put the second commit in the take clock of the first), two read requests 1-3 clocks apart (F000 then F001, F002
-- then F000; the latch must hold what the later one selects; some pairs must put the second request in the clock the
-- first completes, or in the serve clock of a ROM read). The hits are counted on the core's own take / serve signals.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.mb87137_pkg.all;

entity tb_mb87137_rd is
  generic (
    EXPECT    : string := "";
    STEP_CLKS : positive := 24;
    GAP       : positive := 37         -- clocks between two CPU accesses (the firmware's are 13 us = 1300 apart)
  );
end entity;

architecture sim of tb_mb87137_rd is
  signal clk        : std_logic := '0';
  signal rst        : std_logic := '1';
  signal step_ce, frame_sync : std_logic := '0';
  signal cpu_cs, cpu_wr, cpu_rd : std_logic := '0';
  signal cpu_addr   : unsigned(2 downto 0) := (others => '0');
  signal cpu_din, cpu_dout : std_logic_vector(7 downto 0) := (others => '0');
  signal out_l, out_r : signed(15 downto 0);
  signal ram_en, ram_we : std_logic;
  signal ram_addr   : unsigned(11 downto 0);
  signal ram_wdata, ram_rdata : std_logic_vector(15 downto 0);
  signal dbg        : mb87137_dbg_t;
  signal running    : boolean := true;
begin
  clk <= not clk after 5 ns when running;

  dut : entity work.mb87137
    port map (clk => clk, rst => rst, step_ce => step_ce, frame_sync => frame_sync,
              cpu_cs => cpu_cs, cpu_wr => cpu_wr, cpu_rd => cpu_rd, cpu_addr => cpu_addr, cpu_din => cpu_din,
              cpu_dout => cpu_dout, x_lo => x"1234", x_lo_stb => '1', x_up => x"8765", x_up_stb => '1',
              out_l => out_l, out_r => out_r, ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr,
              ram_wdata => ram_wdata, ram_rdata => ram_rdata, dbg => dbg);
  lines : entity work.mb87137_lines
    port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);

  steps : process                         -- the program runs all the time
    variable a : natural := 0;
  begin
    wait until rising_edge(clk);
    while running loop
      step_ce <= '1';
      if a = 0 then frame_sync <= '1'; end if;
      wait until rising_edge(clk);
      step_ce <= '0'; frame_sync <= '0';
      for i in 2 to STEP_CLKS loop wait until rising_edge(clk); end loop;
      a := (a + 1) mod 128;
    end loop;
    wait;
  end process;

  cpu : process
    file f : text;
    variable ln : line;
    variable ad : std_logic_vector(7 downto 0);
    variable wd : std_logic_vector(39 downto 0);
    variable got : std_logic_vector(39 downto 0);
    variable d, d8 : std_logic_vector(7 downto 0);
    variable words, errs : natural := 0;
    alias take_s  is << signal .tb_mb87137_rd.dut.take   : std_logic >>;
    alias serve_s is << signal .tb_mb87137_rd.dut.serve  : std_logic >>;
    alias rd2_s   is << signal .tb_mb87137_rd.dut.rd2    : std_logic >>;
    alias rqsrc_s is << signal .tb_mb87137_rd.dut.rq_src : unsigned(2 downto 0) >>;
    variable hit_take, hit_done, hit_rom : natural := 0;
    variable lo1, lo2 : natural;
    -- one CPU strobe of one clock, 'pre' idle clocks before it; 'hit' = the core's state in the clock it is sampled
    procedure strobe(wr_n_rd : boolean; r, v, pre : natural; tk, dn, rm : out boolean) is
    begin
      for i in 1 to pre loop wait until rising_edge(clk); end loop;
      cpu_cs <= '1'; cpu_addr <= to_unsigned(r, 3); cpu_din <= std_logic_vector(to_unsigned(v, 8));
      if wr_n_rd then cpu_wr <= '1'; else cpu_rd <= '1'; end if;
      wait until rising_edge(clk);                -- the core samples the strobe at this edge; the signals read here are
      tk := take_s = '1';                         -- still those of the clock before it
      dn := (serve_s = '1' and rqsrc_s < 2) or (rd2_s = '1' and rqsrc_s >= 2);
      rm := serve_s = '1' and rqsrc_s >= 2;
      cpu_cs <= '0'; cpu_wr <= '0'; cpu_rd <= '0';
    end procedure;
    variable tk, dn, rm : boolean;
    procedure wr(r : natural; v : natural) is
    begin
      wait until rising_edge(clk);
      cpu_cs <= '1'; cpu_wr <= '1'; cpu_addr <= to_unsigned(r, 3); cpu_din <= std_logic_vector(to_unsigned(v, 8));
      wait until rising_edge(clk);
      cpu_cs <= '0'; cpu_wr <= '0';
      for i in 1 to GAP loop wait until rising_edge(clk); end loop;
    end procedure;
    procedure rd(r : natural; v : out std_logic_vector(7 downto 0)) is
    begin
      wait until rising_edge(clk);
      cpu_cs <= '1'; cpu_rd <= '1'; cpu_addr <= to_unsigned(r, 3);
      wait until rising_edge(clk);
      v := cpu_dout;                       -- the value on the bus during the read strobe
      cpu_cs <= '0'; cpu_rd <= '0';
      for i in 1 to GAP loop wait until rising_edge(clk); end loop;
    end procedure;
    procedure chk(what : string; want, have : std_logic_vector) is
    begin
      if want /= have then
        errs := errs + 1;
        report what & ": expected " & to_hstring(want) & ", read " & to_hstring(have) severity error;
      end if;
    end procedure;
  begin
    for i in 1 to 5 loop wait until rising_edge(clk); end loop;
    rst <= '0';
    for i in 1 to 300 loop wait until rising_edge(clk); end loop;
    rd(7, d); chk("F007 after reset", x"7F", d);
    file_open(f, EXPECT, read_mode);
    while not endfile(f) loop
      readline(f, ln); hread(ln, ad); hread(ln, wd);
      wr(7, to_integer(unsigned(ad)));
      rd(2, d);                            -- returns the latch before; loads byte 1 of the word
      rd(3, got(39 downto 32)); rd(4, got(31 downto 24)); rd(5, got(23 downto 16)); rd(6, got(15 downto 8));
      rd(0, got(7 downto 0));
      chk("ROM word " & to_hstring(ad), wd, got);
      rd(7, d); chk("F007 status bit after word " & to_hstring(ad), "0", d(7 downto 7));   -- busy never set
      words := words + 1;
    end loop;
    -- a register written and read back, and an address without storage
    wr(7, 16#9C#); wr(0, 16#05#); wr(1, 16#A3#);
    rd(0, d); rd(1, d); chk("register 9C high", x"05", d); rd(2, d); chk("register 9C low", x"A3", d);
    wr(7, 16#E5#);
    rd(0, d); rd(1, d); chk("address E5 high", x"0F", d); rd(2, d); chk("address E5 low", x"FF", d);
    -- collisions: two commits (register 9C, high 05H), d clocks apart, at 48 phases
    for dl in 1 to 3 loop
      for k in 0 to 47 loop
        lo1 := (16 * dl + k) mod 128; lo2 := lo1 + 128;
        wr(7, 16#9C#); wr(0, 16#05#);
        strobe(true, 1, lo1, k, tk, dn, rm);
        strobe(true, 1, lo2, dl - 1, tk, dn, rm);
        if tk then hit_take := hit_take + 1; end if;
        for i in 1 to 160 loop wait until rising_edge(clk); end loop;   -- past the longest fetch run (5 steps)
        rd(0, d8); rd(1, d8); chk("commit pair " & integer'image(dl) & "/" & integer'image(k) & " high", x"05", d8);
        rd(2, d8); chk("commit pair " & integer'image(dl) & "/" & integer'image(k) & " low (the later commit)",
                       std_logic_vector(to_unsigned(lo2, 8)), d8);
      end loop;
    end loop;
    -- collisions: two read requests d clocks apart; register 9C = 05 3AH; F007 returns the latch (bit 7 as 0)
    wr(7, 16#9C#); wr(0, 16#05#); wr(1, 16#3A#);
    for dl in 1 to 3 loop
      for k in 0 to 47 loop
        strobe(false, 0, 0, k, tk, dn, rm);       -- F000 then F001: the latch must end with the low byte
        strobe(false, 1, 0, dl - 1, tk, dn, rm);
        if dn then hit_done := hit_done + 1; end if;
        for i in 1 to GAP loop wait until rising_edge(clk); end loop;
        rd(7, d8); chk("read pair F000, F001 " & integer'image(dl) & "/" & integer'image(k), x"3A", d8);
        strobe(false, 2, 0, k, tk, dn, rm);       -- F002 (a ROM byte) then F000: the latch must end with the high byte
        strobe(false, 0, 0, dl - 1, tk, dn, rm);
        if dn then hit_done := hit_done + 1; end if;
        if rm then hit_rom := hit_rom + 1; end if;
        for i in 1 to GAP loop wait until rising_edge(clk); end loop;
        rd(7, d8); chk("read pair F002, F000 " & integer'image(dl) & "/" & integer'image(k), x"05", d8);
      end loop;
    end loop;
    report "collisions: " & integer'image(hit_take) & " second commits in the take clock, " & integer'image(hit_done) &
           " second requests in the completing clock, " & integer'image(hit_rom) & " in a ROM read's serve clock";
    if hit_take = 0 or hit_done = 0 or hit_rom = 0 then
      errs := errs + 1;
      report "a collision case was not reached (the phases no longer cover it)" severity error;
    end if;
    if errs = 0 then
      report "PASS " & integer'image(words) & " ROM words read back through the port while the program runs, F007 7FH, register and E5 read-back, the port's collisions";
    else
      report "FAIL " & integer'image(errs) & " reads" severity failure;
    end if;
    running <= false;
    wait;
  end process;
end architecture;
