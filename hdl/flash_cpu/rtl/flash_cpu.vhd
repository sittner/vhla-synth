-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- flash_cpu: the flash CPU of docs/system.md 7.4.2 as one block: the core with its 12 KiB program RAM and the data
-- bus stub (fcpu_neorv32: NEORV32 RV32IC, the program fw/flash in the RAM's initial contents) and the hardware around
-- it (fcpu_io: the SPI master with the address gate and the CRC32 unit, the HyperRAM client, the ports into the mask
-- ROM's and the EPROM's block RAMs, the timer, the two write counters, the card base and register, the settings, the
-- main CPU's hold and reboot, the power-fail input, the command channel with its page buffer). Reset only by the
-- configuration (`rst`): "done" does not reset it. The register map is fw/flash/hw.h; the ports are
-- hdl/flash_cpu/README.md 6.1: the names and meanings of stage1_core's fc_* group, boot, the SPI pins,
-- the power-fail input, the failure bit and the benches' ports.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity flash_cpu is
  generic (
    WORDS : positive := 3072;                          -- the program RAM: 12 KiB
    FILT  : positive := 98304;                         -- the power-fail filter: 1 ms
    N2_WR : boolean  := true;                          -- a word store is one two-word write (else two one-word writes)
    PRE   : natural  := 8                              -- boot_spi's preamble (SCK periods with S# high)
  );
  port (
    clk, rst   : in  std_logic;
    boot       : in  std_logic;                        -- the main CPU in boot mode (the gate; R_MAIN bit 2)
    spi_sck, spi_cs_n, spi_mosi : out std_logic;       -- the configuration flash
    spi_miso   : in  std_logic;
    -- the HyperRAM's third port (hyperram_arb nv_*, stage1_core fc_nv_*)
    fc_nv_req, fc_nv_we, fc_nv_n2 : out std_logic;
    fc_nv_addr : out unsigned(21 downto 0);
    fc_nv_wdata : out std_logic_vector(31 downto 0);
    fc_nv_be   : out std_logic_vector(3 downto 0);
    fc_nv_ack, fc_nv_valid : in std_logic;
    fc_nv_rdata : in std_logic_vector(15 downto 0);
    fc_hr_ready : in std_logic;                        -- R_HR_STAT
    -- the mask ROM's second port (upd78312_core mrom_*: one write per H, the word read at an H without a write)
    fc_mrom_we : out std_logic;
    fc_mrom_wa : out unsigned(12 downto 0);
    fc_mrom_wd : out std_logic_vector(7 downto 0);
    fc_mrom_ra : out unsigned(12 downto 0);
    fc_mrom_rq : in  std_logic_vector(15 downto 0);    -- bits 7-0 the even byte
    fc_mrom_h  : in  std_logic;
    -- mem_eprom's port B (writes below 2000H dropped there and here)
    fc_ep_a    : out unsigned(15 downto 0);
    fc_ep_we   : out std_logic;
    fc_ep_d    : out std_logic_vector(7 downto 0);
    fc_ep_q    : in  std_logic_vector(7 downto 0);
    -- the command channel FC10-FC1F (d550_bus's strobes, one clock behind the bus cycle)
    fc_chan_a  : in  unsigned(3 downto 0);
    fc_chan_wr, fc_chan_rd : in std_logic;
    fc_wdata   : in  std_logic_vector(7 downto 0);
    fc_chan_rdata : out std_logic_vector(7 downto 0);
    -- the card, the settings, the main CPU
    fc_card_base : out unsigned(5 downto 0);           -- R_CARD_BASE
    fc_card_mnt, fc_card_wrt : out std_logic;          -- R_CARD_REG
    fc_settings : out std_logic_vector(7 downto 0);    -- R_SETTINGS (FC09)
    fc_reboot  : out std_logic;                        -- R_MAIN's pulse into the boot ROM
    fc_hold    : out std_logic;                        -- R_MAIN bit 0: the main CPU held in reset
    fc_cnt_tone, fc_cnt_card : in std_logic;           -- the store strobes (R_CNT_TONE, R_CNT_CARD)
    pfail_n    : in  std_logic;                        -- J2-18 (1 = supply good)
    failure    : out std_logic;                        -- STATUS bit 4 (part C: the LED's blink)
    mark       : out std_logic;                        -- R_MARK (the benches; open in the instrument)
    mark_val   : out std_logic_vector(31 downto 0);
    cnt_rd     : out std_logic_vector(1 downto 0);     -- a read of the write counters: tone (0), card (1) (the benches' gap)
    ram_we     : out std_logic_vector(3 downto 0);     -- the core's stores into its RAM (the stack watch: benches)
    ram_a      : out std_logic_vector(15 downto 0)
  );
end entity;

architecture rtl of flash_cpu is
  signal rstn, io_req, io_we, io_ack : std_logic;
  signal io_be : std_logic_vector(3 downto 0);
  signal io_addr, io_wdata, io_rdata : std_logic_vector(31 downto 0);
  signal mrom_wd : unsigned(7 downto 0);
begin
  rstn <= not rst;
  u_core : entity work.fcpu_neorv32
    generic map (C => 1, E => 0, WORDS => WORDS)
    port map (clk => clk, rstn => rstn, io_req => io_req, io_we => io_we, io_be => io_be, io_addr => io_addr,
              io_wdata => io_wdata, io_ack => io_ack, io_rdata => io_rdata, ram_we => ram_we, ram_a => ram_a);
  u_io : entity work.fcpu_io
    generic map (FILT => FILT, N2_WR => N2_WR, PRE => PRE)
    port map (clk => clk, rst => rst, io_req => io_req, io_we => io_we, io_be => io_be, io_addr => io_addr,
              io_wdata => io_wdata, io_ack => io_ack, io_rdata => io_rdata, boot => boot,
              spi_sck => spi_sck, spi_cs_n => spi_cs_n, spi_mosi => spi_mosi, spi_miso => spi_miso,
              nv_req => fc_nv_req, nv_we => fc_nv_we, nv_n2 => fc_nv_n2, nv_addr => fc_nv_addr,
              nv_wdata => fc_nv_wdata, nv_be => fc_nv_be, nv_ack => fc_nv_ack, nv_valid => fc_nv_valid,
              nv_rdata => fc_nv_rdata, hy_ready => fc_hr_ready,
              mrom_we => fc_mrom_we, mrom_wa => fc_mrom_wa, mrom_wd => mrom_wd, mrom_ra => fc_mrom_ra,
              mrom_rq => unsigned(fc_mrom_rq), mrom_h => fc_mrom_h, ep_we => fc_ep_we, ep_a => fc_ep_a,
              ep_wd => fc_ep_d, ep_q => fc_ep_q,
              st_tone => fc_cnt_tone, st_card => fc_cnt_card, card_base => fc_card_base, card_mnt => fc_card_mnt,
              card_wrt => fc_card_wrt, settings => fc_settings, main_hold => fc_hold,
              main_reboot => fc_reboot, pfail_n => pfail_n, mc_a => fc_chan_a, mc_wr => fc_chan_wr,
              mc_rd => fc_chan_rd, mc_wdata => fc_wdata, mc_rdata => fc_chan_rdata, failure => failure, mark => mark,
              mark_val => mark_val, cnt_rd => cnt_rd);
  fc_mrom_wd <= std_logic_vector(mrom_wd);
end architecture;
