-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vhla_synth_top: the full design's top level on the TE0890 (hdl/vhla_synth/README.md 2, 3, 5): the clocking, the pins and
-- the vendor primitives (the MMCM cascade, hyperram_io as u_io, STARTUPE2 as u_su, the instance u_core: the names
-- board.xdc, base.xdc and the core's generated multicycle constraint use) around vhla_synth_core (the D-550's firmware
-- as the program, the debug port), with vhla_synth_clkgen; pins (README 5): the LCD (through the
-- carrier's 74HCT595: vhla_synth_lcd), the flash, MIDI, the audio, the key matrix (S0-S4, R0-R7), the LEDs CHASE,
-- MONO, MIDI (MIDI XOR the flash CPU's failure blink, made in the core), the debug port's dbg_tx (test only; idle without DEBUG_PORT), and
-- the flash CPU's power-fail input pfail_n. LED D14: the boot's (FC06 bit 0) in boot mode, then a heartbeat;
-- C14: the boot's (FC06 bit 1) in boot mode, then ok (the HyperRAM ready, no controller error, with the debug port no record lost).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
library unisim;
use unisim.vcomponents.all;
use work.vhla_synth_pkg.all;

entity vhla_synth_top is
  generic (
    MROM_INIT : boolean := false;                      -- the mask ROM, the EPROM in the bitstream: false (the boot
    EP_INIT   : boolean := false;                      -- loads them; true only as the planted fault of hdl/boot 8;
                                                       -- MROM_INIT true gives an all-zero ROM: no image is named here)
    DEBUG_PORT : boolean := false;                     -- the debug port (test only): make bitfile DEBUG=1
    BUILD_ID  : std_logic_vector(31 downto 0) := x"00000000"   -- the build identity (the debug port's START; by make)
  );
  port (
    clk_100m : in    std_logic;
    uart_rxd : in    std_logic;                        -- MIDI IN (the CPU's RxD)
    uart_txd : out   std_logic;                        -- MIDI OUT (the CPU's TxD)
    lcd_rs   : out   std_logic;
    lcd_e    : out   std_logic;                        -- E and the 74HCT595's RCLK
    lcd_ser  : out   std_logic;                        -- J2-17: the 595's SER
    lcd_sck  : out   std_logic;                        -- J2-16: its SRCLK
    led1     : out   std_logic;                        -- D14 red: heartbeat
    led2     : out   std_logic;                        -- C14 green: ok
    spi_cs_n : out   std_logic;                        -- the configuration flash: S# (C11)
    spi_mosi : out   std_logic;                        -- DQ0 (B11)
    spi_miso : in    std_logic;                        -- DQ1 (B12)
    hr_ck    : out   std_logic;
    hr_cs_n  : out   std_logic;
    hr_rst_n : out   std_logic;
    hr_dq    : inout std_logic_vector(7 downto 0);
    hr_rwds  : inout std_logic;
    i2s_bck  : out   std_logic;                        -- J2-3: the PCM5102's BCK
    i2s_lrck : out   std_logic;                        -- J2-4: LRCK
    i2s_dout : out   std_logic;                        -- J2-6: DIN
    dac_xsmt : out   std_logic;                        -- J2-7: XSMT (the soft mute: low = muted)
    key_s    : out   std_logic_vector(4 downto 0);     -- J1-13, -14, -16, -17, -18: the scan lines S0-S4
    key_r    : in    std_logic_vector(7 downto 0);     -- J1-3, -4, -6, -7, -8, -9, -11, -12: the return lines R0-R7
                                                       -- (pulled up: no carrier reads FFH, no key)
    led_chase : out  std_logic;                        -- J2-8 (F11): P0.0
    led_mono : out   std_logic;                        -- J2-12: P0.1
    led_midi : out   std_logic;                        -- J2-13: P0.2
    dbg_tx   : out   std_logic;                        -- J9-5 (A5): the debug port (test only; 921 600 baud, 8N1)
    pfail_n  : in    std_logic;                        -- J2-18 (K12): the power-fail input (pulled up: open = supply good)
    vol_pot  : in    std_logic                         -- J2-9 (H12): the volume pot's duty cycle (pulled up: open = full)
  );
end entity;

architecture rtl of vhla_synth_top is
  signal c100, m1_out, m1_fb, m1_lock, c98, m2_fb, m2_c0, m2_c1, m2_c2, m2_lock : std_logic;
  signal clk, clk270, clk3x : std_logic;
  signal rst, rst_snd, rst_cfg, done, boot, xtal_ce, step_ce, rxd, ok, sck : std_logic;
  signal bleds : std_logic_vector(1 downto 0);
  signal q_lcd_rs, q_lcd_e : std_logic;                -- the gate array's LCD port, in front of the serialiser
  signal q_lcd_d : std_logic_vector(7 downto 0);
  signal key_ret : std_logic_vector(7 downto 0);
  signal q_cs_n, q_rst_n, q_ck_en, q_dq_oe, q_rwds_oe, q_rwds_a, q_rwds_b : std_logic;
  signal q_dq_a, q_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal hb : unsigned(25 downto 0) := (others => '0');
  signal hbq, okq : std_logic := '0';
  signal dbg : core_dbg_t;
begin
  ib : IBUF port map (I => clk_100m, O => c100);

  m1 : MMCME2_BASE
    generic map (CLKIN1_PERIOD => 10.0, DIVCLK_DIVIDE => 2, CLKFBOUT_MULT_F => 14.5, CLKOUT0_DIVIDE_F => 7.375,
                 BANDWIDTH => "OPTIMIZED")
    port map (CLKIN1 => c100, CLKFBIN => m1_fb, CLKFBOUT => m1_fb, CLKOUT0 => m1_out, LOCKED => m1_lock,
              PWRDWN => '0', RST => '0', CLKOUT0B => open, CLKOUT1 => open, CLKOUT1B => open, CLKOUT2 => open,
              CLKOUT2B => open, CLKOUT3 => open, CLKOUT3B => open, CLKOUT4 => open, CLKOUT5 => open, CLKOUT6 => open,
              CLKFBOUTB => open);
  b98 : BUFG port map (I => m1_out, O => c98);

  m2 : MMCME2_BASE
    generic map (CLKIN1_PERIOD => 10.172, DIVCLK_DIVIDE => 1, CLKFBOUT_MULT_F => 9.0,
                 CLKOUT0_DIVIDE_F => 9.0, CLKOUT1_DIVIDE => 9, CLKOUT1_PHASE => 285.0, CLKOUT2_DIVIDE => 3,
                 BANDWIDTH => "OPTIMIZED")
    port map (CLKIN1 => c98, CLKFBIN => m2_fb, CLKFBOUT => m2_fb, CLKOUT0 => m2_c0, CLKOUT1 => m2_c1,
              CLKOUT2 => m2_c2, LOCKED => m2_lock, PWRDWN => '0', RST => not m1_lock, CLKOUT0B => open,
              CLKOUT1B => open, CLKOUT2B => open, CLKOUT3 => open, CLKOUT3B => open, CLKOUT4 => open, CLKOUT5 => open,
              CLKOUT6 => open, CLKFBOUTB => open);
  b0 : BUFG port map (I => m2_c0, O => clk);
  b1 : BUFG port map (I => m2_c1, O => clk270);
  b2 : BUFG port map (I => m2_c2, O => clk3x);

  u_cg : entity work.vhla_synth_clkgen
    port map (clk => clk, locked => m2_lock, restart => done, rst => rst, rst_snd => rst_snd, rst_cfg => rst_cfg,
              xtal_ce => xtal_ce, step_ce => step_ce);

  u_pads : entity work.vhla_synth_pads
    port map (clk => clk, rxd_pin => uart_rxd, rxd => rxd, key_pin => key_r, key_ret => key_ret);

  u_lcd : entity work.vhla_synth_lcd
    port map (clk => clk, d => q_lcd_d, rs => q_lcd_rs, e => q_lcd_e, lcd_rs => lcd_rs, lcd_e => lcd_e,
              lcd_ser => lcd_ser, lcd_sck => lcd_sck);

  u_core : entity work.vhla_synth_core
    generic map (MROM_INIT => MROM_INIT, EP_INIT => EP_INIT, DBG_PORT => DEBUG_PORT, BUILD_ID => BUILD_ID)
    port map (clk => clk, key_scan => key_s, key_ret => key_ret,
              led_chase => led_chase, led_mono => led_mono, led_midi => led_midi, dbg_tx => dbg_tx, i2s_bck => i2s_bck, i2s_lrck => i2s_lrck,
              i2s_dout => i2s_dout, dac_xsmt => dac_xsmt, rst => rst, rst_snd => rst_snd, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce, done => done,
              boot => boot, boot_leds => bleds, spi_sck => sck, spi_cs_n => spi_cs_n, spi_mosi => spi_mosi,
              spi_miso => spi_miso, pfail_n => pfail_n, vol_pot => vol_pot, rxd => rxd, txd => uart_txd,
              lcd_d => q_lcd_d, lcd_rs => q_lcd_rs, lcd_e => q_lcd_e, hr_cs_n => q_cs_n, hr_rst_n => q_rst_n,
              hr_ck_en => q_ck_en, hr_dq_oe => q_dq_oe, hr_rwds_oe => q_rwds_oe, hr_rwds_a => q_rwds_a,
              hr_rwds_b => q_rwds_b, hr_dq_a => q_dq_a, hr_dq_b => q_dq_b, s_rwds => s_rwds, s_dq => s_dq, ok => ok,
              dbg => dbg);

  -- the flash's clock: USRCCLKO drives CCLK (A8) once the configuration has ended; the other outputs left to the
  -- configuration logic (DONE, the tristate controls inactive)
  u_su : STARTUPE2
    generic map (PROG_USR => "FALSE", SIM_CCLK_FREQ => 0.0)
    port map (CFGCLK => open, CFGMCLK => open, EOS => open, PREQ => open, CLK => '0', GSR => '0', GTS => '0',
              KEYCLEARB => '1', PACK => '0', USRCCLKO => sck, USRCCLKTS => '0', USRDONEO => '1', USRDONETS => '1');

  u_io : entity work.hyperram_io
    port map (clk => clk, clk270 => clk270, clk3x => clk3x, rst => rst_cfg, hr_cs_n => q_cs_n, hr_rst_n => q_rst_n,
              hr_ck_en => q_ck_en, hr_dq_oe => q_dq_oe, hr_dq_a => q_dq_a, hr_dq_b => q_dq_b,
              hr_rwds_oe => q_rwds_oe, hr_rwds_a => q_rwds_a, hr_rwds_b => q_rwds_b, s_rwds => s_rwds, s_dq => s_dq,
              pin_ck => hr_ck, pin_cs_n => hr_cs_n, pin_rst_n => hr_rst_n, pin_dq => hr_dq, pin_rwds => hr_rwds);

  process (clk)
  begin
    if rising_edge(clk) then
      hb <= hb + 1;
      if hb = 0 then hbq <= not hbq; end if;
      okq <= ok;
    end if;
  end process;
  led1 <= bleds(0) when boot = '1' else hbq;
  led2 <= bleds(1) when boot = '1' else okq;
end architecture;
