-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_fcpu_neorv32: the cycle bench for NEORV32 (hdl/flash_cpu/README.md 4): fcpu_neorv32 with the bench program
-- (fw/flash/bench) and fcpu_simdev; prints every mark as "MARK <value> <clock>" and stops at mark 9 or after LIMIT
-- clocks (a failure).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.env.all;

entity tb_fcpu_neorv32 is
  generic (C : natural range 0 to 1 := 0; E : natural range 0 to 1 := 0; WORDS : positive := 4096; PCM : boolean := false;
           LIMIT : natural := 3000000);
end entity;

architecture sim of tb_fcpu_neorv32 is
  signal clk : std_logic := '0';
  signal rstn, rst : std_logic := '0';
  signal io_req, io_we, io_ack, mark : std_logic;
  signal io_be : std_logic_vector(3 downto 0);
  signal io_addr, io_wdata, io_rdata, mark_val, clocks : std_logic_vector(31 downto 0);
begin
  clk <= not clk after 5.086 ns;
  rst <= not rstn;
  process
  begin
    for i in 1 to 4 loop wait until rising_edge(clk); end loop;
    rstn <= '1';
    wait;
  end process;
  u_dut : entity work.fcpu_neorv32
    generic map (C => C, E => E, WORDS => WORDS)
    port map (clk => clk, rstn => rstn, io_req => io_req, io_we => io_we, io_be => io_be, io_addr => io_addr,
              io_wdata => io_wdata, io_ack => io_ack, io_rdata => io_rdata);
  u_dev : entity work.fcpu_simdev
    generic map (PCM => PCM)
    port map (clk => clk, rst => rst, io_req => io_req, io_we => io_we, io_be => io_be, io_addr => io_addr,
              io_wdata => io_wdata, io_ack => io_ack, io_rdata => io_rdata, mark => mark, mark_val => mark_val,
              clocks => clocks);
  process (clk)
  begin
    if rising_edge(clk) then
      if mark = '1' then
        report "MARK " & integer'image(to_integer(unsigned(mark_val))) & " " &
               integer'image(to_integer(unsigned(clocks))) severity note;
        if mark_val(7 downto 0) = x"09" then
          finish;
        end if;
      end if;
      if to_integer(unsigned(clocks)) > LIMIT then
        report "LIMIT: no end mark" severity failure;
      end if;
    end if;
  end process;
end architecture;
