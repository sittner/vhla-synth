-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vhla_synth_core: the middle of the full design's top level (docs/system.md 7.2's d550_core as far as the full design goes; no vendor
-- primitive; hdl/vhla_synth/README.md 2), with the D-550's own firmware as the program (the flash CPU loads the
-- EPROM image from the flash: nothing in the design names the program):
--   u_cpu, u_d550, u_snd (vhla_synth_snd), u_rom, u_ram, u_boot, u_hr
--           the chain runs free (snd_ce = step_ce, the LA32's ce = 1, no test resets, no memory clear); d550_bus decodes
--           nothing at FD00-FD7F (xt_sel = 0: reads FFH like every unused address, docs/system.md 7.6); the card register
--           the flash CPU's only
--   u_fcpu  flash_cpu (hdl/flash_cpu; docs/system.md 7.2, 7.4.2): the flash CPU on
--           the signals fc_* (the mask ROM's second port with its H, mem_eprom's port B, the HyperRAM's third port, the
--           command channel's strobes, the card base and register, the settings, the reboot pulse, the hold, the store
--           strobes), reset by rst_cfg only (done does not reset it), boot from the boot block, the flash's pins spi_*
--           (SCK through STARTUPE2 in the top), the power-fail input pfail_n (J2-18; the block synchronises and filters
--           it). FCPU = false leaves it out (its outputs at their idle values: the firmware bench tb_s5fw, which has no
--           flash and loads the memories at time 0)
--   u_au    vhla_synth_audio on clk itself (the instrument's form: no BUFGCE), its reset rst or
--           boot (docs/system.md 7.1 step 2), its mode from FC09 (bits 0 / 1: 7.5), its volume from u_vol
--   u_vol   vol_pot (hdl/vol_pot): the carrier's volume pot on J2-9, a duty cycle, to audio_out's gain (row 16 of
--           docs/system.md 9.3); the pin's pull-up gives full volume with no carrier, the output words then unchanged
--   keys    d550_ga's key port (d550_keys: the 74HC165 on the carrier, docs/system.md 7.4.3) to pins: S0-S4, SH/LD, CLK,
--           QH (the top level pulls QH up: an absent carrier reads FFH, no key)
--   LEDs    CHASE, MONO, MIDI = P0.0, P0.1, P0.2: the port latch where the bit is an output, else off (a port pin in
--           input mode floats on the original and the transistor's base resistor holds the LED off: 3.2); MIDI XOR a
--           5.9 Hz blink (bit BLINK_LOG2 - 1 of a free-running counter: 98.304 MHz / 2^24) while the flash CPU's failure
--           state is set (docs/system.md 7.4.2 "Tries": the gate at the pin, behind the port latch)
--   g_dbg.u_dbg  vhla_synth_dbg: TEST ONLY (generic DBG_PORT), the debug port (its records on dbg_tx: hdl/vhla_synth/README.md 6); it reads signals the
--           blocks have anyway and drives nothing but its pin and the ovf flag (LED C14)
-- What has no block yet: the CPU's PWM unit and macro service (the A/D converter's inputs are constants below).
-- FAULT (README 7.3): 0 the design; the flash CPU's join (the joined bench's plants, tools/s5join.py):
-- 10 fc_hold not wired (the main CPU never held), 11 the
-- channel's read data not wired (FFH), 12 the mask ROM's H not wired to the flash CPU, 13 the EPROM's port B write
-- not wired, 14 the flash CPU reset by rst (every done restarts it), 15 the MIDI LED's gate OR instead of XOR.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.vhla_synth_pkg.all;
use work.la32_pkg.all;

entity vhla_synth_core is
  generic (
    FAULT     : natural  := 0;
    T_VCS     : positive := 15000;
    RX_DLY    : positive := 3;
    MROM_INIT : boolean  := false;                     -- the internal ROM at configuration: off (the boot loads it),
    MROM_IMG  : std_logic_vector(0 to 65535) := (others => '0');   -- or this image (a bench's: upd78312_core)
    EP_INIT   : boolean  := false;
    N_RST     : positive := 16;
    BUILD_ID  : std_logic_vector(31 downto 0) := x"00000000";
    DBG_PORT  : boolean  := true;                      -- the debug port (false: left out, the release's bitstream)
    FCPU      : boolean  := true;                      -- the flash CPU (false: left out, the firmware bench)
    PF_FILT   : positive := 98304;                     -- its power-fail filter: 1 ms
    BLINK_LOG2 : positive := 24                        -- the failure blink: clk / 2^BLINK_LOG2 (5.9 Hz)
  );
  port (
    clk, rst, rst_snd, rst_cfg, xtal_ce, step_ce : in std_logic;
    i2s_bck, i2s_lrck, i2s_dout, dac_xsmt : out std_logic;   -- the pins (the pad registers)
    done       : out std_logic;
    boot       : out std_logic;
    boot_leds  : out std_logic_vector(1 downto 0);
    spi_sck, spi_cs_n, spi_mosi : out std_logic;
    spi_miso   : in  std_logic;
    pfail_n    : in  std_logic := '1';                 -- J2-18 (1 = supply good; the pin's pull-up: open = good)
    vol_pot    : in  std_logic := '1';                 -- J2-9: the volume pot's duty cycle (pulled up: open = full)
    rxd        : in  std_logic;
    txd        : out std_logic;
    lcd_d      : out std_logic_vector(7 downto 0);
    lcd_rs     : out std_logic;
    lcd_e      : out std_logic;
    hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : out std_logic;
    hr_dq_a, hr_dq_b : out std_logic_vector(7 downto 0);
    s_rwds     : in  std_logic_vector(5 downto 0);
    s_dq       : in  std_logic_vector(47 downto 0);
    key_scan   : out std_logic_vector(4 downto 0);    -- S0-S4 (d550_ga's scan latch bits 0-4)
    key_ld_n   : out std_logic;                        -- the 74HC165's SH/LD
    key_clk    : out std_logic;                        -- its CLK
    key_q      : in  std_logic;                        -- its QH (behind the pad's synchroniser)
    led_chase, led_mono, led_midi : out std_logic;     -- P0.0, P0.1, P0.2 (high = on)
    dbg_tx     : out std_logic;                        -- the debug port (test only; without it the idle level 1)
    ok         : out std_logic;
    dbg        : out core_dbg_t;
    fcmon      : out vhla_synth_fcmon_t                  -- the flash CPU's side for the joined bench (open in the top)
  );
end entity;

architecture rtl of vhla_synth_core is

  signal reset_n : std_logic := '0';
  signal bus_a   : unsigned(15 downto 0);
  signal bus_as, bus_we, bus_rd, bus_wr, wait_cpu : std_logic;
  signal bus_dout, bus_din : unsigned(7 downto 0);
  signal rcnt : unsigned(7 downto 0) := (others => '0');
  type v8 is array (0 to 3) of std_logic_vector(7 downto 0);
  signal pin, pout, poe : v8;
  signal state_ce, h_ce, lg_ale, ea_cpu, p21 : std_logic;
  signal lg_a, x_a : unsigned(7 downto 0);
  signal dbg_pc, x_wd : unsigned(15 downto 0);
  signal x_we, x_wide, x_re, x_rst, x_e3, x_e6 : std_logic;
  signal x_tbc : unsigned(19 downto 0);
  signal din_d550, eprom_q, work_q, wdata, boot_q, bdev_q, la32_q, cho_q : std_logic_vector(7 downto 0);
  signal eprom_a, addr : unsigned(15 downto 0);
  signal la32_a : unsigned(8 downto 0);
  signal cho_a : unsigned(2 downto 0);
  signal work_we, bus_wait, ea_n, int2_n, frame_sync, la32_we : std_logic;
  signal cho_cs, cho_wr, cho_rd, rv_wr : std_logic;
  signal rv_step : unsigned(6 downto 0);
  signal rv_word1, rv_word2 : std_logic_vector(13 downto 0);
  signal c_req, c_we, hy_valid : std_logic;
  signal c_addr : unsigned(22 downto 0);
  signal c_wdata, hy_rdata : std_logic_vector(7 downto 0);
  signal dirty_tone, dirty_card, kq, dbg_ovf : std_logic;
  signal boot_i, done_i, bdev_wr : std_logic;
  signal boot_a : unsigned(12 downto 0);
  signal bdev_a : unsigned(3 downto 0);
  signal mrom_rq : unsigned(15 downto 0);
  signal b_status : std_logic_vector(3 downto 0);
  signal b_settings : std_logic_vector(7 downto 0);
  -- the chain, HyperRAM and the test block
  signal pcm_req, pcm_valid, ready, err, ok_i, la_int_n, la_fs : std_logic;
  signal rst_s, rst_la, rst_fx : std_logic;
  signal lcd_d_i : std_logic_vector(7 downto 0);
  signal lcd_rs_i, lcd_e_i, p22, txd_i : std_logic;
  signal pcm_addr : unsigned(18 downto 0);
  signal pcm_data, id0, cr0rb : std_logic_vector(15 downto 0);
  signal la_word : la32_words_t;
  signal dcbus, ch_l, ch_r : signed(15 downto 0);
  signal y3a, y3b : std_logic;
  signal dac_l, dac_u : signed(19 downto 0);
  -- the flash CPU's side (docs/system.md 7.4.2; fw/flash/hw.h; hdl/flash_cpu/README.md 6.1)
  signal fc_mrom_we, fc_mrom_h, fc_ep_we, fc_nv_req, fc_nv_we, fc_nv_n2, fc_nv_ack, fc_nv_valid, fc_hr_ready : std_logic;
  signal fc_mrom_wa, fc_mrom_ra : unsigned(12 downto 0);
  signal fc_mrom_wd, fc_ep_d, fc_ep_q, fc_wdata, fc_chan_rdata, fc_chan_rq, fc_settings : std_logic_vector(7 downto 0);
  signal fc_mrom_rq, fc_nv_rdata : std_logic_vector(15 downto 0);
  signal fc_ep_a : unsigned(15 downto 0);
  signal fc_nv_addr : unsigned(21 downto 0);
  signal fc_nv_wdata : std_logic_vector(31 downto 0);
  signal fc_nv_be : std_logic_vector(3 downto 0);
  signal fc_chan_a : unsigned(3 downto 0);
  signal fc_chan_wr, fc_chan_rd, fc_card_mnt, fc_card_wrt, fc_reboot, fc_hold, fc_hold_q, fc_cnt_tone, fc_cnt_card : std_logic;
  signal fc_failure, fc_rst, fc_h, fc_ep_wq : std_logic;
  signal fc_card_base : unsigned(5 downto 0);
  signal blink : unsigned(BLINK_LOG2 - 1 downto 0) := (others => '0');
  signal led_midi_p0, led_midi_bl : std_logic;
  signal dac_ls, dac_us, rst_ao, a_raw, a_noof, a_bck, a_lrck, a_dout, a_xsmt, a_err, boot_done : std_logic;
  -- the A/D converter's inputs (docs/system.md 3.4, 9.1): the D-550 has no real converter;
  -- AN1 = BATT and AN2 = CRBT read 99H (3.0 V against AVREF = 5 V; the firmware's threshold is 84H) with any card and
  -- with none, AN0 and AN3 are grounded; no channel is ever busy (busy '0' = the chip's timing)
  constant D550_AN0  : unsigned(7 downto 0) := x"00";
  constant D550_AN1  : unsigned(7 downto 0) := x"99";
  constant D550_AN2  : unsigned(7 downto 0) := x"99";
  constant D550_AN3  : unsigned(7 downto 0) := x"00";
  constant D550_BUSY : std_logic_vector(3 downto 0) := "0000";
  signal a_gain : unsigned(16 downto 0);
begin
  -- ---- the CPU's /RESET ---------------------------------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' or fc_hold_q = '1' then
        rcnt <= (others => '0'); reset_n <= '0';
      elsif rcnt /= N_RST then
        if xtal_ce = '1' then rcnt <= rcnt + 1; end if;
      else
        reset_n <= '1';
      end if;
    end if;
  end process;

  u_cpu : entity work.upd78312_chip
    generic map (MROM_INIT => MROM_INIT, MROM_IMG => MROM_IMG)
    port map (clk => clk, reset_n => reset_n, xtal_ce => xtal_ce, ea_n => ea_cpu, bus_a => bus_a, bus_as => bus_as,
              bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din,
              bus_wait => wait_cpu, p0_in => pin(0), p1_in => pin(1), p2_in => pin(2), p3_in => pin(3),
              p0_out => pout(0), p1_out => pout(1), p2_out => pout(2), p3_out => pout(3), p0_oe => poe(0),
              p1_oe => poe(1), p2_oe => poe(2), p3_oe => poe(3), an0 => D550_AN0, an1 => D550_AN1,
              an2 => D550_AN2, an3 => D550_AN3, ad_start => open, ad_busy => D550_BUSY, x_a => x_a, x_wd => x_wd,
              x_we => x_we, x_wide => x_wide, x_re => x_re, x_rd => x"FFFF", x_flag => (others => '0'), x_pwm => "00",
              x_frcc => open, x_rst => x_rst, x_tbc => x_tbc, x_e3 => x_e3, x_e6 => x_e6,
              state_ce => state_ce, h_ce => h_ce, lg_ale => lg_ale, lg_a => lg_a, dbg_pc => dbg_pc,
              mrom_we => fc_mrom_we, mrom_wa => fc_mrom_wa, mrom_wd => unsigned(fc_mrom_wd), mrom_ra => fc_mrom_ra,
              mrom_rq => mrom_rq);
  fc_mrom_rq <= std_logic_vector(mrom_rq);
  fc_mrom_h  <= h_ce;
  wait_cpu <= bus_wait;
  ea_cpu   <= ea_n;
  p21      <= la_int_n;
  g_pin : for j in 0 to 7 generate
    pin(0)(j) <= ea_n when j = 4 else pout(0)(j) when poe(0)(j) = '1' else '1';
    pin(1)(j) <= pout(1)(j) when poe(1)(j) = '1' else '1';
    pin(3)(j) <= '0' when j < 4 else pout(3)(j) when poe(3)(j) = '1' else '1';
  end generate;
  p22    <= int2_n;
  pin(2) <= '0' & (pout(2)(6) or not poe(2)(6)) & rxd & (pout(2)(4) or not poe(2)(4)) & '1' & p22 & p21 & '1';
  txd_i  <= pout(2)(4) or not poe(2)(4);
  txd    <= txd_i;

  u_d550 : entity work.d550_wrap
    port map (clk => clk, rst => rst, boot => boot_i, xtal_ce => xtal_ce, step_ce => step_ce, frame_sync => frame_sync,
              state_ce => state_ce, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we, bus_rd => bus_rd,
              bus_wr => bus_wr, bus_dout => std_logic_vector(bus_dout), bus_din => din_d550, bus_wait => bus_wait,
              p0 => pout(0), pm0_4 => not poe(0)(4), ea_n => ea_n, addr => addr, wdata => wdata, eprom_a => eprom_a,
              boot_a => boot_a, bdev_a => bdev_a, eprom_rdata => eprom_q, boot_rdata => boot_q,
              work_rdata => work_q, la32_rdata => la32_q, cho_rdata => cho_q, bdev_rdata => bdev_q,
              work_we => work_we, la32_we => la32_we, la32_re => open,
              la32_a => la32_a, cho_a => cho_a, cho_cs => cho_cs, cho_wr => cho_wr,
              cho_rd => cho_rd, bdev_wr => bdev_wr, bdev_rd => open, chan_a => fc_chan_a, chan_wr => fc_chan_wr,
              chan_rd => fc_chan_rd, chan_rdata => fc_chan_rq, xt_sel => '0', xt_rdata => x"FF",
              card_mounted => fc_card_mnt, card_writable => fc_card_wrt, card_base => fc_card_base,
              hy_req => c_req, hy_we => c_we, hy_addr => c_addr, hy_wdata => c_wdata, hy_valid => hy_valid,
              hy_rdata => hy_rdata, dirty_tone => dirty_tone, dirty_card => dirty_card, cnt_tone => fc_cnt_tone,
              cnt_card => fc_cnt_card, int2_n => int2_n, rv_wr => rv_wr,
              rv_step => rv_step, rv_word1 => rv_word1, rv_word2 => rv_word2, lcd_d => lcd_d_i, lcd_rs => lcd_rs_i,
              lcd_e => lcd_e_i, key_scan => key_scan, key_ld_n => key_ld_n, key_clk => key_clk, key_q => kq);
  kq <= key_q;
  lcd_d <= lcd_d_i; lcd_rs <= lcd_rs_i; lcd_e <= lcd_e_i;
  led_chase <= pout(0)(0) and poe(0)(0);
  led_mono  <= pout(0)(1) and poe(0)(1);
  -- the MIDI LED: P0.2 XOR the blink while the flash CPU's failure state is set (7.4.2 "Tries"); nothing else drives it
  process (clk)
  begin
    if rising_edge(clk) then blink <= blink + 1; end if;
  end process;
  led_midi_p0 <= pout(0)(2) and poe(0)(2);
  led_midi_bl <= fc_failure and blink(BLINK_LOG2 - 1);
  led_midi  <= (led_midi_p0 or led_midi_bl) when FAULT = 15 else (led_midi_p0 xor led_midi_bl);
  bus_din <= unsigned(din_d550);

  -- ---- the chain -----------------------------------------------------------------------------------------------------
  rst_s  <= rst_snd;
  rst_la <= rst_s or boot_i;
  rst_fx <= rst_s or boot_i;
  la_fs  <= frame_sync and step_ce;                    -- the LA32's frame_start: its slot 31 clock 95
  u_snd : entity work.vhla_synth_snd
    port map (clk => clk, rst_la => rst_la, rst_fx => rst_fx, snd_ce => step_ce, la_ce => '1', la_fs => la_fs,
              frame_sync => frame_sync, clr_en => '0', clr_a => (others => '0'),
              la_cs => la32_we, la_wr => la32_we, la_addr => la32_a, la_din => wdata,
              la_dout => la32_q, la_int_n => la_int_n, pcm_req => pcm_req, pcm_addr => pcm_addr,
              pcm_valid => pcm_valid, pcm_data => pcm_data, la_word => la_word,
              rv_wr => rv_wr, rv_step => rv_step, rv_word1 => rv_word1, rv_word2 => rv_word2,
              ch_cs => cho_cs, ch_wr => cho_wr, ch_rd => cho_rd, ch_addr => cho_a, ch_din => wdata,
              ch_dout => cho_q, dcbus => dcbus, y3a_stb => y3a, y3b_stb => y3b, ch_out_l => ch_l, ch_out_r => ch_r,
              dac_lower => dac_l, dac_upper => dac_u, dac_lower_stb => dac_ls, dac_upper_stb => dac_us);

  -- ---- the audio output ----------------------------------------------------------------------------------------------
  rst_ao    <= rst or boot_i;
  a_raw     <= b_settings(0);
  a_noof    <= b_settings(1);
  boot_done <= not boot_i;
  -- the volume pot (hdl/vol_pot): no reset, measures from configuration on; full volume until its first reading
  u_vol : entity work.vol_pot port map (clk => clk, pot => vol_pot, gain => a_gain, pos => open, held => open, idx => open);
  u_au : entity work.vhla_synth_audio
    generic map (FAULT => 0)
    port map (clk => clk, clk_ao => clk, rst_ao => rst_ao, rst_sys => rst, dac_lower => dac_l, dac_lower_stb => dac_ls,
              dac_upper => dac_u, dac_upper_stb => dac_us, mode_raw => a_raw, mode_nooffs => a_noof,
              boot_done => boot_done, gain => a_gain, bck_q => a_bck, lrck_q => a_lrck, dout_q => a_dout, xsmt_q => a_xsmt,
              sync_err => a_err);
  i2s_bck <= a_bck; i2s_lrck <= a_lrck; i2s_dout <= a_dout; dac_xsmt <= a_xsmt;

  fc_wdata <= wdata;
  u_rom : entity work.mem_eprom generic map (EP_INIT => EP_INIT)
    port map (clk => clk, a => eprom_a, q => eprom_q, b_a => fc_ep_a, b_we => fc_ep_wq, b_d => fc_ep_d,
              b_q => fc_ep_q);
  u_ram : entity work.mem_work port map (clk => clk, a => addr(12 downto 0), we => work_we, d => wdata, q => work_q);

  u_boot : entity work.boot
    port map (clk => clk, rst => rst_cfg, boot_a => boot_a, boot_rdata => boot_q, bdev_a => bdev_a,
              bdev_wr => bdev_wr, wdata => wdata, bdev_rdata => bdev_q, reboot => fc_reboot, settings => fc_settings,
              card_mnt => fc_card_mnt, card_wrt => fc_card_wrt, boot => boot_i, done => done_i, hy_ready => ready,
              leds => boot_leds, status => b_status);
  boot <= boot_i;
  done <= done_i or fc_reboot;                          -- the restart: done, or the flash CPU's reboot
  b_settings <= fc_settings;
  fc_hr_ready <= ready;

  -- ---- the flash CPU (docs/system.md 7.4.2) ------------------------------------------------------------------------
  fc_hold_q   <= '0' when FAULT = 10 else fc_hold;
  fc_rst      <= rst when FAULT = 14 else rst_cfg;     -- the configuration's reset only: done does not reset it
  fc_h        <= '0' when FAULT = 12 else fc_mrom_h;
  fc_ep_wq    <= '0' when FAULT = 13 else fc_ep_we;
  fc_chan_rq  <= x"FF" when FAULT = 11 else fc_chan_rdata;
  g_fcpu : if FCPU generate
    u_fcpu : entity work.flash_cpu
      generic map (FILT => PF_FILT)
      port map (clk => clk, rst => fc_rst, boot => boot_i, spi_sck => spi_sck, spi_cs_n => spi_cs_n,
                spi_mosi => spi_mosi, spi_miso => spi_miso, fc_nv_req => fc_nv_req, fc_nv_we => fc_nv_we,
                fc_nv_n2 => fc_nv_n2, fc_nv_addr => fc_nv_addr, fc_nv_wdata => fc_nv_wdata, fc_nv_be => fc_nv_be,
                fc_nv_ack => fc_nv_ack, fc_nv_valid => fc_nv_valid, fc_nv_rdata => fc_nv_rdata,
                fc_hr_ready => fc_hr_ready, fc_mrom_we => fc_mrom_we, fc_mrom_wa => fc_mrom_wa,
                fc_mrom_wd => fc_mrom_wd, fc_mrom_ra => fc_mrom_ra, fc_mrom_rq => fc_mrom_rq, fc_mrom_h => fc_h,
                fc_ep_a => fc_ep_a, fc_ep_we => fc_ep_we, fc_ep_d => fc_ep_d, fc_ep_q => fc_ep_q,
                fc_chan_a => fc_chan_a, fc_chan_wr => fc_chan_wr, fc_chan_rd => fc_chan_rd, fc_wdata => fc_wdata,
                fc_chan_rdata => fc_chan_rdata, fc_card_base => fc_card_base, fc_card_mnt => fc_card_mnt,
                fc_card_wrt => fc_card_wrt, fc_settings => fc_settings, fc_reboot => fc_reboot, fc_hold => fc_hold,
                fc_cnt_tone => fc_cnt_tone, fc_cnt_card => fc_cnt_card, pfail_n => pfail_n, failure => fc_failure,
                mark => open, mark_val => open, ram_we => open, ram_a => open);
  end generate;
  g_nofcpu : if not FCPU generate                     -- an idle flash CPU (what the top tied before the join)
    spi_sck <= '0'; spi_cs_n <= '1'; spi_mosi <= '1';
    fc_mrom_we <= '0'; fc_mrom_wa <= (others => '0'); fc_mrom_wd <= x"00"; fc_mrom_ra <= (others => '0');
    fc_ep_a <= (others => '0'); fc_ep_we <= '0'; fc_ep_d <= x"00";
    fc_nv_req <= '0'; fc_nv_we <= '0'; fc_nv_n2 <= '0'; fc_nv_addr <= (others => '0'); fc_nv_wdata <= (others => '0');
    fc_nv_be <= "0000"; fc_chan_rdata <= x"FF"; fc_card_base <= (others => '0'); fc_card_mnt <= '0';
    fc_card_wrt <= '0'; fc_settings <= x"00"; fc_reboot <= '0'; fc_hold <= '0'; fc_failure <= '0';
  end generate;

  u_hr : entity work.hyperram
    generic map (T_VCS => T_VCS, RX_DLY => RX_DLY)
    port map (clk => clk, rst => rst_cfg, pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid,
              pcm_data => pcm_data, hy_req => c_req, hy_we => c_we, hy_addr => c_addr, hy_wdata => c_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata, nv_req => fc_nv_req, nv_we => fc_nv_we,
              nv_n2 => fc_nv_n2, nv_addr => fc_nv_addr, nv_wdata => fc_nv_wdata, nv_be => fc_nv_be, nv_ack => fc_nv_ack,
              nv_valid => fc_nv_valid, nv_rdata => fc_nv_rdata, ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq);

  g_dbg : if DBG_PORT generate
  u_dbg : entity work.vhla_synth_dbg
    generic map (BUILD_ID => BUILD_ID)
    port map (clk => clk, rst => rst, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce,
              frame_sync => frame_sync, boot => boot_i, settings => b_settings, la_we => la32_we, addr => addr,
              la32_a => la32_a, cho_a => cho_a,
              wdata => wdata, cho_wr => cho_wr, nv_tone => dirty_tone, nv_card => dirty_card, p0 => pout(0),
              p0oe => poe(0), rv_wr => rv_wr, rv_step => rv_step, rv_word1 => rv_word1, rv_word2 => rv_word2,
              lcd_e => lcd_e_i, lcd_rs => lcd_rs_i, lcd_d => lcd_d_i, rxd => rxd, txd => txd_i,
              la_word => la_word, dcbus => dcbus, y3a_stb => y3a, y3b_stb => y3b, ch_out_l => ch_l,
              ch_out_r => ch_r, dac_lower => dac_l, dac_upper => dac_u, i2s_bck => a_bck, i2s_lrck => a_lrck,
              i2s_dout => a_dout, dbg_tx => dbg_tx, ovf => dbg_ovf);
  end generate;
  g_no_dbg : if not DBG_PORT generate
    dbg_tx <= '1';
    dbg_ovf <= '0';
  end generate;
  ok_i <= ready and not err and not boot_i and not dbg_ovf;
  ok <= ok_i;

  dbg <= (reset_n => reset_n, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr,
          bus_din => std_logic_vector(bus_din), bus_wait => wait_cpu, state_ce => state_ce, hy_req => c_req,
          hy_we => c_we, hy_valid => hy_valid, hy_addr => c_addr, hy_wdata => c_wdata, pcm_req => pcm_req,
          pcm_valid => pcm_valid, int2_n => int2_n, p2_2 => int2_n, ea_n => ea_cpu, ready => ready, boot => boot_i,
          ok => ok_i, pc => dbg_pc, b_status => b_status, b_settings => b_settings,
          b_card => fc_card_mnt & fc_card_wrt, mrom_we => fc_mrom_we, mrom_wa => fc_mrom_wa, eprom_we => fc_ep_wq,
          eprom_a => fc_ep_a, wdata => fc_ep_d);
  fcmon <= (hold => fc_hold, failure => fc_failure, led_p0 => led_midi_p0, mrom_we => fc_mrom_we, mrom_h => fc_h, mrom_wa => fc_mrom_wa, mrom_ra => fc_mrom_ra,
            mrom_wd => fc_mrom_wd, ep_we => fc_ep_wq, ep_a => fc_ep_a, ep_d => fc_ep_d, nv_req => fc_nv_req,
            nv_we => fc_nv_we, nv_ack => fc_nv_ack);
end architecture;
