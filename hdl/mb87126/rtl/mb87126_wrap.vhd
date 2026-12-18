-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The reverb core with its working memory: the unit the synthesis counts (gate 4) and the one the top level will place.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.mb87126_pkg.all;

entity mb87126_wrap is
  port (
    clk           : in  std_logic;
    rst           : in  std_logic;
    step_ce       : in  std_logic;
    frame_sync    : out std_logic;
    wr            : in  std_logic;
    wr_step       : in  unsigned(6 downto 0);
    word1         : in  std_logic_vector(13 downto 0);
    word2         : in  std_logic_vector(13 downto 0);
    la32_l2       : in  signed(15 downto 0);
    la32_l1       : in  signed(15 downto 0);
    la32_u2       : in  signed(15 downto 0);
    la32_u1       : in  signed(15 downto 0);
    chorus_l      : in  signed(15 downto 0);
    chorus_r      : in  signed(15 downto 0);
    dcbus         : out signed(15 downto 0);
    y3a_stb       : out std_logic;
    y3b_stb       : out std_logic;
    dac_lower     : out signed(19 downto 0);
    dac_lower_stb : out std_logic;
    dac_upper     : out signed(19 downto 0);
    dac_upper_stb : out std_logic
  );
end entity;

architecture rtl of mb87126_wrap is
  signal ram_en, ram_we : std_logic;
  signal ram_addr       : unsigned(13 downto 0);
  signal ram_wdata, ram_rdata : std_logic_vector(23 downto 0);
  signal dbg            : mb87126_dbg_t;
begin
  core : entity work.mb87126
    port map (clk => clk, rst => rst, step_ce => step_ce, frame_sync => frame_sync,
              wr => wr, wr_step => wr_step, word1 => word1, word2 => word2,
              la32_l2 => la32_l2, la32_l1 => la32_l1, la32_u2 => la32_u2, la32_u1 => la32_u1,
              chorus_l => chorus_l, chorus_r => chorus_r, dcbus => dcbus, y3a_stb => y3a_stb, y3b_stb => y3b_stb,
              dac_lower => dac_lower, dac_lower_stb => dac_lower_stb, dac_upper => dac_upper,
              dac_upper_stb => dac_upper_stb, ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr,
              ram_wdata => ram_wdata, ram_rdata => ram_rdata, dbg => dbg);
  mem : entity work.mb87126_mem
    port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);
end architecture;
