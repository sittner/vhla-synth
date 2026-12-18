-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_dbus: the data side of the flash CPU's bus (the "bus stub" of the cycle benches, README 4): a request
-- (one clock: d_req with d_addr, d_we, d_be, d_wdata) goes to the program RAM's port B (addresses below 1000 0000H;
-- answered in the next clock) or out as one I/O request (io_req for one clock with the registered address, data and
-- byte enables; the answer io_ack for one clock with io_rdata), which the hardware around the core (the SPI master,
-- the HyperRAM port, the registers of fw/flash/hw.h) gives. d_ack is one clock.
-- In the cycle benches' synthesis the io_* signals are the wrapper's ports (nothing behind them is counted).
library ieee;
use ieee.std_logic_1164.all;

entity fcpu_dbus is
  port (
    clk, rst : in  std_logic;
    d_req    : in  std_logic;
    d_we     : in  std_logic;
    d_be     : in  std_logic_vector(3 downto 0);
    d_addr   : in  std_logic_vector(31 downto 0);
    d_wdata  : in  std_logic_vector(31 downto 0);
    d_ack    : out std_logic;
    d_rdata  : out std_logic_vector(31 downto 0);
    -- the program RAM's port B
    m_addr   : out std_logic_vector(31 downto 0);
    m_we     : out std_logic_vector(3 downto 0);
    m_wdata  : out std_logic_vector(31 downto 0);
    m_rdata  : in  std_logic_vector(31 downto 0);
    -- the I/O side
    io_req   : out std_logic;
    io_we    : out std_logic;
    io_be    : out std_logic_vector(3 downto 0);
    io_addr  : out std_logic_vector(31 downto 0);
    io_wdata : out std_logic_vector(31 downto 0);
    io_ack   : in  std_logic;
    io_rdata : in  std_logic_vector(31 downto 0)
  );
end entity;

architecture rtl of fcpu_dbus is
  signal mem_q, req_q : std_logic := '0';
begin
  m_addr  <= d_addr;
  m_wdata <= d_wdata;
  m_we    <= d_be when d_req = '1' and d_we = '1' and d_addr(31 downto 28) = x"0" else "0000";
  process (clk)
  begin
    if rising_edge(clk) then
      mem_q  <= d_req and not (d_addr(31) or d_addr(30) or d_addr(29) or d_addr(28));
      req_q  <= d_req and (d_addr(31) or d_addr(30) or d_addr(29) or d_addr(28));
      if d_req = '1' then
        io_addr  <= d_addr;
        io_we    <= d_we;
        io_be    <= d_be;
        io_wdata <= d_wdata;
      end if;
      if rst = '1' then mem_q <= '0'; req_q <= '0'; end if;
    end if;
  end process;
  io_req  <= req_q;
  d_ack   <= mem_q or io_ack;
  d_rdata <= m_rdata when mem_q = '1' else io_rdata;
end architecture;
