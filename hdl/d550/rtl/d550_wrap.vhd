-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- d550_wrap: d550_bus, d550_ga and d550_card joined, the unit the synthesis figure is taken of (gate 5). The memories,
-- the LA32, the chorus, the boot devices, the flash CPU (its command channel, its card register and card base, its
-- write counters' strobes) and the HyperRAM controller are outside: their ports are the wrapper's (d550_bus's LA32
-- offset la32_a and chorus address cho_a out: the top level takes them from here and forms no address of its own).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.d550_pkg.all;

entity d550_wrap is
  generic (BUS_FAULT : natural := 0);                  -- d550_bus's planted faults
  port (
    clk, rst, boot, xtal_ce, step_ce, frame_sync : in std_logic;
    state_ce   : in  std_logic;                        -- the CPU core's S (d550_bus's hold register)
    bus_a      : in  unsigned(15 downto 0);
    bus_as, bus_we, bus_rd, bus_wr : in std_logic;
    bus_dout   : in  std_logic_vector(7 downto 0);
    bus_din    : out std_logic_vector(7 downto 0);
    bus_wait   : out std_logic;
    p0         : in  std_logic_vector(7 downto 0);
    pm0_4      : in  std_logic;
    ea_n       : out std_logic;
    addr       : out unsigned(15 downto 0);
    wdata      : out std_logic_vector(7 downto 0);
    eprom_a    : out unsigned(15 downto 0);
    boot_a     : out unsigned(12 downto 0);
    bdev_a     : out unsigned(3 downto 0);
    eprom_rdata, boot_rdata, work_rdata, la32_rdata, cho_rdata, bdev_rdata : in std_logic_vector(7 downto 0);
    work_we, la32_we, la32_re, cho_cs, cho_wr, cho_rd, bdev_wr, bdev_rd : out std_logic;
    la32_a     : out unsigned(8 downto 0);             -- d550_bus's LA32 offset (A & 3F) | ((A >> 8) & 7) << 6
    cho_a      : out unsigned(2 downto 0);             -- d550_bus's chorus address A2-A0
    chan_a     : out unsigned(3 downto 0);             -- the command channel FC10-FC1F (7.4.2)
    chan_wr, chan_rd : out std_logic;
    chan_rdata : in  std_logic_vector(7 downto 0);
    xt_sel     : in  std_logic;
    xt_rdata   : in  std_logic_vector(7 downto 0);
    card_mounted, card_writable : in std_logic;        -- the flash CPU's card register (FC0A's bits)
    card_base  : in  unsigned(5 downto 0);             -- the flash CPU's card base
    hy_req, hy_we : out std_logic;
    hy_addr    : out unsigned(22 downto 0);
    hy_wdata   : out std_logic_vector(7 downto 0);
    hy_valid   : in  std_logic;
    hy_rdata   : in  std_logic_vector(7 downto 0);
    dirty_tone, dirty_card : out std_logic;
    cnt_tone, cnt_card : out std_logic;                -- the flash CPU's write counters' strobes (7.4.2)
    int2_n     : out std_logic;
    rv_wr      : out std_logic;
    rv_step    : out unsigned(6 downto 0);
    rv_word1, rv_word2 : out std_logic_vector(13 downto 0);
    lcd_d      : out std_logic_vector(7 downto 0);
    lcd_rs, lcd_e : out std_logic;
    key_scan   : out std_logic_vector(4 downto 0);
    key_ld_n, key_clk : out std_logic;
    key_q      : in  std_logic
  );
end entity;

architecture rtl of d550_wrap is
  signal ga_a : unsigned(8 downto 0);
  signal ga_wr, ga_rd, ga_smp : std_logic;
  signal ga_rdata, card_status, wd : std_logic_vector(7 downto 0);
  signal card_bank : unsigned(2 downto 0);
  signal card_a : unsigned(15 downto 0);
  signal card_is_st, card_hy_rd, card_hy_wr : std_logic;
  signal card_b : unsigned(5 downto 0);
  signal dbg : d550_ga_dbg_t;
begin
  bus0 : entity work.d550_bus
    generic map (FAULT => BUS_FAULT)
    port map (clk => clk, rst => rst, boot => boot, state_ce => state_ce, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we,
              bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din, bus_wait => bus_wait, p0 => p0, pm0_4 => pm0_4,
              ea_n => ea_n, sel => open, addr => addr, wdata => wd, rd_stb => open, wr_stb => open,
              eprom_a => eprom_a, eprom_rd => open, eprom_rdata => eprom_rdata, boot_a => boot_a, boot_rdata => boot_rdata,
              work_a => open, work_we => work_we, work_rdata => work_rdata,
              la32_a => la32_a, la32_we => la32_we, la32_re => la32_re, la32_rdata => la32_rdata,
              cho_cs => cho_cs, cho_wr => cho_wr, cho_rd => cho_rd, cho_a => cho_a, cho_rdata => cho_rdata,
              ga_a => ga_a, ga_wr => ga_wr, ga_rd => ga_rd, ga_rdata => ga_rdata, ga_smp => ga_smp,
              bdev_a => bdev_a, bdev_wr => bdev_wr, bdev_rd => bdev_rd, bdev_rdata => bdev_rdata,
              chan_a => chan_a, chan_wr => chan_wr, chan_rd => chan_rd, chan_rdata => chan_rdata,
              xt_sel => xt_sel, xt_rdata => xt_rdata,
              card_bank => card_bank, card_a => card_a, card_is_st => card_is_st, card_hy_rd => card_hy_rd,
              card_hy_wr => card_hy_wr, card_status => card_status, card_base => card_b,
              hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata, hy_valid => hy_valid,
              hy_rdata => hy_rdata, dirty_tone => dirty_tone, dirty_card => dirty_card, cnt_tone => cnt_tone,
              cnt_card => cnt_card);
  wdata <= wd;

  card0 : entity work.d550_card
    port map (mounted => card_mounted, writable => card_writable, base_in => card_base,
              bank => card_bank, a => card_a, is_status => card_is_st, hy_rd => card_hy_rd, hy_wr => card_hy_wr,
              base => card_b, status => card_status);

  ga0 : entity work.d550_ga
    port map (clk => clk, rst => rst, xtal_ce => xtal_ce, step_ce => step_ce, frame_sync => frame_sync,
              cpu_wr => ga_wr, cpu_rd => ga_rd, cpu_smp => ga_smp, cpu_a => ga_a, cpu_din => wd, cpu_dout => ga_rdata, int2_n => int2_n,
              rv_wr => rv_wr, rv_step => rv_step, rv_word1 => rv_word1, rv_word2 => rv_word2,
              lcd_d => lcd_d, lcd_rs => lcd_rs, lcd_e => lcd_e, key_scan => key_scan,
              key_ld_n => key_ld_n, key_clk => key_clk, key_q => key_q, dbg => dbg);
end architecture;
