-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_spi: the flash CPU's SPI master (docs/system.md 7.4.2 "hardware"; fw/flash/hw.h R_SPI_DATA / R_SPI_CTRL) with
-- the address gate of 7.4.1, around the boot block's byte engine `boot_spi` (hdl/boot/rtl, used unchanged: 33 clocks
-- a byte, mode 0, the preamble after rst, S# taken only between bytes).
--
-- The registers (fcpu_io gives the strobes):
--   data write  shift the byte out, one in; a write while busy is not taken and sets overrun
--   data read   the byte shifted in (rxd); in auto mode the read starts the next byte (MOSI FFH)
--   ctrl write  bit 0 select (S# low; applied between bytes), bit 1 auto; clears overrun
--   status      busy (also during a gate's two clocks below), overrun, refused, auto, select
--
-- The address gate (7.4.1), on the bytes after the select bit goes 0 -> 1 (a new selection; S# stays high until the
-- gate has passed its first byte):
--   CMD   the byte started is the command: 03 05 06 04 9F 70 50 pass (S# low for it), 02 / D8 pass and go to ADDR,
--         anything else is refused (S# stays high)
--   ADDR  the byte started is a PP / SE's second byte (address bits 23-16): 30-7F pass, 20-2B pass while `boot` = 1;
--         anything else is refused: S# rises before the byte is shifted (the flash drops a PP / SE whose address is
--         incomplete: both data sheets)
--   PASS  every byte with S# low until the select bit is cleared; REFUSED: S# high until the next selection
-- A refusal sets `refused` until the next selection. The gate decides on the byte written, before it is shifted:
-- the byte of a CMD / ADDR decision starts two clocks after its write (clock 1: S# set as decided, boot_spi idle;
-- clock 2: the start), so S# has its value before the byte's first SCK; busy is shown from the write on. A refused
-- byte is still shifted (S# high: the flash ignores it), so the program's timing is the same either way.
-- FAULT (planted faults, the gate's bench): 1 the second byte not checked (every PP / SE address passes);
-- 2 a refused address byte shifted with S# low; 3 `boot` ignored (20-2B never pass).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_spi is
  generic (PRE : natural := 8; FAULT : natural := 0);
  port (
    clk, rst  : in  std_logic;
    boot      : in  std_logic;
    wr_data   : in  std_logic;                         -- one clock: a data write (wdata)
    rd_data   : in  std_logic;                         -- one clock: a data read (starts the next byte in auto mode)
    wr_ctrl   : in  std_logic;                         -- one clock: a control write (wdata bits 1-0)
    wdata     : in  std_logic_vector(7 downto 0);
    rxd       : out std_logic_vector(7 downto 0);
    busy      : out std_logic;
    ovr       : out std_logic;
    refused   : out std_logic;
    sel       : out std_logic;
    auto      : out std_logic;
    sck, cs_n, mosi : out std_logic;
    miso      : in  std_logic
  );
end entity;

architecture rtl of fcpu_spi is
  type gst_t is (G_IDLE, G_CMD, G_ADDR, G_PASS, G_REF);
  signal gst     : gst_t := G_IDLE;
  signal sel_q, auto_q, ref_q, ovr_q : std_logic := '0';
  signal csel    : std_logic := '0';                   -- S# low asked of boot_spi (between bytes)
  signal p1, p2  : std_logic := '0';                   -- a decided byte: clock 1 (S# set), clock 2 (its start)
  signal ptxd    : std_logic_vector(7 downto 0) := x"FF";
  signal s_start, s_busy, s_ovr, s_clr : std_logic;
  signal s_txd   : std_logic_vector(7 downto 0);
  signal req     : std_logic;                          -- a start asked for in this clock
  signal rbyte   : std_logic_vector(7 downto 0);
  signal bsy     : std_logic;
  signal dec     : std_logic;                          -- the gate decides on the next byte (CMD, ADDR)

  function cmd_ok(b : std_logic_vector(7 downto 0)) return boolean is
  begin
    case b is
      when x"03" | x"05" | x"06" | x"04" | x"9F" | x"70" | x"50" | x"02" | x"D8" => return true;
      when others => return false;
    end case;
  end function;
  function addr_ok(b : std_logic_vector(7 downto 0); bt : std_logic) return boolean is
    variable u : unsigned(7 downto 0);
  begin
    u := unsigned(b);
    if FAULT = 1 then return true; end if;
    return (u >= 16#30# and u <= 16#7F#) or (bt = '1' and FAULT /= 3 and u >= 16#20# and u <= 16#2B#);
  end function;
begin
  u_spi : entity work.boot_spi
    generic map (PRE => PRE)
    port map (clk => clk, rst => rst, start => s_start, txd => s_txd, rxd => rxd, busy => s_busy, sel => csel,
              ovr => s_ovr, clr_ovr => s_clr, sck => sck, cs_n => cs_n, mosi => mosi, miso => miso);

  bsy   <= s_busy or p1 or p2;
  req   <= wr_data or (rd_data and auto_q);
  rbyte <= wdata when wr_data = '1' else x"FF";
  -- a start straight through (no decision: IDLE, PASS, REFUSED), or the decided byte two clocks late
  dec     <= '1' when gst = G_CMD or gst = G_ADDR else '0';
  s_start <= p2 or (req and not bsy and not dec);
  s_txd   <= ptxd when p2 = '1' else rbyte;
  s_clr   <= wr_ctrl;

  process (clk)
    variable ok : boolean;
  begin
    if rising_edge(clk) then
      p2 <= p1;
      p1 <= '0';
      if wr_ctrl = '1' then
        sel_q <= wdata(0); auto_q <= wdata(1); ovr_q <= '0';
        if wdata(0) = '0' then
          gst <= G_IDLE; csel <= '0';
        elsif sel_q = '0' then                           -- a new selection: the gate waits for the command
          gst <= G_CMD; csel <= '0'; ref_q <= '0';
        end if;
      end if;
      if req = '1' then
        if bsy = '1' then
          ovr_q <= '1';                                  -- not taken (boot_spi never sees it)
        elsif gst = G_CMD then
          ok := cmd_ok(rbyte);
          p1 <= '1'; ptxd <= rbyte;
          if not ok then gst <= G_REF; ref_q <= '1'; csel <= '0';
          elsif rbyte = x"02" or rbyte = x"D8" then gst <= G_ADDR; csel <= '1';
          else gst <= G_PASS; csel <= '1'; end if;
        elsif gst = G_ADDR then
          ok := addr_ok(rbyte, boot);
          p1 <= '1'; ptxd <= rbyte;
          if ok then gst <= G_PASS;
          else
            gst <= G_REF; ref_q <= '1';
            if FAULT /= 2 then csel <= '0'; end if;
          end if;
        end if;
      end if;
      if rst = '1' then
        gst <= G_IDLE; sel_q <= '0'; auto_q <= '0'; ref_q <= '0'; ovr_q <= '0'; csel <= '0'; p1 <= '0'; p2 <= '0';
      end if;
    end if;
  end process;

  busy    <= bsy;
  ovr     <= ovr_q;
  refused <= ref_q;
  sel     <= sel_q;
  auto    <= auto_q;
end architecture;
