-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- audio_out_wrap: the unit synthesis counts (hdl/audio_out/README.md). The block's memories (sample buffer,
-- coefficient ROM) are inferred inside audio_out, so the wrapper is the block itself with the top level's ports.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity audio_out_wrap is
  generic (BHALF : positive := 16);
  port (
    clk, rst                     : in  std_logic;
    dac_lower                    : in  signed(19 downto 0);
    dac_lower_stb                : in  std_logic;
    dac_upper                    : in  signed(19 downto 0);
    dac_upper_stb                : in  std_logic;
    mode_raw, mode_nooffs        : in  std_logic;
    boot_done                    : in  std_logic;
    gain                         : in  unsigned(16 downto 0) := to_unsigned(65536, 17);
    i2s_bck, i2s_lrck, i2s_dout  : out std_logic;
    mclk, xsmt, sync_err         : out std_logic
  );
end entity;

architecture rtl of audio_out_wrap is
begin
  u : entity work.audio_out
    generic map (BHALF => BHALF)
    port map (clk => clk, rst => rst, dac_lower => dac_lower, dac_lower_stb => dac_lower_stb,
              dac_upper => dac_upper, dac_upper_stb => dac_upper_stb, mode_raw => mode_raw,
              mode_nooffs => mode_nooffs, boot_done => boot_done, gain => gain, i2s_bck => i2s_bck, i2s_lrck => i2s_lrck,
              i2s_dout => i2s_dout, mclk => mclk, xsmt => xsmt, sync_err => sync_err);
end architecture;
