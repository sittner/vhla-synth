-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_int2: INT2's release behind a read of F9BF, judged at every clock offset of a report's arrival around the read
-- (make check-hdl-ga-int2; hdl/d550/README.md 1.2 "INT2's release", 2.1).
--
-- The rule (docs/system.md 7.7): every read strobe of F9BF holds int2_n high for T_REL crystal
-- cycles; a report left by the read, or set in or behind its strobe, pulls int2_n low at the release's end (or at its
-- own arrival, if that is later). The bound the high time must meet comes from the CPU's document, not from T_REL: NEC
-- uPD78312A user's manual 4.7 [M p.178 = page 4-99]: "INTE2 to INTE0 contain digital noise removal circuits using
-- internal system clocks. To prevent removal of signal as noise, signal whose width is wider than three system clocks
-- must be input"; Figure 4-64 draws a short high pulse "Removed as Noise" and "min. 500 ns" at the 6 MHz system clock.
-- The slowest system clock of the D-550 is the set-up's fXX / 8 = 1.5 MHz (docs/system.md 2.1; the reverb's set-up runs
-- there with interrupts on): three system clocks = 24 crystal cycles. The bound is counted in xtal_ce, the clock the
-- CPU core's states are made of (docs/system.md 7.3.2: one state = 2 or 8 crystal enables): a high level the CPU can
-- sample on MIN_X crystal enables. (The core as built needs two states, 16 crystal enables at fXX / 8:
-- hdl/upd78312/README.md 12.2, the chip's capture q54.)
--
-- d550_ga alone, clk at 98.304 MHz with xtal_ce from the 125 / 1024 accumulator (as tb_d550_log), short report times
-- (generics) so that a run is about 2 600 clocks. Three scenarios, each with the second report's arrival A (the first
-- clock with its pending register set) at OFF = A - S clocks from the read strobe S, OFF = OFF_LO ... OFF_HI:
--   lr  an LCD report pending, a reverb answer arrives
--   rl  a reverb answer pending, an LCD report arrives
--   nr  nothing pending (the read returns 00H), a reverb answer arrives
-- The hold register's load (cpu_smp) is SMP_GAP clocks in front of the strobe (hdl/d550/README.md 1.2: about 10 at
-- the D-550's phases). A report pending at that load is the one the read clears (the reverb's first). Judged per run,
-- at every clock from the strobe to the window's end:
--   1. int2_n low exactly when a report is pending and the T_REL-th xtal_ce behind the strobe has passed (the rule);
--   2. a run that must make a new falling edge: int2_n high on at least MIN_X crystal enables in front of it (the bound);
--   3. the read cleared the report the byte showed, the other stays pending (dbg.ip_r / ip_l at the end);
--   4. scenarios lr / rl: int2_n low in the clock of the strobe (the read makes a rise).
-- Planted once (the rule before: the release only for a read that leaves a report pending): 567 of 903 runs
-- fail, OFF = 1 ... 189 in each scenario: in lr / rl rules 1 and 2 (int2_n high on 0 ... 23 crystal enables in front
-- of the new edge; at OFF = 1 none: the edge is lost), in nr rule 1 only (int2_n had been high since before the read).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.d550_pkg.all;

entity tb_int2 is
  generic (
    T_REL   : natural := 32;       -- d550_ga's default (the rule's length)
    MIN_X   : natural := 3 * 8;    -- three system clocks at fXX / 8 in crystal cycles [M p.178]
    SMP_GAP : natural := 10;
    OFF_LO  : integer := -40;
    OFF_HI  : integer := 340;
    WIN     : natural := 600       -- clocks judged behind the strobe
  );
end entity;

architecture sim of tb_int2 is
  constant FR : natural := 768;    -- the frame (32 steps of 24 clocks): frame_sync in its last 24 clocks
  signal clk : std_logic := '0';
  signal rst, xce, step_ce, fsync : std_logic := '0';
  signal wr, rd, smp : std_logic := '0';
  signal a : unsigned(8 downto 0) := (others => '0');
  signal din, dout : std_logic_vector(7 downto 0) := (others => '0');
  signal int2_n : std_logic;
  signal dbg : d550_ga_dbg_t;
begin
  clk <= not clk after 5 ns;

  dut : entity work.d550_ga
    generic map (T_ANS => 40, T_LCD_FIX => 10, T_LCD_BYTE => 100, T_REL => T_REL)
    port map (clk => clk, rst => rst, xtal_ce => xce, step_ce => step_ce, frame_sync => fsync,
              cpu_wr => wr, cpu_rd => rd, cpu_smp => smp, cpu_a => a, cpu_din => din, cpu_dout => dout,
              int2_n => int2_n, rv_wr => open, rv_step => open, rv_word1 => open, rv_word2 => open,
              lcd_d => open, lcd_rs => open, lcd_e => open, key_scan => open, key_ld_n => open, key_clk => open,
              key_q => '1', dbg => dbg);

  process
    type sc_t is (lr, rl, nr);
    variable l : line;
    variable errs, runs, edges, nerr_sc, nrule, nbound, nend : natural := 0;
    variable min_hx, max_hx : integer;
    -- one run: reset, the scenario's writes at fixed clocks, the read with its strobe at clock s (s < 0: no read).
    -- Returns the clock the second report arrives (the first clock its register shows it) and judges the read.
    procedure run(sc : sc_t; s : integer; arr : out integer; judge : boolean; off : integer) is
      variable acc, nx, hx, hrun, fall, cl : integer;
      variable xc_now : boolean;
      variable left_r, left_l, seen_r, seen_l, pend, exp_low, fail, hi_was, f_rule, f_bound, f_end : boolean;
      variable r_was, l_was : std_logic;
      variable second_r : boolean;
      procedure note(msg : string) is begin
        if not fail and nerr_sc < 3 then                       -- the first failure of a run, three runs a scenario
          write(l, "FAIL " & sc_t'image(sc) & " off " & integer'image(off) & ": " & msg); writeline(output, l);
        end if;
        fail := true;
      end procedure;
    begin
      second_r := sc /= rl;
      rst <= '1'; wr <= '0'; rd <= '0'; smp <= '0'; xce <= '0'; step_ce <= '0'; fsync <= '0';
      for i in 1 to 4 loop wait until rising_edge(clk); end loop;
      rst <= '0';
      acc := 0; arr := -1; nx := -1; hx := 0; hrun := 0; fall := -1; fail := false;
      f_rule := false; f_bound := false; f_end := false;
      seen_r := false; seen_l := false;
      for c in 0 to 2700 loop
        -- the inputs of the edge that ends clock c
        xc_now := acc + 125 >= 1024;
        acc := (acc + 125) mod 1024;
        xce <= '1' when xc_now else '0';
        step_ce <= '1' when c mod 24 = 23 else '0';
        fsync <= '1' when c mod FR >= FR - 24 else '0';
        wr <= '0'; rd <= '0'; smp <= '0';
        -- the writes: an LCD send of one byte (F840, F87F: its report about 900 clocks later), a reverb word
        -- (F800-F804, odd parity: its answer 40 crystal cycles behind the next frame start)
        cl := -1;
        case sc is
          when lr => if c = 10 then cl := 16#040#; elsif c = 20 then cl := 16#07F#;
                     elsif c >= 800 and c <= 804 then cl := c - 800; end if;
          when rl => if c >= 30 and c <= 34 then cl := c - 30;
                     elsif c = 1090 then cl := 16#040#; elsif c = 1100 then cl := 16#07F#; end if;
          when nr => if c >= 800 and c <= 804 then cl := c - 800; end if;
        end case;
        if cl >= 0 then
          a <= to_unsigned(cl, 9); din <= x"01" when cl = 0 else x"00"; wr <= '1';
        elsif s >= 0 and c = s - SMP_GAP then
          a <= to_unsigned(16#1BF#, 9); smp <= '1';
          seen_r := dbg.ip_r = '1'; seen_l := dbg.ip_l = '1';  -- the register the load takes (during clock c)
        elsif s >= 0 and c = s then
          a <= to_unsigned(16#1BF#, 9); rd <= '1';
          if judge and (sc = lr or sc = rl) and int2_n /= '0' then
            note("int2_n high in the strobe's clock"); f_rule := true;
          end if;
          left_r := dbg.ip_r = '1' and not seen_r;             -- what the read leaves (the reverb's first)
          left_l := dbg.ip_l = '1' and (seen_r or not seen_l);
          nx := 0;
        end if;
        r_was := dbg.ip_r; l_was := dbg.ip_l; hi_was := int2_n = '1';
        wait until rising_edge(clk);
        wait for 1 ns;
        -- after the edge that ends clock c: the outputs of clock c + 1; hrun: the crystal enables that sampled int2_n
        -- high since it was last low
        if not hi_was then hrun := 0; elsif xc_now then hrun := hrun + 1; end if;
        if arr < 0 and ((second_r and dbg.ip_r = '1' and r_was = '0') or
                        (not second_r and dbg.ip_l = '1' and l_was = '0')) then
          arr := c + 1;
        end if;
        if judge and nx >= 0 and c <= s + WIN then             -- c >= s: the strobe's edge and behind it
          if xc_now and c > s then
            nx := nx + 1;                                      -- xtal_ce behind the strobe (this edge included)
          end if;
          if c + 1 = arr then
            if second_r then left_r := true; else left_l := true; end if;
          end if;
          pend := left_r or left_l;
          exp_low := pend and nx >= T_REL;
          if (int2_n = '0') /= exp_low then
            note("int2_n " & std_logic'image(int2_n) & " in clock " & integer'image(c + 1 - s) &
                 " behind the strobe, the rule: " & boolean'image(not exp_low) & " (xtal_ce behind it " &
                 integer'image(nx) & ", a report pending " & boolean'image(pend) & ")");
            f_rule := true;
          end if;
          if int2_n = '0' and fall < 0 then
            fall := c + 1; hx := hrun;
            if hx <= MIN_X then                -- "wider than": strictly more
              f_bound := true;
              note("int2_n high on " & integer'image(hx) & " crystal enables in front of the new edge, the CPU needs " &
                   integer'image(MIN_X) & " (three system clocks at fXX / 8)");
            end if;
          end if;
        end if;
      end loop;
      if judge then
        if (dbg.ip_r = '1') /= left_r or (dbg.ip_l = '1') /= left_l then
          note("pending at the end: ip_r " & std_logic'image(dbg.ip_r) & " ip_l " & std_logic'image(dbg.ip_l) &
               ", expected " & boolean'image(left_r) & " / " & boolean'image(left_l));
          f_end := true;
        end if;
        if fall >= 0 then
          edges := edges + 1;
          if hx < min_hx then min_hx := hx; end if;
          if hx > max_hx then max_hx := hx; end if;
        end if;
        runs := runs + 1;
        if fail then errs := errs + 1; nerr_sc := nerr_sc + 1; end if;
        if f_rule then nrule := nrule + 1; end if;
        if f_bound then nbound := nbound + 1; end if;
        if f_end then nend := nend + 1; end if;
      end if;
    end procedure;
    variable arr, arr2 : integer;
  begin
    for sc in sc_t loop
      run(sc, -1, arr, false, 0);                              -- dry run: the second report's arrival
      write(l, sc_t'image(sc) & ": the second report arrives in clock " & integer'image(arr)); writeline(output, l);
      min_hx := integer'high; max_hx := -1; nerr_sc := 0; edges := 0; nrule := 0; nbound := 0; nend := 0;
      for off in OFF_LO to OFF_HI loop
        run(sc, arr - off, arr2, true, off);
        assert arr2 = arr report "the arrival moved" severity failure;
      end loop;
      write(l, sc_t'image(sc) & ": " & integer'image(OFF_HI - OFF_LO + 1) & " offsets " & integer'image(OFF_LO) &
            " ... " & integer'image(OFF_HI) & ", failing " & integer'image(nerr_sc) & " (the rule " &
            integer'image(nrule) & ", the CPU's bound " & integer'image(nbound) & ", the report cleared " &
            integer'image(nend) & "); new edges behind the read " & integer'image(edges) &
            ", int2_n high in front of them on " & integer'image(min_hx) & " ... " & integer'image(max_hx) &
            " crystal enables (T_REL " & integer'image(T_REL) & ", the CPU's bound " & integer'image(MIN_X) & ")");
      writeline(output, l);
    end loop;
    if errs = 0 then
      write(l, "int2: PASS, " & integer'image(runs) & " / " & integer'image(runs) & " runs"); writeline(output, l);
      std.env.finish;
    else
      write(l, "int2: FAIL, " & integer'image(errs) & " of " & integer'image(runs) & " runs"); writeline(output, l);
      report "tb_int2 failed" severity failure;
    end if;
    wait;
  end process;
end architecture;
