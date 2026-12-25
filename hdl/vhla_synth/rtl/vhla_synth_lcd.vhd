-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vhla_synth_lcd: the LCD's byte through the carrier's 74HCT595 (docs/system.md 7.4.3, hdl/vhla_synth/README.md 5.1;
-- shared with hdl/stage1). In: d550_ga's parallel LCD port (E high for 0.5 us, one byte per 62.5 us). Out: RS, E and the
-- 595's SER and SRCLK; the 595's RCLK is the LCD's own E line, so the byte is on D0-D7 behind E's rise and the LCD
-- takes it with E's fall.
-- One counter: E's rise at the input takes the byte and RS and starts it; it runs through 12 slots of 64 clocks (0.65 us):
--   slots 0-7    D7 ... D0 on SER (the first bit ends at QH), SRCLK high in each slot's second half
--   slot  8      nothing moves: RS and the 595's register settle
--   slots 9-10   E high (1.30 us)
--   slot  11     nothing moves: the hold behind E's fall
-- Done 7.8 us behind the byte's start: far inside the byte period, so the gate array's times do not change.
-- No reset: a byte in progress when the design restarts is finished with whole pulses.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity vhla_synth_lcd is
  port (
    clk     : in  std_logic;
    d       : in  std_logic_vector(7 downto 0);        -- d550_ga's lcd_d, lcd_rs, lcd_e
    rs      : in  std_logic;
    e       : in  std_logic;
    lcd_rs  : out std_logic;                           -- the pins, each a register
    lcd_e   : out std_logic;                           -- the LCD's E and the 595's RCLK
    lcd_ser : out std_logic;                           -- the 595's SER
    lcd_sck : out std_logic                            -- the 595's SRCLK
  );
end entity;

architecture rtl of vhla_synth_lcd is
  signal run, e_l : std_logic := '0';
  signal n        : unsigned(9 downto 0) := (others => '0');   -- the slot (9:6) and the clock in it (5:0)
  signal sh       : std_logic_vector(7 downto 0) := (others => '0');
  signal rs_q, e_q, ck_q : std_logic := '0';
begin
  process (clk)
  begin
    if rising_edge(clk) then
      e_l  <= e;
      ck_q <= run and not n(9) and n(5);               -- slots 0-7
      e_q  <= '0';
      if run = '1' then
        if n(9 downto 6) = 9 or n(9 downto 6) = 10 then
          e_q <= '1';
        end if;
        if n(9) = '0' and n(5 downto 0) = 63 then
          sh <= sh(6 downto 0) & '0';
        end if;
        n <= n + 1;
        if n = 12 * 64 - 1 then
          run <= '0';
        end if;
      elsif e = '1' and e_l = '0' then
        run <= '1'; n <= (others => '0'); sh <= d; rs_q <= rs;
      end if;
    end if;
  end process;

  lcd_rs  <= rs_q;
  lcd_e   <= e_q;
  lcd_ser <= sh(7);
  lcd_sck <= ck_q;
end architecture;
