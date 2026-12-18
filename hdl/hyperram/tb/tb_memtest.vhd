-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_memtest: the board test's sequencer (board/memtest.vhd) on the unit `hyperram`, the behavioural I/O layer and
-- the device model, with the regions shrunk (hdl/hyperram/README.md 4.3). The UART is taken at the byte level: every
-- byte memtest sends is collected into lines, written to OUTF, and the run stops after the first PASS line (or two
-- passes with PASSES = 2). The judge is the host script's (tools/hrtest.py --file OUTF), so the script is tested too.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.hyperram_dev_mem.all;

entity tb_memtest is
  generic (OUTF : string := "memtest.log.txt"; PASSES : positive := 1; FAULT : natural := 0);
end entity;

architecture sim of tb_memtest is
  constant TCLK : time := 10172526 fs;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal done : boolean := false;
  signal pcm_req, pcm_valid, hy_req, hy_we, hy_valid, nv_req, nv_valid, ready, err : std_logic;
  signal pcm_addr : unsigned(18 downto 0);
  signal pcm_data, nv_rdata, id0, cr0rb : std_logic_vector(15 downto 0);
  signal hy_addr : unsigned(22 downto 0);
  signal hy_wdata, hy_rdata : std_logic_vector(7 downto 0);
  signal nv_addr : unsigned(21 downto 0);
  signal q_cs_n, q_rst_n, q_ck_en, q_dq_oe, q_rwds_oe, q_rwds_a, q_rwds_b : std_logic;
  signal q_dq_a, q_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal pin_ck, pin_cs_n, pin_rst_n, pin_rwds : std_logic;
  signal pin_dq : std_logic_vector(7 downto 0);
  signal tx_load, ok : std_logic;
  signal tx_busy : std_logic := '0';
  signal tx_data : std_logic_vector(7 downto 0);
begin
  clk <= not clk after TCLK / 2 when not done;

  u_hr : entity work.hyperram
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst, pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid,
              pcm_data => pcm_data, hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata, nv_req => nv_req, nv_addr => nv_addr,
              nv_valid => nv_valid, nv_rdata => nv_rdata, ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => q_cs_n, hr_rst_n => q_rst_n, hr_ck_en => q_ck_en, hr_dq_oe => q_dq_oe, hr_dq_a => q_dq_a,
              hr_dq_b => q_dq_b, hr_rwds_oe => q_rwds_oe, hr_rwds_a => q_rwds_a, hr_rwds_b => q_rwds_b,
              s_rwds => s_rwds, s_dq => s_dq);
  pins : entity work.hyperram_pins
    port map (clk => clk, hr_cs_n => q_cs_n, hr_rst_n => q_rst_n, hr_ck_en => q_ck_en, hr_dq_oe => q_dq_oe,
              hr_dq_a => q_dq_a, hr_dq_b => q_dq_b, hr_rwds_oe => q_rwds_oe, hr_rwds_a => q_rwds_a,
              hr_rwds_b => q_rwds_b, s_rwds => s_rwds, s_dq => s_dq, pin_ck => pin_ck, pin_cs_n => pin_cs_n,
              pin_rst_n => pin_rst_n, pin_dq => pin_dq, pin_rwds => pin_rwds);
  dev : entity work.hyperram_dev
    generic map (TX_PRE => 1.58 ns, ROW_STALL => 2)
    port map (cs_n => pin_cs_n, ck => pin_ck, reset_n => pin_rst_n, dq => pin_dq, rwds => pin_rwds);

  u_mt : entity work.memtest
    generic map (FILL_BYTES => 16#4000#, NV_WORDS => 16#2000#, PCM_WORDS => 16#1000#, MIX_CLOCKS => 20000,
                 MASK_BASE => 16#2000#, MASK_LEN => 16#800#, MIXN_BASE => 16#2800#, MIXN_LEN => 16#800#,
                 MIXC_BASE => 16#3800#, MIXC_LEN => 16#400#)
    port map (clk => clk, rst => rst, restart => '0', ready => ready, err_in => err, id0 => id0, cr0 => cr0rb,
              pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid, pcm_data => pcm_data,
              hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata, hy_valid => hy_valid,
              hy_rdata => hy_rdata, nv_req => nv_req, nv_addr => nv_addr, nv_valid => nv_valid, nv_rdata => nv_rdata,
              tx_load => tx_load, tx_data => tx_data, tx_busy => tx_busy, ok => ok);

  -- the UART at the byte level: busy for 4 clocks per byte
  process
    file f : text;
    variable l, o : line;
    variable n : natural := 0;
  begin
    file_open(f, OUTF, write_mode);
    for i in 1 to 4 loop wait until rising_edge(clk); end loop;
    rst <= '0';
    loop
      wait until rising_edge(clk);
      if tx_load = '1' then
        tx_busy <= '1';
        if tx_data = x"0A" then
          if l /= null and l'length >= 4 then
            if l(1 to 4) = "PASS" then n := n + 1; end if;
          end if;
          write(o, l.all); writeline(output, o);
          writeline(f, l);
        elsif tx_data /= x"0D" then
          write(l, character'val(to_integer(unsigned(tx_data))));
        end if;
        for i in 1 to 4 loop wait until rising_edge(clk); end loop;
        tx_busy <= '0';
      end if;
      exit when n = PASSES;
      exit when now > 200 ms;
    end loop;
    write(o, string'("tb_memtest: device ") & integer'image(dev_mem.violations) & " protocol violations");
    writeline(output, o);
    write(l, string'("DEVICE VIOLATIONS ") & integer'image(dev_mem.violations)); writeline(f, l);
    file_close(f);
    done <= true;
    wait;
  end process;
end architecture;
