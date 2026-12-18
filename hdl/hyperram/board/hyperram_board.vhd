-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_board: the HyperRAM controller on the TE0890 by itself (hdl/hyperram/README.md 4). The 100 MHz oscillator
-- (L5, not clock capable) into MMCM 1: 100 x 14.5 / 2 / 7.375 = 98.305 MHz (docs/system.md 7.1); its output into
-- MMCM 2: x 9 (VCO 884.7 MHz) / 9 = clk (0 deg), / 9 at 285 deg = clk270 (3/4 period + 0.42 ns: the output window
-- centred on the timing analysis, README 3.3), / 3 = clk3x (README 3.3: one MMCM cannot
-- make a second 98.3 MHz output, the first one's divider is the only fractional one). The unit `hyperram`, its I/O
-- layer, the memory test, the UART at 31 250 baud (hdl/boardtest's uart_tx / uart_rx, by reference), LED D14 the
-- heartbeat (1 Hz), LED C14 a pass without error. No other header pin is driven.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
library unisim;
use unisim.vcomponents.all;

entity hyperram_board is
  port (
    clk_100m   : in    std_logic;
    uart_rxd   : in    std_logic;
    uart_txd   : out   std_logic;
    led1       : out   std_logic;                       -- D14 red: heartbeat
    led2       : out   std_logic;                       -- C14 green: test passed
    hr_ck      : out   std_logic;
    hr_cs_n    : out   std_logic;
    hr_rst_n   : out   std_logic;
    hr_dq      : inout std_logic_vector(7 downto 0);
    hr_rwds    : inout std_logic
  );
end entity;

architecture rtl of hyperram_board is
  constant BIT_CLKS : positive := 3146;                -- 98.305 MHz / 31 250
  signal c100, m1_out, m1_fb, m1_lock, c98, m2_fb, m2_c0, m2_c1, m2_c2, m2_lock : std_logic;
  signal clk, clk270, clk3x : std_logic;
  signal lock_s : std_logic_vector(2 downto 0) := (others => '0');
  signal rcnt : unsigned(11 downto 0) := (others => '0');
  signal rst : std_logic := '1';

  signal pcm_req, pcm_valid, hy_req, hy_we, hy_valid, nv_req, nv_valid, ready, err : std_logic;
  signal pcm_addr : unsigned(18 downto 0);
  signal pcm_data, nv_rdata, id0, cr0rb : std_logic_vector(15 downto 0);
  signal hy_addr : unsigned(22 downto 0);
  signal hy_wdata, hy_rdata : std_logic_vector(7 downto 0);
  signal nv_addr : unsigned(21 downto 0);
  signal q_cs_n, q_rst_n, q_ck_en, q_dq_oe, q_rwds_oe, q_rwds_a, q_rwds_b : std_logic;
  signal q_dq_a, q_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal tx_load, tx_busy, rx_valid, ok : std_logic;
  signal tx_data, rx_data : std_logic_vector(7 downto 0);
  signal hb : unsigned(25 downto 0) := (others => '0');
  signal hbq : std_logic := '0';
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

  -- reset: until MMCM 2 has been locked for 4096 clocks
  process (clk)
  begin
    if rising_edge(clk) then
      lock_s <= lock_s(1 downto 0) & m2_lock;
      if lock_s(2) = '0' then
        rcnt <= (others => '0'); rst <= '1';
      elsif rcnt /= x"FFF" then
        rcnt <= rcnt + 1;
      else
        rst <= '0';
      end if;
      -- heartbeat: 2^26 clocks = 0.68 s per half period
      hb <= hb + 1;
      if hb = 0 then hbq <= not hbq; end if;
    end if;
  end process;
  led1 <= hbq;
  led2 <= ok;

  u_hr : entity work.hyperram
    port map (clk => clk, rst => rst, pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid,
              pcm_data => pcm_data, hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata, nv_req => nv_req, nv_addr => nv_addr,
              nv_valid => nv_valid, nv_rdata => nv_rdata, ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => q_cs_n, hr_rst_n => q_rst_n, hr_ck_en => q_ck_en, hr_dq_oe => q_dq_oe, hr_dq_a => q_dq_a,
              hr_dq_b => q_dq_b, hr_rwds_oe => q_rwds_oe, hr_rwds_a => q_rwds_a, hr_rwds_b => q_rwds_b,
              s_rwds => s_rwds, s_dq => s_dq);

  u_io : entity work.hyperram_io
    port map (clk => clk, clk270 => clk270, clk3x => clk3x, rst => rst, hr_cs_n => q_cs_n, hr_rst_n => q_rst_n,
              hr_ck_en => q_ck_en, hr_dq_oe => q_dq_oe, hr_dq_a => q_dq_a, hr_dq_b => q_dq_b,
              hr_rwds_oe => q_rwds_oe, hr_rwds_a => q_rwds_a, hr_rwds_b => q_rwds_b, s_rwds => s_rwds, s_dq => s_dq,
              pin_ck => hr_ck, pin_cs_n => hr_cs_n, pin_rst_n => hr_rst_n, pin_dq => hr_dq, pin_rwds => hr_rwds);

  u_mt : entity work.memtest
    port map (clk => clk, rst => rst, restart => rx_valid, ready => ready, err_in => err, id0 => id0, cr0 => cr0rb,
              pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid, pcm_data => pcm_data,
              hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata, hy_valid => hy_valid,
              hy_rdata => hy_rdata, nv_req => nv_req, nv_addr => nv_addr, nv_valid => nv_valid, nv_rdata => nv_rdata,
              tx_load => tx_load, tx_data => tx_data, tx_busy => tx_busy, ok => ok);

  u_tx : entity work.uart_tx
    generic map (BIT_CLKS => BIT_CLKS)
    port map (clk => clk, load => tx_load, data => tx_data, busy => tx_busy, txd => uart_txd);
  u_rx : entity work.uart_rx
    generic map (BIT_CLKS => BIT_CLKS)
    port map (clk => clk, rxd => uart_rxd, data => rx_data, valid => rx_valid);
end architecture;
