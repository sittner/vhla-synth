-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vol_pot: the carrier's volume pot (hdl/vol_pot/README.md): the duty cycle of the MCP6561 on
-- J2-9 measured in windows of whole periods, the position with hysteresis, the volume table, the glide.
--   sync      two registers (the pin is asynchronous)
--   window    opens where the last one closed; closes at the first rising edge once WIN clocks have passed (so it
--             holds whole periods: H / T is the duty cycle exactly), or after TMO clocks without one (a stop or a
--             pot too slow: the clocks counted give 0, the level, or the true ratio within one short phase); a
--             window that did not open at a rising edge (the first after configuration, the first after a timeout)
--             and closes at one is not used: its reading holds a partial period
--   divide    pos = floor(1024 H / T), 10 bits (H = T: 1023); restoring, one bit per clock
--   hold      held position takes pos only if it moved HYST or more, or pos is at a stop (0 or 1023)
--   glide     the table index cur moves one step per GSTEP clocks toward held / 8
--   gain      VOL_TABLE(cur), registered: Q1.16, 65536 = unity
-- No reset: the block starts at configuration with full volume (cur = 127) and measures from then on; by the end of
-- the boot (XSMT high) the gain has long reached the pot's position. With no carrier the pin's pull-up reads 100 %.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.vol_pot_table_pkg.all;

entity vol_pot is
  generic (
    WIN   : positive := 2 ** 21;       -- shortest window, clocks (21.3 ms at 98.304 MHz)
    TMO   : positive := 2 ** 22;       -- longest window (no rising edge: a stop), clocks; < 2^23
    GSTEP : positive := 2048;          -- clocks per glide step (one 48 kHz word)
    HYST  : positive := 6              -- position units (1 / 1024) the held position needs to move
  );
  port (
    clk  : in  std_logic;
    pot  : in  std_logic;              -- the pin (asynchronous)
    gain : out unsigned(16 downto 0);  -- Q1.16
    pos  : out unsigned(9 downto 0);   -- the last measured position (test and debug)
    held : out unsigned(9 downto 0);   -- the held position
    idx  : out unsigned(6 downto 0)    -- the table index in use
  );
end entity;

architecture rtl of vol_pot is
  signal s1, s2, sp : std_logic := '0';
  attribute ASYNC_REG : string;
  attribute ASYNC_REG of s1, s2 : signal is "TRUE";
  signal cnt_t, cnt_h : unsigned(22 downto 0) := (others => '0');
  signal den : unsigned(22 downto 0) := (others => '1');
  signal rem_r : unsigned(23 downto 0) := (others => '0');
  signal quo : unsigned(9 downto 0) := (others => '0');
  signal aligned : std_logic := '0';              -- the window opened at a rising edge
  signal dbit : integer range 0 to 10 := 10;       -- 10 = idle
  signal full_r : std_logic := '0';                -- H = T
  signal pos_r : unsigned(9 downto 0) := (others => '1');
  signal held_r : unsigned(9 downto 0) := (others => '1');
  signal newpos : std_logic := '0';
  signal cur : unsigned(6 downto 0) := (others => '1');
  signal gcnt : integer range 0 to GSTEP - 1 := 0;
  signal gain_r : unsigned(16 downto 0) := VOL_TABLE(127);
  -- the table in LUTs, not a block RAM: Vivado otherwise maps the 128 x 17 lookup with its output register into a
  -- RAMB18, and the instrument has one RAMB18 half left (docs/system.md 6.0.3; hdl/vol_pot/README.md 1)
  attribute rom_style : string;
  attribute rom_style of gain_r : signal is "distributed";
begin
  gain <= gain_r; pos <= pos_r; held <= held_r; idx <= cur;

  process (clk)
    variable r2 : unsigned(23 downto 0);
    variable d : unsigned(9 downto 0);
    variable tgt : unsigned(6 downto 0);
  begin
    if rising_edge(clk) then
      s1 <= pot; s2 <= s1; sp <= s2;

      -- the window: a rising edge belongs to the window it opens
      if (s2 = '1' and sp = '0' and cnt_t >= WIN) or cnt_t = TMO then
        if aligned = '1' or cnt_t = TMO then
          den <= cnt_t; rem_r <= resize(cnt_h, 24);
          if cnt_h = cnt_t then full_r <= '1'; else full_r <= '0'; end if;
          dbit <= 0;
        end if;
        if cnt_t = TMO and not (s2 = '1' and sp = '0') then aligned <= '0'; else aligned <= '1'; end if;
        cnt_t <= to_unsigned(1, 23);
        if s2 = '1' then cnt_h <= to_unsigned(1, 23); else cnt_h <= (others => '0'); end if;
      else
        cnt_t <= cnt_t + 1;
        if s2 = '1' then cnt_h <= cnt_h + 1; end if;
      end if;

      -- the division: the fraction H / T, one bit per clock (H < T, so the remainder stays below T)
      newpos <= '0';
      if dbit < 10 then
        r2 := rem_r(22 downto 0) & '0';
        if r2 >= resize(den, 24) then
          rem_r <= r2 - resize(den, 24); quo <= quo(8 downto 0) & '1';
        else
          rem_r <= r2; quo <= quo(8 downto 0) & '0';
        end if;
        if dbit = 9 then newpos <= '1'; end if;
        dbit <= dbit + 1;
      end if;

      -- the held position
      if newpos = '1' then
        if full_r = '1' then pos_r <= (others => '1'); else pos_r <= quo; end if;
      end if;
      if pos_r > held_r then d := pos_r - held_r; else d := held_r - pos_r; end if;
      if d >= HYST or pos_r = 0 or pos_r = 1023 then held_r <= pos_r; end if;

      -- the glide: one table step per GSTEP clocks toward the held position
      tgt := held_r(9 downto 3);
      if gcnt = GSTEP - 1 then
        gcnt <= 0;
        if cur < tgt then cur <= cur + 1; elsif cur > tgt then cur <= cur - 1; end if;
      else
        gcnt <= gcnt + 1;
      end if;
      gain_r <= VOL_TABLE(to_integer(cur));
    end if;
  end process;
end architecture;
