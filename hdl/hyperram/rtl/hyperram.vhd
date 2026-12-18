-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram: the unit d550_core instantiates (docs/system.md 7.2 `hyperram_ctl`; hdl/hyperram/README.md 1): the PCM
-- adapter, the arbiter, the command sequencer and the read-word finder, no vendor primitive. Its pin side goes to
-- hyperram_io in d550_top (registered outputs; the oversampled inputs).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.hyperram_pkg.all;

entity hyperram is
  generic (
    T_VCS  : positive := 15000;
    RX_DLY : positive := 3;
    FAULT  : natural  := 0
  );
  port (
    clk, rst   : in  std_logic;
    -- LA32 (docs/system.md 7.3.2)
    pcm_req    : in  std_logic;
    pcm_addr   : in  unsigned(18 downto 0);
    pcm_valid  : out std_logic;
    pcm_data   : out std_logic_vector(15 downto 0);
    -- d550_bus (hdl/d550/README.md 1.2)
    hy_req     : in  std_logic;
    hy_we      : in  std_logic;
    hy_addr    : in  unsigned(22 downto 0);
    hy_wdata   : in  std_logic_vector(7 downto 0);
    hy_valid   : out std_logic;
    hy_rdata   : out std_logic_vector(7 downto 0);
    -- the flash CPU (docs/system.md 7.4.2; README 1: one request open at a time, the lowest priority)
    nv_req     : in  std_logic;
    nv_we      : in  std_logic := '0';
    nv_n2      : in  std_logic := '0';
    nv_addr    : in  unsigned(21 downto 0);
    nv_wdata   : in  std_logic_vector(31 downto 0) := (others => '0');
    nv_be      : in  std_logic_vector(3 downto 0) := (others => '0');
    nv_ack     : out std_logic;
    nv_valid   : out std_logic;
    nv_rdata   : out std_logic_vector(15 downto 0);
    -- status
    ready      : out std_logic;
    err        : out std_logic;
    id0, cr0rb : out std_logic_vector(15 downto 0);
    -- hyperram_io
    hr_cs_n    : out std_logic;
    hr_rst_n   : out std_logic;
    hr_ck_en   : out std_logic;
    hr_dq_oe   : out std_logic;
    hr_dq_a    : out std_logic_vector(7 downto 0);
    hr_dq_b    : out std_logic_vector(7 downto 0);
    hr_rwds_oe : out std_logic;
    hr_rwds_a  : out std_logic;
    hr_rwds_b  : out std_logic;
    s_rwds     : in  std_logic_vector(5 downto 0);
    s_dq       : in  std_logic_vector(47 downto 0)
  );
end entity;

architecture rtl of hyperram is
  signal pj_valid, pj_n2, pj_take : std_logic;
  signal pj_wa : unsigned(18 downto 0);
  signal job_valid, job_take, rd_valid, rd_bsel : std_logic;
  signal jb : job_t;
  signal rd_data, rx_word : std_logic_vector(15 downto 0);
  signal rd_tag : tag_t;
  signal rx_arm, rx_n2, rx_valid : std_logic;
begin
  u_pcm : entity work.hyperram_pcm
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst, pcm_req => pcm_req, pcm_addr => pcm_addr,
              pj_valid => pj_valid, pj_wa => pj_wa, pj_n2 => pj_n2, pj_take => pj_take);

  u_arb : entity work.hyperram_arb
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst,
              pj_valid => pj_valid, pj_wa => pj_wa, pj_n2 => pj_n2, pj_take => pj_take,
              pcm_valid => pcm_valid, pcm_data => pcm_data,
              hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata,
              nv_req => nv_req, nv_we => nv_we, nv_n2 => nv_n2, nv_addr => nv_addr, nv_wdata => nv_wdata,
              nv_be => nv_be, nv_ack => nv_ack, nv_valid => nv_valid, nv_rdata => nv_rdata,
              job_valid => job_valid, job => jb, job_take => job_take,
              rd_valid => rd_valid, rd_data => rd_data, rd_tag => rd_tag, rd_bsel => rd_bsel);

  u_ctl : entity work.hyperram_ctl
    generic map (T_VCS => T_VCS, RX_DLY => RX_DLY, FAULT => FAULT)
    port map (clk => clk, rst => rst, job_valid => job_valid, job => jb, job_take => job_take,
              rd_valid => rd_valid, rd_data => rd_data, rd_tag => rd_tag, rd_bsel => rd_bsel,
              ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, rx_arm => rx_arm, rx_n2 => rx_n2, rx_valid => rx_valid, rx_word => rx_word);

  u_rx : entity work.hyperram_rx
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst, s_rwds => s_rwds, s_dq => s_dq, arm => rx_arm, arm_n2 => rx_n2,
              valid => rx_valid, word => rx_word);
end architecture;
