-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- boot_spi: the SPI master of the boot block (hdl/boot/README.md 3; docs/system.md 7.4: FC00 / FC01), SPI mode 0, one
-- data line each way (the module's flash has HOLD# and W# at 3.3 V: x1 only; the schematic, hdl/boot/README.md 2).
--
-- One bit is 4 clocks (SCK = clk / 4 = 24.6 MHz; the flash's READ (03H) allows fR = 54 MHz, the other commands 108 MHz:
-- the Micron N25Q064A data sheet, Rev. K, p. 70, Table 38). Clock k of a bit (k = 0 .. 3):
--   k = 0: SCK low, MOSI = the bit (MSB first)      the flash drives its output bit after this fall (tCLQV <= 7 ns)
--   k = 2: SCK high (the flash takes MOSI: 20 ns of set-up and of hold against tDVCH 2 ns / tCHDX 3 ns)
--   k = 3: MISO is taken at the edge that ends this clock, the edge that also makes the next fall: 40.7 ns behind the
--          fall that put the bit out, and the bit is held tCLQX >= 1 ns behind the next fall the flash sees
-- A byte is 32 clocks; behind its last bit SCK goes low in the next clock and busy ends there (33 clocks per byte;
-- the next byte can start in that clock: SCK runs on without a gap).
-- After rst: PRE (8) SCK periods with S# high: the STARTUPE2 primitive passes USRCCLKO to CCLK only from its fourth
-- cycle after the end of the configuration (Xilinx UG470 v1.17, PDF p. 89; hdl/boot/README.md 2); the flash ignores
-- clocks while S# is high.
-- S# (cs_n) follows the select register while no byte runs; a change asked for during a byte waits for its end.
-- A start while busy (or during the preamble) is not taken and sets ovr (sticky until clr_ovr).
-- FAULT (planted faults): 1 MISO taken one clock behind SCK's fall (the flash's next bit); 2 no preamble.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity boot_spi is
  generic (
    PRE   : natural := 8;
    FAULT : natural := 0
  );
  port (
    clk, rst : in  std_logic;
    start    : in  std_logic;                          -- one clock: shift txd out, a byte in
    txd      : in  std_logic_vector(7 downto 0);
    rxd      : out std_logic_vector(7 downto 0);       -- the byte shifted in (held until the next byte ends)
    busy     : out std_logic;
    sel      : in  std_logic;                          -- 1 = the flash selected (S# low)
    ovr      : out std_logic;
    clr_ovr  : in  std_logic;
    -- pins (registers): SCK to STARTUPE2's USRCCLKO, S#, MOSI (DQ0), MISO (DQ1)
    sck      : out std_logic;
    cs_n     : out std_logic;
    mosi     : out std_logic;
    miso     : in  std_logic
  );
end entity;

architecture rtl of boot_spi is
  signal run    : std_logic := '0';
  signal pre_n  : unsigned(4 downto 0) := (others => '0');   -- preamble periods left
  signal k      : unsigned(1 downto 0) := (others => '0');
  signal n      : unsigned(2 downto 0) := (others => '0');   -- bit in the byte
  signal sh     : std_logic_vector(7 downto 0) := (others => '1');
  signal rx_q   : std_logic_vector(7 downto 0) := (others => '1');
  signal sck_q, mosi_q : std_logic := '0';
  signal cs_q   : std_logic := '1';
  signal ovr_q  : std_logic := '0';
  signal lag    : std_logic := '0';                          -- FAULT 1: the sample one clock late
  signal lagn   : unsigned(2 downto 0) := (others => '0');
begin
  process (clk)
    variable smp : boolean;
  begin
    if rising_edge(clk) then
      if pre_n /= 0 then                               -- the preamble: S# high, SCK runs
        k <= k + 1;
        if k = 0 then sck_q <= '0'; elsif k = 2 then sck_q <= '1'; end if;
        if k = 3 then pre_n <= pre_n - 1; end if;
        if start = '1' then ovr_q <= '1'; end if;
      elsif run = '1' then
        if k = 0 then sck_q <= '0'; mosi_q <= sh(7); end if;
        if k = 2 then sck_q <= '1'; end if;
        smp := (FAULT /= 1 and k = 3) or (FAULT = 1 and lag = '1' and k = 0);
        if FAULT = 1 and k = 3 then lag <= '1'; lagn <= n; end if;
        if smp then
          sh <= sh(6 downto 0) & miso;
          if FAULT = 1 then lag <= '0'; end if;
        end if;
        if k = 3 then
          n <= n + 1;
          if n = 7 and FAULT /= 1 then
            run <= '0';
          end if;
        end if;
        if FAULT = 1 and lag = '1' and k = 0 and lagn = 7 then
          run <= '0';
        end if;
        k <= k + 1;
        if start = '1' then ovr_q <= '1'; end if;
      else
        sck_q <= '0';
        if start = '1' then
          run <= '1'; sh <= txd; k <= (others => '0'); n <= (others => '0'); lag <= '0';
          mosi_q <= txd(7);
        else
          cs_q <= not sel;                             -- S# changes between bytes only
        end if;
      end if;
      if run = '1' and ((FAULT /= 1 and k = 3 and n = 7) or (FAULT = 1 and lag = '1' and k = 0 and lagn = 7)) then
        rx_q <= (sh(6 downto 0) & miso);
      end if;
      if clr_ovr = '1' then ovr_q <= '0'; end if;
      if rst = '1' then
        run <= '0'; k <= (others => '0'); n <= (others => '0'); sck_q <= '0'; cs_q <= '1'; ovr_q <= '0'; lag <= '0';
        pre_n <= to_unsigned(PRE, 5) when FAULT /= 2 else (others => '0');
      end if;
    end if;
  end process;
  rxd  <= rx_q;
  busy <= run or (pre_n(4) or pre_n(3) or pre_n(2) or pre_n(1) or pre_n(0));
  ovr  <= ovr_q;
  sck  <= sck_q;
  cs_n <= cs_q;
  mosi <= mosi_q;
end architecture;
