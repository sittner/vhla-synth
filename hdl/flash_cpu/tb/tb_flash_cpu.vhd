-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_flash_cpu: the flash CPU's program on the RTL (hdl/flash_cpu/README.md 7.2): the block flash_cpu with the gcc
-- RV32IC build of fw/flash in its RAM, the flash model with the write commands (fcpu_flash, the image IMG), the
-- HyperRAM stand-in (fcpu_hrmodel), the mask ROM's and the EPROM's block RAMs as the core and mem_eprom have them
-- (the mask ROM's port acts at H, one H every 65 clocks: 6 MHz states), and a stand-in main CPU: the boot ROM's
-- protocol on the channel (STATUS polled until "loaded", "done", the commands with their arguments and page buffer
-- as 7.4.2 "The protocol"), stores into the tone RAM / the mounted card with their strobes, the hold and the reboot.
-- The scenario is SCEN (below); the tools/fcpu_rtl.py judge reads the report lines and the dumps:
--   "LOADED <n> <clocks> <status> <result> HOLD <h>"  the n-th power-on's "loaded", the main CPU's hold then
--   "HOLD <h>"                               the hold 2 ms later (the main CPU must run: '0')
--   "CMD <code> <result> <status> <clocks>"  a command's end (its clocks from the CMD write)
--   "CARD <base> <reg>" / "SETTINGS <v>"     the outputs at the end
--   "STACK <lowest address stored at or above STACK_LO>"   the stack's deepest point (the store watch: every store of
--                                            the core into its RAM is seen on the block's ram_we / ram_a port, so the lowest one
--                                            in the stack's room is the painting's high-water mark, exactly)
--   "STEPS <n>"                              the flash model's program / erase count (a cut is given as CUT_AT)
--   "PROGRESS <v> <clocks> <result>"         a partial power-on's end
--   "END <clocks>"; dumps: DUMP_FLASH, DUMP_HR, DUMP_ROMS (the mask ROM 8 KiB then the EPROM 64 KiB)
-- Scenarios (SCEN):
--   bench    the cycle bench's program (fw/flash/bench/bench.c, built in its place) on the block: "MARK <v> <clock>"
--            for each mark, until mark 9 (tools/fcpu_rtl.py --bench)
--   fixed    a part of a power-on (the formatted store with written cards): until PROGRESS 42H (card 1's load begins):
--            the fixed images into their sinks with both CRC checks, the 80 headers, card 0's record and log
--   format1  a part of a power-on on a blank store: until PROGRESS 81H: the format's first record (card 0) written
--   boot     one power-on, "done", 1 ms more
--   entry    a power-on, "done", one byte stored into the tone RAM, FLUSH: one delta entry
--   record   a power-on, "done", eight bytes stored into the mounted card, FLUSH: a record and the old slot's erase
--   cut      as record, the flash cut at step CUT_AT with residue RES, then the next power-on
--   cmds     a power-on, in boot mode STAGE_WR / STAGE_RD / STORE_RECORD / READ_RECORD / LIST / SET_SETTINGS /
--            STORE_FIXED / RELOAD, "done", SELECT_CARD / SET_CARD_LABEL / SET_CARD_FLAGS / RESET_CARD / CARD_INFO /
--            FLUSH / LOADER (the reboot: boot mode again, "loader requested" read once)
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.env.all;
use std.textio.all;

entity tb_flash_cpu is
  generic (
    SCEN       : string  := "boot";
    IMG        : string  := "flash.bin";
    DUMP_FLASH : string  := "flash_out.bin";
    DUMP_HR    : string  := "hr_out.bin";
    DUMP_ROMS  : string  := "roms_out.bin";
    CUT_AT     : natural := 0;
    RES        : natural := 0;
    MICRON     : boolean := false;
    T_PP       : time    := 200 us;                    -- the ISSI part's typical page program
    T_SE       : time    := 2 ms;                      -- (an erase: scaled down from 150 ms for the bench)
    PCM        : boolean := false;
    STACK_LO   : natural := 16#2500#;                  -- __bss_end of the build
    LIMIT      : natural := 400000000                  -- clocks
  );
end entity;

architecture sim of tb_flash_cpu is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal pwr : std_logic := '0';
  signal clocks : natural := 0;
  signal boot : std_logic := '1';
  signal sck, csn, mosi, miso : std_logic;
  signal nv_req, nv_we, nv_n2, nv_ack, nv_valid, hy_ready : std_logic;
  signal nv_addr : unsigned(21 downto 0);
  signal nv_wdata : std_logic_vector(31 downto 0);
  signal nv_be : std_logic_vector(3 downto 0);
  signal nv_rdata : std_logic_vector(15 downto 0);
  signal mrom_we, mrom_h : std_logic := '0';
  signal mrom_wa, mrom_ra : unsigned(12 downto 0);
  signal mrom_wd : std_logic_vector(7 downto 0);
  signal mrom_rq : std_logic_vector(15 downto 0) := (others => '0');
  signal ep_we : std_logic;
  signal ep_a : unsigned(15 downto 0);
  signal ep_wd, ep_q : std_logic_vector(7 downto 0) := x"00";
  signal st_tone, st_card : std_logic := '0';
  signal card_base : unsigned(5 downto 0);
  signal card_mnt, card_wrt, main_hold, main_reboot, fail_o, mark : std_logic;
  signal settings : std_logic_vector(7 downto 0);
  signal mark_val : std_logic_vector(31 downto 0);
  signal pfail_n : std_logic := '1';
  signal mc_a : unsigned(3 downto 0) := x"0";
  signal mc_wr, mc_rd : std_logic := '0';
  signal mc_wdata, mc_rdata : std_logic_vector(7 downto 0) := x"00";
  signal m_we : std_logic := '0';
  signal m_a : unsigned(22 downto 0) := (others => '0');
  signal m_d : std_logic_vector(7 downto 0) := x"00";
  signal d_flash, d_hr, d_roms : std_logic := '0';
  signal viol, nread, nrd, steps, ndrop, hr_reads, hr_writes : natural;
  signal min_per : time;
  signal cut_hit : std_logic;
  signal stack_min : natural := 16#FFFF#;
  signal rebooted : natural := 0;
  signal ram_we : std_logic_vector(3 downto 0);
  signal ram_a : std_logic_vector(15 downto 0);
  signal cnt_rd : std_logic_vector(1 downto 0);
  signal gap_on, gap_clr : std_logic := '0';            -- the counter gap measured after "loaded"; its maximum cleared
  signal gap_max : natural := 0;
  type gap_at_t is array (0 to 1) of natural;
  signal gap_at : gap_at_t := (0, 0);
begin
  clk <= not clk after 5.086 ns;

  dut : entity work.flash_cpu
    generic map (WORDS => 3072, PRE => 8)
    port map (clk => clk, rst => rst, boot => boot, spi_sck => sck, spi_cs_n => csn, spi_mosi => mosi,
              spi_miso => miso, fc_nv_req => nv_req, fc_nv_we => nv_we, fc_nv_n2 => nv_n2, fc_nv_addr => nv_addr,
              fc_nv_wdata => nv_wdata, fc_nv_be => nv_be, fc_nv_ack => nv_ack, fc_nv_valid => nv_valid,
              fc_nv_rdata => nv_rdata, fc_hr_ready => hy_ready, fc_mrom_we => mrom_we, fc_mrom_wa => mrom_wa,
              fc_mrom_wd => mrom_wd, fc_mrom_ra => mrom_ra, fc_mrom_rq => mrom_rq, fc_mrom_h => mrom_h,
              fc_ep_a => ep_a, fc_ep_we => ep_we, fc_ep_d => ep_wd, fc_ep_q => ep_q,
              fc_chan_a => mc_a, fc_chan_wr => mc_wr, fc_chan_rd => mc_rd, fc_wdata => mc_wdata,
              fc_chan_rdata => mc_rdata, fc_card_base => card_base, fc_card_mnt => card_mnt,
              fc_card_wrt => card_wrt, fc_settings => settings, fc_reboot => main_reboot, fc_hold => main_hold,
              fc_cnt_tone => st_tone, fc_cnt_card => st_card, pfail_n => pfail_n, failure => fail_o, mark => mark,
              mark_val => mark_val, cnt_rd => cnt_rd, ram_we => ram_we, ram_a => ram_a);

  u_flash : entity work.fcpu_flash
    generic map (IMG => IMG, MICRON => MICRON, T_PP => T_PP, T_SE => T_SE, DUMPF => DUMP_FLASH, TVTR => 10 us)
    port map (cs_n => csn, sck => sck, mosi => mosi, miso => miso, viol => viol, nread => nread, nrd => nrd,
              min_per => min_per, cut_at => CUT_AT, residue => RES, seed => 1, dump => d_flash, cut_hit => cut_hit,
              steps => steps, ndrop => ndrop, pwr => pwr);

  u_hr : entity work.fcpu_hrmodel
    generic map (PCM => PCM, DUMPF => DUMP_HR)
    port map (clk => clk, pwr => pwr, ready => hy_ready, nv_req => nv_req, nv_we => nv_we, nv_n2 => nv_n2,
              nv_addr => nv_addr, nv_wdata => nv_wdata, nv_be => nv_be, nv_ack => nv_ack, nv_valid => nv_valid,
              nv_rdata => nv_rdata, m_we => m_we, m_a => m_a, m_d => m_d, dump => d_hr, reads => hr_reads,
              writes => hr_writes);

  -- the mask ROM's second port (upd78312_core mrom_p) and mem_eprom's second port
  roms : process (clk, d_roms)
    type m8_t is array (0 to 16#FFFF#) of natural range 0 to 255;
    variable mrom : m8_t := (others => 0);             -- 0-1FFF used
    variable eprom : m8_t := (others => 0);
    variable mw_p : boolean := false;
    variable mw_a : natural;
    variable mw_d : natural;
    variable hc : natural := 0;
    type char_file is file of character;
    file df : char_file;
  begin
    if rising_edge(clk) then
      mrom_h <= '0';
      if hc = 64 then
        hc := 0; mrom_h <= '1';
      else
        hc := hc + 1;
      end if;
      if mrom_h = '1' then
        if mw_p then mrom(mw_a) := mw_d;
        else mrom_rq <= std_logic_vector(to_unsigned(mrom(to_integer(mrom_ra(12 downto 1)) * 2 + 1), 8) &
                                         to_unsigned(mrom(to_integer(mrom_ra(12 downto 1)) * 2), 8)); end if;
        mw_p := false;
      end if;
      if mrom_we = '1' then mw_p := true; mw_a := to_integer(mrom_wa); mw_d := to_integer(unsigned(mrom_wd)); end if;
      if ep_we = '1' then eprom(to_integer(ep_a)) := to_integer(unsigned(ep_wd)); end if;
      ep_q <= std_logic_vector(to_unsigned(eprom(to_integer(ep_a)), 8));
    end if;
    if d_roms'event and d_roms = '1' then
      file_open(df, DUMP_ROMS, write_mode);
      for i in 0 to 16#1FFF# loop write(df, character'val(mrom(i))); end loop;
      for i in 0 to 16#FFFF# loop write(df, character'val(eprom(i))); end loop;
      file_close(df);
    end if;
  end process;

  -- clocks; the stack watch (the core's stores into its RAM: fcpu_dbus's port B)
  watch : block
  begin
    process (clk)
      variable a : natural;
    begin
      if rising_edge(clk) then
        clocks <= clocks + 1;
        if ram_we /= "0000" then
          a := to_integer(unsigned(ram_a));
          if a >= STACK_LO and a < stack_min then stack_min <= a; end if;
        end if;
        if main_reboot = '1' then rebooted <= rebooted + 1; end if;
        -- the longest gap between two reads of one write counter while the instrument runs (7.4.2: at most 10 ms):
        -- after "loaded", the main CPU out of boot mode and not held (as fcpu-judge measures it, per counter)
        if gap_clr = '1' then gap_max <= 0; end if;
        for k in 0 to 1 loop
          if cnt_rd(k) = '1' then
            if gap_on = '1' and boot = '0' and main_hold = '0' and clocks - gap_at(k) > gap_max and gap_clr = '0' then
              gap_max <= clocks - gap_at(k);
            end if;
            gap_at(k) <= clocks;
          end if;
        end loop;
        if clocks = LIMIT then
          report "LIMIT: " & integer'image(LIMIT) & " clocks" severity failure;
        end if;
      end if;
    end process;
  end block;

  main : process
    variable npo : natural := 0;
    variable b : std_logic_vector(7 downto 0);
    variable t0 : natural;
    variable l : line;

    procedure tick(n : natural := 1) is
    begin
      for i in 1 to n loop wait until rising_edge(clk); end loop;
      wait for 1 ns;
    end procedure;
    procedure say(s : string) is
    begin
      write(l, s); writeline(output, l);
    end procedure;
    procedure mwr(a : natural; d : natural) is
    begin
      mc_a <= to_unsigned(a, 4); mc_wdata <= std_logic_vector(to_unsigned(d, 8)); mc_wr <= '1'; tick; mc_wr <= '0';
      tick(15);                                          -- (the boot ROM's next bus cycle: a few states later)
    end procedure;
    procedure mrd(a : natural; d : out std_logic_vector(7 downto 0)) is
    begin
      mc_a <= to_unsigned(a, 4); tick; d := mc_rdata; mc_rd <= '1'; tick; mc_rd <= '0'; tick(15);
    end procedure;
    procedure power_on is
    begin
      gap_on <= '0';
      rst <= '1'; pwr <= '0'; boot <= '1'; tick(4); pwr <= '1'; tick(4); rst <= '0';
    end procedure;
    procedure wait_loaded is
    begin
      t0 := clocks;
      loop
        mrd(1, b);
        exit when b(0) = '1';
        tick(500);
      end loop;
      npo := npo + 1;
      mrd(2, b);
      say("LOADED " & integer'image(npo) & " " & integer'image(clocks - t0) & " " & to_hstring(mc_rdata) & " " &
          to_hstring(b) & " HOLD " & std_logic'image(main_hold));
      gap_on <= '1';
      tick(2 * 98304);                                   -- (2 ms: a hold that the program still releases)
      say("HOLD " & std_logic'image(main_hold));
    end procedure;
    -- a command as the boot ROM sends it: BUSY 0, the arguments, the page buffer (from 0), CMD, BUSY polled, RESULT
    type buf_t is array (natural range <>) of natural range 0 to 255;
    procedure command(code : natural; a0, a1, a2 : natural := 0; buf : buf_t := (0 => 0); nbuf : natural := 0) is
      variable s : std_logic_vector(7 downto 0);
    begin
      loop mrd(1, s); exit when s(7) = '0'; tick(200); end loop;
      mwr(3, a0); mwr(4, a1); mwr(5, a2);
      if nbuf > 0 then
        mwr(8, 0);
        for i in 0 to nbuf - 1 loop mwr(9, buf(i)); end loop;
      end if;
      t0 := clocks;
      mwr(0, code);
      loop mrd(1, s); exit when s(7) = '0'; tick(200); end loop;
      mrd(2, b);
      say("CMD " & to_hstring(to_unsigned(code, 8)) & " " & to_hstring(b) & " " & to_hstring(s) & " " &
          integer'image(clocks - t0) & " GAP " & integer'image(gap_max));
      gap_clr <= '1'; tick; gap_clr <= '0';
    end procedure;
    -- a store of the main CPU into the tone RAM (w = 0) or the card window (w = 1) at image offset off
    procedure store(w : natural; off : natural; v : natural) is
    begin
      if w = 0 then
        m_a <= to_unsigned(16#100000# + off, 23); st_tone <= '1';
      else
        m_a <= to_unsigned(16#200000# + to_integer(card_base) * 16#8000# + off, 23);
        st_card <= '1';
      end if;
      m_d <= std_logic_vector(to_unsigned(v, 8));
      m_we <= '1' when w = 0 or (card_mnt = '1' and card_wrt = '1') else '0';
      tick; m_we <= '0'; st_tone <= '0'; st_card <= '0'; tick(30);
    end procedure;
    procedure finish_run is
    begin
      tick(4 * 98304);                                   -- (4 ms: an erase that runs on behind a job ends: T_SE)
      gap_on <= '0';
      say("CNTGAP " & integer'image(gap_max));
      say("CARD " & integer'image(to_integer(card_base)) & " " & std_logic'image(card_mnt) & std_logic'image(card_wrt));
      say("SETTINGS " & to_hstring(settings));
      say("STACK " & integer'image(stack_min));
      say("STEPS " & integer'image(steps) & " VIOL " & integer'image(viol) & " DROP " & integer'image(ndrop) &
          " HR " & integer'image(hr_reads) & " " & integer'image(hr_writes) & " REBOOT " & integer'image(rebooted));
      d_flash <= '1'; d_hr <= '1'; d_roms <= '1'; tick; d_flash <= '0'; d_hr <= '0'; d_roms <= '0'; tick;
      say("END " & integer'image(clocks));
      finish;
    end procedure;
    variable lb : buf_t(0 to 255);
    variable crc : std_logic_vector(31 downto 0);
    -- a partial power-on: until PROGRESS shows the value v (the program's own progress marks, fw/flash)
    procedure wait_progress(v : natural) is
    begin
      t0 := clocks;
      loop
        mrd(10, b);
        exit when to_integer(unsigned(b)) = v;
        tick(500);
      end loop;
      mrd(2, b);
      say("PROGRESS " & to_hstring(to_unsigned(v, 8)) & " " & integer'image(clocks - t0) & " " & to_hstring(b));
    end procedure;
  begin
    power_on;
    if SCEN = "bench" then                              -- the cycle bench's program (fw/flash/bench): its marks
      loop
        wait until rising_edge(clk) and mark = '1';
        say("MARK " & integer'image(to_integer(unsigned(mark_val))) & " " & integer'image(clocks));
        exit when mark_val(7 downto 0) = x"09";
      end loop;
      tick;
      finish_run;
    end if;
    if SCEN = "fixed" then
      wait_progress(16#42#);                            -- the fixed images, the headers, card 0's record and log
      finish_run;
    elsif SCEN = "format1" then
      wait_progress(16#81#);                            -- the format's first record (card 0) written and read back
      finish_run;
    end if;
    wait_loaded;
    if SCEN = "boot" then
      boot <= '0';
      tick(98304);
    elsif SCEN = "entry" then
      boot <= '0'; tick(100);
      store(0, 16#7F10#, 16#2A#);                       -- W1: the patch number (T1:BF10, 7.4.1's example)
      command(16#15#);
    elsif SCEN = "record" then
      boot <= '0'; tick(100);
      for i in 0 to 7 loop store(1, 16#0100# + 64 * i, 16#C0# + i); end loop;
      command(16#15#);
    elsif SCEN = "cut" then                             -- the record of "record", the power cut at the flash's
      boot <= '0'; tick(100);                           -- step CUT_AT (residue RES), then the next power-on
      for i in 0 to 7 loop store(1, 16#0100# + 64 * i, 16#C0# + i); end loop;
      loop mrd(1, b); exit when b(7) = '0'; tick(200); end loop;
      t0 := clocks;
      mwr(0, 16#15#);                                   -- FLUSH, not waited for: the cut comes inside it
      loop
        exit when cut_hit = '1';
        mrd(1, b);
        exit when b(7) = '0';
        tick(200);
      end loop;
      say("CUT " & std_logic'image(cut_hit) & " " & integer'image(clocks - t0) & " STEPS " & integer'image(steps));
      power_on;
      wait_loaded;
      boot <= '0'; tick(98304);
    elsif SCEN = "cmds" then
      for i in 0 to 255 loop lb(i) := (i * 7 + 3) mod 256; end loop;
      for p in 0 to 127 loop                             -- a card image into the staging area: 128 pages
        command(16#01#, p, 0, 0, lb, 256);
      end loop;
      command(16#02#, 5, 0, 0);                         -- STAGE_RD page 5: the buffer holds the page again
      mwr(8, 0);
      for i in 0 to 3 loop
        mrd(9, b);
        if to_integer(unsigned(b)) /= (i * 7 + 3) mod 256 then say("STAGE_RD BAD " & integer'image(i)); end if;
      end loop;
      for i in 0 to 15 loop lb(i) := 16#41# + i; end loop;
      command(16#05#, 3, 0, 1, lb, 16);                 -- STORE_RECORD card 3, flags 01, label "ABCDEFGHIJKLMNOP"
      command(16#06#, 3, 0, 0);                         -- READ_RECORD card 3
      command(16#07#, 0, 0, 0);                         -- LIST page 0
      command(16#04#, 16#02#, 0, 0);                    -- SET_SETTINGS 02H
      for i in 0 to 255 loop lb(i) := (i * 13 + 1) mod 256; end loop;
      for p in 0 to 15 loop command(16#01#, p, 0, 0, lb, 256); end loop;   -- PCM A: 4 KiB
      crc := x"FFFFFFFF";                               -- zlib's CRC32 of the 4 KiB
      for p in 0 to 15 loop
        for i in 0 to 255 loop
          crc := crc xor (x"000000" & std_logic_vector(to_unsigned(lb(i), 8)));
          for k in 0 to 7 loop
            if crc(0) = '1' then crc := ('0' & crc(31 downto 1)) xor x"EDB88320"; else crc := '0' & crc(31 downto 1); end if;
          end loop;
        end loop;
      end loop;
      crc := not crc;
      lb(0) := 0; lb(1) := 16#10#; lb(2) := 0; lb(3) := 0;              -- length 1000H, then its CRC32
      for i in 0 to 3 loop lb(4 + i) := to_integer(unsigned(crc(8 * i + 7 downto 8 * i))); end loop;
      command(16#03#, 2, 0, 0, lb, 8);                  -- STORE_FIXED PCM A
      command(16#08#);                                  -- RELOAD
      boot <= '0'; tick(100);
      command(16#10#, 3);                               -- SELECT_CARD 3
      for i in 0 to 15 loop lb(i) := 16#61# + i; end loop;
      command(16#11#, 5, 0, 0, lb, 16);                 -- SET_CARD_LABEL 5
      command(16#12#, 6, 0, 0);                         -- SET_CARD_FLAGS 6, read-only
      command(16#13#, 3);                               -- RESET_CARD 3 (mounted)
      command(16#14#, 5);                               -- CARD_INFO 5
      store(1, 16#0010#, 16#77#);
      command(16#15#);                                  -- FLUSH: one entry in card 3's log
      command(16#20#);                                  -- LOADER
      tick(200);
      if rebooted = 1 then boot <= '1'; end if;         -- (part B: the reboot puts the main CPU into boot mode)
      mrd(1, b); say("STATUS " & to_hstring(b));
      mrd(1, b); say("STATUS " & to_hstring(b));
    end if;
    finish_run;
  end process;
end architecture;
