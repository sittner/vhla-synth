-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Gate 4: the LA32 core as synthesis counts it: the core with its memories (register file, state RAM, the exp /
-- log-sine ROM, the control ROM, the ring store: all inside the core); the PCM memory is outside, the debug record
-- is left open (synthesis removes it).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_pkg.all;

entity la32_wrap is
  port (
    clk, rst, ce, frame_start : in std_logic;
    cpu_cs, cpu_wr : in std_logic;
    cpu_addr  : in  unsigned(8 downto 0);
    cpu_din   : in  std_logic_vector(7 downto 0);
    cpu_dout  : out std_logic_vector(7 downto 0);
    int_n     : out std_logic;
    pcm_req   : out std_logic;
    pcm_addr  : out unsigned(18 downto 0);
    pcm_valid : in  std_logic;
    pcm_data  : in  std_logic_vector(15 downto 0);
    la_word   : out la32_words_t
  );
end entity;

architecture rtl of la32_wrap is
begin
  core : entity work.la32
    port map (clk => clk, rst => rst, ce => ce, frame_start => frame_start, cpu_cs => cpu_cs, cpu_wr => cpu_wr,
              cpu_addr => cpu_addr, cpu_din => cpu_din, cpu_dout => cpu_dout, int_n => int_n, pcm_req => pcm_req,
              pcm_addr => pcm_addr, pcm_valid => pcm_valid, pcm_data => pcm_data, la_word => la_word, dbg => open);
end architecture;
