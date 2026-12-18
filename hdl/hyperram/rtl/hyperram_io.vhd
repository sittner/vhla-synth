-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_io: the HyperRAM's pins on the XC7S25 (hdl/hyperram/README.md 3.3): the only part with vendor primitives,
-- instantiated by d550_top (docs/system.md 7.2) and by the board test. All outputs leave from the I/O tiles:
--   CS#, RESET#   ODDR on clk, D1 = D2 (an output register: the pin is the core's register one clock later)
--   CK            ODDR on clk, D1 = ck_en, D2 = 0: high in the first half of the clock behind the core's cycle
--   DQ, RWDS      ODDR on clk270 (clk delayed by about 3/4 period), D1 = byte A, D2 = byte B: byte A from 1/4 period
--                 before CK rises to 1/4 after, byte B around CK's fall (centre aligned, tIS / tIH = 1 ns, p. 39);
--                 the tristate the same way, switched off half a clock after the last byte
--   DQ, RWDS in   ISERDESE2 NETWORKING, DDR, 6 : 1 on clk3x (3 x clk, both edges: six samples per clock, every
--                 T / 6 = 1.695 ns), CLKDIV = clk; sample 0 of a clock the earliest (s_rwds, s_dq)
-- The 3 x clock and clk270 come from the same MMCM as clk (aligned phases).
library ieee;
use ieee.std_logic_1164.all;
library unisim;
use unisim.vcomponents.all;

entity hyperram_io is
  port (
    clk, clk270, clk3x : in std_logic;
    rst        : in  std_logic;                        -- the ISERDESs' reset (synchronous to clk)
    hr_cs_n    : in  std_logic;
    hr_rst_n   : in  std_logic;
    hr_ck_en   : in  std_logic;
    hr_dq_oe   : in  std_logic;
    hr_dq_a    : in  std_logic_vector(7 downto 0);
    hr_dq_b    : in  std_logic_vector(7 downto 0);
    hr_rwds_oe : in  std_logic;
    hr_rwds_a  : in  std_logic;
    hr_rwds_b  : in  std_logic;
    s_rwds     : out std_logic_vector(5 downto 0);
    s_dq       : out std_logic_vector(47 downto 0);
    -- pins
    pin_ck      : out   std_logic;
    pin_cs_n    : out   std_logic;
    pin_rst_n : out   std_logic;
    pin_dq      : inout std_logic_vector(7 downto 0);
    pin_rwds    : inout std_logic
  );
end entity;

architecture xilinx of hyperram_io is
  signal dq_o, dq_t, dq_i : std_logic_vector(8 downto 0);  -- 0 - 7 DQ, 8 RWDS
  signal a9, b9 : std_logic_vector(8 downto 0);
  signal t1_n, t2_n : std_logic_vector(8 downto 0);
  signal dq_oe_d, rwds_oe_d : std_logic := '0';
  type q_t is array (0 to 8) of std_logic_vector(5 downto 0);
  signal q : q_t;
begin
  o_cs : ODDR generic map (DDR_CLK_EDGE => "SAME_EDGE", INIT => '1', SRTYPE => "SYNC")
    port map (Q => pin_cs_n, C => clk, CE => '1', D1 => hr_cs_n, D2 => hr_cs_n, R => '0', S => '0');
  o_rst : ODDR generic map (DDR_CLK_EDGE => "SAME_EDGE", INIT => '0', SRTYPE => "SYNC")
    port map (Q => pin_rst_n, C => clk, CE => '1', D1 => hr_rst_n, D2 => hr_rst_n, R => '0', S => '0');
  o_ck : ODDR generic map (DDR_CLK_EDGE => "SAME_EDGE", INIT => '0', SRTYPE => "SYNC")
    port map (Q => pin_ck, C => clk, CE => '1', D1 => hr_ck_en, D2 => '0', R => '0', S => '0');

  a9 <= hr_rwds_a & hr_dq_a;
  b9 <= hr_rwds_b & hr_dq_b;
  -- the tristates: on from the first half of a driven clock, off only in the second half of the clock behind the
  -- last driven one (the last byte B keeps its hold time against CK's fall: README 3.3)
  t1_n <= (8 => not (hr_rwds_oe or rwds_oe_d), others => not (hr_dq_oe or dq_oe_d));
  t2_n <= (8 => not hr_rwds_oe, others => not hr_dq_oe);
  process (clk)
  begin
    if rising_edge(clk) then
      dq_oe_d <= hr_dq_oe; rwds_oe_d <= hr_rwds_oe;
    end if;
  end process;

  g : for i in 0 to 8 generate
    o_d : ODDR generic map (DDR_CLK_EDGE => "SAME_EDGE", INIT => '0', SRTYPE => "SYNC")
      port map (Q => dq_o(i), C => clk270, CE => '1', D1 => a9(i), D2 => b9(i), R => '0', S => '0');
    o_t : ODDR generic map (DDR_CLK_EDGE => "SAME_EDGE", INIT => '1', SRTYPE => "SYNC")
      port map (Q => dq_t(i), C => clk270, CE => '1', D1 => t1_n(i), D2 => t2_n(i), R => '0', S => '0');
    i_s : ISERDESE2
      generic map (DATA_RATE => "DDR", DATA_WIDTH => 6, INTERFACE_TYPE => "NETWORKING", IOBDELAY => "NONE",
                   NUM_CE => 1, SERDES_MODE => "MASTER", OFB_USED => "FALSE", DYN_CLKDIV_INV_EN => "FALSE",
                   DYN_CLK_INV_EN => "FALSE", IS_CLKB_INVERTED => '1')
      port map (O => open, Q1 => q(i)(0), Q2 => q(i)(1), Q3 => q(i)(2), Q4 => q(i)(3), Q5 => q(i)(4), Q6 => q(i)(5),
                Q7 => open, Q8 => open, SHIFTOUT1 => open, SHIFTOUT2 => open,
                BITSLIP => '0', CE1 => '1', CE2 => '1', CLK => clk3x, CLKB => clk3x, CLKDIV => clk, CLKDIVP => '0',
                D => dq_i(i), DDLY => '0', DYNCLKDIVSEL => '0', DYNCLKSEL => '0', OCLK => '0', OCLKB => '0',
                OFB => '0', RST => rst, SHIFTIN1 => '0', SHIFTIN2 => '0');
  end generate;

  g_dq : for i in 0 to 7 generate
    b : IOBUF port map (O => dq_i(i), IO => pin_dq(i), I => dq_o(i), T => dq_t(i));
  end generate;
  b_rw : IOBUF port map (O => dq_i(8), IO => pin_rwds, I => dq_o(8), T => dq_t(8));

  -- Q6 is the first of the six bits received, Q1 the last (UG471, ISERDESE2 bit order; checked by the xsim bench)
  g_s : for k in 0 to 5 generate
    s_rwds(k) <= q(8)(5 - k);
    g_b : for i in 0 to 7 generate
      s_dq(8 * k + i) <= q(i)(5 - k);
    end generate;
  end generate;
end architecture;
