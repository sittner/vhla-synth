-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_pins: a behavioural stand-in for hyperram_io (the vendor primitives) in the GHDL benches
-- (hdl/hyperram/README.md 2.1). Same core-side ports; it does in time what the primitives do:
--   CS#, RESET#: an output register on clk (pin = the core's register one clock later);
--   CK: an ODDR on clk, D1 = ck_en, D2 = 0 (high in the first half of the clock behind the core's cycle);
--   DQ, RWDS out: ODDRs on clk270 (the clock delayed by 3/4 of a period), D1 = byte A, D2 = byte B, the tristate the
--   same way: each byte centred on its CK edge;
--   DQ, RWDS in: sampled at the six edges of the 3 x clock (every T / 6 from the clk edge), one clock's six samples
--   handed to the core RX_DLY clocks after the clock in which they were taken (an ISERDESE2, 6 : 1, DDR).
-- Pin delays: T_OUT clock to pad for every output plus a skew per pin (fixed, from SEED, within +- SKEW_OUT), T_IN
-- pad to sampling flip-flop plus a skew per input within +- SKEW_IN. The board's traces are in T_OUT / T_IN.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;

entity hyperram_pins is
  generic (
    TCLK     : time := 10172527 fs;    -- 98.304 MHz
    RX_DLY   : positive := 3;
    T_OUT    : time := 4.0 ns;
    SKEW_OUT : time := 0.2 ns;
    T_IN     : time := 1.2 ns;
    SKEW_IN  : time := 0.15 ns;
    SEED     : positive := 5
  );
  port (
    clk        : in  std_logic;
    hr_cs_n    : in  std_logic;
    hr_rst_n   : in  std_logic;
    hr_ck_en   : in  std_logic;
    hr_dq_oe   : in  std_logic;
    hr_dq_a    : in  std_logic_vector(7 downto 0);
    hr_dq_b    : in  std_logic_vector(7 downto 0);
    hr_rwds_oe : in  std_logic;
    hr_rwds_a  : in  std_logic;
    hr_rwds_b  : in  std_logic;
    s_rwds     : out std_logic_vector(5 downto 0) := (others => '0');
    s_dq       : out std_logic_vector(47 downto 0) := (others => '0');
    -- pins
    pin_ck     : out   std_logic := '0';
    pin_cs_n   : out   std_logic := '1';
    pin_rst_n  : out   std_logic := '0';
    pin_dq     : inout std_logic_vector(7 downto 0) := (others => 'Z');
    pin_rwds   : inout std_logic := 'Z'
  );
end entity;

architecture beh of hyperram_pins is
  type tarr is array (0 to 9) of time;
  -- per-pin skews: 0 - 7 DQ, 8 RWDS, 9 CK (outputs); the same indices for the inputs
  impure function skews(seed_v : positive; span : time) return tarr is
    variable s1, s2 : positive := seed_v;
    variable r : real;
    variable t : tarr;
  begin
    for i in t'range loop
      uniform(s1, s2, r);
      t(i) := span * (2.0 * r - 1.0);
    end loop;
    return t;
  end function;
  constant SO : tarr := skews(SEED, SKEW_OUT);
  constant SI : tarr := skews(SEED + 17, SKEW_IN);

  signal dq_in : std_logic_vector(7 downto 0);
  signal rw_in : std_logic;
begin
  -- CS#, RESET#, CK
  process (clk)
  begin
    if rising_edge(clk) then
      pin_cs_n  <= transport hr_cs_n after T_OUT;
      pin_rst_n <= transport hr_rst_n after T_OUT;
      if hr_ck_en = '1' then
        pin_ck <= transport '1' after T_OUT + SO(9);
        pin_ck <= transport '0' after T_OUT + SO(9) + TCLK / 2;
      end if;
    end if;
  end process;

  -- DQ / RWDS out: captured at clk270 (3/4 T behind clk), A for half a period, then B
  process
    variable a, b : std_logic_vector(7 downto 0);
    variable oe, ra, rb, roe : std_logic;
    variable oe_d, roe_d : std_logic := '0';
  begin
    wait until rising_edge(clk);
    wait for 3 * TCLK / 4;                             -- clk270's edge: the core's register of this cycle
    a := hr_dq_a; b := hr_dq_b; oe := hr_dq_oe; ra := hr_rwds_a; rb := hr_rwds_b; roe := hr_rwds_oe;
    for i in 0 to 7 loop
      if oe = '1' then
        pin_dq(i) <= transport a(i) after T_OUT + SO(i);
        pin_dq(i) <= transport b(i) after TCLK / 2 + T_OUT + SO(i);
      elsif oe_d = '1' then
        pin_dq(i) <= transport 'Z' after TCLK / 2 + T_OUT + SO(i);
      else
        pin_dq(i) <= transport 'Z' after T_OUT + SO(i);
      end if;
    end loop;
    if roe = '1' then
      pin_rwds <= transport ra after T_OUT + SO(8);
      pin_rwds <= transport rb after TCLK / 2 + T_OUT + SO(8);
    elsif roe_d = '1' then
      pin_rwds <= transport 'Z' after TCLK / 2 + T_OUT + SO(8);   -- off half a clock late (hyperram_io)
    else
      pin_rwds <= transport 'Z' after T_OUT + SO(8);
    end if;
    oe_d := oe; roe_d := roe;
  end process;

  -- the inputs as the sampling flip-flops see them
  g_in : for i in 0 to 7 generate
    dq_in(i) <= transport to_x01(pin_dq(i)) after T_IN + SI(i);
  end generate;
  rw_in <= transport to_x01(pin_rwds) after T_IN + SI(8);

  -- six samples per clock, handed over RX_DLY clocks later
  process
    type win_t is record r : std_logic_vector(5 downto 0); d : std_logic_vector(47 downto 0); end record;
    type hist_t is array (0 to RX_DLY) of win_t;
    variable h : hist_t := (others => ((others => '0'), (others => '0')));
    variable w : win_t;
  begin
    wait until rising_edge(clk);
    -- the window of the clock that just ended is complete: hand over the one RX_DLY - 1 edges older
    s_rwds <= h(RX_DLY - 1).r; s_dq <= h(RX_DLY - 1).d;
    for k in 0 to 5 loop
      w.r(k) := rw_in;
      w.d(8 * k + 7 downto 8 * k) := dq_in;
      if k < 5 then wait for TCLK / 6; end if;
    end loop;
    -- (the next edge comes TCLK / 6 later)
    h(1 to RX_DLY) := h(0 to RX_DLY - 1);
    h(0) := w;
  end process;
end architecture;
