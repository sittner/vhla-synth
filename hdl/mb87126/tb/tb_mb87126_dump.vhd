-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Gate 1 (and gate 2): the reverb core step for step against the reference's per-step dump (REVERB_DUMP format,
-- docs/mb87126.md "Per-step dump": 20 fields, the document says 21). STIM (hdl/mb87126/tools/tbrun.py) gives one line per frame:
--   L2 L1 U2 U1 CL CR k, then k triples (step, word 1, word 2): the four LA32 words and the chorus output words of the
--   frame (held for the frame), and the writes the reference applies before this frame (decimal).
-- The writes go through the word port during step 7F of the frame before (after its read; before frame 0 while the core
-- is idle), one per clock from the step's idle clocks on; a step with more writes than idle clocks is lengthened
-- (README 1.4). WRSTEP >= 0 moves them into that step of the frame before instead (gate 2's early writes: a word for a
-- step after WRSTEP then acts in the frame before, and the dump must differ). After every step the debug view is compared
-- with the next dump line; a difference prints the frame, the step and the field and fails the run.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.mb87126_pkg.all;

entity tb_mb87126_dump is
  generic (
    STIM      : string := "";
    DUMP      : string := "";
    STEP_CLKS : positive := 24;                    -- clocks per step (the core needs at least 7)
    MAXERR    : positive := 10;
    WRSTEP    : natural range 0 to 127 := 127      -- the step of the frame before in which the writes are made
  );
end entity;

architecture sim of tb_mb87126_dump is
  signal clk        : std_logic := '0';
  signal rst        : std_logic := '1';
  signal step_ce    : std_logic := '0';
  signal frame_sync : std_logic;
  signal wr         : std_logic := '0';
  signal wr_step    : unsigned(6 downto 0) := (others => '0');
  signal word1, word2 : std_logic_vector(13 downto 0) := (others => '0');
  signal la_l2, la_l1, la_u2, la_u1, ch_l, ch_r : signed(15 downto 0) := (others => '0');
  signal dcbus      : signed(15 downto 0);
  signal y3a_stb, y3b_stb, dls, dus : std_logic;
  signal dac_l, dac_u : signed(19 downto 0);
  signal ram_en, ram_we : std_logic;
  signal ram_addr   : unsigned(13 downto 0);
  signal ram_wdata, ram_rdata : std_logic_vector(23 downto 0);
  signal dbg        : mb87126_dbg_t;
  signal running    : boolean := true;
  signal mon_errs   : natural := 0;                -- the strobe monitor's findings
  signal mon_cnt    : integer_vector(0 to 3) := (others => 0);   -- strobes seen: y3a, y3b, dac upper, dac lower
begin
  clk <= not clk after 5 ns when running;

  -- the strobe monitor (hdl/mb87126/README.md, the chorus's and the DAC's words): every strobe one clock wide, each
  -- only in its step (y3a_stb 39, y3b_stb 79, dac_upper_stb 43, dac_lower_stb 03), and the DAC word = the bus word
  -- (dcbus) at its strobe. The verdict below fails on any finding and on a strobe that never came.
  mon : process (clk)
    variable prev : std_logic_vector(3 downto 0) := "0000";
    variable e : natural := 0;
    variable c : integer_vector(0 to 3) := (others => 0);
    procedure bad(m : string) is
    begin
      if e < 10 then report "strobe monitor: " & m severity error; end if;
      e := e + 1;
    end procedure;
  begin
    if rising_edge(clk) and rst = '0' then
      if y3a_stb = '1' then
        c(0) := c(0) + 1;
        if dbg.s /= 16#39# then bad("y3a_stb in step " & to_hstring(dbg.s)); end if;
      end if;
      if y3b_stb = '1' then
        c(1) := c(1) + 1;
        if dbg.s /= 16#79# then bad("y3b_stb in step " & to_hstring(dbg.s)); end if;
      end if;
      if dus = '1' then
        c(2) := c(2) + 1;
        if dbg.s /= 16#43# then bad("dac_upper_stb in step " & to_hstring(dbg.s)); end if;
        if dac_u(19 downto 4) /= dcbus then
          bad("dac_upper " & to_hstring(dac_u) & " is not the bus word " & to_hstring(dcbus) & " at its strobe");
        end if;
      end if;
      if dls = '1' then
        c(3) := c(3) + 1;
        if dbg.s /= 16#03# then bad("dac_lower_stb in step " & to_hstring(dbg.s)); end if;
        if dac_l(19 downto 4) /= dcbus then
          bad("dac_lower " & to_hstring(dac_l) & " is not the bus word " & to_hstring(dcbus) & " at its strobe");
        end if;
      end if;
      if (y3a_stb and prev(0)) = '1' or (y3b_stb and prev(1)) = '1' or (dus and prev(2)) = '1' or
         (dls and prev(3)) = '1' then
        bad("a strobe longer than one clock in step " & to_hstring(dbg.s));
      end if;
      prev := dls & dus & y3b_stb & y3a_stb;
      mon_errs <= e;
      mon_cnt <= c;
    end if;
  end process;

  dut : entity work.mb87126
    port map (clk => clk, rst => rst, step_ce => step_ce, frame_sync => frame_sync,
              wr => wr, wr_step => wr_step, word1 => word1, word2 => word2,
              la32_l2 => la_l2, la32_l1 => la_l1, la32_u2 => la_u2, la32_u1 => la_u1,
              chorus_l => ch_l, chorus_r => ch_r, dcbus => dcbus, y3a_stb => y3a_stb, y3b_stb => y3b_stb,
              dac_lower => dac_l, dac_lower_stb => dls, dac_upper => dac_u, dac_upper_stb => dus,
              ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr, ram_wdata => ram_wdata,
              ram_rdata => ram_rdata, dbg => dbg);
  mem : entity work.mb87126_mem
    port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);

  run : process
    file fs : text;
    type char_file is file of character;
    file fd : char_file;
    variable ls : line;
    variable buf : string(1 to 256);                -- the dump line (read by characters: readline leaks too)
    variable v : integer;
    variable inp : integer_vector(0 to 5);
    variable k, nk : integer := 0;
    type wr_t is array (0 to 1023) of integer;
    variable ws, w1, w2 : wr_t;
    variable frame, steps, errs, idle, extra : natural := 0;
    variable sfs : boolean := false;               -- frame_sync seen in step 7F and nowhere else
    variable h32 : std_logic_vector(31 downto 0);
    variable h24 : std_logic_vector(23 downto 0);
    variable h20 : std_logic_vector(19 downto 0);
    variable h16 : std_logic_vector(15 downto 0);
    variable h8  : std_logic_vector(7 downto 0);
    variable h4  : std_logic_vector(3 downto 0);
    variable pos : positive;

    procedure dump_line is                         -- the next line of the dump into buf
      variable c : character;
      variable kk : natural := 0;
    begin
      loop
        read(fd, c);
        exit when c = LF;
        kk := kk + 1; buf(kk) := c;
      end loop;
      buf(kk + 1) := ' ';
    end procedure;

    -- one hex field of the dump line from position pos (GHDL 5's hread leaks memory on every call: about 14 MB per
    -- second of simulation here, which ends a long case in the out-of-memory killer)
    procedure hx(vv : out std_logic_vector) is
      variable c : character;
      variable d : natural;
    begin
      while buf(pos) = ' ' loop pos := pos + 1; end loop;
      for i in vv'length / 4 - 1 downto 0 loop
        c := buf(pos); pos := pos + 1;
        case c is
          when '0' to '9' => d := character'pos(c) - 48;
          when 'A' to 'F' => d := character'pos(c) - 55;
          when others     => d := 0; report "not a hex digit in the dump: " & c severity failure;
        end case;
        for b in 0 to 3 loop
          if (d / 2 ** b) mod 2 = 1 then vv(vv'low + 4 * i + b) := '1'; else vv(vv'low + 4 * i + b) := '0'; end if;
        end loop;
      end loop;
    end procedure;
    variable more : boolean;

    procedure cmp(name : string; want, got : std_logic_vector) is
    begin
      if want /= got then
        errs := errs + 1;
        if errs <= MAXERR then
          report "frame " & integer'image(frame) & " step " & to_hstring(dbg.s) & " field " & name & ": dump " &
                 to_hstring(want) & ", vhdl " & to_hstring(got) severity error;
        end if;
      end if;
    end procedure;

    procedure read_frame is                        -- the next frame's inputs and the writes before it
    begin
      more := not endfile(fs);
      if more then
        readline(fs, ls);
        for i in 0 to 5 loop read(ls, inp(i)); end loop;
        read(ls, nk);
        for i in 0 to nk - 1 loop read(ls, ws(i)); read(ls, w1(i)); read(ls, w2(i)); end loop;
      end if;
    end procedure;

    procedure do_writes is                         -- one per clock; called just after an edge
    begin
      for i in 0 to nk - 1 loop
        wr <= '1'; wr_step <= to_unsigned(ws(i), 7);
        word1 <= std_logic_vector(to_unsigned(w1(i), 14)); word2 <= std_logic_vector(to_unsigned(w2(i), 14));
        wait for 10 ns;
      end loop;
      wr <= '0';
      extra := nk;
      nk := 0;
    end procedure;

    procedure set_inputs is
    begin
      la_l2 <= to_signed(inp(0), 16); la_l1 <= to_signed(inp(1), 16); la_u2 <= to_signed(inp(2), 16);
      la_u1 <= to_signed(inp(3), 16); ch_l <= to_signed(inp(4), 16); ch_r <= to_signed(inp(5), 16);
    end procedure;
  begin
    file_open(fs, STIM, read_mode);
    file_open(fd, DUMP, read_mode);
    wait until rising_edge(clk);
    wait for 2 ns;
    wait for 40 ns;
    rst <= '0';
    wait for 20 ns;
    read_frame;                                    -- frame 0: its writes while the core is idle
    do_writes;
    set_inputs;
    wait for 20 ns;
    while more loop
      for a in 0 to 127 loop
        step_ce <= '1';                            -- sampled at the next edge: step a starts
        wait for 10 ns;
        step_ce <= '0';
        wait for 60 ns;                            -- the edge of clock 5 has passed: the state after step a
        if endfile(fd) then
          report "the dump ends before the simulation (step " & integer'image(steps) & ")" severity failure;
        end if;
        assert dbg.valid = '1' report "the debug view is not valid at the sampling time" severity failure;
        if (frame_sync = '1') /= (a = 127) then sfs := true; end if;
        dump_line;
        pos := 1;
        hx(h32); cmp("n", h32, std_logic_vector(to_unsigned(frame, 32)));
        cmp("n mod 16384", h32(13 downto 0), std_logic_vector(dbg.n));
        hx(h8); cmp("s", h8, '0' & std_logic_vector(dbg.s));
        cmp("s (count)", h8, std_logic_vector(to_unsigned(a, 8)));
        for i in 0 to 4 loop hx(h32); cmp("A" & integer'image(i), h32, std_logic_vector(dbg.acc(i))); end loop;
        for i in 0 to 5 loop hx(h24); cmp("O" & integer'image(i), h24, std_logic_vector(dbg.opr(i))); end loop;
        hx(h32); cmp("P", h32, std_logic_vector(dbg.p));
        hx(h4);  cmp("mop", h4, "00" & std_logic_vector(dbg.mop));
        hx(h16); cmp("cell", h16, "00" & std_logic_vector(dbg.cell));
        hx(h24); cmp("data", h24, dbg.data);
        hx(h16); cmp("dc", h16, dbg.dc);
        hx(h20); cmp("dacl", h20, dbg.dacl);
        hx(h20); cmp("dacu", h20, dbg.dacu);
        steps := steps + 1;
        exit when errs >= MAXERR;
        extra := 0;
        if a = WRSTEP then                         -- the next frame's line; its writes now
          read_frame;
          do_writes;
        end if;
        if a = 127 then set_inputs; end if;        -- the next frame's outside words, held for it
        idle := STEP_CLKS - 7;
        if extra < idle then wait for (idle - extra) * 10 ns; end if;
      end loop;
      exit when errs >= MAXERR;
      frame := frame + 1;
    end loop;
    if errs = 0 and not endfile(fd) then
      report "the dump has more steps than the simulation ran (" & integer'image(steps) & ")" severity error;
      errs := errs + 1;
    end if;
    if sfs then
      report "frame_sync was not high exactly in step 7F" severity error;
      errs := errs + 1;
    end if;
    -- the strobe monitor: no finding, and each strobe at least once per frame but the first and the last
    if mon_errs /= 0 then
      report "the strobe monitor found " & integer'image(mon_errs) & " fault(s)" severity error;
      errs := errs + mon_errs;
    end if;
    for i in 0 to 3 loop
      if steps >= 3 * 128 and mon_cnt(i) < steps / 128 - 2 then
        report "strobe " & integer'image(i) & " (y3a, y3b, dac upper, dac lower) came " & integer'image(mon_cnt(i)) &
               " times in " & integer'image(steps / 128) & " frames" severity error;
        errs := errs + 1;
      end if;
    end loop;
    if errs = 0 then
      report "PASS " & integer'image(steps / 128) & " frames, " & integer'image(steps) & " steps, the 20 fields of the dump each; strobes " &
             integer'image(mon_cnt(0)) & " / " & integer'image(mon_cnt(1)) & " / " & integer'image(mon_cnt(2)) & " / " &
             integer'image(mon_cnt(3)) & " (y3a / y3b / dac upper / dac lower), each in its step, one clock";
    else
      report "FAIL " & integer'image(errs) & " differences (first " & integer'image(MAXERR) & " shown) after " &
             integer'image(steps) & " steps" severity failure;
    end if;
    running <= false;
    wait;
  end process;
end architecture;
