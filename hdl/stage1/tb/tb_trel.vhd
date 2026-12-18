-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_trel: the shortest release of INT2 that the CPU's INTE1 edge detector (hdl/upd78312 upd78312_extint) turns into a
-- new request (hdl/stage1/README.md 10, the obligation T_REL of docs/system.md 7.7 / 9.5). INTE1 (falling edge, INTM =
-- 00H, the reset value) is held low, released high for W crystal periods starting at every offset O = 0 ... P - 1
-- crystal periods from a state's S, then low again; the bench counts EXIF1's set pulses behind the release (one is a
-- new request, none is a lost one). The clocking is the core's (hdl/upd78312/README.md 1.2): a state is two phases, a
-- phase 4 crystal periods at fXX / 8 (P = 8) and 1 at fXX / 2 (P = 2); H (the sampler's edge) ends the state's first
-- phase, S the second; the bench's clock is one crystal period (the unit sees only its enables).
-- Prints per clocking "TREL P p: W w offsets ok k / P", and "TREL min P p w" for the smallest W that every offset takes.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;

entity tb_trel is
end entity;

architecture sim of tb_trel is
  signal clk : std_logic := '0';
  signal fin : boolean := false;
  signal rst : std_logic := '1';
  signal s_ce, h_ce : std_logic := '0';
  signal inte, exif : std_logic_vector(2 downto 0);
  signal pin : std_logic := '0';
  signal pp : natural := 8;                              -- crystal periods per state
  signal k : natural := 0;                               -- crystal period in the state (0 .. P - 1)
  signal nexif : natural := 0;
begin
  clk <= not clk after 5 ns when not fin;
  inte <= '1' & pin & '1';

  -- the core's enables: H at the end of period P / 2 - 1, S at the end of period P - 1
  process (clk)
  begin
    if rising_edge(clk) then
      if k >= pp - 1 then k <= 0; else k <= k + 1; end if;
    end if;
  end process;
  h_ce <= '1' when k = pp / 2 - 1 else '0';
  s_ce <= '1' when k = pp - 1 else '0';

  dut : entity work.upd78312_extint
    port map (clk => clk, rst => rst, state_ce => s_ce, h_ce => h_ce, p_a => x"00", p_wd => x"0000", p_we => '0',
              p_wide => '0', rd => open, inte => inte, exif => exif, nmi_es => open);

  process (clk)
  begin
    if rising_edge(clk) then
      if s_ce = '1' and exif(1) = '1' then nexif <= nexif + 1; end if;
    end if;
  end process;

  stim : process
    variable l : line;
    variable ok, best : natural;
    variable n0 : natural;
  begin
    for c in 0 to 1 loop
      if c = 0 then pp <= 8; else pp <= 2; end if;
      best := 0;
      for w in 1 to 40 loop
        ok := 0;
        for o in 0 to 7 loop
          next when o >= pp;
          -- low for 12 states, settled (no pulse pending)
          pin <= '0';
          for i in 1 to 12 * 8 loop wait until rising_edge(clk); end loop;
          rst <= '0';
          wait until rising_edge(clk) and s_ce = '1';            -- the S
          for i in 1 to o loop wait until rising_edge(clk); end loop;
          n0 := nexif;
          pin <= '1';
          for i in 1 to w loop wait until rising_edge(clk); end loop;
          pin <= '0';
          for i in 1 to 12 * 8 loop wait until rising_edge(clk); end loop;
          if nexif - n0 = 1 then ok := ok + 1; end if;
        end loop;
        write(l, "TREL P " & integer'image(pp) & ": W " & integer'image(w) & " offsets ok " & integer'image(ok) &
                 " / " & integer'image(pp));
        writeline(output, l);
        if ok = pp and best = 0 then best := w; end if;
      end loop;
      write(l, "TREL min P " & integer'image(pp) & " " & integer'image(best));
      writeline(output, l);
    end loop;
    fin <= true;
    wait;
  end process;
end architecture;
