-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_neorv32: NEORV32 (hdl/ext/neorv32, v1.13.9, BSD-3-Clause; not edited) as the flash CPU: the bare
-- `neorv32_cpu` (no processor top, no peripherals, no caches), the program RAM (fcpu_mem: instruction fetch on port
-- A, data on port B) and the data bus stub (fcpu_dbus). Options as hdl/flash_cpu/README.md 2 lists them: RV32I with
-- C / E by generic, Zicsr (part of the core), no counters, no M, no PMP, no debug, the serial shifter, the register
-- file style 0 (the core's default). No interrupt input is driven.
library ieee;
use ieee.std_logic_1164.all;
library neorv32;
use neorv32.neorv32_package.all;

entity fcpu_neorv32 is
  generic (
    C     : natural range 0 to 1 := 0;   -- 1: the C extension (integer generics: Vivado's -generic)
    E     : natural range 0 to 1 := 0;   -- 1: RV32E
    WORDS : positive := 4096
  );
  port (
    clk, rstn : in  std_logic;
    io_req    : out std_logic;
    io_we     : out std_logic;
    io_be     : out std_logic_vector(3 downto 0);
    io_addr   : out std_logic_vector(31 downto 0);
    io_wdata  : out std_logic_vector(31 downto 0);
    io_ack    : in  std_logic;
    io_rdata  : in  std_logic_vector(31 downto 0);
    -- the core's stores into its RAM (the benches' stack watch; open in the instrument: nothing behind it is built)
    ram_we    : out std_logic_vector(3 downto 0);
    ram_a     : out std_logic_vector(15 downto 0)
  );
end entity;

architecture rtl of fcpu_neorv32 is
  signal ireq, dreq : bus_req_t;
  signal irsp, drsp : bus_rsp_t;
  signal iack_q, rst : std_logic := '0';
  signal a_rdata, m_addr, m_wdata, m_rdata, d_rdata : std_logic_vector(31 downto 0);
  signal m_we : std_logic_vector(3 downto 0);
  signal d_ack : std_logic;
  signal fence : std_ulogic_vector(2 downto 0);
begin
  rst <= not rstn;

  u_cpu : entity neorv32.neorv32_cpu
    generic map (
      RISCV_ISA_C       => C = 1,
      RISCV_ISA_E       => E = 1,
      CPU_FAST_SHIFT_EN => false,
      CPU_RF_ARCH_SEL   => 1
    )
    port map (
      clk_i      => clk,
      rstn_i     => rstn,
      mtime_i    => (others => '0'),
      trace_o    => open,
      sleep_o    => open,
      msi_i      => '0',
      mei_i      => '0',
      mti_i      => '0',
      firq_i     => (others => '0'),
      dbi_i      => '0',
      fence_o    => fence,
      fenced_i   => '1',
      ic_miss_i  => '0',
      dc_miss_i  => '0',
      ibus_req_o => ireq,
      ibus_rsp_i => irsp,
      dbus_req_o => dreq,
      dbus_rsp_i => drsp
    );

  -- instruction port: the program RAM's port A, answered in the next clock
  process (clk)
  begin
    if rising_edge(clk) then
      iack_q <= ireq.stb and rstn;
    end if;
  end process;
  irsp.ack  <= iack_q;
  irsp.err  <= '0';
  irsp.data <= std_ulogic_vector(a_rdata);

  u_mem : entity work.fcpu_mem
    generic map (WORDS => WORDS)
    port map (clk => clk, a_addr => std_logic_vector(ireq.addr), a_rdata => a_rdata,
              b_addr => m_addr, b_we => m_we, b_wdata => m_wdata, b_rdata => m_rdata);

  u_bus : entity work.fcpu_dbus
    port map (clk => clk, rst => rst,
              d_req => dreq.stb, d_we => dreq.rw, d_be => std_logic_vector(dreq.ben),
              d_addr => std_logic_vector(dreq.addr), d_wdata => std_logic_vector(dreq.data),
              d_ack => d_ack, d_rdata => d_rdata,
              m_addr => m_addr, m_we => m_we, m_wdata => m_wdata, m_rdata => m_rdata,
              io_req => io_req, io_we => io_we, io_be => io_be, io_addr => io_addr, io_wdata => io_wdata,
              io_ack => io_ack, io_rdata => io_rdata);
  ram_we    <= m_we;
  ram_a     <= m_addr(15 downto 0);
  drsp.ack  <= d_ack;
  drsp.err  <= '0';
  drsp.data <= std_ulogic_vector(d_rdata);
end architecture;
