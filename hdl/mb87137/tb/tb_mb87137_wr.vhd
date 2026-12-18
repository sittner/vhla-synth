-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Gate 2: CPU writes against their deadline. EVENTS (hdl/mb87137/tools/tbrun.py gate2) lists, sorted by time,
--   W frame step clock address data   a CPU write strobe (address 0-7) in the given clock of the step
--   C frame word value                 the coefficient the word must fetch in that frame (debug view fv)
-- 'clock k' is the k-th clock after the edge that starts the step (clock 0 = the step's first clock).
-- The core runs at its real cadence (24 clocks per step). A difference prints the frame, the word and both values.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.mb87137_pkg.all;

entity tb_mb87137_wr is
  generic (
    EVENTS    : string := "";
    STEP_CLKS : positive := 24
  );
end entity;

architecture sim of tb_mb87137_wr is
  constant NMAX : positive := 4096;
  type iv_t is array (0 to NMAX - 1) of integer;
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
  signal frame      : integer := -1;
  signal done       : boolean := false;
  signal running    : boolean := true;
begin
  clk <= not clk after 5 ns when running;

  dut : entity work.mb87137
    port map (clk => clk, rst => rst, step_ce => step_ce, frame_sync => frame_sync,
              cpu_cs => cpu_cs, cpu_wr => cpu_wr, cpu_rd => cpu_rd, cpu_addr => cpu_addr, cpu_din => cpu_din,
              cpu_dout => cpu_dout, x_lo => x"0123", x_lo_stb => '0', x_up => x"0456", x_up_stb => '0',
              out_l => out_l, out_r => out_r, ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr,
              ram_wdata => ram_wdata, ram_rdata => ram_rdata, dbg => dbg);
  lines : entity work.mb87137_lines
    port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);

  run : process
    file f : text;
    variable ln : line;
    variable ch : character;
    variable wf, ws, wc, wa, wd : iv_t;            -- writes
    variable cf, cw, cv : iv_t;                    -- checks
    variable nw, nc, iw, ic, c, last, errs, oks : natural := 0;
    procedure tick(nclk : natural := 1) is
    begin
      if nclk > 0 then wait for nclk * 10 ns; end if;
    end procedure;
  begin
    file_open(f, EVENTS, read_mode);
    while not endfile(f) loop
      readline(f, ln);
      read(ln, ch);
      if ch = 'W' then
        read(ln, wf(nw)); read(ln, ws(nw)); read(ln, wc(nw)); read(ln, wa(nw)); read(ln, wd(nw)); nw := nw + 1;
      elsif ch = 'C' then
        read(ln, cf(nc)); read(ln, cw(nc)); read(ln, cv(nc)); nc := nc + 1;
      end if;
    end loop;
    last := cf(nc - 1) + 1;
    wait until rising_edge(clk);
    tick(4);
    rst <= '0';
    tick(30);
    for fr in 0 to last loop
      for a in 0 to 127 loop
        step_ce <= '1';
        if a = 0 then frame_sync <= '1'; frame <= fr; end if;
        tick;
        step_ce <= '0'; frame_sync <= '0';
        c := 0;
        while iw < nw and wf(iw) = fr and ws(iw) = a loop
          tick(wc(iw) - c);
          cpu_cs <= '1'; cpu_wr <= '1'; cpu_addr <= to_unsigned(wa(iw), 3);
          cpu_din <= std_logic_vector(to_unsigned(wd(iw), 8));
          tick;
          cpu_cs <= '0'; cpu_wr <= '0';
          c := wc(iw) + 1; iw := iw + 1;
        end loop;
        tick(STEP_CLKS - 1 - c);
      end loop;
    end loop;
    done <= true;
    wait;
  end process;

  check : process
    file f : text;
    variable ln : line;
    variable ch : character;
    variable cf, cw, cv : iv_t;
    variable nc, ic, errs : natural := 0;
    variable x : integer;
  begin
    file_open(f, EVENTS, read_mode);
    while not endfile(f) loop
      readline(f, ln); read(ln, ch);
      if ch = 'C' then read(ln, cf(nc)); read(ln, cw(nc)); read(ln, cv(nc)); nc := nc + 1; end if;
    end loop;
    while ic < nc loop
      wait until dbg.valid = '1' or done;
      exit when done;
      if frame = cf(ic) and to_integer(dbg.a) = cw(ic) then
        if to_integer(unsigned(dbg.fv)) /= cv(ic) then
          errs := errs + 1;
          report "frame " & integer'image(frame) & " word " & to_hstring(dbg.a) & ": fetched " &
                 to_hstring(dbg.fv) & ", expected " & to_hstring(to_unsigned(cv(ic), 12)) severity error;
        end if;
        ic := ic + 1;
      end if;
    end loop;
    if ic < nc then
      report "only " & integer'image(ic) & " of " & integer'image(nc) & " checks reached" severity failure;
    elsif errs = 0 then
      report "PASS " & integer'image(nc) & " fetches as the deadlines say";
    else
      report "FAIL " & integer'image(errs) & " of " & integer'image(nc) & " fetches" severity failure;
    end if;
    running <= false;
    wait;
  end process;
end architecture;
