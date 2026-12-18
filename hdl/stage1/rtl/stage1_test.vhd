-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage1_test: the first-stage top level's test block (hdl/stage1/README.md 6). Stage 1 only, outside d550_bus: it is
-- not a part of the D-550 and the full top level does not have it.
--
-- 1. (Stage 1a's preload is gone: the boot ROM loads the PCM test region 040000-041FFF and the EPROM's low 8 KiB from
--    the flash, README 4.2.) The boot's outcome: boot_done, the time from the configuration's reset to done, and what
--    the boot devices hold (FD20-FD25: the registers as they stand now, not a copy taken at done: a register cleared
--    after done must show).
-- 2. The PCM traffic generator: the LA32's request pattern on the unit's PCM port (docs/system.md 7.3.2, 7.8): in
--    every slot (96 clocks, 32 per 3 072-clock frame) two word requests at slot clocks 6 and 8; mode 1 ("on"): the
--    second word the first + 1 (one two-word read) in 7 slots of 8, another word in the eighth (two single reads), and
--    every 64th pair starting at a row's last word (the adapter splits it); mode 2 ("worst case"): every pair two
--    single reads (the most PCM time per slot). The first word walks the region by 37 words per slot. Every answer is
--    checked: the data against fpat, the order, the deadlines (word 1 by 74 clocks behind its request, word 2 by 73:
--    7.8), the largest latencies kept. Mode 0: no request.
-- 3. The test registers FD00-FD3F (an address range d550_bus leaves undecoded; this block claims it through d550_bus's
--    outside-device select xt_sel, so its byte goes through d550_bus's hold register). A read of FD00 takes a
--    snapshot of every counter; FD01-FD1F read
--    the snapshot (so that a multi-byte counter is read whole by the monitor's `read FD00 32`):
--      FD00 53H ('S')   FD01 31H ('1')   FD02 traffic mode (R / W: 0 off, 1 on, 2 worst case)
--      FD03 write 01H: clear the counters and the sticky flags (reads 00H)
--      FD04 status: bit 0 HyperRAM ready, 1 boot done, 2 the controller's err (sticky), 3 PCM data error,
--           4 PCM deadline miss, 5 PCM order error (an answer nobody asked for, or none within 200 clocks),
--           6 traffic on (sticky flags 3-5 until FD03)
--      FD05 the test's card register (R / W: bit 0 mounted, bit 1 writable; a write loads d550_card: the host test
--           mounts, protects and unmounts the card window; the boot devices' FC0A loads it at boot)
--      FD06 / FD07 the largest PCM latency of word 1 / word 2 (clocks from the request to the answer, saturating)
--      FD08-FD0A pairs answered (24 bits, low byte first)   FD0B data errors   FD0C deadline misses   FD0D order errors
--      FD0E / FD0F CR0 as the controller read it back (high, low)
--      FD10-FD19 the CPU's HyperRAM reads by their wait states 0, 1, 2, 3, 4 or more (16 bits each, low byte first):
--           a wait state counted as an S edge at which bus_wait and bus_rd are high (the core's decision edge at
--           m = 0, the monitor's MM = 07H: hdl/upd78312/README.md 4.5)
--      FD1A / FD1B the CPU's HyperRAM writes (16 bits)   FD1C the largest CPU read answer time (request to valid,
--           clocks, saturating)   FD1D 00H   FD1E / FD1F ID0 as the controller read it (high, low)
--      FD20-FD22 the boot's time: frames (3 072 clocks) from the configuration's reset to done (24 bits, low first)
--      FD23 the boot devices' card register (FC0A: bit 1 mounted, bit 0 writable)   FD24 their settings (FC09)
--      FD25 the boot ROM's state (FC06 bits 7-4, in bits 3-0)   FD26 42H ('B')   FD27 01H   FD28-FD3F FFH
--      (FD20-FD27 read directly, no snapshot; FD23-FD25 are the boot block's registers themselves, live: the boot
--      ROM wrote them before done and nothing may change them after)
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity stage1_test is
  port (
    clk, rst   : in  std_logic;
    slot_clk   : in  unsigned(6 downto 0);             -- 0 .. 95: the clock in the LA32's slot (the frame stand-in)
    slot_end   : in  std_logic;                        -- the slot's last clock
    -- the CPU's bus (the core's)
    bus_a      : in  unsigned(15 downto 0);
    bus_as, bus_we, bus_rd, bus_wr, bus_wait, state_ce : in std_logic;
    bus_dout   : in  std_logic_vector(7 downto 0);
    sel        : out std_logic;                        -- the address is FD00-FD3F (live: d550_bus's xt_sel)
    dout       : out std_logic_vector(7 downto 0);
    -- the CPU's HyperRAM client port as d550_bus drives it (counted)
    c_req, c_we: in  std_logic;
    hy_valid   : in  std_logic;
    -- the PCM port
    pcm_req    : out std_logic;
    pcm_addr   : out unsigned(18 downto 0);
    pcm_valid  : in  std_logic;
    pcm_data   : in  std_logic_vector(15 downto 0);
    -- status
    hy_ready, hy_err : in std_logic;
    id0, cr0rb : in  std_logic_vector(15 downto 0);
    -- the boot: done (boot = 0), the boot devices' registers
    boot       : in  std_logic;
    b_status   : in  std_logic_vector(3 downto 0);
    b_settings : in  std_logic_vector(7 downto 0);
    b_card     : in  std_logic_vector(1 downto 0);
    card_stb, card_mnt, card_wrt : out std_logic;
    ok         : out std_logic
  );
end entity;

architecture rtl of stage1_test is
  constant PCM_BASE : unsigned(18 downto 0) := to_unsigned(16#20000#, 19);   -- byte 040000H
  constant ND : unsigned(11 downto 0) := to_unsigned(16#155#, 12);          -- a non-neighbour's distance

  -- the pattern: byte address b (word w = b / 2): byte A (even) = w(7:0) xor A5H, byte B = w(15:8) + w(7:0) + 3CH
  function fword(w : unsigned(21 downto 0)) return std_logic_vector is
    variable lo, hi : unsigned(7 downto 0);
    variable r : std_logic_vector(15 downto 0);
  begin
    lo := w(7 downto 0) xor x"A5";
    hi := w(15 downto 8) + w(7 downto 0) + x"3C";
    r := std_logic_vector(hi) & std_logic_vector(lo);  -- bits 7-0 the even byte (the PCM port's order)
    return r;
  end function;

  -- the boot
  signal bt_done : std_logic := '0';                  -- boot done (FD04 bit 1)
  signal bt_fr   : unsigned(23 downto 0) := (others => '0');
  signal bt_cnt  : unsigned(11 downto 0) := (others => '0');
  signal tdout   : std_logic_vector(7 downto 0);

  -- PCM generator and checker
  signal mode, md : std_logic_vector(1 downto 0) := "00";
  signal ptr     : unsigned(11 downto 0) := (others => '0');
  signal w1      : unsigned(11 downto 0) := (others => '0');
  signal npair   : unsigned(23 downto 0) := (others => '0');
  signal slotn   : unsigned(2 downto 0) := (others => '0');
  signal rq, rq2 : std_logic := '0';                 -- a request in this clock; it is a pair's second word
  signal ra      : unsigned(18 downto 0) := (others => '0');
  type ent_t is record v : std_logic; w : unsigned(11 downto 0); age : unsigned(7 downto 0); n2 : std_logic; end record;
  constant ENT0 : ent_t := ('0', (others => '0'), (others => '0'), '0');
  signal q0, q1  : ent_t := ENT0;
  signal max1, max2, derr, miss, oerr : unsigned(7 downto 0) := (others => '0');
  signal f_d, f_m, f_o : std_logic := '0';

  -- the CPU's HyperRAM accesses
  signal hr_act  : std_logic := '0';
  signal hr_k    : unsigned(2 downto 0) := (others => '0');
  signal lat_act : std_logic := '0';
  signal lat     : unsigned(7 downto 0) := (others => '0');
  signal cmax    : unsigned(7 downto 0) := (others => '0');
  type h16_t is array (0 to 5) of unsigned(15 downto 0);   -- 0 - 4 waits, 5 writes
  signal hist    : h16_t := (others => (others => '0'));
  signal rd_d, wr_d, as_d : std_logic := '0';

  -- registers and the snapshot
  signal card    : std_logic_vector(1 downto 0) := "00";
  signal cstb    : std_logic := '0';
  signal wa      : unsigned(5 downto 0) := (others => '0');
  signal wsel    : std_logic := '0';
  signal wd      : std_logic_vector(7 downto 0) := (others => '0');
  type snap_t is array (0 to 31) of std_logic_vector(7 downto 0);
  signal snap    : snap_t := (others => (others => '0'));
  signal st      : std_logic_vector(7 downto 0);
  signal is_t    : std_logic;
begin
  is_t <= '1' when bus_a(15 downto 6) = "1111110100" else '0';   -- FD00-FD3F
  sel  <= is_t;

  -- ---- the boot: done, its time in frames ---------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      if boot = '1' then
        if bt_cnt = 3071 then bt_cnt <= (others => '0'); bt_fr <= bt_fr + 1; else bt_cnt <= bt_cnt + 1; end if;
      else
        bt_done <= '1';
      end if;
      if rst = '1' then
        bt_done <= '0'; bt_fr <= (others => '0'); bt_cnt <= (others => '0');
      end if;
    end if;
  end process;

  -- ---- the PCM generator and checker ------------------------------------------------------------------------------
  process (clk)
    variable a, b : ent_t;
    variable w : unsigned(11 downto 0);
    variable wx : unsigned(21 downto 0);
    variable clr : boolean;
    procedure sat(signal c : inout unsigned(7 downto 0)) is
    begin
      if c /= 255 then c <= c + 1; end if;
    end procedure;
  begin
    if rising_edge(clk) then
      clr := wsel = '1' and wr_d = '1' and bus_wr = '0' and wa = 3 and wd(0) = '1';
      rq <= '0'; rq2 <= '0';
      -- the mode is taken at a slot's start; no request before the preload is done
      if slot_end = '1' then
        md <= mode when bt_done = '1' else "00";
        slotn <= slotn + 1;
        if md /= "00" then ptr <= ptr + 37; end if;
      end if;
      -- (registered: the requests are on the port in slot clocks 6 and 8)
      if md /= "00" and slot_clk = 5 then
        w := ptr;
        if npair(5 downto 0) = 13 then w(8 downto 0) := (others => '1'); end if;   -- a row's last word
        w1 <= w; rq <= '1'; ra <= PCM_BASE + w;
      elsif md /= "00" and slot_clk = 7 then
        if md = "10" or slotn = 7 then w := w1 + ND; else w := w1 + 1; end if;
        rq <= '1'; rq2 <= '1'; ra <= PCM_BASE + w;
      end if;

      -- the answers in request order
      a := q0; b := q1;
      if a.v = '1' and a.age /= 255 then a.age := a.age + 1; end if;
      if b.v = '1' and b.age /= 255 then b.age := b.age + 1; end if;
      if pcm_valid = '1' then
        if a.v = '0' then
          f_o <= '1'; sat(oerr);
        else
          wx := "000" & PCM_BASE(18 downto 12) & a.w;
          if pcm_data /= fword(wx) then f_d <= '1'; sat(derr); end if;
          if a.n2 = '0' then
            if q0.age > 74 then f_m <= '1'; sat(miss); end if;
            if q0.age > max1 then max1 <= q0.age; end if;
          else
            if q0.age > 73 then f_m <= '1'; sat(miss); end if;
            if q0.age > max2 then max2 <= q0.age; end if;
            npair <= npair + 1;
          end if;
          a := b; b := ENT0;
        end if;
      elsif a.v = '1' and a.age = 200 then             -- no answer at all: an order error, the queue dropped
        f_o <= '1'; sat(oerr);
        a := ENT0; b := ENT0;
      end if;
      if rq = '1' then                                 -- the request of this clock (age 1 in the next)
        if a.v = '0' then
          a := ('1', ra(11 downto 0), to_unsigned(1, 8), rq2);
        elsif b.v = '0' then
          b := ('1', ra(11 downto 0), to_unsigned(1, 8), rq2);
        else
          f_o <= '1'; sat(oerr);                       -- a third open request: the pairs overlap
        end if;
      end if;
      q0 <= a; q1 <= b;
      if clr then
        f_d <= '0'; f_m <= '0'; f_o <= '0'; max1 <= (others => '0'); max2 <= (others => '0');
        derr <= (others => '0'); miss <= (others => '0'); oerr <= (others => '0'); npair <= (others => '0');
      end if;
      if rst = '1' then
        md <= "00"; rq <= '0'; rq2 <= '0'; q0 <= ENT0; q1 <= ENT0; f_d <= '0'; f_m <= '0'; f_o <= '0';
        max1 <= (others => '0'); max2 <= (others => '0'); derr <= (others => '0'); miss <= (others => '0');
        oerr <= (others => '0'); npair <= (others => '0'); slotn <= (others => '0'); ptr <= (others => '0');
      end if;
    end if;
  end process;
  pcm_req  <= rq;
  pcm_addr <= ra;

  -- ---- the CPU's HyperRAM accesses: waits per read, answer time, writes ---------------------------------------------
  process (clk)
    variable clr : boolean;
    variable k : natural range 0 to 4;
  begin
    if rising_edge(clk) then
      clr := wsel = '1' and wr_d = '1' and bus_wr = '0' and wa = 3 and wd(0) = '1';
      rd_d <= bus_rd; wr_d <= bus_wr; as_d <= bus_as;
      if bt_done = '1' and c_req = '1' and c_we = '0' then
        hr_act <= '1'; hr_k <= (others => '0'); lat_act <= '1'; lat <= (others => '0');
      else
        if hr_act = '1' and state_ce = '1' and bus_rd = '1' and bus_wait = '1' and hr_k /= 7 then
          hr_k <= hr_k + 1;
        end if;
        if hr_act = '1' and rd_d = '1' and bus_rd = '0' then
          hr_act <= '0';
          k := 4 when hr_k >= 4 else to_integer(hr_k);
          hist(k) <= hist(k) + 1;
        end if;
        if lat_act = '1' then
          if hy_valid = '1' then
            lat_act <= '0';
            if lat + 1 > cmax then cmax <= lat + 1; end if;   -- valid in the clock request + lat + 1
          elsif lat /= 254 then
            lat <= lat + 1;
          end if;
        end if;
      end if;
      if bt_done = '1' and c_req = '1' and c_we = '1' then
        hist(5) <= hist(5) + 1;
      end if;
      if clr then
        hist <= (others => (others => '0')); cmax <= (others => '0');
      end if;
      if rst = '1' then
        hr_act <= '0'; lat_act <= '0'; hist <= (others => (others => '0')); cmax <= (others => '0');
      end if;
    end if;
  end process;

  -- ---- the registers ------------------------------------------------------------------------------------------------
  st <= '0' & (md(1) or md(0)) & f_o & f_m & f_d & hy_err & bt_done & hy_ready;
  process (clk)
  begin
    if rising_edge(clk) then
      cstb <= '0';
      if bus_wr = '1' then                             -- the write's address and data, taken in every bus_wr clock
        wa <= bus_a(5 downto 0); wsel <= is_t; wd <= bus_dout;
      end if;
      if wsel = '1' and wr_d = '1' and bus_wr = '0' then   -- the write strobe (bus_wr falls)
        case to_integer(wa) is
          when 2 => mode <= wd(1 downto 0);
          when 5 => card <= wd(1 downto 0); cstb <= '1';
          when others => null;
        end case;
        wsel <= '0';
      end if;
      -- a read of FD00: the snapshot, taken at the address strobe
      if is_t = '1' and bus_as = '1' and as_d = '0' and bus_we = '0' and bus_a(5 downto 0) = 0 then
        snap(2) <= "000000" & mode; snap(4) <= st; snap(5) <= "000000" & card;
        snap(6) <= std_logic_vector(max1); snap(7) <= std_logic_vector(max2);
        snap(8) <= std_logic_vector(npair(7 downto 0)); snap(9) <= std_logic_vector(npair(15 downto 8));
        snap(10) <= std_logic_vector(npair(23 downto 16));
        snap(11) <= std_logic_vector(derr); snap(12) <= std_logic_vector(miss); snap(13) <= std_logic_vector(oerr);
        snap(14) <= cr0rb(15 downto 8); snap(15) <= cr0rb(7 downto 0);
        for i in 0 to 5 loop
          snap(16 + 2 * i) <= std_logic_vector(hist(i)(7 downto 0));
          snap(17 + 2 * i) <= std_logic_vector(hist(i)(15 downto 8));
        end loop;
        snap(28) <= std_logic_vector(cmax); snap(29) <= x"00";
        snap(30) <= id0(15 downto 8); snap(31) <= id0(7 downto 0);
      end if;
      if rst = '1' then
        mode <= "00"; card <= "00"; wsel <= '0';
      end if;
    end if;
  end process;
  card_stb <= cstb;
  card_mnt <= card(0);
  card_wrt <= card(1);

  with to_integer(bus_a(4 downto 0)) select tdout <=
    x"53" when 0,
    x"31" when 1,
    "000000" & mode when 2,
    x"00" when 3,
    "000000" & card when 5,
    snap(to_integer(bus_a(4 downto 0))) when others;
  dout <= tdout when bus_a(5) = '0' else
          std_logic_vector(bt_fr(7 downto 0))   when bus_a(4 downto 0) = 0 else
          std_logic_vector(bt_fr(15 downto 8))  when bus_a(4 downto 0) = 1 else
          std_logic_vector(bt_fr(23 downto 16)) when bus_a(4 downto 0) = 2 else
          "000000" & b_card                     when bus_a(4 downto 0) = 3 else
          b_settings                            when bus_a(4 downto 0) = 4 else
          "0000" & b_status                     when bus_a(4 downto 0) = 5 else
          x"42"                                 when bus_a(4 downto 0) = 6 else
          x"01"                                 when bus_a(4 downto 0) = 7 else
          x"FF";

  ok <= hy_ready and bt_done and not (hy_err or f_d or f_m or f_o);
end architecture;
