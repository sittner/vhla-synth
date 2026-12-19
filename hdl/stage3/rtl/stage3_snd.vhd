-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage3_snd: the sound chain of the third-stage top level (hdl/stage3/README.md 2): the LA32 (hdl/la32, la32_wrap),
-- the reverb core with its working memory (hdl/mb87126: mb87126 + mb87126_mem) and the chorus core with its lines
-- (hdl/mb87137: mb87137 + mb87137_lines), wired as docs/system.md 7.3.3 says:
--   reverb frame_sync -> chorus frame_sync; the LA32's frame_start is given from outside (the top level: the reverb's
--     frame_sync and step_ce)
--   LA32 la_word(0 to 3) -> reverb la32_l2, la32_l1, la32_u2, la32_u1 (held from slot 31 clock 95 for a frame)
--   reverb dcbus with y3a_stb / y3b_stb -> chorus x_lo / x_lo_stb, x_up / x_up_stb (stores 39 / 79)
--   chorus out_l / out_r -> reverb chorus_l / chorus_r (held; read at 1F / 5F)
--   reverb dac_lower / dac_upper with their strobes -> out (audio_out is not part of stage 3: the test block takes them)
-- The cores and the memories are the blocks' own files, unchanged; the wrappers mb87126_wrap / mb87137_wrap are not
-- used because of one test-only addition: each memory port has a 2:1 select in front of it, through which a test
-- block can write zeros into every word (clr_en, clr_a: the reverb's 16 K words, the chorus's 4 K) while it holds the
-- two cores in reset. The memories are not cleared by rst (hdl/mb87126/README.md workaround 3, hdl/mb87137/README.md
-- workaround 2). The instrument (vhla_synth_core) places this entity, not the wrappers, with clr_en = '0': the selects are
-- constant there and synthesis removes them.
--   snd_ce   the reverb's and the chorus's step_ce (the test block withholds the one that would end step 7F to make
--            the chain stand between frames: README 6.2); la_ce the LA32's ce
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_pkg.all;
use work.mb87126_pkg.all;
use work.mb87137_pkg.all;

entity stage3_snd is
  port (
    clk        : in  std_logic;
    rst_la     : in  std_logic;                        -- the LA32's reset (registers only)
    rst_fx     : in  std_logic;                        -- the reverb's and the chorus's reset (registers only)
    snd_ce     : in  std_logic;                        -- their step_ce
    la_ce      : in  std_logic;
    la_fs      : in  std_logic;                        -- the LA32's frame_start
    frame_sync : out std_logic;                        -- the reverb's (high during its step 7F)
    -- the test block's clear of the two memories (only while rst_fx holds the cores)
    clr_en     : in  std_logic;
    clr_a      : in  unsigned(13 downto 0);
    -- the LA32's CPU port and its PCM port
    la_cs, la_wr : in std_logic;
    la_addr    : in  unsigned(8 downto 0);
    la_din     : in  std_logic_vector(7 downto 0);
    la_dout    : out std_logic_vector(7 downto 0);
    la_int_n   : out std_logic;
    pcm_req    : out std_logic;
    pcm_addr   : out unsigned(18 downto 0);
    pcm_valid  : in  std_logic;
    pcm_data   : in  std_logic_vector(15 downto 0);
    la_word    : out la32_words_t;
    -- the reverb's word port (d550_ga)
    rv_wr      : in  std_logic;
    rv_step    : in  unsigned(6 downto 0);
    rv_word1, rv_word2 : in std_logic_vector(13 downto 0);
    -- the chorus's CPU port (d550_bus)
    ch_cs, ch_wr, ch_rd : in std_logic;
    ch_addr    : in  unsigned(2 downto 0);
    ch_din     : in  std_logic_vector(7 downto 0);
    ch_dout    : out std_logic_vector(7 downto 0);
    -- what the test block watches
    dcbus      : out signed(15 downto 0);
    y3a_stb, y3b_stb : out std_logic;
    ch_out_l, ch_out_r : out signed(15 downto 0);
    dac_lower, dac_upper : out signed(19 downto 0);
    dac_lower_stb, dac_upper_stb : out std_logic
  );
end entity;

architecture rtl of stage3_snd is
  signal fs : std_logic;
  signal lw : la32_words_t;
  signal dc : signed(15 downto 0);
  signal ya, yb : std_logic;
  signal ol, orr, ret_l, ret_r : signed(15 downto 0);
  -- the reverb's memory port, the core's side and the memory's
  signal rc_en, rc_we, rm_en, rm_we : std_logic;
  signal rc_addr, rm_addr : unsigned(13 downto 0);
  signal rc_wdata, rm_wdata, r_rdata : std_logic_vector(23 downto 0);
  -- the chorus's
  signal cc_en, cc_we, cm_en, cm_we : std_logic;
  signal cc_addr, cm_addr : unsigned(11 downto 0);
  signal cc_wdata, cm_wdata, c_rdata : std_logic_vector(15 downto 0);
  signal rdbg : mb87126_dbg_t;
  signal cdbg : mb87137_dbg_t;
begin
  u_la : entity work.la32_wrap
    port map (clk => clk, rst => rst_la, ce => la_ce, frame_start => la_fs, cpu_cs => la_cs, cpu_wr => la_wr,
              cpu_addr => la_addr, cpu_din => la_din, cpu_dout => la_dout, int_n => la_int_n, pcm_req => pcm_req,
              pcm_addr => pcm_addr, pcm_valid => pcm_valid, pcm_data => pcm_data, la_word => lw);
  la_word <= lw;

  ret_l <= ol;
  ret_r <= orr;

  u_rv : entity work.mb87126
    port map (clk => clk, rst => rst_fx, step_ce => snd_ce, frame_sync => fs, wr => rv_wr, wr_step => rv_step,
              word1 => rv_word1, word2 => rv_word2, la32_l2 => lw(0), la32_l1 => lw(1), la32_u2 => lw(2),
              la32_u1 => lw(3), chorus_l => ret_l, chorus_r => ret_r, dcbus => dc, y3a_stb => ya, y3b_stb => yb,
              dac_lower => dac_lower, dac_lower_stb => dac_lower_stb, dac_upper => dac_upper,
              dac_upper_stb => dac_upper_stb, ram_en => rc_en, ram_we => rc_we, ram_addr => rc_addr,
              ram_wdata => rc_wdata, ram_rdata => r_rdata, dbg => rdbg);
  rm_en    <= '1' when clr_en = '1' else rc_en;
  rm_we    <= '1' when clr_en = '1' else rc_we;
  rm_addr  <= clr_a when clr_en = '1' else rc_addr;
  rm_wdata <= (others => '0') when clr_en = '1' else rc_wdata;
  u_rvm : entity work.mb87126_mem
    port map (clk => clk, en => rm_en, we => rm_we, addr => rm_addr, wdata => rm_wdata, rdata => r_rdata);

  u_ch : entity work.mb87137
    port map (clk => clk, rst => rst_fx, step_ce => snd_ce, frame_sync => fs, cpu_cs => ch_cs, cpu_wr => ch_wr,
              cpu_rd => ch_rd, cpu_addr => ch_addr, cpu_din => ch_din, cpu_dout => ch_dout, x_lo => dc,
              x_lo_stb => ya, x_up => dc, x_up_stb => yb, out_l => ol, out_r => orr, ram_en => cc_en, ram_we => cc_we,
              ram_addr => cc_addr, ram_wdata => cc_wdata, ram_rdata => c_rdata, dbg => cdbg);
  cm_en    <= '1' when clr_en = '1' else cc_en;
  cm_we    <= '1' when clr_en = '1' else cc_we;
  cm_addr  <= clr_a(11 downto 0) when clr_en = '1' else cc_addr;
  cm_wdata <= (others => '0') when clr_en = '1' else cc_wdata;
  u_chm : entity work.mb87137_lines
    port map (clk => clk, en => cm_en, we => cm_we, addr => cm_addr, wdata => cm_wdata, rdata => c_rdata);

  frame_sync <= fs;
  dcbus      <= dc;
  y3a_stb    <= ya;
  y3b_stb    <= yb;
  ch_out_l   <= ol;
  ch_out_r   <= orr;
end architecture;
