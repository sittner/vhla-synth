-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_simdev: what the cycle bench puts behind the core's io_* port (hdl/flash_cpu/README.md 4): the timing the
-- two inner loops see, nothing more. Synthesisable: no file access and no report here, the marks go out through ports.
--   SPI      the real SPI master `boot_spi` (hdl/boot/rtl, 33 clocks a byte, the preamble after reset); MISO a
--            counting pattern; R_SPI_DATA / R_SPI_CTRL as fw/flash/hw.h (auto mode: a read starts the next byte)
--   HyperRAM the window 8000 0000: the controller's timing of docs/system.md 6.3 / 7.8 on an idle bus. A read waits
--            for the controller (a write before it first), then answers 19 clocks (a single read: be /= 1111) or
--            20 clocks (a two-word read: be = 1111) after it started (7.8: request to answer 19 on an idle bus;
--            6.3: one more word one more clock). A write is taken into a one-entry buffer in the next clock when the
--            buffer is free (else the bus waits); the controller takes it when it is free, and is then busy
--            2 + 14 (single) or 2 + 15 (two-word) clocks (the arbiter's clocks and CS# fall to fall, 6.3). The data
--            read are the address (the compare sees equal images). With PCM = true the LA32's worst case is added:
--            two single reads (2 x 15 clocks) every 96 clocks (64 per 3 072-clock frame, 6.3), before the flash CPU.
--   others   every other address answers in the next clock (reads 0); R_TIMER counts clocks
--   marks    a write to R_MARK (FFFF F8FC, as fcpu_io) pulses mark with the value and the clock
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_simdev is
  generic (PCM : boolean := false);
  port (
    clk, rst  : in  std_logic;
    io_req    : in  std_logic;
    io_we     : in  std_logic;
    io_be     : in  std_logic_vector(3 downto 0);
    io_addr   : in  std_logic_vector(31 downto 0);
    io_wdata  : in  std_logic_vector(31 downto 0);
    io_ack    : out std_logic;
    io_rdata  : out std_logic_vector(31 downto 0);
    mark      : out std_logic;
    mark_val  : out std_logic_vector(31 downto 0);
    clocks    : out std_logic_vector(31 downto 0)
  );
end entity;

architecture sim of fcpu_simdev is
  signal now_c                    : unsigned(31 downto 0) := (others => '0');
  -- SPI
  signal s_start, s_busy, s_sel, s_auto, s_ovr, s_sck, s_cs, s_mosi, s_miso : std_logic := '0';
  signal s_txd, s_rxd             : std_logic_vector(7 downto 0);
  signal pat                      : unsigned(7 downto 0) := (others => '0');
  -- HyperRAM
  signal ctl                      : unsigned(7 downto 0) := (others => '0');   -- clocks until the controller is free
  signal wb_v                     : std_logic := '0';                          -- the write buffer holds a write
  signal wb_two                   : std_logic := '0';
  signal rd_v                     : std_logic := '0';                          -- a read waits or runs
  signal rd_run                   : std_logic := '0';
  signal rd_left                  : unsigned(7 downto 0) := (others => '0');
  signal wr_wait                  : std_logic := '0';                          -- a write waits for the buffer
  signal pcm_t                    : unsigned(6 downto 0) := (others => '0');
  signal pcm_due                  : std_logic := '0';
  signal hold_q                   : std_logic_vector(31 downto 0) := (others => '0');
  signal hold_two                 : std_logic := '0';
  signal ack, ack_hr              : std_logic := '0';
  signal rdata, rdata_hr          : std_logic_vector(31 downto 0) := (others => '0');
begin
  clocks <= std_logic_vector(now_c);

  u_spi : entity work.boot_spi
    port map (clk => clk, rst => rst, start => s_start, txd => s_txd, rxd => s_rxd, busy => s_busy, sel => s_sel,
              ovr => s_ovr, clr_ovr => '0', sck => s_sck, cs_n => s_cs, mosi => s_mosi, miso => s_miso);
  -- MISO: the bits of a counting byte, one per SCK rise
  process (clk)
  begin
    if rising_edge(clk) then
      if s_sck = '0' and s_start = '1' then
        pat <= pat + 1;
      end if;
    end if;
  end process;
  s_miso <= pat(0) xor s_sck;

  process (clk)
    variable hr, reg : boolean;
    variable o       : natural;
  begin
    if rising_edge(clk) then
      now_c   <= now_c + 1;
      s_start <= '0';
      ack     <= '0';
      mark    <= '0';
      ack_hr  <= '0';
      -- the PCM's two single reads every 96 clocks (first in the queue)
      if PCM then
        if pcm_t = 95 then pcm_t <= (others => '0'); pcm_due <= '1'; else pcm_t <= pcm_t + 1; end if;
      end if;
      if ctl /= 0 then ctl <= ctl - 1; end if;
      if rd_run = '1' then
        if rd_left = 1 then
          rd_run <= '0'; rd_v <= '0'; ack_hr <= '1'; rdata_hr <= hold_q;
        end if;
        rd_left <= rd_left - 1;
      end if;
      -- the controller starts the next transaction when it is free: the PCM, the buffered write, a read
      if ctl = 0 then
        if pcm_due = '1' then
          pcm_due <= '0'; ctl <= to_unsigned(30, 8);
        elsif wb_v = '1' then
          wb_v <= '0';
          if wb_two = '1' then ctl <= to_unsigned(17, 8); else ctl <= to_unsigned(16, 8); end if;
        elsif rd_v = '1' and rd_run = '0' then
          rd_run <= '1';
          if hold_two = '1' then rd_left <= to_unsigned(20, 8); ctl <= to_unsigned(16, 8);
          else rd_left <= to_unsigned(19, 8); ctl <= to_unsigned(15, 8); end if;
        end if;
      end if;
      -- a write waiting for the buffer
      if wr_wait = '1' and wb_v = '0' then
        wr_wait <= '0'; wb_v <= '1'; ack_hr <= '1';
      end if;
      if io_req = '1' then
        hr  := io_addr(31 downto 28) = x"8";
        reg := io_addr(31 downto 11) = (31 downto 11 => '1');
        o   := to_integer(unsigned(io_addr(10 downto 0)));
        if hr then
          hold_two <= '1' when io_be = "1111" else '0';
          if io_we = '1' then
            wb_two <= '1' when io_be = "1111" else '0';
            if wb_v = '0' then wb_v <= '1'; ack_hr <= '1'; else wr_wait <= '1'; end if;
          else
            rd_v <= '1'; hold_q <= io_addr;
          end if;
        else
          ack   <= '1';
          rdata <= (others => '0');
          if reg and o = 16#000# then                     -- R_SPI_DATA
            if io_we = '1' then
              s_txd <= io_wdata(7 downto 0); s_start <= '1';
            else
              rdata(7 downto 0) <= s_rxd;
              if s_auto = '1' then s_txd <= x"FF"; s_start <= '1'; end if;
            end if;
          elsif reg and o = 16#004# then                  -- R_SPI_CTRL
            if io_we = '1' then
              s_sel <= io_wdata(0); s_auto <= io_wdata(1);
            else
              rdata(31) <= s_busy; rdata(1) <= s_auto; rdata(0) <= s_sel;
            end if;
          elsif reg and o = 16#014# then                  -- R_TIMER
            rdata <= std_logic_vector(now_c);
          elsif reg and o = 16#018# then                  -- R_HR_STAT: ready
            rdata(0) <= '1';
          elsif reg and o = 16#0FC# and io_we = '1' then  -- the bench's mark (R_MARK)
            mark <= '1'; mark_val <= io_wdata;
          end if;
        end if;
      end if;
      if rst = '1' then
        ctl <= (others => '0'); wb_v <= '0'; rd_v <= '0'; rd_run <= '0'; wr_wait <= '0'; pcm_due <= '0';
        s_sel <= '0'; s_auto <= '0';
      end if;
    end if;
  end process;
  io_ack   <= ack or ack_hr;
  io_rdata <= rdata_hr when ack_hr = '1' else rdata;
end architecture;
