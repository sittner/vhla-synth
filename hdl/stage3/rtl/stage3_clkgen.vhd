-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage3_clkgen: the enables and the resets of docs/system.md 7.1 for the third-stage top level (hdl/stage3/README.md
-- 3). stage1_clkgen's counters (hdl/stage1/rtl/stage1_clkgen.vhd, without its planted fault) and one change that the
-- real reverb core needs as the frame master:
--   rst      high until the MMCMs' lock has been seen and one frame (3 072 clocks) behind it, and again for one frame
--            from a restart (the boot block's done), as stage1_clkgen
--   rst_snd  rst, but low in rst's last clock: the sound cores' reset (the reverb, the chorus, the LA32)
--   rst_cfg  the first of them only, as stage1_clkgen
--   xtal_ce  as stage1_clkgen: clock n behind rst (n = 0 the first clock with rst low) belongs to crystal cycle
--            floor(125 n / 1024); xtal_ce is high in its last clock
--   step_ce  high in the last of every 24 clocks counted so that a step starts at clock 3 072 k: clocks 23, 47, ... as
--            stage1_clkgen, and also in clock -1 (rst's last clock), "the last clock before crystal cycle 375 k" of
--            7.1 for k = 0. The reverb core resets to step 7F; this step_ce, with rst_snd already low, moves it to step
--            00 at clock 0, so its frame k starts at clock 3 072 k = crystal cycle 375 k (7.1 step 4, 7.3.4). With
--            stage1_clkgen the first step_ce is at clock 23 and every reverb frame starts 24 clocks (2 crystal cycles)
--            late (hdl/d550/README.md 4.1 row 21).
-- A file of its own (not a generic of stage1_clkgen: a change of that file would stale the stage-1 and stage-2
-- bitstream stamps). Both enables are registers (the next clock's value computed one clock ahead).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity stage3_clkgen is
  port (
    clk     : in  std_logic;
    locked  : in  std_logic;                           -- both MMCMs locked (asynchronous)
    restart : in  std_logic := '0';                    -- one clock: rst again for one frame (7.1 step 3)
    rst     : out std_logic;
    rst_snd : out std_logic;
    rst_cfg : out std_logic;
    xtal_ce : out std_logic;
    step_ce : out std_logic
  );
end entity;

architecture rtl of stage3_clkgen is
  signal lock_s : std_logic_vector(2 downto 0) := (others => '0');
  signal rcnt   : natural range 0 to 3071 := 0;
  signal rst_q  : std_logic := '1';
  signal snd_q  : std_logic := '1';
  signal cfg_q  : std_logic := '1';
  signal acc    : natural range 0 to 1023 := 0;            -- 125 n mod 1024 in clock n
  signal xq     : std_logic := '0';
  signal stc    : natural range 0 to 23 := 0;              -- n mod 24
  signal sq     : std_logic := '0';
begin
  process (clk)
    variable a1 : natural range 0 to 1023;
  begin
    if rising_edge(clk) then
      lock_s <= lock_s(1 downto 0) & locked;
      if lock_s(2) = '0' then
        rcnt <= 0; rst_q <= '1'; snd_q <= '1'; cfg_q <= '1';
      elsif restart = '1' then
        rcnt <= 0; rst_q <= '1'; snd_q <= '1';
      elsif rcnt /= 3071 then
        rcnt <= rcnt + 1;
        if rcnt = 3070 then snd_q <= '0'; end if;      -- low in rst's last clock (rcnt = 3071)
      else
        rst_q <= '0'; cfg_q <= '0'; snd_q <= '0';
      end if;

      if rst_q = '1' then
        -- clock 0 (the first with rst low): acc = 0, no enable (0 + 125 < 1024), stc = 0; the step_ce of clock -1
        acc <= 0; xq <= '0'; stc <= 0;
        if lock_s(2) = '1' and restart = '0' and rcnt = 3070 then sq <= '1'; else sq <= '0'; end if;
      else
        a1 := (acc + 125) mod 1024;
        acc <= a1;
        xq <= '1' when a1 + 125 >= 1024 else '0';    -- the next clock's enable: (acc + 125) + 125 carries
        if stc = 23 then stc <= 0; else stc <= stc + 1; end if;
        sq <= '1' when stc = 22 else '0';
      end if;
    end if;
  end process;
  rst     <= rst_q;
  rst_snd <= snd_q;
  rst_cfg <= cfg_q;
  xtal_ce <= xq;
  step_ce <= sq;
end architecture;
