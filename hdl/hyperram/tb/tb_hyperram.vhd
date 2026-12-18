-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_hyperram: the self-checking bench of the HyperRAM block (hdl/hyperram/README.md 2.2). The unit `hyperram`
-- (adapter, arbiter, controller, read-word finder) through hyperram_pins (the behavioural I/O layer) on the device
-- model hyperram_dev; the CPU side through the real d550_bus (hdl/d550/rtl), played with the CPU core's bus edges at
-- the D-550's fXX / 2, m = 0 (a phase = one crystal period, the crystal enable from the accumulator + 125 mod 1024 per
-- clock: docs/system.md 7.1; hdl/d550/README.md 1.2; hdl/upd78312/README.md 4.5); the LA32's PCM port played as the
-- LA32 drives it (two requests two clocks apart, answers in order, word 1 by +74 clocks, word 2 by +73: system.md
-- 7.8); the flash CPU's port (nv_*) as its block drives it (README 1): single and two-word reads, one- and
-- two-word writes with byte enables, one request open at a time (the next after nv_ack and a read's answers).
--
-- Scenarios (SCEN bits; all by default): 1 init and every transaction alone, 2 the worst cases (sweeps), 4 a read
-- behind the CPU's own write, 8 the random soak (N_SOAK CPU accesses with PCM slots and flash CPU accesses around
-- them), 16 the CPU port driven directly, 32 the flash CPU's port: every kind with its byte enables read back, then
-- a snapshot and a compare back to back (README 2.2) with the PCM's slots and CPU accesses beside them.
-- Every read is compared with the shadow memory (init_byte, then the CPU's writes); after the run every byte the CPU
-- wrote is looked up in the device model's own array (byte address 2 w = byte A of word w). The end: "RESULT PASS"
-- or "RESULT FAIL" (then a failure severity, so the simulator's exit status is non-zero).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use std.textio.all;
use work.hyperram_pkg.all;
use work.hyperram_dev_pkg.all;
use work.hyperram_dev_mem.all;
use work.tb_hyperram_pkg.all;
use work.tb_hyperram_sv.all;
use work.d550_pkg.all;

entity tb_hyperram is
  generic (
    FAULT    : natural := 0;
    SCEN     : natural := 63;
    N_SOAK   : natural := 2000;
    SEED     : positive := 3;
    TCKD_MIN : natural := 1000;      -- ps (GHDL cannot set a time generic from its command line)
    TCKD_MAX : natural := 7000;      -- ps
    TX_PRE   : time := 1.58 ns;     -- 5.086 - 0.8 - 2.7: the valid window tDV = 2.7 ns (p. 39), the narrowest reading
    ROW_STALL: natural := 2;
    DBG      : boolean := false
  );
end entity;

architecture sim of tb_hyperram is
  constant TCLK : time := 10172526 fs;
  -- the bounds the priority PCM > CPU > writer gives with this controller's transaction times (README 3.6): a read
  -- 15 clocks CS# fall to fall, request to answer 19 (CPU, writer) or 22 (PCM: the adapter's two clocks + 1)
  constant PCM1_MAX : natural := 15 + 22;           -- one transaction in progress, then the pair's first word
  constant PCM2_MAX : natural := 15 + 22 + 15 - 2;  -- and the second read (from the second request)
  constant CPU_MAX  : natural := 14 + 15 + 15 + 19; -- in progress (started a clock before), two PCM reads, its own

  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal done : boolean := false;

  -- hyperram
  signal pcm_req, pcm_valid : std_logic := '0';
  signal pcm_addr : unsigned(18 downto 0) := (others => '0');
  signal pcm_data : std_logic_vector(15 downto 0);
  signal hy_req, hy_we, hy_valid : std_logic;
  -- the CPU port: from d550_bus, or (scenario 16) driven directly by the director
  signal b_req, b_we, d_req, d_we : std_logic := '0';
  signal b_addr, d_addr : unsigned(22 downto 0) := (others => '0');
  signal b_wdata, d_wdata : std_logic_vector(7 downto 0) := x"00";
  signal direct : boolean := false;
  signal hv_c, nv_c, pv_c : integer := -1;              -- the clock of the last answer per client
  signal hy_addr : unsigned(22 downto 0);
  signal hy_wdata, hy_rdata : std_logic_vector(7 downto 0);
  signal nv_req, nv_valid, nv_we, nv_n2, nv_ack : std_logic := '0';
  signal nv_addr : unsigned(21 downto 0) := (others => '0');
  signal nv_wdata : std_logic_vector(31 downto 0) := (others => '0');
  signal nv_be : std_logic_vector(3 downto 0) := (others => '0');
  signal nv_rdata : std_logic_vector(15 downto 0);
  signal ready, err : std_logic;
  signal id0, cr0rb : std_logic_vector(15 downto 0);
  signal hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : std_logic;
  signal hr_dq_a, hr_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal pin_ck, pin_cs_n, pin_rst_n, pin_rwds : std_logic;
  signal pin_dq : std_logic_vector(7 downto 0);

  -- d550_bus
  signal bus_a : unsigned(15 downto 0) := (others => '0');
  signal bus_as, bus_we, bus_rd, bus_wr, bus_wait : std_logic := '0';
  signal bus_dout, bus_din : std_logic_vector(7 downto 0) := x"00";
  signal p0 : std_logic_vector(7 downto 0) := x"00";        -- bank 0, P0.4 low
  signal pm0_4 : std_logic := '0';                           -- P0.4 an output: /EA low (the EPROM's 0000-1FFF)

  signal cpu_busy, pcm_busy, nv_busy : boolean := false;
  signal nv_end_c : integer := 0;                        -- the clock the flash CPU's last request ended

  function cyc(t : time) return integer is
  begin
    return integer(real(t / 1 fs) / real(TCLK / 1 fs) - 0.5);
  end function;

  -- the HyperRAM byte address of a CPU address (docs/system.md 7.6) with bank 0 / 1 and /EA low
  function hya(a : natural; bank : natural) return natural is
  begin
    if a < 16#2000# then return 16#110000# + a; end if;                 -- EPROM 0000-1FFF (read only)
    if bank < 2 then return 16#100000# + bank * 16#4000# + (a mod 16#4000#); end if;
    return 16#200000# + (bank - 2) * 16#4000# + (a mod 16#4000#);       -- card 0 (mounted, writable; 6.2)
  end function;

  impure function sh_byte(a : natural) return std_logic_vector is
  begin
    return shadow.read_ab(a / 2, a mod 2);
  end function;

  function ab_name(i : natural) return string is
  begin
    if i = 0 then return " byte A"; else return " byte B"; end if;
  end function;

  procedure fail(msg : string) is
  begin
    st.error;
    report "tb: " & msg severity error;
  end procedure;
begin
  clk <= not clk after TCLK / 2 when not done;

  dut : entity work.hyperram
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst, pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid,
              pcm_data => pcm_data, hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata, nv_req => nv_req, nv_we => nv_we, nv_n2 => nv_n2,
              nv_addr => nv_addr, nv_wdata => nv_wdata, nv_be => nv_be, nv_ack => nv_ack,
              nv_valid => nv_valid, nv_rdata => nv_rdata, ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq);

  pins : entity work.hyperram_pins
    port map (clk => clk, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq, pin_ck => pin_ck, pin_cs_n => pin_cs_n,
              pin_rst_n => pin_rst_n, pin_dq => pin_dq, pin_rwds => pin_rwds);

  dev : entity work.hyperram_dev
    generic map (TCKD_MIN => TCKD_MIN * 1 ps, TCKD_MAX => TCKD_MAX * 1 ps, TX_PRE => TX_PRE, ROW_STALL => ROW_STALL,
                 QUIET => FAULT /= 0)
    port map (cs_n => pin_cs_n, ck => pin_ck, reset_n => pin_rst_n, dq => pin_dq, rwds => pin_rwds);

  bus0 : entity work.d550_bus
    port map (clk => clk, rst => rst, boot => '0', bus_a => bus_a, bus_as => bus_as, bus_we => bus_we,
              bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din, bus_wait => bus_wait,
              p0 => p0, pm0_4 => pm0_4, ea_n => open, sel => open, addr => open, wdata => open, rd_stb => open,
              wr_stb => open, eprom_a => open, eprom_rd => open, eprom_rdata => x"00", boot_a => open,
              boot_rdata => x"00", work_a => open, work_we => open, work_rdata => x"00", la32_a => open,
              la32_we => open, la32_re => open, la32_rdata => x"00", cho_cs => open, cho_wr => open, cho_rd => open,
              cho_a => open, cho_rdata => x"00", ga_a => open, ga_wr => open, ga_rd => open, ga_rdata => x"00",
              ga_smp => open, bdev_a => open, bdev_wr => open, bdev_rd => open,
              bdev_rdata => x"00", card_bank => open, card_a => open, card_is_st => '0', card_hy_rd => '1',
              card_hy_wr => '1', card_status => x"00", hy_req => b_req, hy_we => b_we, hy_addr => b_addr,
              hy_wdata => b_wdata, hy_valid => hy_valid, hy_rdata => hy_rdata, dirty_tone => open,
              dirty_card => open);

  hy_req   <= d_req when direct else b_req;
  hy_we    <= d_we when direct else b_we;
  hy_addr  <= d_addr when direct else b_addr;
  hy_wdata <= d_wdata when direct else b_wdata;
  process (clk)
  begin
    if rising_edge(clk) then
      if hy_valid = '1' then hv_c <= cyc(now); end if;
      if nv_valid = '1' then nv_c <= cyc(now); end if;
      if pcm_valid = '1' then pv_c <= cyc(now); end if;
    end if;
  end process;

  -- ---- the pins: CS# low and high times in clocks (the transaction table, measured) ----
  mon : process
    variable tf, tr : time := 0 ns;
    variable first : boolean := true;
    variable lo, hi : integer;
  begin
    wait until falling_edge(pin_cs_n);
    if not first then
      hi := integer((now - tr) / (TCLK / 10));            -- tenths of a clock
      st.add(6, hi);
      st.add(7, integer((now - tf) / (TCLK / 10)));
    end if;
    tf := now;
    wait until rising_edge(pin_cs_n);
    tr := now;
    lo := integer(real((now - tf) / 1 fs) / real(TCLK / 1 fs));
    if lo >= 5 and lo <= 16 then st.add(10 + lo - 5, lo); end if;
    first := false;
  end process;

  -- ---- the LA32's PCM port: q_pcm entries (t = cycle of the first request, a = word 1, b = word 2) ----
  pcm : process
    variable e : ev_t;
    type exp_t is array (0 to 1) of integer;
    variable ea, et : exp_t;
    variable n_exp : natural;
    variable c : integer;
    variable c1 : integer := 0;
    variable w : std_logic_vector(15 downto 0);
    procedure check_answers is
    begin
      if pcm_valid = '1' then
        if n_exp = 0 then
          fail("a PCM answer nobody asked for");
        else
          c := cyc(now);
          w := sh_byte(2 * ea(0) + 1) & sh_byte(2 * ea(0));             -- low byte = even address
          if pcm_data /= w then
            fail("PCM word " & to_hstring(to_unsigned(ea(0), 19)) & " = " & to_hstring(pcm_data) & ", expected " & to_hstring(w));
          end if;
          if et(0) = 0 then
            st.add(0, c - c1);
            if c - c1 > 74 then fail("PCM word 1 late: " & integer'image(c - c1) & " clocks behind its request (74)"); end if;
            if c - c1 > PCM1_MAX then fail("PCM word 1: " & integer'image(c - c1) & " clocks, more than PCM first allows (" & integer'image(PCM1_MAX) & ")"); end if;
          else
            st.add(1, c - (c1 + 2));
            if c - (c1 + 2) > 73 then fail("PCM word 2 late: " & integer'image(c - c1 - 2) & " clocks (73)"); end if;
            if c - (c1 + 2) > PCM2_MAX then fail("PCM word 2: " & integer'image(c - c1 - 2) & " clocks, more than PCM first allows (" & integer'image(PCM2_MAX) & ")"); end if;
          end if;
          ea(0) := ea(1); et(0) := et(1); n_exp := n_exp - 1;
        end if;
      end if;
    end procedure;
  begin
    n_exp := 0;
    loop
      wait until rising_edge(clk);
      check_answers;
      pcm_req <= '0';
      if not q_pcm.empty and n_exp = 0 then
        e := q_pcm.head;
        if cyc(now) + 1 >= e.t then
          q_pcm.pop; pcm_busy <= true;
          -- the request clock: slot clock 6, the second at 8
          pcm_req <= '1'; pcm_addr <= to_unsigned(e.a, 19); c1 := cyc(now) + 1;
          ea(0) := e.a; et(0) := 0; ea(1) := e.b; et(1) := 1; n_exp := 2;
          wait until rising_edge(clk); check_answers;
          pcm_req <= '0';
          wait until rising_edge(clk); check_answers;
          pcm_req <= '1'; pcm_addr <= to_unsigned(e.b, 19);
          st.add(9, 1);
        end if;
      end if;
      if n_exp = 0 then pcm_busy <= false; end if;
      if cyc(now) - c1 > 200 and n_exp /= 0 then fail("PCM answers missing"); n_exp := 0; end if;
    end loop;
  end process;

  -- ---- the flash CPU: q_nv entries (t = not before this cycle, a = word address, b = kind: 0 a single read, 1 a
  -- two-word read, 2 a one-word write, 3 a two-word write; c = the first word's data, d = the second word's data +
  -- 65536 * the byte enables (bit 0 the first word's even byte ... bit 3 the second word's odd byte)); one request
  -- open at a time: the next at the earliest in the clock after nv_ack and the read's answers ----
  nvp : process
    variable e : ev_t;
    variable c1, c_ack : integer;
    variable open_a, n_ans, kind : integer := -1;
    variable acked : boolean := true;
    variable w : std_logic_vector(15 downto 0);
    variable be : natural;
    variable wd : std_logic_vector(31 downto 0);
  begin
    wait until rising_edge(clk);
    nv_req <= '0';
    if nv_ack = '1' then
      if acked then fail("an nv_ack nobody asked for"); end if;
      acked := true; c_ack := cyc(now);
      if kind >= 2 then st.add(5, c_ack - c1); end if;
    end if;
    if nv_valid = '1' then
      if open_a < 0 or n_ans = 0 then
        fail("a flash CPU answer nobody asked for");
      else
        w := sh_byte(2 * open_a + 1) & sh_byte(2 * open_a);
        if nv_rdata /= w then fail("flash CPU word " & to_hstring(to_unsigned(open_a, 22)) & " = " & to_hstring(nv_rdata) & ", expected " & to_hstring(w)); end if;
        if kind = 1 and n_ans = 1 then st.add(23, cyc(now) - c1); else st.add(4, cyc(now) - c1); end if;
        open_a := open_a + 1; n_ans := n_ans - 1;
      end if;
    end if;
    if acked and open_a >= 0 and n_ans = 0 then open_a := -1; nv_end_c <= cyc(now); end if;
    if open_a < 0 and not q_nv.empty then
      e := q_nv.head;
      if cyc(now) + 1 >= e.t then
        q_nv.pop;
        kind := e.b; acked := false; c1 := cyc(now) + 1;
        be := (e.d / 65536) mod 16;
        wd := std_logic_vector(to_unsigned(e.d mod 65536, 16)) & std_logic_vector(to_unsigned(e.c mod 65536, 16));
        nv_req <= '1'; nv_addr <= to_unsigned(e.a, 22); nv_we <= b2s(kind >= 2); nv_n2 <= b2s(kind mod 2 = 1);
        nv_wdata <= wd; nv_be <= std_logic_vector(to_unsigned(be, 4));
        open_a := e.a; n_ans := 0;
        if kind < 2 then
          n_ans := 1 + kind;
        else                                          -- the shadow takes the bytes enabled, at the request
          for i in 0 to 1 + 2 * (kind - 2) loop
            if (be / 2**i) mod 2 = 1 then
              shadow.write_ab(e.a + i / 2, i mod 2, wd(8 * i + 7 downto 8 * i));
            end if;
          end loop;
        end if;
      end if;
    end if;
    if open_a >= 0 and cyc(now) - c1 > 5000 then fail("flash CPU answer or nv_ack missing"); open_a := -1; acked := true; end if;
    nv_busy <= open_a >= 0 or not q_nv.empty;
  end process;

  -- ---- the CPU: q_cpu entries (t = not before this cycle, a = CPU address, b = 1 write / 0 read, c = data,
  -- d = bank 0 .. 3 + 4 * companions + 8 * the flash CPU's kind (its q_nv kind 0 - 3): then c = (offN + 100) + 1000 *
  -- (offP + 100) + 1000000 * kind: a flash CPU access (offN /= 99) and a PCM pair (offP /= 99; kind 0 two reads, 1
  -- neighbours) whose first request is offN / offP
  -- clocks from the CPU's own request (its clock predicted from the crystal enables ahead)); the bus cycle with the core's edges (hdl/d550/tb/tb_d550_log.vhd's player, at real time) ----
  cpu : process
    variable e : ev_t;
    variable acc : natural := 0;
    variable wlast : std_logic;
    variable nwait : natural;
    variable c_req, c_val : integer;
    variable got, expb : std_logic_vector(7 downto 0);
    variable isw : boolean;
    variable ha : natural;
    variable k, n, ph, pred : integer;
    variable wd8 : natural;
    variable s2c, d0c : integer;

    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ps;                       -- the registers of this edge settled: reads see this clock's values
      acc := (acc + 125) mod 1024;
      if hy_req = '1' and c_req < 0 then c_req := cyc(now); end if;   -- (sampled in the clock it is high)
      if hy_valid = '1' and c_val < 0 then c_val := cyc(now); end if;
    end procedure;
    -- one phase: to the clock with the crystal enable; wlast = bus_wait in its last clock
    procedure phase is
      variable ce : boolean;
    begin
      loop
        ce := acc + 125 >= 1024;
        wlast := bus_wait;
        tick;
        exit when ce;
      end loop;
    end procedure;
  begin
    wait until rising_edge(clk);
    loop
      if q_cpu.empty then
        cpu_busy <= false;
        tick;
      else
        e := q_cpu.head;
        if cyc(now) < e.t then
          tick;
        else
          q_cpu.pop; cpu_busy <= true;
          isw := e.b = 1;
          p0 <= (5 => '0', 7 => std_logic(to_unsigned(e.d mod 4, 2)(1)),
                 6 => std_logic(to_unsigned(e.d mod 4, 2)(0)), others => '0');
          ha := hya(e.a mod 65536, e.d mod 4);
          wd8 := e.c mod 256 when e.d < 4 else e.a mod 256;
          if e.d >= 4 then
            -- the clock of the CPU's request: the edge that ends T1's second phase (read) or T2's (write) + 1
            k := acc; n := 0; ph := 0;
            loop
              n := n + 1;
              if k + 125 >= 1024 then ph := ph + 1; end if;
              k := (k + 125) mod 1024;
              exit when ph = 2 + 2 * e.b;
            end loop;
            pred := cyc(now) + n + 1;
            if (e.c mod 1000) /= 199 then
              if e.d / 8 >= 2 then                    -- a write: in the harbor, which no other client reads
                q_nv.push((pred + (e.c mod 1000) - 100 + 1, 16#94000# + 2 * (e.a mod 256), e.d / 8,
                           16#1234# + e.a mod 256, 16#5678# + 15 * 65536));
              else
                q_nv.push((pred + (e.c mod 1000) - 100 + 1, 16#54600# + 2 * (e.a mod 256), e.d / 8, 0, 0));
              end if;
            end if;
            if ((e.c / 1000) mod 1000) /= 199 then
              if e.c / 1000000 = 1 then
                q_pcm.push((pred + (e.c / 1000) mod 1000 - 100 + 1, 16#26000# + 2 * (e.a mod 256), 16#26001# + 2 * (e.a mod 256), 0, 0));
              else
                q_pcm.push((pred + (e.c / 1000) mod 1000 - 100 + 1, 16#26000# + 2 * (e.a mod 256), 16#46000# + (e.a mod 256), 0, 0));
              end if;
            end if;
          end if;
          c_req := -1; c_val := -1; nwait := 0;
          -- T1 (two phases, nothing at the bus)
          phase; phase;
          s2c := cyc(now);
          -- T2: the S that ends T1 puts out the address, bus_we and the address strobe for one phase
          bus_a <= to_unsigned(e.a mod 65536, 16); bus_as <= '1'; bus_we <= '1' when isw else '0';
          bus_dout <= std_logic_vector(to_unsigned(wd8, 8));
          phase;
          bus_as <= '0';
          phase;
          -- T3: the strobe; at the S in front of the last state bus_wait inserts a wait state
          if isw then bus_wr <= '1'; else bus_rd <= '1'; end if;
          phase; phase;
          d0c := cyc(now);
          while wlast = '1' loop
            nwait := nwait + 1;
            if nwait > 20 then fail("bus_wait high after 20 wait states"); exit; end if;
            phase; phase;
          end loop;
          -- the last state's first half: the byte taken in its last clock
          loop
            if acc + 125 >= 1024 then
              got := bus_din;
              tick;
              exit;
            end if;
            tick;
          end loop;
          bus_rd <= '0'; bus_wr <= '0';
          phase;
          if isw then
            if ha < 16#110000# or ha >= 16#200000# then     -- (the EPROM's 110000-111FFF is read only)
              shadow.write_ab(ha / 2, ha mod 2, std_logic_vector(to_unsigned(wd8, 8)));
            end if;
          else
            expb := sh_byte(ha);
            if got /= expb then
              fail("CPU read " & to_hstring(to_unsigned(e.a, 16)) & " (HyperRAM " & to_hstring(to_unsigned(ha, 23)) &
                   ") = " & to_hstring(got) & ", expected " & to_hstring(expb));
            end if;
            if c_req < 0 or c_val < 0 then
              fail("CPU read without request or answer");
            else
              st.add(2, c_val - c_req); st.add(3, nwait);
              if DBG then report "tb: CPU read lat " & integer'image(c_val - c_req) & " waits " & integer'image(nwait) & " S2 " & integer'image(s2c) & " req " & integer'image(c_req) & " val " & integer'image(c_val) & " D0 " & integer'image(d0c) severity note; end if;
              if c_val - c_req > 62 then st.add(22, c_val - c_req); end if;   -- beyond two waits' budget
              if c_val - c_req > CPU_MAX then
                fail("CPU read " & to_hstring(to_unsigned(e.a mod 65536, 16)) & ": " & integer'image(c_val - c_req) &
                     " clocks, more than PCM > CPU > writer allows (" & integer'image(CPU_MAX) & ")");
              end if;
            end if;
          end if;
          st.add(8, 1);
        end if;
      end if;
    end loop;
  end process;

  -- ---- the director ----
  main : process
    variable l : line;
    variable s1, s2 : positive := SEED;
    variable r : real;
    variable base, a : integer;
    variable x : natural;
    variable b2 : boolean;

    impure function rnd(n : natural) return natural is
    begin
      uniform(s1, s2, r);
      return natural(floor(r * real(n)));
    end function;
    procedure say(s : string) is
    begin
      write(l, s); writeline(output, l);
    end procedure;
    procedure idle is
    begin
      loop
        wait until rising_edge(clk);
        exit when q_pcm.empty and q_nv.empty and q_cpu.empty and not cpu_busy and not pcm_busy and not nv_busy;
      end loop;
      for i in 1 to 40 loop wait until rising_edge(clk); end loop;     -- the last transaction's tail
    end procedure;
    impure function now_c return integer is begin return cyc(now); end function;
    procedure pcm_pair(t : integer; w1, w2 : natural) is begin q_pcm.push((t, w1, w2, 0, 0)); end procedure;
    procedure nv_read(t : integer; w : natural) is begin q_nv.push((t, w, 0, 0, 0)); end procedure;
    procedure nv_acc(t : integer; w : natural; kind : natural; d1, d2, be : natural) is
    begin
      q_nv.push((t, w, kind, d1, d2 + 65536 * be));
    end procedure;
    procedure cpu_acc(t : integer; ad : natural; wr : boolean; d : natural; bank : natural) is
    begin
      q_cpu.push((t, ad, b2n(wr), d, bank));
    end procedure;
    procedure cpu_comp(ad : natural; wr : boolean; offn, offp : integer; kind : natural; nvk : natural := 0) is
    begin
      q_cpu.push((0, ad, b2n(wr), (offn + 100) + 1000 * (offp + 100) + 1000000 * kind, 4 + 8 * nvk));
    end procedure;
    procedure clr is begin for i in 0 to N_ST - 1 loop st.clear(i); end loop; end procedure;
    function nv_name(k : natural) return string is
    begin
      case k is
        when 0 => return "single read";
        when 1 => return "two-word read";
        when 2 => return "one-word write";
        when others => return "two-word write";
      end case;
    end function;
    function cl(c : integer) return string is
    begin
      return integer'image(c) & " clocks = " & integer'image(integer(real(c) * 10.1725)) & " ns";
    end function;
  begin
    -- ---- reset, the device's power-up time, the CR0 write and the two reads behind it ----
    for i in 1 to 4 loop wait until rising_edge(clk); end loop;
    rst <= '0';
    wait until ready = '1' for 200 us;
    if ready /= '1' then fail("ready never came"); end if;
    say("init: ready after " & integer'image(now_c) & " clocks; ID0 " & to_hstring(id0) & " CR0 " & to_hstring(cr0rb));
    if id0 /= x"0C83" then fail("ID0 read back " & to_hstring(id0)); end if;
    if cr0rb /= CR0_VAL then fail("CR0 read back " & to_hstring(cr0rb)); end if;
    if dev_mem.counted(3) /= 1 or dev_mem.counted(4) /= 2 then fail("init: not one register write and two reads"); end if;

    if SCEN mod 2 = 1 then
      -- ---- 1: every transaction alone ----
      clr;
      cpu_acc(0, 16#8001#, true, 16#A5#, 0); cpu_acc(0, 16#8002#, true, 16#5A#, 0);   -- byte B, byte A
      cpu_acc(0, 16#8001#, false, 0, 0); cpu_acc(0, 16#8002#, false, 0, 0); cpu_acc(0, 16#8000#, false, 0, 0);
      cpu_acc(0, 16#0123#, false, 0, 0);                                            -- EPROM 0000-1FFF
      cpu_acc(0, 16#BFFF#, true, 16#3C#, 1); cpu_acc(0, 16#BFFF#, false, 0, 1);      -- bank 1
      cpu_acc(0, 16#9000#, true, 16#11#, 2); cpu_acc(0, 16#9000#, false, 0, 2);      -- card
      idle;
      say("alone: CPU read " & cl(st.mx(2)) & " (" & integer'image(st.mx(3)) & " waits)");
      clr;
      pcm_pair(now_c + 5, 16#20010#, 16#20011#); idle;                              -- neighbours: one two-word read
      say("alone: PCM neighbours word 1 " & cl(st.mx(0)) & ", word 2 " & cl(st.mx(1)));
      clr;
      pcm_pair(now_c + 5, 16#20010#, 16#40000#); idle;                              -- two-level: two reads
      say("alone: PCM two reads word 1 " & cl(st.mx(0)) & ", word 2 " & cl(st.mx(1)));
      clr;
      pcm_pair(now_c + 5, 16#201FF#, 16#20200#); idle;                              -- across a row: two reads
      pcm_pair(now_c + 5, 16#7FFFF#, 16#00000#); idle;                              -- the loop's wrap
      pcm_pair(now_c + 5, 16#3FFFF#, 16#3FFFE#); idle;
      say("alone: PCM row / wrap word 1 " & cl(st.mx(0)) & ", word 2 " & cl(st.mx(1)));
      clr;
      nv_read(now_c + 5, 16#54000#); idle;
      say("alone: writer read " & cl(st.mx(4)));
      -- the transaction table at the pins: CS# low per kind, CS# high, fall to fall in a queue
      clr;
      nv_read(0, 16#54001#); idle;
      pcm_pair(now_c + 5, 16#20030#, 16#20031#); idle;
      cpu_acc(0, 16#8010#, true, 16#77#, 0); idle;
      pcm_pair(now_c + 5, 16#20040#, 16#30000#); idle;                              -- two reads back to back
      nv_acc(0, 16#94010#, 3, 16#1357#, 16#2468#, 15); idle;                        -- the flash CPU's two-word write
      nv_acc(0, 16#94010#, 1, 0, 0, 0); idle;                                       -- and its two-word read (two)
      for i in 5 to 16 loop
        if st.cnt(10 + i - 5) > 0 then say("pins: CS# low " & integer'image(i) & " clocks: " & integer'image(st.cnt(10 + i - 5)) & " transactions"); end if;
      end loop;
      say("pins: CS# high at least " & integer'image(st.mn(6) / 10) & "." & integer'image(st.mn(6) mod 10) &
          " clocks; CS# fall to fall at least " & integer'image(st.mn(7) / 10) & "." & integer'image(st.mn(7) mod 10) & " clocks");
    end if;

    if (SCEN / 2) mod 2 = 1 then
      -- ---- 2: the worst cases of 7.8 (each swept over the clock at which the others' requests come; offsets are
      -- clocks from the CPU's request, see the CPU player) ----
      -- PCM: a transaction of each other kind in progress, the pair arriving dp clocks into it
      clr;
      for nb in 0 to 1 loop
        for dp in -2 to 16 loop
          base := now_c + 30;
          nv_read(base, 16#54100# + dp + 2);
          if nb = 1 then pcm_pair(base + dp + 1, 16#21000# + 4 * dp + 8, 16#21001# + 4 * dp + 8);
          else pcm_pair(base + dp + 1, 16#21000# + 4 * dp + 8, 16#41000# + 4 * dp + 8); end if;
          idle;
          cpu_comp(16#8100# + dp + 2, false, 99, dp, nb);          -- the CPU's read in progress
          idle;
          cpu_comp(16#8140# + dp + 2, true, 99, dp, nb);           -- the CPU's write in progress
          idle;
        end loop;
      end loop;
      for nb in 0 to 1 loop                                          -- a two-word write of the flash CPU in progress
        for dp in -2 to 16 loop
          base := now_c + 30;
          nv_acc(base, 16#94200# + 2 * (dp + 2), 3, 16#A000# + dp + 2, 16#B000# + dp + 2, 15);
          if nb = 1 then pcm_pair(base + dp + 1, 16#21800# + 4 * dp + 8, 16#21801# + 4 * dp + 8);
          else pcm_pair(base + dp + 1, 16#21800# + 4 * dp + 8, 16#41800# + 4 * dp + 8); end if;
          idle;
        end loop;
      end loop;
      say("worst PCM (one transaction in progress): word 1 " & cl(st.mx(0)) & " (deadline 74 clocks = 753 ns), word 2 " &
          cl(st.mx(1)) & " (deadline 73 = 742 ns); 7.8: 426 ns");
      -- CPU: a writer read in progress, a PCM pair (two reads, then one two-word read) behind it, the CPU's read
      for nb in 0 to 1 loop
        clr;
        for offn in -4 to 0 loop
          for op in -4 to 16 loop
            if op >= offn then
              cpu_comp(16#8200# + 16 * (offn + 4) + op + 4, false, offn, op, nb);
              idle;
            end if;
          end loop;
        end loop;
        if nb = 0 then
          say("worst CPU (in progress + two PCM reads + its own): " & cl(st.mx(2)) & ", " & integer'image(st.mx(3)) &
              " waits, " & integer'image(st.cnt(22)) & " of " & integer'image(st.cnt(2)) & " alignments beyond 62 clocks" &
              "; 7.8: 568 ns, two waits (the request to answer budget for two waits: 62 clocks, R .. V = 63 = 641 ns)");
        else
          say("worst CPU (in progress + one two-word PCM read + its own): " & cl(st.mx(2)) & ", " & integer'image(st.mx(3)) & " waits");
        end if;
      end loop;
      -- CPU: the same with each other kind of the flash CPU's access in progress (a two-word read, a one-word
      -- write, a two-word write)
      for nvk in 1 to 3 loop
        clr;
        for offn in -4 to 0 loop
          for op in -4 to 16 loop
            if op >= offn then
              cpu_comp(16#8200# + 16 * (offn + 4) + op + 4, false, offn, op, 0, nvk);
              idle;
            end if;
          end loop;
        end loop;
        say("worst CPU (the flash CPU's " & nv_name(nvk) & " in progress + two PCM reads + its own): " & cl(st.mx(2)) &
            ", " & integer'image(st.mx(3)) & " waits, " & integer'image(st.cnt(22)) & " of " & integer'image(st.cnt(2)) &
            " alignments beyond 62 clocks");
      end loop;
      -- CPU: a two-word PCM read in progress, then the CPU's read
      clr;
      for op in -30 to 0 loop
        cpu_comp(16#8400# + op + 30, false, 99, op, 1);
        idle;
      end loop;
      say("two-word PCM read in progress + the CPU's read: " & cl(st.mx(2)) & ", " & integer'image(st.mx(3)) &
          " waits; 7.8: 295 ns, no wait (the budget for none: 29 clocks, R .. V = 30 = 305 ns)");
      -- CPU: one transaction in progress (a writer read)
      clr;
      for offn in -20 to 0 loop
        cpu_comp(16#8500# + offn + 20, false, offn, 99, 0);
        idle;
      end loop;
      say("one transaction in progress + the CPU's read: " & cl(st.mx(2)) & ", " & integer'image(st.mx(3)) &
          " waits; 7.8: 284 ns, no wait");
      -- CPU: one transaction in progress and one PCM read in front (one PCM word, 7.8: 426 ns, one wait)
      clr;
      for offn in -4 to 0 loop
        for op in -4 to 12 loop
          if op >= offn then
            cpu_comp(16#8540# + 16 * (offn + 4) + op + 4, false, offn, op, 1);
            idle;
          end if;
        end loop;
      end loop;
      say("in progress + one two-word PCM read in front + the CPU's read: " & cl(st.mx(2)) & ", " &
          integer'image(st.mx(3)) & " waits; 7.8 (one PCM word): 426 ns, one wait");
    end if;

    if (SCEN / 4) mod 2 = 1 then
      -- ---- 4: a read right behind the CPU's own write, the write held up by a writer read and a PCM pair ----
      clr;
      for offn in -4 to 0 loop
        for op in -4 to 14 loop
          if op >= offn then
            a := 16#8600# + 32 * (offn + 4) + op + 4;
            cpu_comp(a, true, offn, op, 0);                          -- the byte written: a mod 256
            cpu_acc(0, a, false, 0, 0);                            -- read back at once
            idle;
          end if;
        end loop;
      end loop;
      say("read behind its own write: " & cl(st.mx(2)) & ", " & integer'image(st.mx(3)) & " waits (" &
          integer'image(st.cnt(2)) & " reads)");
    end if;

    if (SCEN / 8) mod 2 = 1 then
      -- ---- 8: the soak: PCM slots every 96 clocks, CPU accesses and writer reads at random ----
      clr;
      base := now_c + 20;
      for i in 0 to N_SOAK - 1 loop
        a := rnd(16#4000#);
        case rnd(8) is
          when 0 | 1 | 2 => cpu_acc(0, 16#8000# + a, true, rnd(256), rnd(2));
          when 3 | 4 | 5 => cpu_acc(0, 16#8000# + a, false, 0, rnd(2));
          when 6 => cpu_acc(0, rnd(16#2000#), false, 0, 0);
          when others => cpu_acc(0, 16#8000# + a, false, 0, 2 + rnd(2));
        end case;
      end loop;
      for i in 0 to N_SOAK - 1 loop
        a := 16#20000# + rnd(16#40000#);
        b2 := rnd(10) < 7;
        if b2 then pcm_pair(base + 96 * i + rnd(3), a, a + 1);
        else pcm_pair(base + 96 * i + rnd(3), a, 16#20000# + rnd(16#40000#)); end if;
        if rnd(3) = 0 then
          case rnd(4) is
            when 0 => nv_read(base + 96 * i + rnd(96), 16#54000# + rnd(16#4000#));
            when 1 => nv_acc(base + 96 * i + rnd(96), 16#94000# + 2 * rnd(16#2000#), 1, 0, 0, 0);
            when 2 => nv_acc(base + 96 * i + rnd(96), 16#94000# + rnd(16#4000#), 2, rnd(65536), 0, 1 + rnd(3));
            when others => nv_acc(base + 96 * i + rnd(96), 16#94000# + 2 * rnd(16#2000#), 3, rnd(65536), rnd(65536), rnd(16));
          end case;
        end if;
      end loop;
      idle;
      say("soak: " & integer'image(st.cnt(8)) & " CPU accesses (" & integer'image(st.cnt(2)) & " reads: at most " &
          cl(st.mx(2)) & ", " & integer'image(st.mx(3)) & " waits), " & integer'image(st.cnt(9)) &
          " PCM pairs (word 1 at most " & integer'image(st.mx(0)) & ", word 2 " & integer'image(st.mx(1)) &
          " clocks), " & integer'image(st.cnt(4)) & " flash CPU read words (at most " & integer'image(st.mx(4)) &
          " clocks), " & integer'image(st.cnt(5)) & " flash CPU writes (taken at most " & integer'image(st.mx(5)) &
          " clocks after the request)");
    end if;

    if (SCEN / 16) mod 2 = 1 then
      -- ---- 16: the CPU port driven directly (not through d550_bus, which cannot make these cases with this
      -- controller's times, README 2.2): a read queued behind an open write; the order of the answers ----
      direct <= true;
      for i in 0 to 15 loop
        -- (a) a writer read in progress; a CPU write and, i mod 4 clocks behind it, a read of the same byte
        nv_read(now_c + 2, 16#54700# + i);
        for c in 1 to 4 loop wait until rising_edge(clk); end loop;
        wait for 1 ps;
        a := 16#100400# + i;
        d_req <= '1'; d_we <= '1'; d_addr <= to_unsigned(a, 23); d_wdata <= std_logic_vector(to_unsigned(16#C3# + i, 8));
        shadow.write_ab(a / 2, a mod 2, std_logic_vector(to_unsigned(16#C3# + i, 8)));
        wait until rising_edge(clk); wait for 1 ps;
        d_req <= '0';
        for c in 1 to i mod 4 loop wait until rising_edge(clk); end loop;
        wait for 1 ps;
        d_req <= '1'; d_we <= '0'; d_addr <= to_unsigned(a, 23);
        wait until rising_edge(clk); wait for 1 ps;
        d_req <= '0';
        loop
          wait until rising_edge(clk); wait for 1 ps;
          exit when hy_valid = '1';
        end loop;
        if hy_rdata /= sh_byte(a) then
          fail("direct: the read behind the open write returned " & to_hstring(hy_rdata) & ", written " & to_hstring(sh_byte(a)));
        end if;
        idle;
        -- (b) a two-word PCM read in progress; a writer read and, a clock later, a CPU read: the CPU's first
        pcm_pair(now_c + 2, 16#27000# + 2 * i, 16#27001# + 2 * i);
        nv_read(now_c + 6 + i mod 3, 16#54800# + i);
        for c in 1 to 7 + i mod 3 loop wait until rising_edge(clk); end loop;
        wait for 1 ps;
        d_req <= '1'; d_we <= '0'; d_addr <= to_unsigned(16#100500# + i, 23);
        wait until rising_edge(clk); wait for 1 ps;
        d_req <= '0';
        loop
          wait until rising_edge(clk); wait for 1 ps;
          exit when hy_valid = '1';
        end loop;
        if hy_rdata /= sh_byte(16#100500# + i) then fail("direct: CPU read " & to_hstring(hy_rdata)); end if;
        idle;
        if not (hv_c < nv_c) then fail("direct: the writer's read was answered before the CPU's"); end if;
        -- (c) a writer read in progress; a PCM pair and a CPU read waiting together: the PCM's first
        nv_read(now_c + 2, 16#54900# + i);
        pcm_pair(now_c + 4, 16#28000# + i, 16#48000# + i);
        for c in 1 to 7 + i mod 3 loop wait until rising_edge(clk); end loop;
        wait for 1 ps;
        d_req <= '1'; d_we <= '0'; d_addr <= to_unsigned(16#100600# + i, 23);
        wait until rising_edge(clk); wait for 1 ps;
        d_req <= '0';
        idle;
        if not (pv_c < hv_c) then fail("direct: the CPU's read was answered before the PCM's"); end if;
      end loop;
      direct <= false;
      say("direct: 16 reads behind an open write, 16 CPU before writer, 16 PCM before CPU checked");
    end if;

    if (SCEN / 32) mod 2 = 1 then
      -- ---- 32: the flash CPU's port. (a) every kind with its byte enables, alone: writes into the tone RAM's area
      -- (word 80700H = byte 100E00H), read back by the flash CPU's single and two-word reads and by the CPU's byte
      -- reads (bank 0, 8E00H ...): the byte mapping across clients ----
      clr;
      for i in 0 to 15 loop
        nv_acc(0, 16#80700# + 4 * i, 3, 16#FFFF#, 16#FFFF#, 15);                -- a base pattern
        nv_acc(0, 16#80702# + 4 * i, 3, 16#EEEE#, 16#EEEE#, 15);
        nv_acc(0, 16#80700# + 4 * i, 3, 16#1100# + 16#11# * i, 16#3300# + 16#22# * i, i);   -- every byte enable
        nv_acc(0, 16#80702# + 4 * i, 2, 16#5500# + 16#44# * i, 0, i mod 4);
      end loop;
      idle;
      say("flash CPU alone: a write taken " & cl(st.mn(5)) & " .. " & cl(st.mx(5)) & " after its request");
      clr;
      for i in 0 to 15 loop
        nv_acc(0, 16#80700# + 4 * i, 1, 0, 0, 0);
        nv_read(0, 16#80702# + 4 * i); nv_read(0, 16#80703# + 4 * i);
      end loop;
      idle;
      say("flash CPU alone: single read " & cl(st.mx(4)) & ", two-word read's second word " & cl(st.mx(23)));
      for i in 0 to 63 loop
        cpu_acc(0, 16#8E00# + i, false, 0, 0);
      end loop;
      idle;
      -- (b) a snapshot (two-word reads of the tone RAM, two-word writes into the harbor, back to back) and then a
      -- compare (two-word reads of the harbor and the shadow, alternately), with a PCM slot every 96 clocks (70 %
      -- neighbours) and CPU accesses at random (reads of banks 0 / 1, writes into bank 1's upper half, which the
      -- flash CPU does not read here)
      clr;
      base := now_c + 20;
      for i in 0 to 511 loop
        nv_acc(0, 16#80000# + 2 * i, 1, 0, 0, 0);
        nv_acc(0, 16#94000# + 2 * i, 3, i, 16#8000# + i, 15);
      end loop;
      for i in 0 to 511 loop
        nv_acc(0, 16#94000# + 2 * i, 1, 0, 0, 0);
        nv_acc(0, 16#90000# + 2 * i, 1, 0, 0, 0);
      end loop;
      for i in 0 to 2047 loop
        a := 16#20000# + rnd(16#40000#);
        if rnd(10) < 7 then pcm_pair(base + 96 * i + rnd(3), a, a + 1);
        else pcm_pair(base + 96 * i + rnd(3), a, 16#20000# + rnd(16#40000#)); end if;
      end loop;
      for i in 0 to 299 loop
        if rnd(3) = 0 then cpu_acc(base + 600 * i, 16#A000# + rnd(16#2000#), true, rnd(256), 1);
        else cpu_acc(base + 600 * i, 16#8000# + rnd(16#4000#), false, 0, rnd(2)); end if;
      end loop;
      idle;
      say("snapshot + compare (1 024 two-word reads, 512 two-word writes) in " & integer'image(nv_end_c - base) &
          " clocks, PCM slots and CPU accesses beside them: PCM word 1 at most " & integer'image(st.mx(0)) &
          ", word 2 " & integer'image(st.mx(1)) & " clocks; CPU reads at most " & cl(st.mx(2)) & ", " &
          integer'image(st.mx(3)) & " waits (" & integer'image(st.cnt(2)) & " reads, " & integer'image(st.cnt(22)) &
          " beyond 62 clocks); flash CPU first words at most " & integer'image(st.mx(4)) & ", second words " &
          integer'image(st.mx(23)) & ", writes taken at most " & integer'image(st.mx(5)) & " clocks");
    end if;

    -- ---- the byte mapping in the device's own array: every byte the CPU wrote, A = even ----
    for k in 16#100000# to 16#137FFF# loop                -- 100000-12FFFF and the card 200000-207FFF
      x := k when k < 16#130000# else k - 16#130000# + 16#200000#;
      if dev_mem.read_ab(x / 2, x mod 2) /= sh_byte(x) then
        fail("device byte " & to_hstring(to_unsigned(x, 23)) & " (word " & to_hstring(to_unsigned(x / 2, 22)) &
             ab_name(x mod 2) & ") = " & to_hstring(dev_mem.read_ab(x / 2, x mod 2)) &
             ", expected " & to_hstring(sh_byte(x)));
        exit;
      end if;
    end loop;
    if err /= '0' then fail("the controller's err flag is set"); end if;
    say("device: " & integer'image(dev_mem.counted(0)) & " reads (" & integer'image(dev_mem.counted(1)) &
        " second words), " & integer'image(dev_mem.counted(2)) & " writes, " & integer'image(dev_mem.counted(3)) &
        " register writes, " & integer'image(dev_mem.counted(4)) & " register reads; " &
        integer'image(dev_mem.violations) & " protocol violations");
    if dev_mem.violations /= 0 then st.error; end if;
    if st.errors = 0 then
      say("RESULT PASS");
    else
      say("RESULT FAIL " & integer'image(st.errors) & " errors");
    end if;
    done <= true;
    wait for 100 ns;
    assert st.errors = 0 report "tb_hyperram: failed" severity failure;
    wait;
  end process;
end architecture;
