-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage4_audio: the audio output of the fourth-stage top level (hdl/stage4/README.md 2, 3): the block audio_out
-- (hdl/audio_out) on the reverb's DAC words, its volume input from the full design's vol_pot (unity when left open), and the pad registers of its four pins.
--   audio_out   on clk_ao: clk itself in the instrument; in stage 4 the top level's BUFGCE, which the test block
--               disables while the chain stands between stepped frames (README 6.2), so that audio_out's own counter
--               counts only the clocks of the frames that run. Its rst is given from outside (rst or boot or the test
--               block's hold: README 3). Its mclk stays inside (no pin: the PCM5102 makes its clock from BCK).
--   pad registers  bck_q, lrck_q, dout_q, xsmt_q: one register each on clk behind audio_out's own output registers;
--               each drives its pin and the test block's I2S decoder, so that the decoder judges what goes to the pads
--               (README 6.2). Not packed into the IOB (a register with a fabric load cannot be): the pins' skew is a
--               few ns of routing against BCK's 162 ns half period (README 8.1).
-- FAULT (the board plants, README 7.3): 4 DOUT one bit clock late (a register that takes DOUT at BCK's rise: the shifter
-- out of step with the word clock); 5 XSMT from not rst (the form 7.5 rules out: high in boot mode, low again in the
-- done's rst pulse); 6 the two channels exchanged at audio_out's inputs, word and strobe (the wiring between the reverb
-- and audio_out). (A first form of 6, LOWER fed the reverb's UPPER word at LOWER's strobe, was too weak: the chips put
-- LOWER a frame behind UPPER for one sound, so the word it took, UPPER of the frame before, equalled LOWER for the
-- first 280 frames of the note start: history 3.)
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity stage4_audio is
  generic (FAULT : natural := 0);
  port (
    clk, clk_ao   : in  std_logic;
    rst_ao        : in  std_logic;                     -- audio_out's reset (synchronous on clk_ao)
    rst_sys       : in  std_logic;                     -- the system's rst (FAULT 5 only)
    dac_lower     : in  signed(19 downto 0);
    dac_lower_stb : in  std_logic;
    dac_upper     : in  signed(19 downto 0);
    dac_upper_stb : in  std_logic;
    mode_raw      : in  std_logic;
    mode_nooffs   : in  std_logic;
    boot_done     : in  std_logic;
    gain          : in  unsigned(16 downto 0) := to_unsigned(65536, 17);   -- the volume (Q1.16; hdl/vol_pot)
    bck_q, lrck_q, dout_q, xsmt_q : out std_logic;     -- the pad registers (the pins)
    sync_err      : out std_logic
  );
end entity;

architecture rtl of stage4_audio is
  signal lo_w, up_w : signed(19 downto 0);
  signal lo_s, up_s : std_logic;
  signal bck, lrck, dout, xsmt, mclk : std_logic;
  signal bprev, dlate : std_logic := '0';
  signal b_q, l_q, d_q, x_q : std_logic := '0';
begin
  lo_w <= dac_upper when FAULT = 6 else dac_lower;
  lo_s <= dac_upper_stb when FAULT = 6 else dac_lower_stb;
  up_w <= dac_lower when FAULT = 6 else dac_upper;
  up_s <= dac_lower_stb when FAULT = 6 else dac_upper_stb;

  u_ao : entity work.audio_out
    port map (clk => clk_ao, rst => rst_ao, dac_lower => lo_w, dac_lower_stb => lo_s,
              dac_upper => up_w, dac_upper_stb => up_s, mode_raw => mode_raw,
              mode_nooffs => mode_nooffs, boot_done => boot_done, gain => gain, i2s_bck => bck, i2s_lrck => lrck, i2s_dout => dout,
              mclk => mclk, xsmt => xsmt, sync_err => sync_err);

  -- FAULT 4: DOUT taken at BCK's rise and held to the next rise: every bit one bit clock late
  process (clk_ao)
  begin
    if rising_edge(clk_ao) then
      bprev <= bck;
      if bck = '1' and bprev = '0' then dlate <= dout; end if;
    end if;
  end process;

  process (clk)
  begin
    if rising_edge(clk) then
      b_q <= bck;
      l_q <= lrck;
      d_q <= dlate when FAULT = 4 else dout;
      x_q <= not rst_sys when FAULT = 5 else xsmt;
    end if;
  end process;
  bck_q <= b_q; lrck_q <= l_q; dout_q <= d_q; xsmt_q <= x_q;
end architecture;
