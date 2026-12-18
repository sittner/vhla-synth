-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Gate 1: the chorus core word for word against the reference's per-word dump (CHORUS_DUMP format, docs/mb87137.md
-- "ROM interpreter in C++", 22 fields). STIM (hdl/mb87137/tools/cases.py) gives the inputs and register writes:
--   first line: the upper input word of frame 0;
--   one line per frame: lower word of this frame, upper word of the next frame, k, then k pairs (register, value):
--   the writes the reference applies before this frame.
-- The lower word is strobed in word 3C, the upper in word 7C of the frame before it uses it (as INCK does on the board).
-- The writes are made through the CPU port in word 00, which the testbench lengthens until they are all taken
-- (README 4.4). After every word the debug view is compared with the next dump line; a difference prints the frame,
-- the word and the field and fails the run.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.mb87137_pkg.all;

entity tb_mb87137_dump is
  generic (
    STIM      : string := "";
    DUMP      : string := "";
    STEP_CLKS : positive := 24;                    -- clocks per step (the core needs at least 7)
    MAXERR    : positive := 10
  );
end entity;

architecture sim of tb_mb87137_dump is
  signal clk        : std_logic := '0';
  signal rst        : std_logic := '1';
  signal step_ce, frame_sync : std_logic := '0';
  signal cpu_cs, cpu_wr, cpu_rd : std_logic := '0';
  signal cpu_addr   : unsigned(2 downto 0) := (others => '0');
  signal cpu_din, cpu_dout : std_logic_vector(7 downto 0);
  signal x_lo, x_up : signed(15 downto 0) := (others => '0');
  signal x_lo_stb, x_up_stb : std_logic := '0';
  signal out_l, out_r : signed(15 downto 0);
  signal ram_en, ram_we : std_logic;
  signal ram_addr   : unsigned(11 downto 0);
  signal ram_wdata, ram_rdata : std_logic_vector(15 downto 0);
  signal dbg        : mb87137_dbg_t;
  signal done       : boolean := false;
  signal running    : boolean := true;
begin
  clk <= not clk after 5 ns when running;

  dut : entity work.mb87137
    port map (clk => clk, rst => rst, step_ce => step_ce, frame_sync => frame_sync,
              cpu_cs => cpu_cs, cpu_wr => cpu_wr, cpu_rd => cpu_rd, cpu_addr => cpu_addr, cpu_din => cpu_din,
              cpu_dout => cpu_dout, x_lo => x_lo, x_lo_stb => x_lo_stb, x_up => x_up, x_up_stb => x_up_stb,
              out_l => out_l, out_r => out_r, ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr,
              ram_wdata => ram_wdata, ram_rdata => ram_rdata, dbg => dbg);
  lines : entity work.mb87137_lines
    port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);

  drive : process
    file f : text;
    variable ln : line;
    variable xl, xu, k, rg, v : integer;
    type wr_t is array (0 to 511) of integer;
    variable regs, vals : wr_t;
    procedure tick(nclk : natural := 1) is
    begin
      if nclk > 0 then wait for nclk * 10 ns; end if;  -- called just after a rising edge: lands on the edge nclk clocks later
    end procedure;
    procedure cpu_write(ad : natural; d : natural) is
    begin
      cpu_cs <= '1'; cpu_wr <= '1'; cpu_addr <= to_unsigned(ad, 3); cpu_din <= std_logic_vector(to_unsigned(d, 8));
      tick;
      cpu_cs <= '0'; cpu_wr <= '0';
      tick;
    end procedure;
  begin
    file_open(f, STIM, read_mode);
    wait until rising_edge(clk);
    tick(4);
    rst <= '0';
    readline(f, ln); read(ln, xu);
    x_up <= to_signed(xu, 16); x_up_stb <= '1'; tick; x_up_stb <= '0';
    tick(30);
    while not endfile(f) loop
      readline(f, ln);
      read(ln, xl); read(ln, xu); read(ln, k);
      for i in 0 to k - 1 loop read(ln, rg); read(ln, v); regs(i) := rg; vals(i) := v; end loop;
      for a in 0 to 127 loop
        step_ce <= '1';
        if a = 0 then frame_sync <= '1'; end if;
        tick;
        step_ce <= '0'; frame_sync <= '0';
        if a = 16#3C# then
          tick(2); x_lo <= to_signed(xl, 16); x_lo_stb <= '1'; tick; x_lo_stb <= '0'; tick(STEP_CLKS - 4);
        elsif a = 16#7C# then
          tick(2); x_up <= to_signed(xu, 16); x_up_stb <= '1'; tick; x_up_stb <= '0'; tick(STEP_CLKS - 4);
        elsif a = 0 and k > 0 then
          tick(STEP_CLKS - 1);                        -- the step's work is done: writes are taken (README 4.4)
          for i in 0 to k - 1 loop
            cpu_write(7, regs(i)); cpu_write(0, vals(i) / 256); cpu_write(1, vals(i) mod 256);
          end loop;
          tick(2);
        else
          tick(STEP_CLKS - 1);
        end if;
      end loop;
    end loop;
    tick(STEP_CLKS);                                  -- the last word has been compared in its own step
    done <= true;
    wait;
  end process;

  check : process
    file f : text;
    variable ln : line;
    variable words, errs : natural := 0;
    variable hn : std_logic_vector(31 downto 0);
    variable h2 : std_logic_vector(7 downto 0);
    variable h3 : std_logic_vector(11 downto 0);
    variable h4 : std_logic_vector(15 downto 0);
    variable h5 : std_logic_vector(19 downto 0);
    variable h6 : std_logic_vector(23 downto 0);
    variable h1 : std_logic_vector(3 downto 0);
    variable pk, cop, rop : std_logic_vector(3 downto 0);
    variable frame : natural;
    procedure cmp(name : string; want, got : std_logic_vector) is
    begin
      if want /= got then
        errs := errs + 1;
        if errs <= MAXERR then
          report "frame " & integer'image(frame) & " word " & to_hstring(dbg.a) & " field " & name & ": dump " &
                 to_hstring(want) & ", vhdl " & to_hstring(got) severity error;
        end if;
      end if;
    end procedure;
    function z(b : boolean; v : std_logic_vector) return std_logic_vector is
      variable r : std_logic_vector(v'length - 1 downto 0) := (others => '0');
    begin
      if b then r := v; end if;
      return r;
    end function;
  begin
    file_open(f, DUMP, read_mode);
    loop
      wait until dbg.valid = '1' or done;          -- dbg.valid rises with the commit edge: the state after the word
      wait for 2 ns;                               -- read in the middle of the clock (after the cells' read path)
      exit when done;
      frame := words / 128;
      if endfile(f) then
        report "the dump ends before the simulation (word " & integer'image(words) & ")" severity failure;
      end if;
      readline(f, ln);
      hread(ln, hn); cmp("n", std_logic_vector(to_unsigned(frame, 32)), hn);
      cmp("n mod 1024", hn(9 downto 0), std_logic_vector(dbg.n));
      hread(ln, h2); cmp("a", h2, '0' & std_logic_vector(dbg.a));
      cmp("a (count)", h2, std_logic_vector(to_unsigned(words mod 128, 8)));
      hread(ln, h6); cmp("A", h6, std_logic_vector(resize(dbg.acc, 24)));
      hread(ln, h6); cmp("B", h6, std_logic_vector(resize(dbg.b, 24)));
      hread(ln, h3); cmp("D", h3, dbg.d);
      hread(ln, pk); cmp("pk", pk, "00" & std_logic_vector(dbg.pk));
      hread(ln, h3); cmp("coef", h3, z(dbg.pk /= 0, dbg.coef));
      hread(ln, h4); cmp("mc", h4, z(dbg.pk /= 0, dbg.mc));
      hread(ln, h5); cmp("P", h5, std_logic_vector(resize(dbg.p, 20)));
      hread(ln, h6); cmp("L", h6, std_logic_vector(resize(dbg.l, 24)));
      hread(ln, h6); cmp("R", h6, std_logic_vector(resize(dbg.r, 24)));
      hread(ln, h4); cmp("Q", h4, dbg.q);
      hread(ln, h4); cmp("WD", h4, dbg.wd);
      hread(ln, h3); cmp("G", h3, '0' & dbg.g);
      hread(ln, cop); cmp("cop", cop, "00" & std_logic_vector(dbg.cop));
      hread(ln, h2); cmp("ca", h2, z(dbg.cop /= 0, '0' & dbg.ca));
      hread(ln, h4); cmp("cd", h4, z(dbg.cop /= 0, dbg.cd));
      hread(ln, rop); cmp("rop", rop, "00" & std_logic_vector(dbg.rop));
      hread(ln, h4); cmp("raddr", h4, z(dbg.rop /= 0, "0000" & dbg.raddr));
      hread(ln, h4); cmp("rdata", h4, z(dbg.rop /= 0, dbg.rdata));
      hread(ln, h4); cmp("OL", h4, dbg.ol);
      hread(ln, h4); cmp("OR", h4, dbg.orr);
      words := words + 1;
      if errs >= MAXERR then exit; end if;
    end loop;
    if errs = 0 and not endfile(f) then
      report "the dump has more words than the simulation ran (" & integer'image(words) & ")" severity error;
      errs := errs + 1;
    end if;
    if errs = 0 then
      report "PASS " & integer'image(words / 128) & " frames, " & integer'image(words) & " words, 22 fields each";
    else
      report "FAIL " & integer'image(errs) & " differences (first " & integer'image(MAXERR) & " shown) after " &
             integer'image(words) & " words" severity failure;
    end if;
    running <= false;
    wait;
  end process;
end architecture;
