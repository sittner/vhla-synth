-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- UART transmitter, 8N1, idle high. load is taken when busy = '0'.
library ieee;
use ieee.std_logic_1164.all;

entity uart_tx is
  generic (BIT_CLKS : positive := 3200);
  port (
    clk  : in  std_logic;
    load : in  std_logic;
    data : in  std_logic_vector(7 downto 0);
    busy : out std_logic;
    txd  : out std_logic
  );
end entity;

architecture rtl of uart_tx is
  signal sh   : std_logic_vector(9 downto 0) := (others => '1');  -- stop & data & start, LSB out first
  signal left : natural range 0 to 10 := 0;                       -- bits still to send
  signal cnt  : natural range 0 to BIT_CLKS - 1 := 0;
begin
  busy <= '0' when left = 0 else '1';
  txd  <= sh(0);

  process (clk)
  begin
    if rising_edge(clk) then
      if left = 0 then
        if load = '1' then
          sh   <= '1' & data & '0';
          left <= 10;
          cnt  <= BIT_CLKS - 1;
        end if;
      elsif cnt = 0 then
        sh   <= '1' & sh(9 downto 1);
        left <= left - 1;
        cnt  <= BIT_CLKS - 1;
      else
        cnt <= cnt - 1;
      end if;
    end if;
  end process;
end architecture;
