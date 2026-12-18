-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- d550_bus: the decode of docs/system.md 7.6 (what IC21b, IC18, IC20 and the decode / address-latch halves of IC28
-- did), without the multiplexed bus. One clock, no clock enable needed (it follows the CPU's bus signals), synchronous
-- reset. hdl/d550/README.md 1.2 has the cycle's shape.
--
-- Per external cycle: the target is decoded from the live address; in every clock with bus_rd or bus_wr high the
-- address, the target and the mapped addresses are taken (a_q ...), with bus_wr also the data; a read strobe in the
-- clock after bus_rd falls, a write strobe in the clock after bus_wr falls (the rising /RD, /WR edge of the original,
-- 7.3.1), each with the latched address and one target. The read multiplexer is a function of the latched target
-- and the targets' data (combinational there: 7.3.1); the HyperRAM byte is held from its valid.
-- HyperRAM: a read is requested at the edge behind the address strobe's first clock (bus_as, bus_we = 0), a write at
-- the edge behind its first bus_wr clock, with the data (7.6, 7.8); with a stored write of the tone RAM (banks 0 / 1)
-- or the card (banks 2 / 3, mounted and writable) the store strobe of its window (cnt_tone, cnt_card: one clock, the
-- clock of the request, before the controller can take the write) for the flash CPU's write counters (7.4.2). The client port is a byte port: the byte address and
-- the data byte; the controller forms the 16-bit word and its byte enable (7.8). A read raises bus_wait (the register
-- wt_q, set with the read's request, cleared at the edge at which hy_valid loads the byte into hyd): the CPU core
-- inserts wait states while it is high at the S in front of the cycle's last state (hdl/upd78312/README.md 4.5). Writes
-- are buffered (ha, hd), never waited (README 1.2, hdl/upd78312/README.md 4.5); no other target raises bus_wait.
-- The read data the core takes is held (din_q, README 1.2 item 2): loaded from the read multiplexer at every S
-- (state_ce) while bus_rd is high, so the byte is the one the target gave at the S that starts the cycle's last state,
-- whatever the target does after it (the gate array's report flags change at any clock); ga_smp marks that load for
-- the gate array (its read clears the report the CPU saw: README 1.2).
-- Boot mode (boot = 1, docs/system.md 7.4, 7.6): /EA forced low; 0000-1FFF the boot ROM; FC00-FC0F the boot
-- devices. 8000-BFFF are the banks in both modes (the load window went with the flash CPU, 7.4).
-- The command channel (7.4.2): FC10-FC1F in both modes (chan_a = A - FC10H; a read's side effects act on chan_rd,
-- after the core took the byte).
-- The card window (bank 2 / 3, mounted): HyperRAM 200000H + card_base x 8000H + P0.6 x 4000H + (A & 3FFF) (6.2).
-- FAULT (planted faults, hdl/boot/README.md): 1 the hold register removed (bus_din the multiplexer itself); 2 /EA not
-- forced low in boot mode; 3 the card window's address without the card base (card 0's).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.d550_pkg.all;

entity d550_bus is
  generic (FAULT : natural := 0);
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    boot       : in  std_logic;                        -- boot mode (7.1, 7.4)
    state_ce   : in  std_logic := '1';                 -- the core's S enable (hold register; '1': every clock)
    -- CPU (README 1.2)
    bus_a      : in  unsigned(15 downto 0);
    bus_as     : in  std_logic;                        -- the address strobe (S of T2 to H of T2)
    bus_we     : in  std_logic;
    bus_rd     : in  std_logic;
    bus_wr     : in  std_logic;
    bus_dout   : in  std_logic_vector(7 downto 0);
    bus_din    : out std_logic_vector(7 downto 0);
    bus_wait   : out std_logic;                        -- a HyperRAM read's byte is not there yet (README 1.2)
    p0        : in  std_logic_vector(7 downto 0);     -- the P0 latch: P0.4 /EA net, P0.5-7 bank
    pm0_4      : in  std_logic;                        -- PM0.4: 0 = P0.4 is an output
    ea_n       : out std_logic;
    -- the cycle as latched (valid from the cycle's second clock to its strobe)
    sel        : out target_t;
    addr       : out unsigned(15 downto 0);
    wdata      : out std_logic_vector(7 downto 0);
    rd_stb     : out std_logic;
    wr_stb     : out std_logic;
    -- targets
    eprom_a    : out unsigned(15 downto 0);            -- mem_eprom 2000-FFFF
    eprom_rd   : out std_logic;
    eprom_rdata: in  std_logic_vector(7 downto 0);
    boot_a     : out unsigned(12 downto 0);
    boot_rdata : in  std_logic_vector(7 downto 0);
    work_a     : out unsigned(12 downto 0);
    work_we    : out std_logic;
    work_rdata : in  std_logic_vector(7 downto 0);
    la32_a     : out unsigned(8 downto 0);             -- (A & 3F) | ((A >> 8) & 7) << 6
    la32_we    : out std_logic;
    la32_re    : out std_logic;
    la32_rdata : in  std_logic_vector(7 downto 0);
    cho_cs     : out std_logic;
    cho_wr     : out std_logic;
    cho_rd     : out std_logic;
    cho_a      : out unsigned(2 downto 0);
    cho_rdata  : in  std_logic_vector(7 downto 0);
    ga_a       : out unsigned(8 downto 0);             -- the offset in F800-F9FF
    ga_wr      : out std_logic;
    ga_rd      : out std_logic;
    ga_rdata   : in  std_logic_vector(7 downto 0);
    ga_smp     : out std_logic;                        -- the hold register loads the gate array's byte (an S)
    -- boot mode: the boot devices
    bdev_a     : out unsigned(3 downto 0);             -- A - FC00H (boot mode)
    bdev_wr    : out std_logic;
    bdev_rd    : out std_logic;
    bdev_rdata : in  std_logic_vector(7 downto 0);
    -- the command channel (7.4.2), both modes
    chan_a     : out unsigned(3 downto 0);             -- A - FC10H
    chan_wr    : out std_logic;
    chan_rd    : out std_logic;                        -- a read ended (its side effects: BUFPTR, "loader requested")
    chan_rdata : in  std_logic_vector(7 downto 0) := (others => '1');
    -- a device outside the decode (stage 1's test registers, dbg_if): its live select and its byte
    xt_sel     : in  std_logic := '0';
    xt_rdata   : in  std_logic_vector(7 downto 0) := (others => '1');
    -- d550_card (its decode of the live address)
    card_bank  : out unsigned(2 downto 0);
    card_a     : out unsigned(15 downto 0);
    card_is_st : in  std_logic;
    card_hy_rd : in  std_logic;
    card_hy_wr : in  std_logic;
    card_status: in  std_logic_vector(7 downto 0);
    card_base  : in  unsigned(5 downto 0) := (others => '0');   -- the mounted card's index (6.2)
    -- HyperRAM client (7.8)
    hy_req     : out std_logic;
    hy_we      : out std_logic;
    hy_addr    : out unsigned(22 downto 0);
    hy_wdata   : out std_logic_vector(7 downto 0);
    hy_valid   : in  std_logic;
    hy_rdata   : in  std_logic_vector(7 downto 0);
    -- a byte stored into the tone RAM / the card image (one clock, with the write strobe: the debug port's record)
    dirty_tone : out std_logic;
    dirty_card : out std_logic;
    -- the same stores for the flash CPU's write counters (one clock, the HyperRAM write's request: 7.4.2)
    cnt_tone   : out std_logic;
    cnt_card   : out std_logic
  );
end entity;

architecture rtl of d550_bus is
  -- the decode of one address (7.6)
  type dec_t is record
    tgt   : target_t;
    hya   : unsigned(22 downto 0);   -- HyperRAM byte address
    hyw   : std_logic;               -- a write to it is stored
    kind  : std_logic_vector(1 downto 0);  -- "01" tone RAM, "10" card (dirty), "00" other
    epa   : unsigned(15 downto 0);   -- mem_eprom address
  end record;

  signal bank  : unsigned(2 downto 0);
  signal ea_ni : std_logic;
  signal d     : dec_t;

  signal rd_q, wr_q, as_q, wt_q : std_logic := '0';
  signal a_q   : unsigned(15 downto 0) := (others => '0');
  signal sel_q : target_t := T_NONE;
  signal epa_q : unsigned(15 downto 0) := (others => '0');
  signal knd_q : std_logic_vector(1 downto 0) := "00";
  signal wd_q  : std_logic_vector(7 downto 0) := (others => '0');
  signal rds, wrs : std_logic := '0';
  signal dt, dc   : std_logic := '0';
  signal ct, cc   : std_logic := '0';
  signal hq, hw   : std_logic := '0';
  signal ha    : unsigned(22 downto 0) := (others => '0');
  signal hd    : std_logic_vector(7 downto 0) := (others => '0');
  signal hyd   : std_logic_vector(7 downto 0) := (others => '1');
  signal rmux  : std_logic_vector(7 downto 0);
  signal din_q : std_logic_vector(7 downto 0) := (others => '1');
begin
  bank  <= p0(5) & p0(7) & p0(6);                    -- bank = P0.5 * 4 + P0.7 * 2 + P0.6 (3.2)
  ea_ni <= '0' when boot = '1' and FAULT /= 2 else p0(4) when pm0_4 = '0' else '1';   -- the P0.4 net with R40 (3.2)
  ea_n  <= ea_ni;
  card_bank <= bank;
  card_a    <= bus_a;

  dec : process (all)
    variable v : dec_t;
    variable a : unsigned(15 downto 0);
    variable cb : unsigned(5 downto 0);
  begin
    a := bus_a;
    v.tgt := T_NONE; v.hya := (others => '0'); v.hyw := '0'; v.kind := "00"; v.epa := a;
    cb := card_base when FAULT /= 3 else (others => '0');
    if a < x"2000" then
      if ea_ni = '0' then                              -- /EA high: the mask ROM, no external cycle (T_NONE)
        if boot = '1' then
          v.tgt := T_BOOT;
        else                                           -- the EPROM's own low 8 KiB (the L.A. chip test, 3.2)
          v.tgt := T_HYPER; v.hya := to_unsigned(16#110000#, 23) + a;
        end if;
      end if;
    elsif a < x"8000" then
      v.tgt := T_EPROM;
    elsif a < x"C000" then
      case to_integer(bank) is
        when 0 | 1 =>                                  -- tone RAM
          v.tgt := T_HYPER; v.hyw := '1'; v.kind := "01";
          v.hya := to_unsigned(16#100000#, 23) + (bank(0) & a(13 downto 0));
        when 2 | 3 =>                                  -- card n: 200000H + n x 8000H (6.2)
          if card_is_st = '1' then
            v.tgt := T_CARDST;
          elsif card_hy_rd = '1' then
            v.tgt := T_HYPER; v.hyw := card_hy_wr; v.kind := "10";
            v.hya := "01" & cb & bank(0) & a(13 downto 0);
          end if;
        when 4 | 5 =>                                  -- EPROM 8000-BFFF
          v.tgt := T_EPROM; v.epa := "10" & a(13 downto 0);
        when others =>                                 -- EPROM C000-FFFF
          v.tgt := T_EPROM; v.epa := "11" & a(13 downto 0);
      end case;
    elsif a < x"E000" then
      v.tgt := T_WORK;
    elsif a < x"E800" then
      v.tgt := T_LA32;
    elsif a >= x"F000" and a <= x"F007" then
      v.tgt := T_CHORUS;
    elsif (a >= x"F800" and a <= x"F804") or (a >= x"F840" and a <= x"F87F") or a = x"F93F" or a = x"F97F"
          or a = x"F9BF" then
      v.tgt := T_GA;
    elsif boot = '1' and a(15 downto 4) = x"FC0" then
      v.tgt := T_BDEV;
    elsif a(15 downto 4) = x"FC1" then                 -- the command channel, both modes
      v.tgt := T_CHAN;
    end if;                                            -- the rest of E800-FFFF: none (FFB0-FFBF included)
    if v.tgt = T_NONE and xt_sel = '1' then
      v.tgt := T_EXT;
    end if;
    d <= v;
  end process;

  process (clk)
  begin
    if rising_edge(clk) then
      rds <= rd_q and not bus_rd;
      wrs <= wr_q and not bus_wr;
      dt  <= '0'; dc <= '0'; hq <= '0'; ct <= '0'; cc <= '0';
      if wr_q = '1' and bus_wr = '0' and sel_q = T_HYPER then
        dt <= knd_q(0); dc <= knd_q(1);
      end if;
      if bus_rd = '1' or bus_wr = '1' then
        a_q <= bus_a; sel_q <= d.tgt; epa_q <= d.epa;
        knd_q <= d.kind when d.hyw = '1' else "00";
      end if;
      if bus_wr = '1' then
        wd_q <= bus_dout;
      end if;
      -- HyperRAM: a read at the address strobe's first clock, a write at the first bus_wr clock (only if it is stored)
      if d.tgt = T_HYPER and ((bus_as = '1' and as_q = '0' and bus_we = '0') or
                              (bus_wr = '1' and wr_q = '0' and d.hyw = '1')) then
        hq <= '1'; hw <= bus_wr; ha <= d.hya; hd <= bus_dout;
        if bus_wr = '1' then                           -- a stored write: its window's store strobe
          ct <= d.kind(0); cc <= d.kind(1);
        end if;
      end if;
      -- the read's wait: from its request to the edge that takes its byte
      if d.tgt = T_HYPER and bus_as = '1' and as_q = '0' and bus_we = '0' then
        wt_q <= '1';
      elsif hy_valid = '1' then
        wt_q <= '0';
      end if;
      if hy_valid = '1' then
        hyd <= hy_rdata;
      end if;
      -- the held read data: the multiplexer at every S while bus_rd is high (the last load is the S that starts the
      -- cycle's last state; the core takes the byte at that state's H)
      if state_ce = '1' and bus_rd = '1' then
        din_q <= rmux;
      end if;
      rd_q <= bus_rd; wr_q <= bus_wr; as_q <= bus_as;
      if rst = '1' then
        rd_q <= '0'; wr_q <= '0'; as_q <= '0'; wt_q <= '0'; rds <= '0'; wrs <= '0'; dt <= '0'; dc <= '0'; hq <= '0';
        ct <= '0'; cc <= '0'; sel_q <= T_NONE;
      end if;
    end if;
  end process;

  sel   <= sel_q;
  addr  <= a_q;
  wdata <= wd_q;
  rd_stb <= rds;
  wr_stb <= wrs;

  eprom_a  <= epa_q;
  eprom_rd <= rds when sel_q = T_EPROM else '0';
  boot_a   <= a_q(12 downto 0);
  work_a   <= a_q(12 downto 0);
  work_we  <= wrs when sel_q = T_WORK else '0';
  la32_a   <= a_q(10 downto 8) & a_q(5 downto 0);
  la32_we  <= wrs when sel_q = T_LA32 else '0';
  la32_re  <= rds when sel_q = T_LA32 else '0';
  cho_cs   <= '1' when sel_q = T_CHORUS else '0';
  cho_wr   <= wrs when sel_q = T_CHORUS else '0';
  cho_rd   <= rds when sel_q = T_CHORUS else '0';
  cho_a    <= a_q(2 downto 0);
  ga_a     <= a_q(8 downto 0);
  ga_wr    <= wrs when sel_q = T_GA else '0';
  ga_rd    <= rds when sel_q = T_GA else '0';
  ga_smp   <= state_ce and bus_rd when sel_q = T_GA else '0';
  bdev_a   <= a_q(3 downto 0);
  bdev_wr  <= wrs when sel_q = T_BDEV else '0';
  bdev_rd  <= rds when sel_q = T_BDEV else '0';
  chan_a   <= a_q(3 downto 0);
  chan_wr  <= wrs when sel_q = T_CHAN else '0';
  chan_rd  <= rds when sel_q = T_CHAN else '0';

  hy_req   <= hq;
  bus_wait <= wt_q;
  hy_we    <= hw;
  hy_addr  <= ha;
  hy_wdata <= hd;
  dirty_tone <= dt;
  dirty_card <= dc;
  cnt_tone <= ct;
  cnt_card <= cc;

  with sel_q select rmux <=
    eprom_rdata when T_EPROM,
    boot_rdata  when T_BOOT,
    work_rdata  when T_WORK,
    la32_rdata  when T_LA32,
    cho_rdata   when T_CHORUS,
    ga_rdata    when T_GA,
    card_status when T_CARDST,
    hyd         when T_HYPER,
    bdev_rdata  when T_BDEV,
    chan_rdata  when T_CHAN,
    xt_rdata    when T_EXT,
    x"FF"       when others;
  bus_din <= rmux when FAULT = 1 else din_q;
end architecture;
