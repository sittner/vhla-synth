-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- boot: the boot block of docs/system.md 7.2 / 7.4 (hdl/boot/README.md): the boot ROM (our own 78K/3 program, the
-- only code in the bitstream: package boot_rom_pkg, generated from build/boot/boot.bin), the boot devices FC00-FC0F
-- that stay with the main CPU (7.4, changed: every flash access is the flash CPU's, 7.4.2; the SPI master,
-- the CRC32 unit, the load window and its registers went with it), the done register and boot mode itself.
--
-- Registers (boot mode only; CPU side through d550_bus: bdev_a = A - FC00H, the strobes behind the cycle; reads are a
-- function of bdev_a and the registers, held by d550_bus's hold register):
--   FC06    bits 1-0 the LEDs D14, C14 (1 = on) while boot = 1; bits 7-4 the boot ROM's state (hdl/boot/README.md 5)
--   FC07 W  A5H: done (boot := 0, one done pulse: the board's /RESET of docs/system.md 7.1 step 3); reads 00H
--   FC08 R  bit 0 the HyperRAM controller has initialised the device
--   FC09 R  the settings (7.4.1, 7.5) as the flash CPU set them (its settings register, fw/flash/hw.h R_SETTINGS)
--   FC0A R  the card register as the flash CPU set it: bit 1 mounted, bit 0 writable (R_CARD_REG)
--   FC00-FC05, FC0B-FC0F read FFH; writes other than FC06 / FC07 are dropped
-- Boot mode starts with the configuration (rst) and again with the flash CPU's reboot pulse (7.4.2: LOADER, the
-- power-fail input high again; fw/flash/hw.h MAIN_REBOOT), which also clears FC06; done ends it.
-- FAULT 11 (hdl/boot/README.md 7): the boot ROM built with BOOTFAULT = 1 (BOOTROM_F1: the flash CPU's RESULT ignored).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.boot_rom_pkg.all;

entity boot is
  generic (FAULT : natural := 0);
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;                        -- the configuration's reset only (7.1 step 1)
    -- d550_bus
    boot_a     : in  unsigned(12 downto 0);
    boot_rdata : out std_logic_vector(7 downto 0);
    bdev_a     : in  unsigned(3 downto 0);
    bdev_wr    : in  std_logic;
    wdata      : in  std_logic_vector(7 downto 0);
    bdev_rdata : out std_logic_vector(7 downto 0);
    -- the flash CPU
    reboot     : in  std_logic;                        -- one clock: the main CPU back into the boot ROM
    settings   : in  std_logic_vector(7 downto 0);     -- its settings register (FC09)
    card_mnt   : in  std_logic;                        -- its card register (FC0A)
    card_wrt   : in  std_logic;
    -- the system
    boot       : out std_logic;                        -- boot mode (7.1 step 2)
    done       : out std_logic;                        -- one clock: FC07 = A5H written
    hy_ready   : in  std_logic;
    leds       : out std_logic_vector(1 downto 0);     -- D14, C14
    status     : out std_logic_vector(3 downto 0)      -- FC06 bits 7-4
  );
end entity;

architecture rtl of boot is
  constant RSZ : natural := BOOTROM'length;
  signal rom_q : std_logic_vector(7 downto 0) := (others => '0');
  signal boot_q : std_logic := '1';
  signal done_q : std_logic := '0';
  signal led_q  : std_logic_vector(1 downto 0) := "00";
  signal st_q   : std_logic_vector(3 downto 0) := (others => '0');
begin
  -- the boot ROM: one registered read port at d550_bus's latched address (mirrored through 0000-1FFF)
  process (clk)
  begin
    if rising_edge(clk) then
      if FAULT = 11 then
        rom_q <= BOOTROM_F1(to_integer(boot_a) mod RSZ);
      else
        rom_q <= BOOTROM(to_integer(boot_a) mod RSZ);
      end if;
    end if;
  end process;
  boot_rdata <= rom_q;

  process (clk)
  begin
    if rising_edge(clk) then
      done_q <= '0';
      if bdev_wr = '1' then
        case to_integer(bdev_a) is
          when 6 => led_q <= wdata(1 downto 0); st_q <= wdata(7 downto 4);
          when 7 =>
            if wdata = x"A5" and boot_q = '1' then boot_q <= '0'; done_q <= '1'; end if;
          when others => null;
        end case;
      end if;
      if rst = '1' or reboot = '1' then
        boot_q <= '1'; done_q <= '0'; led_q <= "00"; st_q <= (others => '0');
      end if;
    end if;
  end process;

  with to_integer(bdev_a) select bdev_rdata <=
    st_q & "00" & led_q                             when 6,
    x"00"                                           when 7,
    "0000000" & hy_ready                            when 8,
    settings                                        when 9,
    "000000" & card_mnt & card_wrt                  when 10,
    x"FF"                                           when others;

  boot   <= boot_q;
  done   <= done_q;
  leds   <= led_q;
  status <= st_q;
end architecture;
