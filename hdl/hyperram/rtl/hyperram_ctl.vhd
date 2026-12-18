-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_ctl: the command sequencer for one IS66WVH8M8BLL (hdl/hyperram/README.md 3). One transaction at a time;
-- after reset: RESET# low, the power-up time, the CR0 write (fixed latency, 4 clocks), ID0 and CR0 read back, then
-- `ready`. No vendor primitive: the pins are driven through hyperram_io (or the test bench's model of it), which
-- registers every output once more (pin cycle = the register's cycle + 1) and returns the read words through
-- hyperram_rx.
--
-- One transaction, counted in this block's cycles k (k = 0 the first cycle with CS# low; the pins one cycle later):
--   k = 0             CS# low, CK idle (the CS# set-up; tCSS >= 3 ns, p. 39)
--   k = 1 .. 3        CA0 .. CA2 (6 bytes, DDR, p. 9 Figure 3.1)
--   reg write: k = 4  the register's word (zero latency, p. 18 Figure 5.1); last cycle with CS# low
--   k = 4 .. 3 + LN   the latency: LN = 2 * LATC - 1 clocks (fixed latency, the count starts at CA[23:16]:
--                     p. 13 Figure 3.4, p. 14 Figure 3.5)
--   k = 4 + LN ...    data: one word per clock (one or two); a write's RWDS is the mask (driven low from k = 1 + LN,
--                     the preamble)
--   read: one more cycle with CS# low and CK idle (the tail: the last byte comes up to tCKD = 7 ns behind CK's fall)
--   then CS# high for two cycles (tRWR = 40 ns from CS# high to CA[23:16]: p. 39 Table 10.3, p. 14 Figure 3.5)
-- Single read 15 cycles, two-word read 16, write 14, two-word write 15, register write 7 (CS# fall to CS# fall).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.hyperram_pkg.all;

entity hyperram_ctl is
  generic (
    LATC   : positive := 4;        -- CR0[7:4] = 1111 (CR0_VAL)
    T_RP   : positive := 32;       -- RESET# low, clocks (tRP >= 200 ns, p. 36 Table 9.8)
    T_VCS  : positive := 15000;    -- RESET# high to the first CS# low, clocks (tVCS 150 us, p. 34 Table 9.5)
    RX_DLY : positive := 3;        -- the rx input's delay behind the pins, clocks (hyperram_io; README 3.3)
    WD     : positive := 12;       -- a read's words must come within WD clocks of the rx's arming
    FAULT  : natural  := 0         -- planted faults (README 2.3): 1 latency short, 2 mask inverted, 3 CS# high one
                                   -- cycle, 6 no read tail, 30 power-up time short
  );
  port (
    clk, rst   : in  std_logic;
    job_valid  : in  std_logic;
    job        : in  job_t;
    job_take   : out std_logic;                       -- the job is taken in this clock
    rd_valid   : out std_logic;                       -- one read word (from the rx's register)
    rd_data    : out std_logic_vector(15 downto 0);   -- bus order: 15-8 byte A
    rd_tag     : out tag_t;
    rd_bsel    : out std_logic;
    ready      : out std_logic;                       -- the device is configured; client jobs are taken
    err        : out std_logic;                       -- sticky: a read's words did not come (README 3.3)
    id0, cr0rb : out std_logic_vector(15 downto 0);   -- ID0 and CR0 as read after the CR0 write
    -- to hyperram_io (all registers)
    hr_cs_n    : out std_logic;
    hr_rst_n   : out std_logic;
    hr_ck_en   : out std_logic;                       -- one CK pulse in the pin cycle
    hr_dq_oe   : out std_logic;
    hr_dq_a    : out std_logic_vector(7 downto 0);    -- byte on CK's rise
    hr_dq_b    : out std_logic_vector(7 downto 0);    -- byte on CK's fall
    hr_rwds_oe : out std_logic;
    hr_rwds_a  : out std_logic;
    hr_rwds_b  : out std_logic;
    -- hyperram_rx
    rx_arm     : out std_logic;
    rx_n2      : out std_logic;
    rx_valid   : in  std_logic;
    rx_word    : in  std_logic_vector(15 downto 0)
  );
end entity;

architecture rtl of hyperram_ctl is
  constant LN   : natural := 2 * LATC - 1 - b2n(FAULT = 1);
  constant KDAT : natural := 4 + LN;                 -- the first data cycle of a memory / register read or write
  constant GAP  : natural := 2 - b2n(FAULT = 3);
  constant VCS  : natural := T_VCS - b2n(FAULT = 30) * (T_VCS / 3);
  constant KARM : natural := 8;                       -- pin cycle 8: RWDS is low (after CA, before the data)

  type st_t is (S_RST, S_VCS, S_IDLE, S_RUN, S_GAP);
  signal st   : st_t := S_RST;
  signal cnt  : natural range 0 to 65535 := 0;
  signal k    : natural range 0 to 31 := 0;
  signal j    : job_t := JOB_NONE;                    -- the transaction in hand
  signal klast : natural range 0 to 31 := 0;
  signal ini  : natural range 0 to 3 := 0;            -- 0 CR0 write, 1 ID0 read, 2 CR0 read, 3 issued
  signal rdy  : std_logic := '0';
  signal er   : std_logic := '0';
  signal id0q, cr0q : std_logic_vector(15 downto 0) := (others => '0');
  signal init_got : natural range 0 to 2 := 0;

  -- the read in flight behind the pins (rx side)
  signal arm_sr : std_logic_vector(RX_DLY downto 0) := (others => '0');
  type rq_t is record n2 : std_logic; tag : tag_t; bsel : std_logic; end record;
  type rq_sr_t is array (0 to RX_DLY) of rq_t;
  signal rq_sr : rq_sr_t;
  signal exp_n : natural range 0 to 2 := 0;           -- words still expected
  signal wdc   : natural range 0 to 63 := 0;
  signal cur   : rq_t := ('0', TAG_INIT, '0');
  signal ans   : std_logic;                            -- a read word for the client in this clock
  signal ans_d : std_logic_vector(15 downto 0);

  signal can_take, take, int_job : std_logic;
  signal ijob : job_t;

  -- the pin outputs of one cycle
  type po_t is record
    cs_n, ck, dq_oe, rwds_oe, ra, rb : std_logic;
    a, b : std_logic_vector(7 downto 0);
  end record;
  constant PO_IDLE : po_t := ('1', '0', '0', '0', '0', '0', x"00", x"00");
  signal po : po_t := PO_IDLE;
  signal rstn : std_logic := '0';

  function last_k(x : job_t) return natural is
  begin
    if x.rd = '0' and x.reg = '1' then return 4; end if;                     -- register write
    if x.rd = '0' then return KDAT + b2n(x.n2 = '1'); end if;                -- memory write: the data cycle(s)
    if FAULT = 6 then return KDAT + b2n(x.n2 = '1'); end if;     -- (fault: no tail)
    return KDAT + 1 + b2n(x.n2 = '1');                            -- read: data, tail
  end function;

  function out_of(kk : natural; x : job_t) return po_t is
    variable o  : po_t := PO_IDLE;
    variable ca : std_logic_vector(47 downto 0);
  begin
    ca := ca_of(x);
    o.cs_n := '0';
    case kk is
      when 0 => null;
      when 1 => o.ck := '1'; o.dq_oe := '1'; o.a := ca(47 downto 40); o.b := ca(39 downto 32);
      when 2 => o.ck := '1'; o.dq_oe := '1'; o.a := ca(31 downto 24); o.b := ca(23 downto 16);
      when 3 => o.ck := '1'; o.dq_oe := '1'; o.a := ca(15 downto 8);  o.b := ca(7 downto 0);
      when others =>
        if x.rd = '0' and x.reg = '1' then                                   -- register write (k = 4)
          o.ck := '1'; o.dq_oe := '1'; o.a := x.wd(15 downto 8); o.b := x.wd(7 downto 0);
        elsif x.rd = '0' then                                                -- memory write
          o.ck := '1';
          if kk >= KDAT - 3 then o.rwds_oe := '1'; end if;                   -- the mask's preamble, low
          if kk = KDAT then
            o.dq_oe := '1'; o.a := x.wd(15 downto 8); o.b := x.wd(7 downto 0);
            o.ra := x.mask(1) xor b2s(FAULT = 2);
            o.rb := x.mask(0) xor b2s(FAULT = 2);
          elsif kk = KDAT + 1 then                                           -- a two-word write's second word
            o.dq_oe := '1'; o.a := x.wd2(15 downto 8); o.b := x.wd2(7 downto 0);
            o.ra := x.mask2(1) xor b2s(FAULT = 2);
            o.rb := x.mask2(0) xor b2s(FAULT = 2);
          end if;
        else                                                                 -- read: latency, data, tail
          if kk < KDAT + 1 + b2n(x.n2 = '1') then o.ck := '1'; end if;
        end if;
    end case;
    return o;
  end function;
begin
  -- the controller's own jobs: CR0 write, ID0 read, CR0 read
  with ini select ijob <=
    ('0', '1', '0', WA_CR0, CR0_VAL, "00", TAG_INIT, '0', x"0000", "00") when 0,
    ('1', '1', '0', WA_ID0, x"0000",  "00", TAG_INIT, '0', x"0000", "00") when 1,
    ('1', '1', '0', WA_CR0, x"0000",  "00", TAG_INIT, '0', x"0000", "00") when others;
  int_job  <= '1' when ini < 3 else '0';
  can_take <= '1' when st = S_IDLE or (st = S_GAP and cnt = 0) else '0';
  take     <= can_take and rdy and job_valid and not int_job;
  job_take <= take;

  process (clk)
    variable nj : job_t;
    variable go : boolean;
  begin
    if rising_edge(clk) then
      -- ---- the sequencer ----
      go := false;
      case st is
        when S_RST =>
          rstn <= '0';
          if cnt = T_RP - 1 then st <= S_VCS; cnt <= 0; rstn <= '1'; else cnt <= cnt + 1; end if;
        when S_VCS =>
          if cnt = VCS - 1 then st <= S_IDLE; cnt <= 0; else cnt <= cnt + 1; end if;
        when S_RUN =>
          if k = klast then
            st <= S_GAP; cnt <= GAP - 1; po <= PO_IDLE;
          else
            k <= k + 1; po <= out_of(k + 1, j);
          end if;
        when S_GAP | S_IDLE =>
          if st = S_GAP and cnt /= 0 then cnt <= cnt - 1; else st <= S_IDLE; end if;
        end case;
      if can_take = '1' and (int_job = '1' or take = '1') then
        nj := job when int_job = '0' else ijob;
        go := true;
        if int_job = '1' then ini <= ini + 1; end if;
      end if;
      if go then
        j <= nj; klast <= last_k(nj); k <= 0; st <= S_RUN; po <= out_of(0, nj);
      end if;
      -- the arming of the rx: pin cycle KARM of a read, delayed by RX_DLY (the rx's input lag)
      arm_sr <= arm_sr(RX_DLY - 1 downto 0) & '0';
      for i in RX_DLY downto 1 loop rq_sr(i) <= rq_sr(i - 1); end loop;
      if st = S_RUN and k = KARM - 1 and j.rd = '1' then
        arm_sr(0) <= '1'; rq_sr(0) <= (j.n2, j.tag, j.bsel);
      else
        arm_sr(0) <= '0';
      end if;
      -- ---- the answers (rd_* below: combinational from the rx's register, no further clock) ----
      if arm_sr(RX_DLY) = '1' then
        cur <= rq_sr(RX_DLY);
        exp_n <= 2 when rq_sr(RX_DLY).n2 = '1' else 1;
        wdc <= 0;
        if exp_n /= 0 then er <= '1'; end if;                                -- the previous read still open
      elsif exp_n /= 0 then
        if ans = '1' then
          exp_n <= exp_n - 1;
          if rx_valid = '0' then er <= '1'; end if;                         -- missing: answered with zero, flagged
        end if;
        if wdc /= WD then wdc <= wdc + 1; end if;
      elsif rx_valid = '1' then
        er <= '1';                                                           -- a word nobody asked for
      end if;
      if ans = '1' and cur.tag = TAG_INIT then
        if init_got = 0 then id0q <= ans_d; init_got <= 1; else cr0q <= ans_d; init_got <= 2; rdy <= '1'; end if;
      end if;
      if rst = '1' then
        st <= S_RST; cnt <= 0; k <= 0; ini <= 0; rdy <= '0'; er <= '0'; init_got <= 0; exp_n <= 0;
        arm_sr <= (others => '0'); po <= PO_IDLE; rstn <= '0';
      end if;
    end if;
  end process;

  rx_arm   <= arm_sr(RX_DLY);
  rx_n2    <= rq_sr(RX_DLY).n2;
  ans      <= '1' when exp_n /= 0 and arm_sr(RX_DLY) = '0' and (rx_valid = '1' or wdc = WD) else '0';
  ans_d    <= rx_word when rx_valid = '1' else x"0000";
  rd_valid <= ans;
  rd_data  <= ans_d;
  rd_tag   <= cur.tag;
  rd_bsel  <= cur.bsel;
  ready    <= rdy;
  err      <= er;
  id0      <= id0q;
  cr0rb    <= cr0q;
  hr_cs_n    <= po.cs_n;
  hr_rst_n   <= rstn;
  hr_ck_en   <= po.ck;
  hr_dq_oe   <= po.dq_oe;
  hr_dq_a    <= po.a;
  hr_dq_b    <= po.b;
  hr_rwds_oe <= po.rwds_oe;
  hr_rwds_a  <= po.ra;
  hr_rwds_b  <= po.rb;
end architecture;
