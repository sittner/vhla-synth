-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_neorv32_bare: NEORV32's `neorv32_cpu` alone for the out-of-context synthesis (hdl/flash_cpu/README.md 3): the
-- options of fcpu_neorv32, its two bus ports as plain ports (no memory, no stub). No logic of ours.
library ieee;
use ieee.std_logic_1164.all;
library neorv32;
use neorv32.neorv32_package.all;

entity fcpu_neorv32_bare is
  generic (C : natural range 0 to 1 := 0; E : natural range 0 to 1 := 0);
  port (
    clk, rstn                 : in  std_logic;
    i_addr, d_addr, d_wdata   : out std_logic_vector(31 downto 0);
    d_ben                     : out std_logic_vector(3 downto 0);
    i_stb, d_stb, d_rw        : out std_logic;
    i_ack, i_err, d_ack, d_err : in std_logic;
    i_rdata, d_rdata          : in  std_logic_vector(31 downto 0)
  );
end entity;

architecture rtl of fcpu_neorv32_bare is
  signal ireq, dreq : bus_req_t;
  signal irsp, drsp : bus_rsp_t;
begin
  u_cpu : entity neorv32.neorv32_cpu
    generic map (RISCV_ISA_C => C = 1, RISCV_ISA_E => E = 1, CPU_FAST_SHIFT_EN => false, CPU_RF_ARCH_SEL => 1)
    port map (clk_i => clk, rstn_i => rstn, mtime_i => (others => '0'), trace_o => open, sleep_o => open,
              msi_i => '0', mei_i => '0', mti_i => '0', firq_i => (others => '0'), dbi_i => '0',
              fence_o => open, fenced_i => '1', ic_miss_i => '0', dc_miss_i => '0',
              ibus_req_o => ireq, ibus_rsp_i => irsp, dbus_req_o => dreq, dbus_rsp_i => drsp);
  i_addr  <= std_logic_vector(ireq.addr);
  i_stb   <= ireq.stb;
  irsp    <= (ack => i_ack, err => i_err, data => std_ulogic_vector(i_rdata));
  d_addr  <= std_logic_vector(dreq.addr);
  d_wdata <= std_logic_vector(dreq.data);
  d_ben   <= std_logic_vector(dreq.ben);
  d_stb   <= dreq.stb;
  d_rw    <= dreq.rw;
  drsp    <= (ack => d_ack, err => d_err, data => std_ulogic_vector(d_rdata));
end architecture;
