-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- The chorus core with its delay memory: the unit the synthesis counts (gate 4) and the one the top level will place.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.mb87137_pkg.all;

entity mb87137_wrap is
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    step_ce    : in  std_logic;
    frame_sync : in  std_logic;
    cpu_cs     : in  std_logic;
    cpu_wr     : in  std_logic;
    cpu_rd     : in  std_logic;
    cpu_addr   : in  unsigned(2 downto 0);
    cpu_din    : in  std_logic_vector(7 downto 0);
    cpu_dout   : out std_logic_vector(7 downto 0);
    x_lo       : in  signed(15 downto 0);
    x_lo_stb   : in  std_logic;
    x_up       : in  signed(15 downto 0);
    x_up_stb   : in  std_logic;
    out_l      : out signed(15 downto 0);
    out_r      : out signed(15 downto 0)
  );
end entity;

architecture rtl of mb87137_wrap is
  signal ram_en, ram_we : std_logic;
  signal ram_addr       : unsigned(11 downto 0);
  signal ram_wdata, ram_rdata : std_logic_vector(15 downto 0);
  signal dbg            : mb87137_dbg_t;
begin
  core : entity work.mb87137
    port map (clk => clk, rst => rst, step_ce => step_ce, frame_sync => frame_sync,
              cpu_cs => cpu_cs, cpu_wr => cpu_wr, cpu_rd => cpu_rd, cpu_addr => cpu_addr, cpu_din => cpu_din,
              cpu_dout => cpu_dout, x_lo => x_lo, x_lo_stb => x_lo_stb, x_up => x_up, x_up_stb => x_up_stb,
              out_l => out_l, out_r => out_r, ram_en => ram_en, ram_we => ram_we, ram_addr => ram_addr,
              ram_wdata => ram_wdata, ram_rdata => ram_rdata, dbg => dbg);
  lines : entity work.mb87137_lines
    port map (clk => clk, en => ram_en, we => ram_we, addr => ram_addr, wdata => ram_wdata, rdata => ram_rdata);
end architecture;
