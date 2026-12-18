-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_arb: the arbiter in front of hyperram_ctl (docs/system.md 7.8; hdl/hyperram/README.md 3.5). Fixed
-- priority PCM > CPU > writer, decided whenever the controller can take a job; a transaction in progress is never
-- interrupted. The CPU's requests are served in their order: a two-entry queue (the CPU has at most one write and
-- one read open, 7.8), a request taken in its own clock when the queue is empty. Byte mapping (README 3.1): byte
-- address 2 w = byte A of word w (the first byte on the bus), 2 w + 1 = byte B; the PCM and writer words go out with
-- the even byte in bits 7-0 (the LA32's "low byte = even address").
-- The flash CPU (docs/system.md 7.4.2, 7.8; README 1, 3.5) reads and writes at the lowest priority: one request
-- (nv_req, one clock) open at a time, held in one entry (nva ...) until the controller takes it; nv_ack marks the
-- clock in which its last transaction is taken (a write is then posted: the controller keeps the order of its jobs).
-- Reads: one word, or two (nv_n2, an even word address) answered as two nv_valid in order; a two-word read is served
-- as two single reads (README 3.6: one 16-clock transaction in progress would make the CPU's worst case 64 clocks
-- against 7.8's 63; FAULT 13 serves it as one). Writes: one word or two (nv_n2: one 15-clock transaction) with a
-- byte enable per byte (nv_be bit 0 the even byte of the first word ... bit 3 the odd byte of the second).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.hyperram_pkg.all;

entity hyperram_arb is
  generic (FAULT : natural := 0);    -- 5 CPU write's byte lane swapped, 10 CPU before PCM, 11 a read before the open
                                     -- write, 12 writer before CPU, 13 the flash CPU's two-word read as one
                                     -- transaction, 14 its write's words swapped
  port (
    clk, rst   : in  std_logic;
    -- the PCM adapter
    pj_valid   : in  std_logic;
    pj_wa      : in  unsigned(18 downto 0);
    pj_n2      : in  std_logic;
    pj_take    : out std_logic;
    pcm_valid  : out std_logic;
    pcm_data   : out std_logic_vector(15 downto 0);
    -- the CPU (d550_bus: one-clock request, operands valid in that clock only)
    hy_req     : in  std_logic;
    hy_we      : in  std_logic;
    hy_addr    : in  unsigned(22 downto 0);
    hy_wdata   : in  std_logic_vector(7 downto 0);
    hy_valid   : out std_logic;
    hy_rdata   : out std_logic_vector(7 downto 0);
    -- the flash CPU (one request open at a time, README 1)
    nv_req     : in  std_logic;
    nv_we      : in  std_logic;
    nv_n2      : in  std_logic;
    nv_addr    : in  unsigned(21 downto 0);
    nv_wdata   : in  std_logic_vector(31 downto 0);
    nv_be      : in  std_logic_vector(3 downto 0);
    nv_ack     : out std_logic;
    nv_valid   : out std_logic;
    nv_rdata   : out std_logic_vector(15 downto 0);
    -- hyperram_ctl
    job_valid  : out std_logic;
    job        : out job_t;
    job_take   : in  std_logic;
    rd_valid   : in  std_logic;
    rd_data    : in  std_logic_vector(15 downto 0);
    rd_tag     : in  tag_t;
    rd_bsel    : in  std_logic
  );
end entity;

architecture rtl of hyperram_arb is
  type cq_t is record we : std_logic; a : unsigned(22 downto 0); d : std_logic_vector(7 downto 0); end record;
  type cqa_t is array (0 to 1) of cq_t;
  signal cq  : cqa_t := (others => ('0', (others => '0'), x"00"));
  signal cn  : natural range 0 to 2 := 0;
  signal nvp : std_logic := '0';
  signal nva : unsigned(21 downto 0) := (others => '0');
  signal nvw, nv2 : std_logic := '0';
  signal nvd : std_logic_vector(31 downto 0) := (others => '0');
  signal nvb : std_logic_vector(3 downto 0) := (others => '0');
  signal nv_last : std_logic;                          -- the entry's job is its request's last

  signal c_valid : std_logic;
  signal c_head  : cq_t;
  signal c_ix    : natural range 0 to 1;               -- which queue entry is served (1 only with fault 11)
  type who_t is (W_NONE, W_PCM, W_CPU, W_NV);
  signal who : who_t;

  function cpu_job(x : cq_t) return job_t is
    variable j : job_t := JOB_NONE;
  begin
    j.tag := TAG_CPU; j.wa := x.a(22 downto 1); j.bsel := x.a(0);
    if x.we = '1' then
      j.rd := '0'; j.wd := x.d & x.d;
      j.mask := "01" when (x.a(0) = '0') /= (FAULT = 5) else "10";   -- write A (even) masks B, and the reverse
    else
      j.rd := '1';
    end if;
    return j;
  end function;
begin
  c_ix    <= 1 when FAULT = 11 and cn = 2 and cq(0).we = '1' and cq(1).we = '0' else 0;
  c_valid <= '1' when cn /= 0 or hy_req = '1' else '0';
  c_head  <= cq(c_ix) when cn /= 0 else (hy_we, hy_addr, hy_wdata);

  process (all)
  begin
    who <= W_NONE;
    if FAULT = 10 then
      if c_valid = '1' then who <= W_CPU; elsif pj_valid = '1' then who <= W_PCM; elsif nvp = '1' then who <= W_NV; end if;
    elsif FAULT = 12 then
      if pj_valid = '1' then who <= W_PCM; elsif nvp = '1' then who <= W_NV; elsif c_valid = '1' then who <= W_CPU; end if;
    else
      if pj_valid = '1' then who <= W_PCM; elsif c_valid = '1' then who <= W_CPU; elsif nvp = '1' then who <= W_NV; end if;
    end if;
  end process;

  process (all)
    variable j : job_t;
  begin
    j := JOB_NONE;
    case who is
      when W_PCM => j.rd := '1'; j.n2 := pj_n2; j.wa := "000" & pj_wa; j.tag := TAG_PCM;
      when W_CPU => j := cpu_job(c_head);
      when W_NV  =>
        j.wa := nva; j.tag := TAG_NV;
        if nvw = '1' then                              -- the even byte is byte A, the first on the bus
          j.rd := '0'; j.n2 := nv2;
          if FAULT = 14 then
            j.wd := nvd(23 downto 16) & nvd(31 downto 24); j.wd2 := nvd(7 downto 0) & nvd(15 downto 8);
          else
            j.wd := nvd(7 downto 0) & nvd(15 downto 8); j.wd2 := nvd(23 downto 16) & nvd(31 downto 24);
          end if;
          j.mask := not nvb(0) & not nvb(1); j.mask2 := not nvb(2) & not nvb(3);
        else
          j.rd := '1'; j.n2 := nv2 when FAULT = 13 else '0';
        end if;
      when W_NONE => null;
    end case;
    job <= j;
  end process;
  job_valid <= '0' when who = W_NONE else '1';
  pj_take   <= job_take when who = W_PCM else '0';
  nv_last   <= '0' when nvw = '0' and nv2 = '1' and FAULT /= 13 else '1';
  nv_ack    <= job_take and nv_last when who = W_NV else '0';

  process (clk)
    variable q : cqa_t;
    variable n : natural range 0 to 3;
  begin
    if rising_edge(clk) then
      q := cq; n := cn;
      if job_take = '1' and who = W_CPU then
        if n = 0 then
          null;                                        -- the request of this clock, served at once
        else
          if c_ix = 0 then q(0) := q(1); end if;       -- (fault 11 takes entry 1 and keeps entry 0)
          n := n - 1;
          if hy_req = '1' then q(n) := (hy_we, hy_addr, hy_wdata); n := n + 1; end if;
        end if;
      elsif hy_req = '1' then
        assert n < 2 report "hyperram_arb: a third CPU request is open" severity failure;
        q(n) := (hy_we, hy_addr, hy_wdata); n := n + 1;
      end if;
      cq <= q; cn <= n;
      if job_take = '1' and who = W_NV then
        if nv_last = '1' then
          nvp <= '0';
        else                                           -- a two-word read's first word taken: the second next
          nv2 <= '0'; nva <= nva + 1;
        end if;
      end if;
      if nv_req = '1' then
        assert nvp = '0' or (job_take = '1' and who = W_NV and nv_last = '1')
          report "hyperram_arb: a flash CPU request while one is open" severity failure;
        assert nv_n2 = '0' or nv_addr(0) = '0' report "hyperram_arb: a two-word access at an odd word" severity failure;
        nvp <= '1'; nva <= nv_addr; nvw <= nv_we; nv2 <= nv_n2; nvd <= nv_wdata; nvb <= nv_be;
      end if;
      if rst = '1' then
        cn <= 0; nvp <= '0';
      end if;
    end if;
  end process;

  -- the answers (combinational from the controller's registers)
  pcm_valid <= rd_valid when rd_tag = TAG_PCM else '0';
  pcm_data  <= rd_data(7 downto 0) & rd_data(15 downto 8);
  nv_valid  <= rd_valid when rd_tag = TAG_NV else '0';
  nv_rdata  <= rd_data(7 downto 0) & rd_data(15 downto 8);
  hy_valid  <= rd_valid when rd_tag = TAG_CPU else '0';
  hy_rdata  <= rd_data(15 downto 8) when rd_bsel = '0' else rd_data(7 downto 0);
end architecture;
