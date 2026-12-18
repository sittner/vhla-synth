-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_d550_log: d550_bus + d550_ga + d550_card against the emulator's board model, event for event (gates 1-4).
-- The stimulus (hdl/d550/tools/tbrun.py from a d550emu --bus-log) is read by characters (GHDL 5's readline / hread
-- leak: hdl/mb87126/README.md, workaround 6). One line per event, fields separated by one blank, times decimal in
-- crystal cycles, the rest hexadecimal:
--   C M W                    the card register (mounted, writable), set before the run (card base 0: the model's
--                            card at 108000H is card 0 at 200000H here, docs/system.md 6.2; mapped where compared)
--   P T P0 PM0               the P0 latch and PM0 from crystal cycle T
--   M T BITMAP               the pressed keys from T: 16 hex digits, bit 8 * scan + return
--   A T D ADDR V K AUX H Y   an access at T (D = R / W) with the model's byte V (read: expected; write: data), target
--                            K (d550_pkg), AUX the expected target address, H HyperRAM requests 0 / 1, Y dirty 0 / 1 / 2
--   Q T                      sample INT2 at the first clock of T (an emulator P2 read)
--   Z T                      run to T and stop
-- Out (OUTF): I T V (INT2 visible from T), W T STEP W1 W2 (a word presented), E T RS D / F T (LCD E rises / falls),
-- Q T V, and summary lines. Accesses are compared here; their counts and the first errors are reported.
--
-- Time: clock j has crystal time floor(125 j / 1024); frame k starts at clock 3072 k (crystal cycle 375 k); step_ce in
-- the last clock of every 24, frame_sync in step 7F. An access is played from the first clock of its crystal cycle (or
-- behind the access before it) with the CPU core's edges (hdl/upd78312/README.md 4.4, 4.5), PH clocks per phase (half
-- state; PH = 0: one crystal period, the D-550's fXX / 2), m = 0: from the S that ends T1 bus_a, bus_we and bus_as
-- (one phase), a phase without, the strobe bus_rd / bus_wr from the S of T3; at the S in front of the last state (the
-- last clock of T3's second phase, then of each wait state's) bus_wait high inserts one more wait state (two phases); the
-- last state's first half ends with the read byte taken (H) and the strobe's fall; its second half, then the next
-- cycle's T1 (two phases, nothing at the bus). At PH = 1: bus_as in clock 0, the strobe in clocks 2 - 4 (+ 2 per wait),
-- the read data taken in clock 4, the select strobe in clock 6, 8 clocks an access (README 2.2). state_ce (the core's
-- S enable, d550_bus's hold register) is high in the last clock of every phase that ends at an S. The HyperRAM
-- responder answers each request in order, HY_LAT (+ a random 0 ... HY_RND) clocks behind the first clock of hy_req
-- (0: in that clock); with HY_MEM it keeps its own memory (byte A: (7 A + 3) mod 256 at the start, writes stored in
-- order), else a read gets the stimulus's byte at the expected address. Every access is checked for its waits: a
-- HyperRAM read waits exactly while its byte is missing at a decision, every other access never (README 1.2); one
-- line "H T LAT K" per HyperRAM read (LAT = the edges from the request to the edge that takes the byte, K = its waits).
-- An access whose bus_wait does not fall within WMAX wait states is an error and ends the run.
-- While the gate array block is idle (dbg.idle) and no HyperRAM request is open the gaps between events are skipped
-- (README workaround 1); SKIP = false clocks through everything.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use std.textio.all;
use work.d550_pkg.all;

entity tb_d550_log is
  generic (
    STIM   : string := "stim.txt";
    OUTF   : string := "out.txt";
    SKIP   : boolean := true;
    MAXERR : natural := 20;
    FAULT  : natural := 0;     -- planted faults (gate 4): 1 = parity taken as even, 2 = a read of F9BF clears nothing;
                               -- 3 = the key reader samples one bit early (d550_keys SMP_SLOT = 0)
    KDIV   : natural := 12;    -- the key reader's clocks per shift clock (8 only to show the model's assertions fire)
    HC_TPD : natural := 88;    -- the 74HC165 model's t_pd in ns (README 1.4: 88 at 25 degC, 111 at 85 degC)
    -- gate 3: the reverb core (hdl/mb87126) on the word port. It is held in reset and takes the words into its
    -- coefficient / address memory (not cleared by reset) until frame RV_K0; from there it runs, its frame_sync drives
    -- the gate array block, and every coefficient / address word it reads that differs from the last one of its step is
    -- written to OUTF & ".rv" as "C FRAME STEP WORD" (FRAME = the absolute frame, crystal cycle / 375)
    RV     : boolean := false;
    RV_K0  : natural := 1;
    -- the CPU cycle's timing and the HyperRAM responder (the header; README 2.2)
    PH     : natural := 1;
    HY_LAT : natural := 0;
    HY_RND : natural := 0;
    HY_MEM : boolean := false;
    SEED   : positive := 1;
    WMAX   : natural := 64
  );
end entity;

architecture tb of tb_d550_log is
  function b2i(b : boolean) return natural is begin if b then return 1; else return 0; end if; end function;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal xtal_ce, step_ce, frame_sync : std_logic := '0';
  signal bus_a : unsigned(15 downto 0) := (others => '0');
  signal bus_as, bus_we, bus_rd, bus_wr, bus_wait : std_logic := '0';
  signal s_ce, ga_smp : std_logic := '0';
  signal bus_dout, bus_din : std_logic_vector(7 downto 0) := (others => '0');
  signal p0 : std_logic_vector(7 downto 0) := (others => '0');
  signal pm0_4 : std_logic := '1';
  signal ea_n : std_logic;
  signal sel : target_t;
  signal addr : unsigned(15 downto 0);
  signal wdata : std_logic_vector(7 downto 0);
  signal rd_stb, wr_stb : std_logic;
  signal eprom_a : unsigned(15 downto 0);
  signal eprom_rd : std_logic;
  signal boot_a, work_a : unsigned(12 downto 0);
  signal la32_a : unsigned(8 downto 0);
  signal cho_a : unsigned(2 downto 0);
  signal ga_a : unsigned(8 downto 0);
  signal bdev_a : unsigned(3 downto 0);
  signal work_we, la32_we, la32_re, cho_cs, cho_wr, cho_rd, ga_wr, ga_rd, bdev_wr, bdev_rd : std_logic;
  signal rd_eprom, rd_boot, rd_work, rd_la32, rd_cho, rd_bdev : std_logic_vector(7 downto 0) := x"FF";
  signal ga_rdata, card_status : std_logic_vector(7 downto 0);
  signal card_bank : unsigned(2 downto 0);
  signal card_a : unsigned(15 downto 0);
  signal card_is_st, card_hy_rd, card_hy_wr : std_logic;
  signal cfg_m, cfg_w : std_logic := '0';
  signal cnt_tone, cnt_card : std_logic;
  signal hy_req, hy_we, hy_valid : std_logic := '0';
  signal hy_addr : unsigned(22 downto 0);
  signal card_b : unsigned(5 downto 0);
  signal hy_wdata, hy_rdata : std_logic_vector(7 downto 0) := x"FF";
  signal dirty_tone, dirty_card : std_logic;
  signal int2_n, rv_wr, lcd_rs, lcd_e : std_logic;
  signal rv_step : unsigned(6 downto 0);
  signal rv_word1, rv_word2 : std_logic_vector(13 downto 0);
  signal lcd_d : std_logic_vector(7 downto 0);
  signal key_scan : std_logic_vector(4 downto 0);
  signal key_ret : std_logic_vector(7 downto 0) := x"FF";   -- the return lines R0-R7 at the 74HC165's inputs
  signal key_ld_n, key_clk, key_q : std_logic;
  signal hc_viol : natural := 0;
  signal dbg : d550_ga_dbg_t;
  -- planted faults: the gate array's inputs bent
  signal ga_din_f : std_logic_vector(7 downto 0);
  signal ga_rd_f : std_logic;
  -- gate 3
  signal fs_ga, rv_fs, rv_ce : std_logic := '0';
  signal rv_rst, rv_on : std_logic := '1';
begin
  fs_ga <= rv_fs when RV and rv_on = '1' and rv_rst = '0' else frame_sync;
  rv_ce <= step_ce when rv_rst = '0' else '0';

  g_rv : if RV generate
    signal dcbus : signed(15 downto 0);
    signal y3a, y3b, dls, dus, ram_en, ram_we : std_logic;
    signal dac_l, dac_u : signed(19 downto 0);
    signal ram_addr : unsigned(13 downto 0);
    signal ram_wdata, ram_rdata : std_logic_vector(23 downto 0);
    signal rdbg : work.mb87126_pkg.mb87126_dbg_t;
    signal ce_q : std_logic := '0';
  begin
    rv0 : entity work.mb87126
      port map (clk => clk, rst => rv_rst, step_ce => rv_ce, frame_sync => rv_fs,
                wr => rv_wr, wr_step => rv_step, word1 => rv_word1, word2 => rv_word2,
                la32_l2 => (others => '0'), la32_l1 => (others => '0'), la32_u2 => (others => '0'),
                la32_u1 => (others => '0'), chorus_l => (others => '0'), chorus_r => (others => '0'),
                dcbus => dcbus, y3a_stb => y3a, y3b_stb => y3b, dac_lower => dac_l, dac_lower_stb => dls,
                dac_upper => dac_u, dac_upper_stb => dus, ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr,
                ram_wdata => ram_wdata, ram_rdata => ram_rdata, dbg => rdbg);
    mem0 : entity work.mb87126_mem
      port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);
    -- the word the core read at a step boundary (its register CW), after the edge: from the core's debug record (no
    -- external names: GHDL's GCC back end cannot run them, hdl/upd78312/README.md workaround 11)
    mon : process (clk)
      alias cw is rdbg.cw;
      alias s is rdbg.s;
      alias n is rdbg.n;
      file fr : text;
      variable lr : line;
      variable opened : boolean := false;
      type seen_t is array (0 to 127) of integer;
      variable seen : seen_t := (others => -1);
    begin
      if falling_edge(clk) then
        if not opened then file_open(fr, OUTF & ".rv", write_mode); opened := true; end if;
        if ce_q = '1' and rv_rst = '0' then
          if seen(to_integer(s)) /= to_integer(unsigned(cw)) then
            seen(to_integer(s)) := to_integer(unsigned(cw));
            write(lr, "C " & integer'image(RV_K0 + to_integer(n)) & " " & to_hstring(s) & " " & to_hstring(cw));
            writeline(fr, lr);
          end if;
        end if;
      end if;
      if rising_edge(clk) then ce_q <= rv_ce; end if;
    end process;
  end generate;
  bus0 : entity work.d550_bus
    port map (clk => clk, rst => rst, boot => '0', state_ce => s_ce, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we,
              bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din, bus_wait => bus_wait, p0 => p0, pm0_4 => pm0_4,
              ea_n => ea_n, sel => sel, addr => addr, wdata => wdata, rd_stb => rd_stb, wr_stb => wr_stb,
              eprom_a => eprom_a, eprom_rd => eprom_rd, eprom_rdata => rd_eprom, boot_a => boot_a, boot_rdata => rd_boot,
              work_a => work_a, work_we => work_we, work_rdata => rd_work,
              la32_a => la32_a, la32_we => la32_we, la32_re => la32_re, la32_rdata => rd_la32,
              cho_cs => cho_cs, cho_wr => cho_wr, cho_rd => cho_rd, cho_a => cho_a, cho_rdata => rd_cho,
              ga_a => ga_a, ga_wr => ga_wr, ga_rd => ga_rd, ga_rdata => ga_rdata, ga_smp => ga_smp,
              bdev_a => bdev_a, bdev_wr => bdev_wr, bdev_rd => bdev_rd, bdev_rdata => rd_bdev,
              chan_a => open, chan_wr => open, chan_rd => open, chan_rdata => x"FF",
              card_bank => card_bank, card_a => card_a, card_is_st => card_is_st, card_hy_rd => card_hy_rd,
              card_hy_wr => card_hy_wr, card_status => card_status, card_base => card_b,
              hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata, hy_valid => hy_valid,
              hy_rdata => hy_rdata, dirty_tone => dirty_tone, dirty_card => dirty_card, cnt_tone => cnt_tone,
              cnt_card => cnt_card);
  card0 : entity work.d550_card
    port map (mounted => cfg_m, writable => cfg_w, base_in => "000000",
              bank => card_bank, a => card_a, is_status => card_is_st, hy_rd => card_hy_rd, hy_wr => card_hy_wr,
              base => card_b, status => card_status);
  -- fault 1: the F804 byte with one more bit flipped into the parity only (bit 7 is the parity bit, not part of a word)
  ga_din_f <= (wdata xor x"80") when FAULT = 1 and ga_a = 16#004# else wdata;
  ga_rd_f  <= '0' when FAULT = 2 and (ga_a = 16#1BF# or ga_a = 16#17F#) else ga_rd;
  ga0 : entity work.d550_ga
    generic map (KEY_SMP => 1 - boolean'pos(FAULT = 3), KEY_DIV => KDIV)
    port map (clk => clk, rst => rst, xtal_ce => xtal_ce, step_ce => step_ce, frame_sync => fs_ga,
              cpu_wr => ga_wr, cpu_rd => ga_rd_f, cpu_smp => ga_smp, cpu_a => ga_a, cpu_din => ga_din_f, cpu_dout => ga_rdata,
              int2_n => int2_n, rv_wr => rv_wr, rv_step => rv_step, rv_word1 => rv_word1, rv_word2 => rv_word2,
              lcd_d => lcd_d, lcd_rs => lcd_rs, lcd_e => lcd_e, key_scan => key_scan,
              key_ld_n => key_ld_n, key_clk => key_clk, key_q => key_q, dbg => dbg);
  -- the carrier: the key matrix's return lines into the 74HC165 (A-H = R0-R7), its QH back
  hc0 : entity work.hc165
    generic map (T_PD => real(HC_TPD))
    port map (clk => clk, ld_n => key_ld_n, ck => key_clk, d => key_ret, q => key_q, viol => hc_viol);

  run : process
    type char_file is file of character;
    file fs : char_file;
    file fo : text;
    variable lo : line;
    variable buf : string(1 to 256);
    variable pos : positive;
    variable eof : boolean := false;
    -- time
    variable xc   : natural := 0;          -- crystal time of the clock about to run
    variable acc  : natural := 0;          -- the xtal_ce accumulator before it
    variable jf   : natural := 0;          -- the clock in the frame (0 ... 3071)
    variable clocks, skipped : natural := 0;
    -- monitors
    variable int2_l : std_logic := '1';
    variable lcde_l : std_logic := '0';
    variable keys   : std_logic_vector(63 downto 0) := (others => '0');
    variable errs   : natural := 0;
    variable n_acc, n_rd, n_wr, n_ga_rd, n_hy, n_words, n_int2, n_e, n_q : natural := 0;
    type cnt_t is array (0 to 15) of natural;
    variable per_t : cnt_t := (others => 0);
    variable hy_n : natural;
    variable cn_n, cn_k : natural := 0;
    variable hy_a : unsigned(22 downto 0);
    variable hy_w : std_logic;
    variable hy_d : std_logic_vector(7 downto 0);
    variable last_scan : integer := -1;
    -- the line's fields
    variable c    : character;
    variable t    : natural;
    variable h4   : std_logic_vector(3 downto 0);
    variable h8, h8b : std_logic_vector(7 downto 0);
    variable h16  : std_logic_vector(15 downto 0);
    variable h24  : std_logic_vector(23 downto 0);
    variable h64  : std_logic_vector(63 downto 0);
    variable isw  : boolean;
    variable k    : target_t;
    variable hexp : natural;
    variable yexp : natural;
    variable got  : std_logic_vector(7 downto 0);
    variable stb_ok : boolean;
    -- the HyperRAM responder (the header): its queue in order, its memory (HY_MEM)
    type qa_t is array (0 to 7) of unsigned(22 downto 0);
    type qd_t is array (0 to 7) of std_logic_vector(7 downto 0);
    type qn_t is array (0 to 7) of natural;
    type qw_t is array (0 to 7) of std_logic;
    variable rq_a : qa_t;
    variable rq_d : qd_t;
    variable rq_due : qn_t;
    variable rq_w : qw_t;
    variable rq_h, rq_n, last_due : natural := 0;
    type hmem_t is array (0 to 131071) of std_logic_vector(7 downto 0);
    variable hmem : hmem_t;
    variable s1, s2 : positive := 1;
    variable rnd : real;
    variable vclk : integer := -1;             -- the clock in which hy_valid answered the access in hand
    -- the access's phases and decisions
    variable pcnt : natural := 0;
    variable wlast : std_logic := '0';         -- bus_wait in the last clock of the phase just played (the S's clock)
    variable a_clk, nwait, dcnt, n_waited, n_wstates : natural := 0;
    type dl_t is array (0 to 255) of natural;
    variable dclk : dl_t;                      -- the decision clocks of the access in hand
    variable stop_run : boolean := false;
    variable endp : boolean;

    procedure next_line is
      variable kk : natural := 0;
    begin
      if endfile(fs) then eof := true; return; end if;
      loop
        exit when endfile(fs);
        read(fs, c);
        exit when c = LF;
        kk := kk + 1; buf(kk) := c;
      end loop;
      buf(kk + 1) := ' ';
      pos := 1;
    end procedure;

    procedure skip_blank is
    begin
      while buf(pos) = ' ' loop pos := pos + 1; end loop;
    end procedure;

    procedure dec(n : out natural) is
      variable v : natural := 0;
    begin
      skip_blank;
      while buf(pos) >= '0' and buf(pos) <= '9' loop
        v := v * 10 + character'pos(buf(pos)) - 48; pos := pos + 1;
      end loop;
      n := v;
    end procedure;

    procedure hx(vv : out std_logic_vector) is
      variable d : natural;
    begin
      skip_blank;
      for i in vv'length / 4 - 1 downto 0 loop
        c := buf(pos); pos := pos + 1;
        case c is
          when '0' to '9' => d := character'pos(c) - 48;
          when 'A' to 'F' => d := character'pos(c) - 55;
          when others     => d := 0; report "not a hex digit in the stimulus: " & c severity failure;
        end case;
        for b in 0 to 3 loop
          if (d / 2 ** b) mod 2 = 1 then vv(vv'low + 4 * i + b) := '1'; else vv(vv'low + 4 * i + b) := '0'; end if;
        end loop;
      end loop;
    end procedure;

    procedure err(s : string) is
    begin
      errs := errs + 1;
      if errs <= MAXERR then
        report "crystal cycle " & integer'image(xc) & ": " & s severity error;
      end if;
    end procedure;

    procedure emit(s : string) is
    begin
      write(lo, s); writeline(fo, lo);
    end procedure;

    -- one clock: the enables of this clock, the edge, the monitors (an output changed at the edge is visible from the
    -- next clock, whose crystal time is xc after the update)
    procedure tick is
      variable ce : boolean;
      variable lat, due, ix : natural;
    begin
      ce := acc + 125 >= 1024;
      -- the HyperRAM responder (the header): a request seen in this clock is queued, the head answers when it is due
      hy_valid <= '0';
      if hy_req = '1' then
        lat := HY_LAT;
        if HY_RND > 0 then
          uniform(s1, s2, rnd);
          lat := lat + integer(floor(rnd * real(HY_RND + 1)));
        end if;
        due := clocks + lat;
        if rq_n > 0 and due <= last_due then due := last_due + 1; end if;
        ix := (rq_h + rq_n) mod 8;
        rq_a(ix) := hy_addr; rq_w(ix) := hy_we; rq_d(ix) := hy_wdata; rq_due(ix) := due;
        rq_n := rq_n + 1; last_due := due;
      end if;
      if rq_n > 0 and rq_due(rq_h) <= clocks then
        ix := to_integer(rq_a(rq_h)(16 downto 0));
        if rq_a(rq_h)(21) = '1' then ix := 16#8000# + to_integer(rq_a(rq_h)(14 downto 0)); end if;   -- card 0
        if rq_w(rq_h) = '1' then
          if HY_MEM then hmem(ix) := rq_d(rq_h); end if;
        else
          hy_valid <= '1'; vclk := clocks;
          if HY_MEM then
            hy_rdata <= hmem(ix);
          elsif rq_a(rq_h) = unsigned(h24(22 downto 0)) then
            hy_rdata <= h8;
          else
            hy_rdata <= h8b;
          end if;
        end if;
        rq_h := (rq_h + 1) mod 8; rq_n := rq_n - 1;
      end if;
      -- gate 3: the reverb core leaves its reset at the start of step 7F of frame RV_K0 - 1 (its own state after reset
      -- is step 7F): its first step_ce starts step 00 of frame RV_K0 with the testbench's frame
      if RV and rv_rst = '1' and xc / 375 = RV_K0 - 1 and jf = 3048 then
        rv_rst <= '0';
      end if;
      xtal_ce <= '1' when ce else '0';
      step_ce <= '1' when jf mod 24 = 23 else '0';
      frame_sync <= '1' when jf / 24 = 127 else '0';
      -- the key matrix: a return line is low while a pressed key's scan line is low
      for r in 0 to 7 loop
        key_ret(r) <= '1';
        for s in 0 to 4 loop
          if keys(8 * s + r) = '1' and key_scan(s) = '0' then key_ret(r) <= '0'; end if;
        end loop;
      end loop;
      wait for 1 ns;
      if rv_wr = '1' then                              -- the word strobe is combinational: taken in its own clock
        n_words := n_words + 1;
        emit("W " & integer'image(xc) & " " & to_hstring(rv_step) & " " & to_hstring(rv_word1) & " " &
             to_hstring(rv_word2));
      end if;
      clk <= '1';
      wait for 1 ns;
      clk <= '0';
      if ce then xc := xc + 1; end if;
      acc := (acc + 125) mod 1024;
      jf := (jf + 1) mod 3072;
      clocks := clocks + 1;
      if hy_req = '1' then
        hy_n := hy_n + 1; hy_a := hy_addr; hy_w := hy_we; hy_d := hy_wdata;
      end if;
      if cnt_tone = '1' or cnt_card = '1' then        -- the write counters' strobe: with the write's request
        cn_n := cn_n + 1; cn_k := 1 when cnt_tone = '1' else 2;
        if hy_req /= '1' or hy_we /= '1' or (cnt_tone and cnt_card) = '1' then
          err("a store strobe without its HyperRAM write's request");
        end if;
      end if;
      if int2_n /= int2_l then
        int2_l := int2_n; n_int2 := n_int2 + 1;
        emit("I " & integer'image(xc) & " " & std_logic'image(int2_n)(2));
      end if;
      if lcd_e /= lcde_l then
        lcde_l := lcd_e;
        if lcd_e = '1' then
          n_e := n_e + 1;
          emit("E " & integer'image(xc) & " " & std_logic'image(lcd_rs)(2) & " " & to_hstring(lcd_d));
        else
          emit("F " & integer'image(xc));
        end if;
      end if;
      if dbg.cp_run = '1' and (rd_stb = '1' or wr_stb = '1') and sel = T_GA then
        err("a gate array access during the LCD snapshot's copy");
      end if;
    end procedure;

    -- to the first clock of crystal cycle tt
    procedure advance(tt : natural) is
      variable r : natural;
    begin
      while xc < tt loop
        -- skip while idle; with the reverb core never into or past frame RV_K0 - 1 (it runs every clock from there)
        if SKIP and dbg.idle = '1' and hy_valid = '0' and rq_n = 0 and (not RV or (RV_K0 - 1) * 375 > xc) then
          r := tt;
          if RV and r > (RV_K0 - 1) * 375 then r := (RV_K0 - 1) * 375; end if;
          skipped := skipped + (r - xc);
          xc := r;
          r := r mod 375;
          jf := (1024 * r + 124) / 125;
          acc := (125 * jf) mod 1024;
        else
          tick;
        end if;
      end loop;
    end procedure;

    -- one phase (half state) of the played CPU cycle: PH clocks, or (PH = 0) to the clock with the crystal enable;
    -- wlast = bus_wait in its last clock (the clock that ends at the phase's edge); se: the phase ends at an S
    -- (state_ce high in its last clock)
    procedure phase(se : boolean) is
      variable ce : boolean;
    begin
      pcnt := 0;
      loop
        ce := acc + 125 >= 1024;
        wlast := bus_wait;
        s_ce <= '1' when se and ((PH = 0 and ce) or (PH > 0 and pcnt + 1 >= PH)) else '0';
        tick;
        pcnt := pcnt + 1;
        exit when (PH = 0 and ce) or (PH > 0 and pcnt >= PH);
      end loop;
      s_ce <= '0';
    end procedure;

  begin
    file_open(fs, STIM, read_mode);
    file_open(fo, OUTF, write_mode);
    s1 := SEED; s2 := SEED + 7;
    if HY_MEM then
      for i in hmem'range loop hmem(i) := std_logic_vector(to_unsigned((7 * i + 3) mod 256, 8)); end loop;
    end if;
    -- reset: three clocks at crystal time 0 (the counters stay at 0)
    for i in 0 to 2 loop
      wait for 1 ns; clk <= '1'; wait for 1 ns; clk <= '0';
    end loop;
    rst <= '0';
    loop
      next_line;
      exit when eof;
      c := buf(1);
      pos := 2;
      case c is
        when 'C' =>
          hx(h4); cfg_m <= h4(0); hx(h4); cfg_w <= h4(0);
          wait for 1 ns; clk <= '1'; wait for 1 ns; clk <= '0';
        when 'P' =>
          dec(t); advance(t); hx(h8); p0 <= h8; hx(h8); pm0_4 <= h8(4);
        when 'M' =>
          dec(t); advance(t); hx(h64); keys := h64;
          for s in 5 to 7 loop
            if h64(8 * s + 7 downto 8 * s) /= x"00" then
              err("a key on scan line " & integer'image(s) & ": the board has S0-S4");
            end if;
          end loop;
        when 'Q' =>
          dec(t); advance(t); n_q := n_q + 1;
          emit("Q " & integer'image(t) & " " & std_logic'image(int2_n)(2));
        when 'Z' =>
          dec(t); advance(t);
          exit;
        when 'A' =>
          dec(t); advance(t);
          skip_blank; isw := buf(pos) = 'W'; pos := pos + 1;
          hx(h16); hx(h8); hx(h4); k := unsigned(h4); hx(h24); hx(h4); hexp := to_integer(unsigned(h4));
          hx(h4); yexp := to_integer(unsigned(h4));
          if last_scan >= 0 then
            h8b := std_logic_vector(to_unsigned(last_scan, 8));
            if key_scan /= h8b(4 downto 0) then
              err("scan latch " & to_hstring(key_scan) & ", written " & to_hstring(h8b));
            end if;
          end if;
          last_scan := -1;
          n_acc := n_acc + 1;
          per_t(to_integer(k)) := per_t(to_integer(k)) + 1;
          -- the targets' read data: the model's byte at the expected target, a wrong one elsewhere
          h8b := h8 xor x"5A";
          rd_eprom <= h8 when k = T_EPROM else h8b;
          rd_work  <= h8 when k = T_WORK else h8b;
          rd_la32  <= h8 when k = T_LA32 else h8b;
          rd_cho   <= h8 when k = T_CHORUS else h8b;
          rd_boot <= h8b; rd_bdev <= h8b;
          hy_n := 0; vclk := -1; nwait := 0; dcnt := 0; cn_n := 0; cn_k := 0;
          if k = T_HYPER and unsigned(h24(22 downto 0)) >= 16#108000# and unsigned(h24(22 downto 0)) < 16#110000# then
            h24 := std_logic_vector(unsigned(h24) - 16#108000# + 16#200000#);       -- the model's card: card 0
          end if;
          -- T2, first phase: the S that ends T1 puts out the address, bus_we and the address strobe
          a_clk := clocks;
          bus_a <= unsigned(h16); bus_as <= '1'; bus_we <= '1' when isw else '0'; bus_dout <= h8;
          phase(false);
          bus_as <= '0';
          phase(true);
          -- T3: the strobe from its S; at the S in front of the last state bus_wait inserts a wait state (two phases)
          bus_rd <= '0' when isw else '1'; bus_wr <= '1' when isw else '0';
          phase(false); phase(true);
          dclk(0) := clocks - 1; dcnt := 1;
          while wlast = '1' loop
            nwait := nwait + 1;
            if nwait > WMAX then
              err("access " & to_hstring(h16) & ": bus_wait still high after " & integer'image(WMAX) & " wait states");
              stop_run := true;
              exit;
            end if;
            phase(false); phase(true);
            dclk(dcnt mod 256) := clocks - 1; dcnt := dcnt + 1;
          end loop;
          -- the last state's first half: the read byte is taken in its last clock (H), then the strobe falls
          pcnt := 0;
          loop
            if (PH = 0 and acc + 125 >= 1024) or (PH > 0 and pcnt + 1 >= PH) then
              got := bus_din;
              if sel /= k then
                err("access " & to_hstring(h16) & ": target " & to_hstring(sel) & ", the model's " & to_hstring(k));
              end if;
              if not isw and got /= h8 then
                err("read " & to_hstring(h16) & " = " & to_hstring(got) & ", the model's " & to_hstring(h8));
              end if;
              case k is
                when T_EPROM => if eprom_a /= unsigned(h24(15 downto 0)) then err("EPROM address " & to_hstring(eprom_a)); end if;
                when T_WORK  => if work_a /= unsigned(h24(12 downto 0)) then err("work RAM address " & to_hstring(work_a)); end if;
                when T_LA32  => if la32_a /= unsigned(h24(8 downto 0)) then err("LA32 offset " & to_hstring(la32_a)); end if;
                when T_CHORUS => if cho_a /= unsigned(h24(2 downto 0)) then err("chorus address " & to_hstring(cho_a)); end if;
                when T_GA    => if ga_a /= unsigned(h24(8 downto 0)) then err("gate array offset " & to_hstring(ga_a)); end if;
                when others  => null;
              end case;
              tick;
              exit;
            end if;
            tick;
            pcnt := pcnt + 1;
          end loop;
          -- the waits: a HyperRAM read waits at exactly the decisions in front of its byte (hy_valid's clock), every
          -- other access at none (README 1.2)
          if k = T_HYPER and not isw and hexp = 1 then
            hexp := 0;
            for j in 0 to dcnt - 1 loop
              if vclk < 0 or dclk(j mod 256) <= vclk then hexp := hexp + 1; end if;
            end loop;
            if vclk < 0 or hexp /= nwait then
              err("access " & to_hstring(h16) & ": " & integer'image(nwait) & " wait states, the byte came in clock " &
                  integer'image(vclk - a_clk) & " behind the address strobe's");
            end if;
            emit("H " & integer'image(xc) & " " & integer'image(vclk - a_clk) & " " & integer'image(nwait));
            hexp := 1;
          elsif nwait /= 0 then
            err("access " & to_hstring(h16) & ": " & integer'image(nwait) & " wait states (only a HyperRAM read waits)");
          end if;
          if nwait > 0 then n_waited := n_waited + 1; n_wstates := n_wstates + nwait; end if;
          -- the last state's second half: the select strobes in its first clock (the clock behind the strobe's fall)
          bus_rd <= '0'; bus_wr <= '0';
          endp := acc + 125 >= 1024;
          tick;
          stb_ok := (isw and wr_stb = '1' and rd_stb = '0') or (not isw and rd_stb = '1' and wr_stb = '0');
          case k is
            when T_WORK   => stb_ok := stb_ok and (work_we = '1') = isw;
            when T_LA32   => stb_ok := stb_ok and (la32_we = '1') = isw and (la32_re = '1') = not isw;
            when T_CHORUS => stb_ok := stb_ok and cho_cs = '1' and (cho_wr = '1') = isw and (cho_rd = '1') = not isw;
            when T_GA     => stb_ok := stb_ok and (ga_wr = '1') = isw and (ga_rd = '1') = not isw;
            when T_EPROM  => stb_ok := stb_ok and (eprom_rd = '1') = not isw;
            when others   => null;
          end case;
          if not stb_ok then err("access " & to_hstring(h16) & ": the strobes"); end if;
          if (dirty_tone = '1') /= (yexp = 1) or (dirty_card = '1') /= (yexp = 2) then
            err("access " & to_hstring(h16) & ": dirty " & std_logic'image(dirty_tone) & std_logic'image(dirty_card));
          end if;
          if cn_n /= b2i(yexp /= 0) or (yexp /= 0 and cn_k /= yexp) then
            err("access " & to_hstring(h16) & ": " & integer'image(cn_n) & " store strobes (kind " &
                integer'image(cn_k) & "), the model's dirty " & integer'image(yexp));
          end if;
          -- the rest of the second half
          pcnt := 1;
          while not ((PH = 0 and endp) or (PH > 0 and pcnt >= PH)) loop
            endp := acc + 125 >= 1024;
            tick;
            pcnt := pcnt + 1;
          end loop;
          -- the next cycle's T1: two phases without anything at the bus
          phase(false); phase(true);
          if hy_n /= hexp then
            err("access " & to_hstring(h16) & ": " & integer'image(hy_n) & " HyperRAM requests, the model's " & integer'image(hexp));
          elsif hy_n = 1 then
            n_hy := n_hy + 1;
            if hy_a /= unsigned(h24(22 downto 0)) or (hy_w = '1') /= isw or (isw and hy_d /= h8) then
              err("access " & to_hstring(h16) & ": HyperRAM " & to_hstring(hy_a) & " " & std_logic'image(hy_w) & " " & to_hstring(hy_d));
            end if;
          end if;
          if isw then n_wr := n_wr + 1; else n_rd := n_rd + 1; end if;
          if k = T_GA and not isw then n_ga_rd := n_ga_rd + 1; end if;
          if isw and k = T_GA and h16 = x"F93F" then last_scan := to_integer(unsigned(h8)); end if;
        when others =>
          null;
      end case;
      exit when errs >= MAXERR or stop_run;
    end loop;
    emit("S accesses " & integer'image(n_acc) & " reads " & integer'image(n_rd) & " writes " & integer'image(n_wr) &
         " ga_reads " & integer'image(n_ga_rd) & " hyper " & integer'image(n_hy));
    write(lo, string'("T")); for i in 0 to 10 loop write(lo, " " & integer'image(per_t(i))); end loop; writeline(fo, lo);
    emit("S int2_edges " & integer'image(n_int2) & " words " & integer'image(n_words) & " lcd_bytes " & integer'image(n_e) &
         " samples " & integer'image(n_q));
    emit("S clocks " & integer'image(clocks) & " skipped_crystal_cycles " & integer'image(skipped) & " end " & integer'image(xc));
    emit("S hc165_violations " & integer'image(hc_viol));
    emit("S waited_accesses " & integer'image(n_waited) & " wait_states " & integer'image(n_wstates));
    errs := errs + hc_viol;
    emit("S errors " & integer'image(errs));
    file_close(fo);
    report "done: " & integer'image(errs) & " errors" severity note;
    wait;
  end process;
end architecture;
