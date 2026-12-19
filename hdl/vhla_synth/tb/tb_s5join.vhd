-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_s5join: the flash CPU joined into the full design (hdl/vhla_synth/README.md 7.6; driven and judged by
-- hdl/vhla_synth/tools/s5join.py). vhla_synth_clkgen + vhla_synth_pads + vhla_synth_core with the block flash_cpu in it (FCPU true,
-- its program the package the build script compiles in: fw/flash's gcc RV32IC build, or a test program), the real
-- boot ROM (fw/boot), the mask ROM and EPROM block RAMs empty (no MROM_INIT / EP_INIT: the flash CPU fills them), the
-- configuration flash (hdl/flash_cpu/tb/fcpu_flash, its image IMG) behind the STARTUPE2 stand-in on SCK
-- (hdl/boot/tb/startupe2_cclk), the HyperRAM I/O stand-in and device model (protocol checks armed). No MIDI, no key
-- (QH high), the power-fail input high (PFAIL_US > 0: low from that time on).
-- Report lines into OUTF (clocks counted from time 0 at 98.304 MHz):
--   "EV <clock> <name> <value>"   rst, rst_cfg, boot, the flash CPU's hold, the main CPU's /RESET, done, failure,
--                                 the MIDI LED (only its first 64 edges)
--   (into OUTF.lcd) "L2 <clock> <40 characters>"  the LCD's line 2 whenever its last place is written (the boot ROM's
--                                 progress text)
--   "SUM ..."                     the counts at the end (below); "STALL" / "BADL2" when the run ended so
-- and the dumps: DUMP_MROM (8 KiB: the mask ROM's port writes, FFH where none), DUMP_EP (64 KiB: mem_eprom's port B
-- writes, FFH where none), DUMP_HR (the HyperRAM model's 110000-111FFF then 040000-040FFF).
-- The run ends at LIMIT_US, or STOP_US after the first line 2 that begins with STOP_L2 or does not begin with OK_L2
-- (before the first done), or DONE_US after the first done (the boot block's end), or after STALL_US without activity, or at STOP_EPW EPROM writes.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.vhla_synth_pkg.all;
use work.hyperram_dev_mem.all;

entity tb_s5join is
  generic (
    IMG        : string  := "flash.bin";
    OUTF       : string  := "join.txt";
    DUMP_MROM  : string  := "mrom.bin";
    DUMP_EP    : string  := "ep.bin";
    DUMP_HR    : string  := "hr.bin";
    STOP_L2    : string  := "";
    STOP_US    : natural := 100;
    STOP_EPW   : natural := 0;                         -- > 0: the run ends at this many EPROM port B writes
    DONE_US    : natural := 0;                         -- 0: the done does not end the run
    LIMIT_US   : natural := 100000;
    PFAIL_US   : natural := 0;                         -- 0: the input stays high
    OK_L2      : string  := "flash CPU: ";             -- a line 2 not beginning so ends the run STOP_US later
    STALL_US   : natural := 3000;                      -- no flash read, mask ROM or EPROM port address change, port write,
                                                       -- HyperRAM transaction or LCD byte for this long ends the run
                                                       -- (0: never)
    BLINK_LOG2 : positive := 24;
    FAULT      : natural := 0
  );
end entity;

architecture sim of tb_s5join is
  constant TCLK : time := 10172527 fs;                 -- 98.304 MHz
  signal clk : std_logic := '0';
  signal fin : boolean := false;
  signal clocks : natural := 0;
  signal locked : std_logic := '0';
  signal rst, rst_snd, rst_cfg, done_p, boot, xtal_ce, step_ce, rxd, txd, ok, dbg_tx : std_logic;
  signal spi_sck, spi_cs_n, spi_mosi, spi_miso, cclk : std_logic;
  signal boot_leds : std_logic_vector(1 downto 0);
  signal lcd_d : std_logic_vector(7 downto 0);
  signal lcd_rs, lcd_e : std_logic;
  signal key_s : std_logic_vector(4 downto 0);
  signal key_ld_n, key_clk, l_ch, l_mo, l_mi, i_bck, i_lr, i_do, i_xs : std_logic;
  signal hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : std_logic;
  signal hr_dq_a, hr_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal pin_ck, pin_cs_n, pin_rst_n, pin_rwds : std_logic;
  signal pin_dq : std_logic_vector(7 downto 0);
  signal dbg : core_dbg_t;
  signal fcmon : vhla_synth_fcmon_t;
  signal pfail_n : std_logic := '1';
  signal pwr : std_logic := '0';
  signal viol, nread, nrd, steps, ndrop : natural;
  signal min_per : time;
  signal cut_hit : std_logic;
  signal stop_req, stop_txt, stop_dn, stop_st : boolean := false;
  signal l2_count : natural := 0;
begin
  clk <= not clk after TCLK / 2 when not fin;
  locked <= '1' after 200 ns;
  pwr <= '1' after 1 ns;
  process (clk) begin if rising_edge(clk) then clocks <= clocks + 1; end if; end process;
  pfail_n <= '0' after PFAIL_US * 1 us when PFAIL_US > 0 else '1';

  u_cg : entity work.vhla_synth_clkgen
    port map (clk => clk, locked => locked, restart => done_p, rst => rst, rst_snd => rst_snd, rst_cfg => rst_cfg,
              xtal_ce => xtal_ce, step_ce => step_ce);
  u_pads : entity work.vhla_synth_pads port map (clk => clk, rxd_pin => '1', rxd => rxd);
  u_core : entity work.vhla_synth_core
    generic map (BUILD_ID => x"4A4F494E", FCPU => true, BLINK_LOG2 => BLINK_LOG2, FAULT => FAULT)
    port map (clk => clk, rst => rst, rst_snd => rst_snd, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce,
              i2s_bck => i_bck, i2s_lrck => i_lr, i2s_dout => i_do, dac_xsmt => i_xs, done => done_p, boot => boot,
              boot_leds => boot_leds, spi_sck => spi_sck, spi_cs_n => spi_cs_n, spi_mosi => spi_mosi,
              spi_miso => spi_miso, pfail_n => pfail_n, rxd => rxd, txd => txd, lcd_d => lcd_d, lcd_rs => lcd_rs,
              lcd_e => lcd_e, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a, hr_rwds_b => hr_rwds_b, hr_dq_a => hr_dq_a,
              hr_dq_b => hr_dq_b, s_rwds => s_rwds, s_dq => s_dq, key_scan => key_s, key_ld_n => key_ld_n,
              key_clk => key_clk, key_q => '1', led_chase => l_ch, led_mono => l_mo, led_midi => l_mi,
              dbg_tx => dbg_tx, ok => ok, dbg => dbg, fcmon => fcmon);
  pins : entity work.hyperram_pins
    port map (clk => clk, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq, pin_ck => pin_ck, pin_cs_n => pin_cs_n,
              pin_rst_n => pin_rst_n, pin_dq => pin_dq, pin_rwds => pin_rwds);
  dev : entity work.hyperram_dev
    generic map (TCKD_MIN => 1000 ps, TCKD_MAX => 7000 ps, TX_PRE => 1.58 ns, ROW_STALL => 2, QUIET => FAULT /= 0)
    port map (cs_n => pin_cs_n, ck => pin_ck, reset_n => pin_rst_n, dq => pin_dq, rwds => pin_rwds);
  -- the flash: SCK through STARTUPE2 (the first three edges swallowed) to CCLK
  u_su : entity work.startupe2_cclk port map (usrcclko => spi_sck, cclk => cclk);
  u_flash : entity work.fcpu_flash
    generic map (IMG => IMG, TVTR => 10 us)
    port map (cs_n => spi_cs_n, sck => cclk, mosi => spi_mosi, miso => spi_miso, viol => viol, nread => nread,
              nrd => nrd, min_per => min_per, pwr => pwr, cut_hit => cut_hit, steps => steps, ndrop => ndrop);

  -- ---- the monitors (the core's flash CPU side on its port fcmon: ghdl-gcc 5.0.1 aborts on external names) --------------------------------------------------
  mon : block
  begin
    process (clk)
      file fo : text open write_mode is OUTF;
      variable l : line;
      type m8_t is array (natural range <>) of std_logic_vector(7 downto 0);
      variable mrom : m8_t(0 to 16#1FFF#) := (others => x"FF");
      variable ep : m8_t(0 to 16#FFFF#) := (others => x"FF");
      variable q_rst, q_cfg, q_boot, q_hold, q_resn, q_fail, q_led, q_lp : std_logic := 'U';
      variable n_led : natural := 0;
      variable mw_held, mw_run, ew, h_held, h_run, nv_rq, nv_wr, done_n : natural := 0;
      -- behind the first done: the flash CPU's mask ROM writes (a restart of it would write again), the CPU's
      -- HyperRAM reads (request to valid, clocks; the wait states: S with bus_wait high in one stretch), the PCM
      -- requests, the MIDI LED's edges and their spacing
      variable dn : boolean := false;
      variable mw_after, crd, lat, lat_max, wst, wst_max, pcm_n, led_after, t_led : natural := 0;
      variable sp_min : natural := natural'high;
      variable sp_max : natural := 0;
      variable in_rd : boolean := false;
      variable t_set : natural := 0;
      variable q_p0, q_fl : std_logic := '0';
      variable act, act_q, t_act, n_ra, n_ea, n_lcd : natural := 0;
      variable q_ra : unsigned(12 downto 0) := (others => '0');
      variable q_ea : unsigned(15 downto 0) := (others => '0');
      variable q_lcde : std_logic := '0';
      procedure ev(name : string; v : std_logic) is
      begin
        write(l, "EV " & integer'image(clocks) & " " & name & " " & std_logic'image(v)(2)); writeline(fo, l);
      end procedure;
      type cf_t is file of character;
      procedure dump(f : string; m : m8_t) is
        file fh : cf_t;
      begin
        file_open(fh, f, write_mode);
        for i in m'range loop write(fh, character'val(to_integer(unsigned(m(i))))); end loop;
        file_close(fh);
      end procedure;
      variable hr : m8_t(0 to 16#2FFF#);
    begin
      if rising_edge(clk) then
        if rst /= q_rst then ev("rst", rst); q_rst := rst; end if;
        if rst_cfg /= q_cfg then
          ev("rst_cfg", rst_cfg); q_cfg := rst_cfg;
        end if;
        if boot /= q_boot then ev("boot", boot); q_boot := boot; end if;
        if fcmon.hold /= q_hold then ev("hold", fcmon.hold); q_hold := fcmon.hold; end if;
        if dbg.reset_n /= q_resn then ev("reset_n", dbg.reset_n); q_resn := dbg.reset_n; end if;
        if fcmon.failure /= q_fail then ev("failure", fcmon.failure); q_fail := fcmon.failure; end if;
        if fcmon.led_p0 /= q_lp then ev("led_p0", fcmon.led_p0); q_lp := fcmon.led_p0; end if;
        if done_p = '1' then ev("done", '1'); done_n := done_n + 1; dn := true; end if;
        if dn and rst = '0' then
          if fcmon.mrom_we = '1' then mw_after := mw_after + 1; end if;
          if dbg.pcm_req = '1' then pcm_n := pcm_n + 1; end if;
          if dbg.hy_req = '1' and dbg.hy_we = '0' then in_rd := true; lat := 0; crd := crd + 1;   -- clocks: valid - req
          elsif in_rd then
            lat := lat + 1;
            if dbg.hy_valid = '1' then
              in_rd := false;
              if lat > lat_max then lat_max := lat; end if;
            end if;
          end if;
          if dbg.bus_wait = '1' then
            if dbg.state_ce = '1' then wst := wst + 1; end if;
          else
            if wst > wst_max then wst_max := wst; end if;
            wst := 0;
          end if;
          if l_mi /= q_led then
            if led_after > 0 and fcmon.led_p0 = '1' and fcmon.failure = '1' and clocks - t_set > 1 then
              if clocks - t_led < sp_min then sp_min := clocks - t_led; end if;
              if clocks - t_led > sp_max then sp_max := clocks - t_led; end if;
            end if;
            if fcmon.led_p0 = '1' and fcmon.failure = '1' then led_after := led_after + 1; end if;
            t_led := clocks;
          end if;
          -- the spacing counts only edges of the blink: P0.2 high and the failure set, both at least one edge ago
          if fcmon.led_p0 /= q_p0 or fcmon.failure /= q_fl then t_set := clocks; led_after := 0; end if;
          q_p0 := fcmon.led_p0; q_fl := fcmon.failure;
        end if;
        if l_mi /= q_led then
          if n_led < 64 then ev("led_midi", l_mi); end if;
          n_led := n_led + 1; q_led := l_mi;
        end if;
        if fcmon.mrom_we = '1' then
          mrom(to_integer(fcmon.mrom_wa)) := fcmon.mrom_wd;
          if dbg.reset_n = '0' then mw_held := mw_held + 1; else mw_run := mw_run + 1; end if;
        end if;
        if fcmon.mrom_h = '1' and rst = '0' then
          if dbg.reset_n = '0' then h_held := h_held + 1; else h_run := h_run + 1; end if;
        end if;
        if fcmon.ep_we = '1' then
          ep(to_integer(fcmon.ep_a)) := fcmon.ep_d; ew := ew + 1;
          if ew = STOP_EPW then stop_st <= true; end if;
        end if;
        if fcmon.nv_ack = '1' then
          nv_rq := nv_rq + 1;
          if fcmon.nv_we = '1' then nv_wr := nv_wr + 1; end if;
        end if;
        -- the stall watch: any of these moving is activity
        if fcmon.mrom_ra /= q_ra then n_ra := n_ra + 1; q_ra := fcmon.mrom_ra; end if;
        -- mem_eprom's port B address: the EPROM's read back (2000-FFFF, byte reads, about 30 ms) writes nothing
        -- (jfull's first run stalled there at 3 ms)
        if fcmon.ep_a /= q_ea then n_ea := n_ea + 1; q_ea := fcmon.ep_a; end if;
        if lcd_e = '0' and q_lcde = '1' then n_lcd := n_lcd + 1; end if;
        q_lcde := lcd_e;
        act := nread + mw_held + mw_run + ew + nv_rq + n_lcd + n_ra + n_ea + steps;
        if act /= act_q or STALL_US = 0 then act_q := act; t_act := clocks;
        elsif clocks - t_act > STALL_US * 98 and not stop_st then
          write(l, "STALL " & integer'image(clocks) & " since " & integer'image(t_act)); writeline(fo, l);
          stop_st <= true;
        end if;
        if stop_req or now >= LIMIT_US * 1 us then
          write(l, "SUM clocks " & integer'image(clocks) & " limit " & boolean'image(not stop_req) &
                   " mrom_writes_held " & integer'image(mw_held) & " mrom_writes_running " & integer'image(mw_run) &
                   " h_held " & integer'image(h_held) & " h_running " & integer'image(h_run) &
                   " ep_writes " & integer'image(ew) & " nv_transactions " & integer'image(nv_rq) &
                   " nv_writes " & integer'image(nv_wr) & " dones " & integer'image(done_n) &
                   " led_edges " & integer'image(n_led) & " l2 " & integer'image(l2_count) &
                   " hr_violations " & integer'image(dev_mem.violations) & " flash_violations " &
                   integer'image(viol) & " flash_reads " & integer'image(nrd) & " flash_steps " &
                   integer'image(steps) & " flash_ndrop " & integer'image(ndrop) & " ok " & std_logic'image(ok)(2) &
                   " after_done mrom_writes " & integer'image(mw_after) & " cpu_reads " & integer'image(crd) &
                   " cpu_latency_max " & integer'image(lat_max) & " cpu_waits_max " & integer'image(wst_max) &
                   " pcm_requests " & integer'image(pcm_n) & " led_edges " & integer'image(led_after) &
                   " led_spacing_min " & integer'image(sp_min) & " led_spacing_max " & integer'image(sp_max));
          writeline(fo, l);
          dump(DUMP_MROM, mrom);
          dump(DUMP_EP, ep);
          for i in 0 to 16#1FFF# loop hr(i) := dev_mem.read_ab((16#110000# + i) / 2, i mod 2); end loop;
          for i in 0 to 16#FFF# loop hr(16#2000# + i) := dev_mem.read_ab((16#040000# + i) / 2, i mod 2); end loop;
          dump(DUMP_HR, hr);
          fin <= true;
        end if;
      end if;
    end process;
  end block;

  stop_req <= stop_txt or stop_dn or stop_st;
  -- the end: STOP_US behind the first line 2 that begins with STOP_L2, DONE_US behind the first done
  process
  begin
    if DONE_US = 0 then wait; end if;
    wait until done_p = '1';
    wait for DONE_US * 1 us;
    stop_dn <= true;
    wait;
  end process;

  -- ---- the LCD's DDRAM (as tb_stage1's model, without the timing checks): line 2 when its last place is written ---
  lcd : process
    file fo2 : text open write_mode is OUTF & ".lcd";
    type dd_t is array (0 to 127) of std_logic_vector(7 downto 0);
    variable dd : dd_t := (others => x"20");
    variable ac : natural := 0;
    variable cg : boolean := false;
    variable l : line;
    variable s : string(1 to 40);
    variable seen : boolean := false;
  begin
    wait until falling_edge(lcd_e);
    if lcd_rs = '0' then
      if lcd_d(7) = '1' then ac := to_integer(unsigned(lcd_d(6 downto 0))); cg := false;
      elsif lcd_d(6) = '1' then cg := true;
      elsif lcd_d = x"01" then dd := (others => x"20"); ac := 0; cg := false;
      elsif lcd_d(7 downto 1) = "0000001" then ac := 0; cg := false;
      end if;
    elsif not cg then
      dd(ac) := lcd_d;
      if ac = 16#67# then
        for i in 0 to 39 loop s(i + 1) := character'val(to_integer(unsigned(dd(16#40# + i)))); end loop;
        write(l, "L2 " & integer'image(clocks) & " " & s); writeline(fo2, l);
        l2_count <= l2_count + 1;
        if STOP_L2 /= "" and not seen and s(1 to STOP_L2'length) = STOP_L2 then
          seen := true;
          stop_txt <= transport true after STOP_US * 1 us;
        end if;
        if not seen and done_p /= '1' and boot = '1' and s(1 to OK_L2'length) /= OK_L2 then
          seen := true;
          write(l, "BADL2 " & integer'image(clocks)); writeline(fo2, l);
          stop_txt <= transport true after STOP_US * 1 us;
        end if;
      end if;
      if ac = 16#27# then ac := 16#40#; elsif ac = 16#67# then ac := 0; else ac := (ac + 1) mod 128; end if;
    end if;
  end process;
end architecture;
