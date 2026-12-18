-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_hr: the flash CPU's HyperRAM client (docs/system.md 7.4.2 "hardware": "the flash CPU's HyperRAM port"; 7.8:
-- the arbiter's third client, lowest priority; fw/flash/hw.h: the window 8000 0000, 8 MiB).
--   a load   byte / half-word: one single-word read; word: one two-word read (n2). The bus waits for the answer.
--   a store  byte (the word with one byte enabled) / half-word: one single-word write; word: one two-word write, or two
--            single-word writes with N2_WR = false. Posted: the store goes into a one-entry buffer and the bus goes on
--            at once; a store while the buffer is full waits for it to empty.
--   order    one request open at a time (7.8): a load waits until the buffered store was taken (`nv_ack`), so a load
--            behind a store reads what the store wrote.
-- The port to the arbiter (part B's fc_nv_* port: hdl/flash_cpu/README.md 6.1): `nv_req` one
-- clock with the operands held until `nv_ack`; word address `nv_addr` (byte address bits 22-1); `nv_n2` two words
-- (`nv_addr`, `nv_addr` + 1); `nv_wdata` the first word in bits 15-0, the even byte in bits 7-0; `nv_be` bit k = byte
-- k of `nv_wdata`; `nv_ack` one clock when the controller took the request (a write is then done: the controller
-- keeps the order of its jobs); a read's words come on `nv_valid` / `nv_rdata` (even byte in bits 7-0), one or two.
-- The CPU side: `req` one clock with the byte offset `a` (bits 22-0), `we`, `be` (the core's byte enables of the
-- word at a(22-2)), `wdata` (the core's word, aligned); `ack` one clock with `rdata` (aligned: the byte or half-word
-- in its lane, as the core expects).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_hr is
  generic (N2_WR : boolean := true);
  port (
    clk, rst  : in  std_logic;
    req       : in  std_logic;
    we        : in  std_logic;
    be        : in  std_logic_vector(3 downto 0);
    a         : in  unsigned(22 downto 0);
    wdata     : in  std_logic_vector(31 downto 0);
    ack       : out std_logic;
    rdata     : out std_logic_vector(31 downto 0);
    nv_req    : out std_logic;
    nv_we     : out std_logic;
    nv_n2     : out std_logic;
    nv_addr   : out unsigned(21 downto 0);
    nv_wdata  : out std_logic_vector(31 downto 0);
    nv_be     : out std_logic_vector(3 downto 0);
    nv_ack    : in  std_logic;
    nv_valid  : in  std_logic;
    nv_rdata  : in  std_logic_vector(15 downto 0)
  );
end entity;

architecture rtl of fcpu_hr is
  -- the write buffer
  signal wb_v, wb_out : std_logic := '0';               -- holds a store / its request is out
  signal wb_n2 : std_logic := '0';
  signal wb_a  : unsigned(21 downto 0) := (others => '0');
  signal wb_d  : std_logic_vector(31 downto 0) := (others => '0');
  signal wb_be : std_logic_vector(3 downto 0) := "0000";
  -- the CPU's request waiting (a store for the buffer, a load for the buffer to empty)
  signal pend, pend_we : std_logic := '0';
  -- a read
  type rst_t is (RS_IDLE, RS_ACK, RS_W0, RS_W1);
  signal rs : rst_t := RS_IDLE;
  signal r_n2 : std_logic := '0';
  signal r_a  : unsigned(21 downto 0) := (others => '0');
  signal w0_q : std_logic_vector(15 downto 0) := (others => '0');
  signal req_q, we_q : std_logic := '0';
  signal o_req, o_we, o_n2 : std_logic := '0';
  signal o_a  : unsigned(21 downto 0) := (others => '0');
  signal o_d  : std_logic_vector(31 downto 0) := (others => '0');
  signal o_be : std_logic_vector(3 downto 0) := "0000";
  signal ack_q : std_logic := '0';
  signal rd_q : std_logic_vector(31 downto 0) := (others => '0');
begin
  process (clk)
    variable take_st, take_ld : boolean;
    variable wa : unsigned(21 downto 0);
    variable d16 : std_logic_vector(15 downto 0);
    variable b2 : std_logic_vector(1 downto 0);
  begin
    if rising_edge(clk) then
      ack_q <= '0';
      o_req <= '0';
      if req = '1' then pend <= '1'; pend_we <= we; end if;
      take_st := (req = '1' and we = '1') or (pend = '1' and pend_we = '1');
      take_ld := (req = '1' and we = '0') or (pend = '1' and pend_we = '0');
      -- the buffered store's request, and its end
      if wb_out = '1' and nv_ack = '1' then
        if N2_WR or wb_n2 = '0' then
          wb_v <= '0'; wb_out <= '0';
        else                                             -- the second word of a split two-word write
          wb_n2 <= '0'; wb_a <= wb_a + 1; wb_d <= x"0000" & wb_d(31 downto 16); wb_be <= "00" & wb_be(3 downto 2);
          wb_out <= '0';
        end if;
      elsif wb_v = '1' and wb_out = '0' and rs = RS_IDLE then
        o_req <= '1'; o_we <= '1'; o_a <= wb_a; o_d <= wb_d; o_be <= wb_be;
        o_n2 <= wb_n2 when N2_WR else '0';
        wb_out <= '1';
      end if;
      -- a store into the buffer
      if take_st and wb_v = '0' then
        wa := a(22 downto 1);
        if be = "1111" then
          wb_n2 <= '1'; wb_d <= wdata; wb_be <= "1111";
        else
          if a(1) = '0' then d16 := wdata(15 downto 0); b2 := be(1 downto 0);
          else d16 := wdata(31 downto 16); b2 := be(3 downto 2); end if;
          wb_n2 <= '0'; wb_d <= x"0000" & d16; wb_be <= "00" & b2;
        end if;
        wb_a <= wa(21 downto 1) & '0' when be = "1111" else wa;
        wb_v <= '1';
        pend <= '0'; ack_q <= '1';
      end if;
      -- a load: when no store is buffered
      case rs is
        when RS_IDLE =>
          if take_ld and wb_v = '0' then
            r_n2 <= '1' when be = "1111" else '0';
            wa := a(22 downto 1);
            if be = "1111" then wa(0) := '0'; end if;
            o_req <= '1'; o_we <= '0'; o_a <= wa; o_be <= be; o_n2 <= '1' when be = "1111" else '0';
            rs <= RS_ACK; pend <= '0';
          end if;
        when RS_ACK =>
          if nv_ack = '1' then rs <= RS_W0; end if;
          if nv_valid = '1' then                         -- (an answer in the ack's clock is taken too)
            w0_q <= nv_rdata;
            if r_n2 = '1' then rs <= RS_W1; else rs <= RS_IDLE; ack_q <= '1'; rd_q <= nv_rdata & nv_rdata; end if;
          end if;
        when RS_W0 =>
          if nv_valid = '1' then
            w0_q <= nv_rdata;
            if r_n2 = '1' then rs <= RS_W1; else rs <= RS_IDLE; ack_q <= '1'; rd_q <= nv_rdata & nv_rdata; end if;
          end if;
        when RS_W1 =>
          if nv_valid = '1' then
            rs <= RS_IDLE; ack_q <= '1'; rd_q <= nv_rdata & w0_q;
          end if;
      end case;
      if rst = '1' then
        wb_v <= '0'; wb_out <= '0'; pend <= '0'; rs <= RS_IDLE; ack_q <= '0'; o_req <= '0';
      end if;
    end if;
  end process;
  ack      <= ack_q;
  rdata    <= rd_q;
  nv_req   <= o_req;
  nv_we    <= o_we;
  nv_n2    <= o_n2;
  nv_addr  <= o_a;
  nv_wdata <= o_d;
  nv_be    <= o_be;
end architecture;
