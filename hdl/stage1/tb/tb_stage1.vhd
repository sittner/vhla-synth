-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_stage1: the joined first-stage design in simulation (hdl/stage1/README.md 7): stage1_clkgen + vhla_synth_pads +
-- stage1_core (what stage1_top holds but the vendor primitives) on the HyperRAM I/O layer's behavioural stand-in
-- (hdl/hyperram/tb/hyperram_pins) and the device model written from the data sheet (hdl/hyperram/tb/hyperram_dev, its
-- protocol checks armed), at the real clock (98.304 MHz) and the real crystal enable; the unmodified monitor image in
-- the EPROM's block RAM, loaded by the flash CPU's stand-in (docs/system.md 7.4.2; fw/flash/hw.h;
--): a process on the core's fc_* ports that writes the image files through the ports the flash CPU will
-- use (the mask ROM's second port one byte per H, mem_eprom's port B, the HyperRAM's third port in two-word writes),
-- reads every byte back through them, shows PROGRESS on the way and sets the command channel's STATUS / RESULT /
-- PROGRESS (FC11, FC12, FC1A) with "loaded", RESULT and the extra STATUS bits of its generics, through the real channel
-- (hdl/flash_cpu/rtl/fcpu_chan.vhd, its flash CPU side driven here; STATUS bit 1 cleared by its first read); behind
-- "loaded" it carries out the loader's STAGE_WR / STAGE_RD on a staging area of 1 024 pages, refuses LOADER (20H)
-- with 01 and answers any other command 05 (unknown); settings 02H, card register 00H. Generic SB: 0 the stand-in idle (never loaded), 1 one boot, 2 one
-- boot, then 2 ms behind done the reboot pulse and a second boot; SBLOAD false: no images (the channel only), PHOLD
-- the time each shown PROGRESS is held (then "LP" with LCD line 2). The key matrix (KEYS: 0 none, 1 CARD + COPY, 2
-- CARD + COPY + EDIT) behind the carrier's 74HC165 (hdl/d550/tb/hc165).
--
-- The host is tools/stage1test.py, the same program that tests the board, coupled through stdin / stdout (one line
-- each way per action; the simulation stands still while it waits for a line):
--   in   "S hh hh ..."   send these bytes on RxD, 8N1 at 31 250 baud (32 us per bit), back to back
--        "W k tmo"       run until k F7H bytes in all have come from TxD (the end of a monitor message), or tmo us
--        "L"             the LCD model's two lines
--        "Q"             the summary now ("SUM ..." lines, then "QEND")
--        "B tmo"         run until the boot ends: done (boot = 0; with SB = 2 the second done), a failure state (FC06
--                        bits 7-4 >= 8, then 4 ms more for its LCD text), the loader's state (7, then 6 ms more for
--                        its two lines), one of the boot checks fails (a fetch outside the boot ROM, a write of the
--                        CPU's into the HyperRAM in boot mode), or tmo us
--        "R us"          run for us microseconds
--        "E"             the summary, then the end
--   out  "B t hh"        a byte from TxD (t in us since time 0; "X t hh": its stop bit low)
--        "D t n" / "T t n"   W done / timed out (n F7H bytes so far)
--        "BD t" / "BF t s" / "BL t" / "BX t" / "BT t"   B: done / a failure state s (hex) / the loader / a boot check
--                        failed / timed out
--        "LP t pp hh..."  the stand-in: LCD line 2 at the end of its PROGRESS pp (held 6 ms)
--        "R t"           R done
--        "LCD1 hh..." "LCD2 hh..."   the 40 DDRAM bytes of each line
--        "SUM ..." lines, "END"
-- The bench's own checks (in the SUM lines; the host judges them): the crystal enable's gaps (8 or 9 clocks, 375 per
-- 3 072-clock frame: the core's multicycle constraint of 8 clocks rests on it); the LCD pins against the HD44780U
-- (Hitachi's HD44780U data sheet at VCC 2.7 - 4.5 V, as hdl/boardtest/README.md took it: PWEH
-- 450 ns, tcycE 1 000 ns, tAS 60 ns, tDSW 195 ns, tAH 20 ns, tH 10 ns; an instruction or data write at least 53 us
-- behind the one before (37 us at 270 kHz, 53 us at the minimum 190 kHz), Clear display / Return home at least
-- 2.16 ms (1.52 ms scaled to 190 kHz)) and an HD44780 model of its DDRAM; the CPU's wait states per HyperRAM read
-- counted from the cycle's length in states (independent of the test block's counter); a HyperRAM byte taken by the
-- core before the controller answered; INT2's falling edges at the gate array and at the CPU's pin; the device
-- model's protocol violations; the PCM requests and answers. The boot (SUM BOOT): done's time and count, the state;
-- the stand-in's read-back through the ports against the image files MROMF / EPROMF / PCMAF (the EPROM's 0000-1FFF at
-- HyperRAM 110000H, its 2000-FFFF in mem_eprom; PCM A at 040000H): wrong bytes; a write of the CPU's into the HyperRAM
-- in boot mode (else); a fetch (the CPU's PC) outside the boot ROM (0000-0FFF) while boot = 1; D14's rises in a
-- failure state.
-- STAGE = 2 (hdl/stage2/README.md 7): the same bench around stage2_core (the LA32 joined, by a component: stage 1's
-- build needs no stage-2 source); PCM B too (PCMBF at 080000H), each PCM image PCM_LEN bytes long; the LA32's /INT
-- falls at the LA32 and at the CPU's P2.1 (SUM INT0).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.vhla_synth_pkg.all;
use work.hyperram_dev_mem.all;

entity tb_stage1 is
  generic (
    FAULT   : natural := 0;
    TCKD_MIN : natural := 1000;                        -- ps (the device's clock-to-data, per transaction)
    TCKD_MAX : natural := 7000;
    SB      : natural := 1;                            -- the flash CPU's stand-in: 0 idle, 1 one boot, 2 and a reboot
    RESULT  : natural := 0;                            -- its RESULT behind "loaded"
    STX     : natural := 0;                            -- its STATUS bits with "loaded" (10H failure, 02H loader requested)
    KEYS    : natural := 0;                            -- 0 none, 1 CARD + COPY, 2 CARD + COPY + EDIT
    SBLOAD  : boolean := true;                         -- the stand-in loads and reads back the images (false: only
                                                       -- the channel; for the cases that never start the firmware)
    PHOLD   : natural := 6000;                         -- us each shown PROGRESS is held (0: no LP lines)
    MROMF   : string := "mrom.bin";
    EPROMF  : string := "eprom.bin";
    PCMAF   : string := "pcma.bin";
    STAGE   : natural := 1;                            -- 1: stage1_core, 2: stage2_core (hdl/stage2)
    PCMBF   : string := "";                            -- PCM B's image ("": none loaded)
    PCM_LEN : natural := 8192;                         -- the bytes of each PCM image the boot loads
    BUILD_ID : std_logic_vector(31 downto 0) := x"5157AB1E"   -- stage 2's build identity in simulation
  );
end entity;

architecture sim of tb_stage1 is
  constant TCLK : time := 10172527 fs;                 -- 98.304 MHz
  constant TBIT : time := 32 us;                       -- 31 250 baud
  signal clk : std_logic := '0';
  signal done : boolean := false;
  signal locked : std_logic := '0';
  signal rst, rst_cfg, done_p, boot, xtal_ce, step_ce, rxd_pin, rxd, txd : std_logic;
  signal spi_sck, spi_cs_n, spi_mosi : std_logic;
  signal boot_leds : std_logic_vector(1 downto 0);
  -- the flash CPU's side and its stand-in
  signal fc_mrom_we, fc_mrom_h, fc_ep_we, fc_nv_req, fc_nv_we, fc_nv_n2, fc_nv_ack, fc_nv_valid : std_logic := '0';
  signal fc_mrom_wa, fc_mrom_ra : unsigned(12 downto 0) := (others => '0');
  signal fc_mrom_wd, fc_ep_d, fc_ep_q, fc_wdata : std_logic_vector(7 downto 0) := x"00";
  signal fc_mrom_rq, fc_nv_rdata : std_logic_vector(15 downto 0);
  signal fc_ep_a : unsigned(15 downto 0) := (others => '0');
  signal fc_nv_addr : unsigned(21 downto 0) := (others => '0');
  signal fc_nv_wdata : std_logic_vector(31 downto 0) := (others => '0');
  signal fc_nv_be : std_logic_vector(3 downto 0) := "1111";
  signal fc_hr_ready, fc_chan_wr, fc_chan_rd, fc_reboot : std_logic := '0';
  signal fc_chan_a : unsigned(3 downto 0);
  signal fc_chan_rdata : std_logic_vector(7 downto 0);
  -- the stand-in's side of the real channel (hdl/flash_cpu/rtl/fcpu_chan.vhd)
  signal f_req, f_we, f_wait : std_logic := '0';
  signal f_a : unsigned(10 downto 2) := (others => '0');
  signal f_wd, f_rd : std_logic_vector(31 downto 0) := (others => '0');
  signal n_cmds : natural := 0;
  signal key_scan : std_logic_vector(4 downto 0);
  signal key_ld_n, key_clk, key_q : std_logic;
  signal key_ret : std_logic_vector(7 downto 0);
  signal key_viol : natural;
  -- the boot's results
  signal b_done_t, b_first_t : time := 0 ns;
  signal b_fetch_bad, b_wrong, b_else, b_d14, b_dones, b_checked_n : natural := 0;
  signal b_checked : boolean := false;
  signal lcd_d : std_logic_vector(7 downto 0);
  signal lcd_rs, lcd_e, ok : std_logic;
  signal hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : std_logic;
  signal hr_dq_a, hr_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal pin_ck, pin_cs_n, pin_rst_n : std_logic;
  signal pin_dq : std_logic_vector(7 downto 0);
  signal pin_rwds : std_logic;
  signal dbg : core_dbg_t;
  signal f7s : natural := 0;                           -- F7H bytes received
  signal dbg2 : std_logic_vector(7 downto 0) := x"FF";  -- stage 2: 0 the LA32's /INT, 1 P2.1 at the CPU, 2 its ce
  signal int0_falls, p21_falls : natural := 0;
  component stage2_core is
    generic (FAULT : natural := 0; BUILD_ID : std_logic_vector(31 downto 0) := x"00000000");
    port (
      clk, rst, rst_cfg, xtal_ce, step_ce : in std_logic;
      done, boot : out std_logic;
      boot_leds : out std_logic_vector(1 downto 0);
      spi_sck, spi_cs_n, spi_mosi : out std_logic;
      spi_miso, rxd : in std_logic;
      txd : out std_logic;
      lcd_d : out std_logic_vector(7 downto 0);
      lcd_rs, lcd_e : out std_logic;
      hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : out std_logic;
      hr_dq_a, hr_dq_b : out std_logic_vector(7 downto 0);
      s_rwds : in std_logic_vector(5 downto 0);
      s_dq : in std_logic_vector(47 downto 0);
      ok : out std_logic;
      dbg : out core_dbg_t;
      dbg2 : out std_logic_vector(7 downto 0));
  end component;
  signal ncyc : natural := 0;                          -- clocks since time 0

  -- results of the monitors (read by the summary)
  signal x_min, x_max : natural := 0;
  signal x_frames, x_bad : natural := 0;
  type h_t is array (0 to 8) of natural;
  signal w_hist : h_t := (others => 0);                -- HyperRAM reads by their wait states (4+ in 4)
  signal o_hist : h_t := (others => 0);                -- other external reads by their states between bus_as and bus_rd's fall
  signal early_take, hy_reads : natural := 0;
  signal min_margin : natural := 9999;                 -- clocks from the answer to the core's take, the least
  signal int2_falls, p22_falls : natural := 0;
  signal pcm_reqs, pcm_vals : natural := 0;
  signal l_bytes, l_pweh, l_cyc, l_tas, l_tdsw, l_hold, l_exec : natural := 0;
  signal l_first : time := 0 ns;
  signal l_minw : time := 1 sec;
  type dd_t is array (0 to 127) of std_logic_vector(7 downto 0);
  signal ddram : dd_t := (others => x"20");

  function hx(v : std_logic_vector(7 downto 0)) return string is
    constant H : string(1 to 16) := "0123456789ABCDEF";
  begin
    return H(to_integer(unsigned(v(7 downto 4))) + 1) & H(to_integer(unsigned(v(3 downto 0))) + 1);
  end function;
  function tus(t : time) return string is
  begin
    return integer'image(t / 1 us);
  end function;
begin
  clk <= not clk after TCLK / 2 when not done;
  locked <= '1' after 200 ns;
  process (clk) begin if rising_edge(clk) then ncyc <= ncyc + 1; end if; end process;

  u_cg : entity work.stage1_clkgen generic map (FAULT => FAULT)
    port map (clk => clk, locked => locked, restart => done_p, rst => rst, rst_cfg => rst_cfg, xtal_ce => xtal_ce,
              step_ce => step_ce);
  u_pads : entity work.vhla_synth_pads port map (clk => clk, rxd_pin => rxd_pin, rxd => rxd);
  g_s1 : if STAGE = 1 generate
    u_core : entity work.stage1_core
      generic map (FAULT => FAULT)
      port map (clk => clk, rst => rst, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce, done => done_p,
                boot => boot, boot_leds => boot_leds, spi_sck => spi_sck, spi_cs_n => spi_cs_n, spi_mosi => spi_mosi,
                spi_miso => '1', rxd => rxd, txd => txd,
                lcd_d => lcd_d, lcd_rs => lcd_rs, lcd_e => lcd_e, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n,
                hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
                hr_rwds_b => hr_rwds_b, hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, s_rwds => s_rwds, s_dq => s_dq,
                ok => ok, dbg => dbg, key_scan => key_scan, key_ld_n => key_ld_n, key_clk => key_clk, key_q => key_q,
                fc_mrom_we => fc_mrom_we, fc_mrom_wa => fc_mrom_wa, fc_mrom_wd => fc_mrom_wd, fc_mrom_ra => fc_mrom_ra,
                fc_mrom_rq => fc_mrom_rq, fc_mrom_h => fc_mrom_h, fc_ep_a => fc_ep_a, fc_ep_we => fc_ep_we,
                fc_ep_d => fc_ep_d, fc_ep_q => fc_ep_q, fc_nv_req => fc_nv_req, fc_nv_we => fc_nv_we,
                fc_nv_n2 => fc_nv_n2, fc_nv_addr => fc_nv_addr, fc_nv_wdata => fc_nv_wdata, fc_nv_be => fc_nv_be,
                fc_nv_ack => fc_nv_ack, fc_nv_valid => fc_nv_valid, fc_nv_rdata => fc_nv_rdata,
                fc_hr_ready => fc_hr_ready, fc_chan_a => fc_chan_a, fc_chan_wr => fc_chan_wr, fc_chan_rd => fc_chan_rd,
                fc_wdata => fc_wdata, fc_chan_rdata => fc_chan_rdata, fc_card_base => "000000", fc_card_mnt => '0',
                fc_card_wrt => '0', fc_settings => x"02", fc_reboot => fc_reboot, fc_hold => '0',
                fc_cnt_tone => open, fc_cnt_card => open);
  end generate;
  g_s2 : if STAGE = 2 generate
    u_core : stage2_core
      generic map (FAULT => FAULT, BUILD_ID => BUILD_ID)
      port map (clk => clk, rst => rst, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce, done => done_p,
                boot => boot, boot_leds => boot_leds, spi_sck => spi_sck, spi_cs_n => spi_cs_n, spi_mosi => spi_mosi,
                spi_miso => '1', rxd => rxd, txd => txd,
                lcd_d => lcd_d, lcd_rs => lcd_rs, lcd_e => lcd_e, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n,
                hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
                hr_rwds_b => hr_rwds_b, hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, s_rwds => s_rwds, s_dq => s_dq,
                ok => ok, dbg => dbg, dbg2 => dbg2);
  end generate;
  -- the key matrix: a return line low where a pressed key's scan line is low (docs/firmware.md "The key matrix"):
  -- CARD 11H (S2 / R1), COPY 1BH (S3 / R3), EDIT 08H (S1 / R0)
  key_ret(1) <= '0' when KEYS >= 1 and key_scan(2) = '0' else '1';
  key_ret(3) <= '0' when KEYS >= 1 and key_scan(3) = '0' else '1';
  key_ret(0) <= '0' when KEYS >= 2 and key_scan(1) = '0' else '1';
  key_ret(2) <= '1';
  key_ret(7 downto 4) <= "1111";
  kr : entity work.hc165 port map (clk => clk, ld_n => key_ld_n, ck => key_clk, d => key_ret, q => key_q,
                                   viol => key_viol);
  pins : entity work.hyperram_pins
    port map (clk => clk, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq, pin_ck => pin_ck, pin_cs_n => pin_cs_n,
              pin_rst_n => pin_rst_n, pin_dq => pin_dq, pin_rwds => pin_rwds);
  dev : entity work.hyperram_dev
    generic map (TCKD_MIN => TCKD_MIN * 1 ps, TCKD_MAX => TCKD_MAX * 1 ps, TX_PRE => 1.58 ns, ROW_STALL => 2)
    port map (cs_n => pin_cs_n, ck => pin_ck, reset_n => pin_rst_n, dq => pin_dq, rwds => pin_rwds);

  -- ---- the host: commands on stdin, the sender on RxD ----------------------------------------------------------------
  host : process
    variable l, o : line;
    variable c : character;
    variable b : std_logic_vector(7 downto 0);
    variable k, tmo : integer;
    variable ok_r : boolean;
    procedure summary is
    begin
      write(o, "SUM XTAL gaps " & integer'image(x_min) & " " & integer'image(x_max) & " frames " &
               integer'image(x_frames) & " bad " & integer'image(x_bad));
      writeline(output, o);
      write(o, "SUM LCD bytes " & integer'image(l_bytes) & " pweh " & integer'image(l_pweh) & " cyc " &
               integer'image(l_cyc) & " tas " & integer'image(l_tas) & " tdsw " & integer'image(l_tdsw) & " hold " &
               integer'image(l_hold) & " exec " & integer'image(l_exec) & " first_us " & tus(l_first) &
               " min_e_ns " & integer'image(l_minw / 1 ns));
      writeline(output, o);
      write(o, string'("SUM WAITS"));
      for i in 0 to 4 loop write(o, " " & integer'image(w_hist(i))); end loop;
      write(o, " reads " & integer'image(hy_reads) & " early " & integer'image(early_take) & " margin " &
               integer'image(min_margin) & " other");
      for i in 0 to 8 loop write(o, " " & integer'image(o_hist(i))); end loop;
      writeline(output, o);
      write(o, "SUM INT2 " & integer'image(int2_falls) & " P22 " & integer'image(p22_falls));
      writeline(output, o);
      if STAGE = 2 then
        write(o, "SUM INT0 " & integer'image(int0_falls) & " P21 " & integer'image(p21_falls));
        writeline(output, o);
      end if;
      write(o, "SUM HR violations " & integer'image(dev_mem.violations));
      writeline(output, o);
      write(o, "SUM PCM req " & integer'image(pcm_reqs) & " valid " & integer'image(pcm_vals));
      writeline(output, o);
      write(o, "SUM CLK " & integer'image(ncyc) & " T_us " & tus(now));
      writeline(output, o);
      write(o, "SUM BOOT done_us " & tus(b_done_t) & " dones " & integer'image(b_dones) & " first_data_us " &
               tus(b_first_t) & " state " & to_hstring(dbg.b_status) & " boot " & std_logic'image(boot)(2) &
               " fetch_bad " & integer'image(b_fetch_bad) & " checked " & boolean'image(b_checked) & " bytes " &
               integer'image(b_checked_n) & " wrong " & integer'image(b_wrong) & " else " & integer'image(b_else) &
               " d14 " & integer'image(b_d14) & " settings " & to_hstring(dbg.b_settings) & " card " &
               to_hstring(dbg.b_card) & " keyviol " & integer'image(key_viol) & " pc " & to_hstring(dbg.pc));
      writeline(output, o);
    end procedure;
  begin
    rxd_pin <= '1';
    loop
      readline(input, l);
      next when l'length = 0;
      read(l, c);
      if c = 'S' then
        loop
          hread(l, b, ok_r);
          exit when not ok_r;
          rxd_pin <= '0'; wait for TBIT;
          for i in 0 to 7 loop rxd_pin <= b(i); wait for TBIT; end loop;
          rxd_pin <= '1'; wait for TBIT;
        end loop;
      elsif c = 'W' then
        read(l, k); read(l, tmo);
        if f7s < k then
          wait until f7s >= k for tmo * 1 us;
        end if;
        if f7s >= k then write(o, string'("D ")); else write(o, string'("T ")); end if;
        write(o, tus(now) & " " & integer'image(f7s));
        writeline(output, o); flush(output);
      elsif c = 'B' then
        read(l, tmo);
        if rst_cfg /= '0' then wait until rst_cfg = '0'; end if;   -- (the state is a metavalue before)
        if b_dones < maximum(SB, 1) and unsigned(dbg.b_status) < 7 then
          wait until b_dones >= maximum(SB, 1) or unsigned(dbg.b_status) >= 7 or b_fetch_bad > 0 or b_else > 0
                for tmo * 1 us;
        end if;
        if b_fetch_bad > 0 or b_else > 0 then
          write(o, "BX " & tus(now));
        elsif b_dones >= maximum(SB, 1) then
          write(o, "BD " & tus(now));
        elsif unsigned(dbg.b_status) >= 8 then
          wait for 4 ms;
          write(o, "BF " & tus(now) & " " & to_hstring(dbg.b_status));
        elsif unsigned(dbg.b_status) = 7 then
          wait for 6 ms;
          write(o, "BL " & tus(now));
        else
          write(o, "BT " & tus(now));
        end if;
        writeline(output, o); flush(output);
      elsif c = 'R' then
        read(l, tmo);
        wait for tmo * 1 us;
        write(o, "R " & tus(now));
        writeline(output, o); flush(output);
      elsif c = 'L' then
        for ln in 0 to 1 loop
          write(o, "LCD" & integer'image(ln + 1) & " ");
          for i in 0 to 39 loop write(o, hx(ddram(64 * ln + i))); end loop;
          writeline(output, o);
        end loop;
        flush(output);
      elsif c = 'Q' then
        summary;
        write(o, string'("QEND"));
        writeline(output, o); flush(output);
      elsif c = 'E' then
        exit;
      end if;
    end loop;
    summary;
    write(o, string'("END"));
    writeline(output, o);
    flush(output);
    done <= true;
    wait;
  end process;

  -- progress on stderr (the host's log): every 50 ms of simulated time
  prog : process
  begin
    while not done loop
      wait until done for 50 ms;
      if not done then report "tb_stage1: " & tus(now) & " us" severity note; end if;
    end loop;
    wait;
  end process;

  -- ---- the receiver on TxD: the middle of each bit ------------------------------------------------------------------
  rcv : process
    variable o : line;
    variable bv : std_logic_vector(7 downto 0);
    variable n : natural := 0;
  begin
    wait until falling_edge(txd);
    wait for TBIT / 2;
    if txd = '0' then
      for i in 0 to 7 loop
        wait for TBIT;
        bv(i) := txd;
      end loop;
      wait for TBIT;
      if txd = '1' then write(o, string'("B ")); else write(o, string'("X ")); end if;
      write(o, tus(now) & " " & hx(bv));
      writeline(output, o); flush(output);
      if bv = x"F7" then n := n + 1; f7s <= n; end if;
      if txd = '0' then wait until txd = '1'; end if;
    end if;
  end process;

  -- ---- the crystal enable: gaps and the count per frame -------------------------------------------------------------
  xm : process (clk)
    variable g, fc, nce : natural := 0;
    variable seen : boolean := false;
    variable mn : natural := 99;
    variable mx : natural := 0;
  begin
    if rising_edge(clk) then
      if rst = '1' then
        g := 0; fc := 0; nce := 0; seen := false;
      else
        g := g + 1;
        if xtal_ce = '1' then
          if seen then
            if g < mn then mn := g; end if;
            if g > mx then mx := g; end if;
            if g < 8 or g > 9 then x_bad <= x_bad + 1; end if;
          end if;
          seen := true; g := 0; nce := nce + 1;
        end if;
        fc := fc + 1;
        if fc = 3072 then
          if nce /= 375 then x_bad <= x_bad + 1; end if;
          x_frames <= x_frames + 1; fc := 0; nce := 0;
        end if;
        x_min <= mn; x_max <= mx;
      end if;
    end if;
  end process;

  -- ---- the CPU's external reads: wait states (from the cycle's length), the HyperRAM byte's arrival ----------------
  wm : process (clk)
    variable act, hy : boolean := false;
    variable n, cc : natural := 0;
    variable v_at : integer := -1;
    variable as_d, rd_d : std_logic := '0';
  begin
    if rising_edge(clk) then
      -- this edge ends clock cc
      if dbg.bus_as = '1' and as_d = '0' then
        act := dbg.bus_we = '0' and dbg.boot = '0'; hy := false; n := 0; v_at := -1;
      elsif act then
        if dbg.state_ce = '1' then n := n + 1; end if;
        if dbg.hy_req = '1' and dbg.hy_we = '0' then hy := true; end if;
        -- bus_rd fell behind clock cc - 1: the core took bus_din at the edge that ended it (H of the last state);
        -- the HyperRAM's byte must have been answered in an earlier clock (d550_bus's hyd loads at the answer's edge)
        if rd_d = '1' and dbg.bus_rd = '0' then
          if hy then
            hy_reads <= hy_reads + 1;
            if n >= 2 then w_hist(minimum(n - 2, 4)) <= w_hist(minimum(n - 2, 4)) + 1; end if;
            if v_at < 0 or v_at > cc - 2 then
              early_take <= early_take + 1;
            elsif cc - 1 - v_at < min_margin then
              min_margin <= cc - 1 - v_at;
            end if;
          else
            o_hist(minimum(n, 8)) <= o_hist(minimum(n, 8)) + 1;
          end if;
          act := false;
        end if;
      end if;
      if dbg.hy_valid = '1' then v_at := cc; end if;
      as_d := dbg.bus_as; rd_d := dbg.bus_rd;
      if dbg.pcm_req = '1' then pcm_reqs <= pcm_reqs + 1; end if;
      if dbg.pcm_valid = '1' then pcm_vals <= pcm_vals + 1; end if;
      cc := cc + 1;
    end if;
  end process;

  -- ---- the boot: the fetch watch, the CPU's HyperRAM writes in boot mode, done, D14 --------------------------------
  bt : process (clk)
    variable d14 : std_logic := '0';
    variable boot_d : std_logic := '1';
  begin
    if rising_edge(clk) then
      if boot = '1' and dbg.reset_n = '1' and dbg.pc >= 16#1000# then b_fetch_bad <= b_fetch_bad + 1; end if;
      if boot = '1' then
        if dbg.hy_req = '1' and dbg.hy_we = '1' then b_else <= b_else + 1; end if;
        if unsigned(dbg.b_status) >= 8 and boot_leds(0) = '1' and d14 = '0' then b_d14 <= b_d14 + 1; end if;
        d14 := boot_leds(0);
      end if;
      if boot_d = '1' and boot = '0' then b_done_t <= now; b_dones <= b_dones + 1; end if;
      boot_d := boot;
    end if;
  end process;

  -- ---- the flash CPU's stand-in (docs/system.md 7.4.2, fw/flash/hw.h): the real channel (fcpu_chan: the registers,
  -- the page buffer, BUSY, "loader requested" cleared by its read), its flash CPU side driven by the process below
  u_chan : entity work.fcpu_chan
    port map (clk => clk, rst => rst_cfg, mc_a => fc_chan_a, mc_wr => fc_chan_wr, mc_rd => fc_chan_rd,
              mc_wdata => fc_wdata, mc_rdata => fc_chan_rdata, f_req => f_req, f_we => f_we, f_be => "1111",
              f_a => f_a, f_wdata => f_wd, f_wait => f_wait, f_rdata => f_rd, failure => open);

  fcs : process
    type char_file is file of character;
    type bmem_t is array (natural range <>) of integer range -2 to 255;
    variable mr : bmem_t(0 to 8191);
    variable ep : bmem_t(0 to 65535);
    variable pa : bmem_t(0 to PCM_LEN - 1);
    variable pb : bmem_t(0 to PCM_LEN - 1);
    variable o : line;
    variable nw, nc : natural := 0;
    procedure load(f : string; m : out bmem_t) is
      file fh : char_file;
      variable st : file_open_status;
      variable c : character;
      variable n : natural := 0;
    begin
      for i in m'range loop m(i) := 0; end loop;
      file_open(st, fh, f, read_mode);
      -- a named image that cannot be opened ends the run: with an empty image the boot still reaches "done" and
      -- every read-back agrees (zeros against zeros), so the cases would pass on nothing
      assert st = open_ok or f'length = 0 report "tb_stage1: cannot open the image " & f severity failure;
      if st /= open_ok then return; end if;
      while not endfile(fh) and n <= m'high loop read(fh, c); m(n) := character'pos(c); n := n + 1; end loop;
      file_close(fh);
    end procedure;
    variable stg : bmem_t(0 to 1024 * 256 - 1);          -- the staging area (STAGE_WR / STAGE_RD)
    procedure clk1 is begin wait until rising_edge(clk); end procedure;
    function b8(v : integer) return std_logic_vector is begin return std_logic_vector(to_unsigned(v, 8)); end function;
    -- the channel's flash CPU side (fcpu_chan's offsets from FFFF F800H): a word written, a word read
    procedure fw(off : natural; d : std_logic_vector(31 downto 0)) is
    begin
      f_a <= to_unsigned(off / 4, 9); f_wd <= d; f_we <= '1'; f_req <= '1';
      loop clk1; exit when f_wait = '0'; end loop;
      f_req <= '0'; f_we <= '0';
    end procedure;
    procedure fr(off : natural; d : out std_logic_vector(31 downto 0)) is
    begin
      f_a <= to_unsigned(off / 4, 9); clk1; d := f_rd;
    end procedure;
    procedure fw8(off, v : natural) is begin fw(off, x"000000" & b8(v)); end procedure;
    -- a command taken from the channel: STAGE_WR / STAGE_RD p carried out on the staging area, LOADER (20H) refused
    -- (01, as fw/flash in boot mode), any other code unknown (05); RESULT, STATUS (loaded, error), DONE
    procedure serve is
      variable w : std_logic_vector(31 downto 0);
      variable c, p, res : natural;
    begin
      fr(16#44#, w);
      if w(7) = '0' then return; end if;
      fr(16#40#, w); c := to_integer(unsigned(w(7 downto 0)));
      fr(16#4C#, w); p := to_integer(unsigned(w(15 downto 0)));
      res := 0;
      if c = 1 or c = 2 then
        if p >= 1024 then
          res := 2;
        elsif c = 1 then
          for k in 0 to 63 loop
            fr(16#700# + 4 * k, w);
            for l in 0 to 3 loop stg(256 * p + 4 * k + l) := to_integer(unsigned(w(8 * l + 7 downto 8 * l))); end loop;
          end loop;
        else
          for k in 0 to 63 loop
            fw(16#700# + 4 * k, b8(stg(256 * p + 4 * k + 3)) & b8(stg(256 * p + 4 * k + 2)) &
                                b8(stg(256 * p + 4 * k + 1)) & b8(stg(256 * p + 4 * k)));
          end loop;
        end if;
      elsif c = 16#20# then
        res := 1;
      else
        res := 5;
      end if;
      fw8(16#48#, res);
      if res = 0 then fw8(16#44#, 1); else fw8(16#44#, 16#41#); end if;
      fw8(16#58#, 1);
      n_cmds <= n_cmds + 1;
    end procedure;
    -- PROGRESS p held 6 ms, then LCD line 2 as "LP t pp hh..."
    procedure prog(p : natural) is
    begin
      fw8(16#54#, p);
      if PHOLD = 0 then clk1; return; end if;
      wait for PHOLD * 1 us;
      write(o, "LP " & tus(now) & " " & hx(b8(p)) & " ");
      for i in 0 to 39 loop write(o, hx(ddram(64 + i))); end loop;
      writeline(output, o); flush(output);
      clk1;
    end procedure;
    -- the HyperRAM: two-word writes of the bytes m(lo .. lo + n - 1) at byte address ba (even word), all enables
    procedure hw(m : bmem_t; lo, n, ba : natural) is
    begin
      for k in 0 to n / 4 - 1 loop
        fc_nv_addr <= to_unsigned(ba / 2 + 2 * k, 22); fc_nv_we <= '1'; fc_nv_n2 <= '1'; fc_nv_be <= "1111";
        fc_nv_wdata <= b8(m(lo + 4 * k + 3)) & b8(m(lo + 4 * k + 2)) & b8(m(lo + 4 * k + 1)) & b8(m(lo + 4 * k));
        fc_nv_req <= '1'; clk1; fc_nv_req <= '0';
        while fc_nv_ack /= '1' loop clk1; end loop;
      end loop;
      fc_nv_we <= '0'; fc_nv_n2 <= '0';
    end procedure;
    -- read back by single reads, count the wrong bytes
    procedure hr(m : bmem_t; lo, n, ba : natural) is
    begin
      for k in 0 to n / 2 - 1 loop
        fc_nv_addr <= to_unsigned(ba / 2 + k, 22); fc_nv_we <= '0'; fc_nv_n2 <= '0';
        fc_nv_req <= '1'; clk1; fc_nv_req <= '0';
        while fc_nv_valid /= '1' loop clk1; end loop;
        if to_integer(unsigned(fc_nv_rdata(7 downto 0))) /= m(lo + 2 * k) then nw := nw + 1; end if;
        if to_integer(unsigned(fc_nv_rdata(15 downto 8))) /= m(lo + 2 * k + 1) then nw := nw + 1; end if;
        nc := nc + 2;
      end loop;
    end procedure;
    -- the mask ROM's second port: one write per H (the next waits for the H that commits it)
    procedure mw(a : natural; d : natural) is
    begin
      fc_mrom_wa <= to_unsigned(a, 13); fc_mrom_wd <= b8(d); fc_mrom_we <= '1'; clk1; fc_mrom_we <= '0';
      loop clk1; exit when fc_mrom_h = '1'; end loop;
    end procedure;
    procedure one_boot is
    begin
      fw8(16#44#, 0); fw8(16#48#, 0); fw8(16#54#, 1);
      if fc_hr_ready /= '1' then wait until fc_hr_ready = '1'; end if;
      clk1;
      b_first_t <= now;
      if SBLOAD then
        fw8(16#54#, 16#10#);
        for i in 0 to 8191 loop mw(i, mr(i)); end loop;
        prog(16#10#);
        for i in 16#2000# to 16#FFFF# loop
          fc_ep_a <= to_unsigned(i, 16); fc_ep_d <= b8(ep(i)); fc_ep_we <= '1'; clk1;
        end loop;
        fc_ep_we <= '0';
        hw(ep, 0, 16#2000#, 16#110000#);
        prog(16#11#);
        hw(pa, 0, PCM_LEN, 16#040000#);
        if PCMBF'length > 0 then hw(pb, 0, PCM_LEN, 16#080000#); end if;
        prog(16#12#);
        -- the read-back through the same ports
        for i in 0 to 4095 loop                          -- the mask ROM: the word at an H without a write
          fc_mrom_ra <= to_unsigned(2 * i, 13);
          loop clk1; exit when fc_mrom_h = '1'; end loop;
          clk1;
          if to_integer(unsigned(fc_mrom_rq(7 downto 0))) /= mr(2 * i) then nw := nw + 1; end if;
          if to_integer(unsigned(fc_mrom_rq(15 downto 8))) /= mr(2 * i + 1) then nw := nw + 1; end if;
          nc := nc + 2;
        end loop;
        for i in 16#2000# to 16#FFFF# loop
          fc_ep_a <= to_unsigned(i, 16); clk1; clk1;
          if to_integer(unsigned(fc_ep_q)) /= ep(i) then nw := nw + 1; end if;
          nc := nc + 1;
        end loop;
        hr(ep, 0, 16#2000#, 16#110000#);
        hr(pa, 0, PCM_LEN, 16#040000#);
        if PCMBF'length > 0 then hr(pb, 0, PCM_LEN, 16#080000#); end if;
        b_wrong <= nw; b_checked_n <= nc; b_checked <= true;
      end if;
      prog(16#45#);                                    -- a card record, then a record written (the texts' numbers)
      prog(16#46#);                                    -- the next card record: only the two digits are sent
      prog(16#83#);
      prog(16#3B#);                                    -- the slots' repair: more than two slots, 20H +
      prog(16#3A#);                                    -- ceil(left / 3): the template once, then its digits; one or
      prog(16#21#);                                    -- two: 14H "working"; 20H, 3CH: not sent, the format's text
      prog(16#14#);
      prog(16#20#);
      prog(16#3C#);
      prog(16#FF#);
      fw8(16#48#, RESULT);
      fw8(16#44#, 1 + STX);                            -- loaded
    end procedure;
  begin
    for i in stg'range loop stg(i) := 255; end loop;
    load(MROMF, mr); load(EPROMF, ep); load(PCMAF, pa);
    if PCMBF'length > 0 then load(PCMBF, pb); end if;
    if rst_cfg /= '0' then wait until rst_cfg = '0'; end if;
    if SB = 0 then wait; end if;
    one_boot;
    loop                                               -- the commands (the loader's)
      serve;
      exit when SB = 2 and b_dones >= 1;
    end loop;
    wait for 2 ms;
    fc_reboot <= '1'; clk1; fc_reboot <= '0';
    nw := 0; nc := 0;
    one_boot;
    loop
      serve;
    end loop;
  end process;

  -- ---- INT2 ------------------------------------------------------------------------------------------------------------
  process (dbg.int2_n) begin if falling_edge(dbg.int2_n) then int2_falls <= int2_falls + 1; end if; end process;
  process (dbg.p2_2) begin if falling_edge(dbg.p2_2) then p22_falls <= p22_falls + 1; end if; end process;
  process (dbg2(0)) begin if falling_edge(dbg2(0)) then int0_falls <= int0_falls + 1; end if; end process;
  process (dbg2(1)) begin if falling_edge(dbg2(1)) then p21_falls <= p21_falls + 1; end if; end process;

  -- ---- the LCD: the HD44780U's write timing and its DDRAM ------------------------------------------------------------
  lcd : process
    variable t_rs, t_d, t_rise, t_fall, t_lastw, t_need : time := 0 ns;
    variable rs_v : std_logic;
    variable d_v : std_logic_vector(7 downto 0);
    variable ac : natural := 0;
    variable cg : boolean := false;
    variable first : boolean := true;
    variable dd : dd_t := (others => x"20");
  begin
    wait on lcd_e, lcd_rs, lcd_d;
    if lcd_rs'event then
      t_rs := now;
      if lcd_e = '1' or (not first and now - t_fall < 20 ns) then l_hold <= l_hold + 1; end if;     -- tAH
    end if;
    if lcd_d'event then
      t_d := now;
      if lcd_e = '1' and not lcd_e'event then l_tdsw <= l_tdsw + 1; end if;          -- data changed with E high
      if not first and now - t_fall < 10 ns then l_hold <= l_hold + 1; end if;                    -- tH
    end if;
    if rising_edge(lcd_e) then
      if now - t_rs < 60 ns then l_tas <= l_tas + 1; end if;
      if not first and now - t_rise < 1000 ns then l_cyc <= l_cyc + 1; end if;
      t_rise := now;
    elsif falling_edge(lcd_e) then
      if now - t_rise < 450 ns then l_pweh <= l_pweh + 1; end if;
      if now - t_rise < l_minw then l_minw <= now - t_rise; end if;
      if now - t_d < 195 ns then l_tdsw <= l_tdsw + 1; end if;
      if not first and now - t_lastw < t_need then l_exec <= l_exec + 1; end if;
      if first then l_first <= now; first := false; end if;
      t_fall := now; t_lastw := now; t_need := 53 us;
      rs_v := lcd_rs; d_v := lcd_d;
      l_bytes <= l_bytes + 1;
      if rs_v = '0' then
        if d_v(7) = '1' then
          ac := to_integer(unsigned(d_v(6 downto 0))); cg := false;
        elsif d_v(6) = '1' then
          cg := true;
        elsif d_v = x"01" then
          dd := (others => x"20"); ac := 0; cg := false; t_need := 2160 us;
        elsif d_v(7 downto 1) = "0000001" then
          ac := 0; cg := false; t_need := 2160 us;
        end if;
      elsif not cg then
        dd(ac) := d_v;
        if ac = 16#27# then ac := 16#40#; elsif ac = 16#67# then ac := 0; else ac := (ac + 1) mod 128; end if;
      end if;
      ddram <= dd;
    end if;
  end process;
end architecture;
