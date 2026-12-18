-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage1_clkgen: the enables and the reset of docs/system.md 7.1 for the first-stage top level (hdl/stage1/README.md
-- 3). No vendor primitive: d550_top's clkgen (7.2), instantiated by stage1_top and by the joined test bench.
--   rst      high until the MMCMs' lock has been seen (three flip-flops: LOCKED is asynchronous to clk) and one frame
--            (3 072 clocks) behind it (7.1 step 1), and again for one frame from a restart (the boot block's done:
--            the board's /RESET of 7.1 step 3)
--   rst_cfg  the first of them only (the configuration's reset: the boot block, the HyperRAM controller, the test
--            block keep what they hold through the done pulse)
--   xtal_ce  the 12 MHz crystal enable: a phase accumulator, + 125 mod 1024 per clock, high in the clock in which it
--            carries (6.0.4 (a)): 375 per 3 072 clocks, gaps of 8 or 9 clocks. Clock n behind rst (n = 0 the first
--            clock with rst low) belongs to crystal cycle floor(125 n / 1024); xtal_ce is high in its last clock
--   step_ce  high in the last of every 24 clocks (n mod 24 = 23), so that frame k starts at clock 3 072 k = crystal
--            cycle 375 k (7.1 step 4; hdl/d550/README.md 4.1 row 21)
-- Both enables are registers (the next clock's value computed one clock ahead).
-- FAULT = 3 (a planted fault, README 7.3): once in every 3 072 clocks the enable comes one clock early where its gap
-- would be 8 clocks (a gap of 7 against the core's multicycle constraint of 8), and the next one a clock late.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity stage1_clkgen is
  generic (FAULT : natural := 0);
  port (
    clk     : in  std_logic;
    locked  : in  std_logic;                           -- both MMCMs locked (asynchronous)
    restart : in  std_logic := '0';                    -- one clock: rst again for one frame (7.1 step 3)
    rst     : out std_logic;
    rst_cfg : out std_logic;
    xtal_ce : out std_logic;
    step_ce : out std_logic
  );
end entity;

architecture rtl of stage1_clkgen is
  -- the counters are naturals with their ranges (the same registers; numeric_std's unsigned arithmetic made this
  -- process the joined bench's most expensive one)
  signal lock_s : std_logic_vector(2 downto 0) := (others => '0');
  signal rcnt   : natural range 0 to 3071 := 0;
  signal rst_q  : std_logic := '1';
  signal cfg_q  : std_logic := '1';
  signal acc    : natural range 0 to 1023 := 0;            -- 125 n mod 1024 in clock n
  signal xq     : std_logic := '0';
  signal stc    : natural range 0 to 23 := 0;              -- n mod 24
  signal sq     : std_logic := '0';
  signal fcnt   : natural range 0 to 3071 := 0;            -- n mod 3072 (the fault's place)
  signal early  : std_logic := '0';                        -- FAULT 3: the enable came early, swallow the next
  signal armed  : std_logic := '0';                        -- FAULT 3: not yet planted in this frame
  signal gap    : natural range 0 to 15 := 0;              -- clocks since the last enable (FAULT 3 only)
begin
  process (clk)
    variable a1 : natural range 0 to 1023;
    variable ce : boolean;
  begin
    if rising_edge(clk) then
      lock_s <= lock_s(1 downto 0) & locked;
      if lock_s(2) = '0' then
        rcnt <= 0; rst_q <= '1'; cfg_q <= '1';
      elsif restart = '1' then
        rcnt <= 0; rst_q <= '1';
      elsif rcnt /= 3071 then
        rcnt <= rcnt + 1;
      else
        rst_q <= '0'; cfg_q <= '0';
      end if;

      if rst_q = '1' then
        -- clock 0 (the first with rst low): acc = 0, no enable (0 + 125 < 1024), stc = 0
        acc <= 0; xq <= '0'; stc <= 0; sq <= '0'; fcnt <= 0;
        early <= '0'; armed <= '0'; gap <= 0;
      else
        a1 := (acc + 125) mod 1024;
        acc <= a1;
        -- the next clock's enable: (acc + 125) + 125 carries
        ce := a1 + 125 >= 1024;
        if FAULT = 3 then
          -- once per frame (from clock 1000 of it on): one clock early where the gap would have been 8 clocks
          -- (gap = 6 now: the enable in the next clock has gap 7); the enable it replaces is swallowed
          if fcnt = 0 then
            armed <= '1';
          end if;
          if early = '1' and ce then
            ce := false; early <= '0';
          elsif armed = '1' and fcnt >= 1000 and not ce and gap = 6 and (acc + 250) mod 1024 + 125 >= 1024 then
            ce := true; early <= '1'; armed <= '0';
          end if;
        end if;
        if ce then gap <= 0; elsif gap /= 15 then gap <= gap + 1; end if;
        xq <= '1' when ce else '0';
        if stc = 23 then stc <= 0; else stc <= stc + 1; end if;
        sq <= '1' when stc = 22 else '0';
        if fcnt = 3071 then fcnt <= 0; else fcnt <= fcnt + 1; end if;
      end if;
    end if;
  end process;
  rst     <= rst_q;
  rst_cfg <= cfg_q;
  xtal_ce <= xq;
  step_ce <= sq;
end architecture;
