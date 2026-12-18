-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- UART receiver, 8N1. BIT_CLKS clock cycles per bit (100 MHz / 31 250 baud = 3 200).
-- rxd is synchronised with two flip-flops; a falling edge in idle starts a byte, the start bit is
-- checked half a bit later (a shorter low pulse is ignored), then every bit is sampled in its middle.
-- The byte is delivered (valid for one cycle) at the middle of the stop bit if that sample is high;
-- otherwise it is dropped and the receiver waits for the line to go high again (framing error).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity uart_rx is
  generic (BIT_CLKS : positive := 3200);
  port (
    clk   : in  std_logic;
    rxd   : in  std_logic;
    data  : out std_logic_vector(7 downto 0);
    valid : out std_logic
  );
end entity;

architecture rtl of uart_rx is
  signal s1, s2   : std_logic := '1';                 -- synchroniser
  type state_t is (IDLE, START, BITS, STOP, WAIT_HIGH);
  signal state    : state_t := IDLE;
  signal cnt      : natural range 0 to BIT_CLKS - 1 := 0;
  signal nbit     : natural range 0 to 7 := 0;
  signal sh       : std_logic_vector(7 downto 0) := (others => '0');
  attribute ASYNC_REG : string;
  attribute ASYNC_REG of s1, s2 : signal is "TRUE";
begin
  process (clk)
  begin
    if rising_edge(clk) then
      s1    <= rxd;
      s2    <= s1;
      valid <= '0';
      case state is
        when IDLE =>
          if s2 = '0' then
            cnt   <= BIT_CLKS / 2 - 1;
            state <= START;
          end if;
        when START =>                                  -- middle of the start bit
          if cnt = 0 then
            if s2 = '0' then
              cnt   <= BIT_CLKS - 1;
              nbit  <= 0;
              state <= BITS;
            else
              state <= IDLE;                           -- glitch, not a start bit
            end if;
          else
            cnt <= cnt - 1;
          end if;
        when BITS =>                                   -- middle of data bit nbit, LSB first
          if cnt = 0 then
            sh  <= s2 & sh(7 downto 1);
            cnt <= BIT_CLKS - 1;
            if nbit = 7 then
              state <= STOP;
            else
              nbit <= nbit + 1;
            end if;
          else
            cnt <= cnt - 1;
          end if;
        when STOP =>                                   -- middle of the stop bit
          if cnt = 0 then
            if s2 = '1' then
              data  <= sh;
              valid <= '1';
              state <= IDLE;
            else
              state <= WAIT_HIGH;
            end if;
          else
            cnt <= cnt - 1;
          end if;
        when WAIT_HIGH =>
          if s2 = '1' then
            state <= IDLE;
          end if;
      end case;
    end if;
  end process;
end architecture;
