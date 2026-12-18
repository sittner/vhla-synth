-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_dev: a pin-level model of the IS66WVH8M8BLL (3.0 V, 100 MHz), written from the ISSI data sheet
-- IS66/67WVH8M8ALL/BLL Rev. B2 (09/21/2018; page numbers below), not
-- from the controller (hdl/hyperram/README.md 2.1). Every protocol violation it sees is reported (severity error)
-- and counted (dev_mem.violations).
--
-- Modelled: power-up (tVCS after time 0 and after RESET# high), RESET# (tRP, tRH, tRPH; CR0 back to its default),
-- CS# (tCSHI, tCSS, tCSM, CK idle at both CS# edges), CA capture on six CK edges with tIS / tIH, tRWR at CA[23:16],
-- RWDS during CA (high = 2 latency counts: fixed latency, or variable with a refresh due), the latency count from
-- CA[23:16] (data on CK pulse 3 + count: p. 13 Figure 3.4, p. 14 Figure 3.5), tACC and tRFH per count, register
-- space (ID0, ID1, CR0, CR1; writes with zero latency, never masked, the host must not drive RWDS), linear and legacy
-- wrapped bursts, the write mask (RWDS high = byte masked, preamble low before the latency ends), read data and RWDS
-- edge aligned tCKD behind CK (chosen per transaction in TCKD_MIN .. TCKD_MAX), DQ invalid from TX_PRE before to
-- TX_POST after each RWDS edge (tDSS / tDSH, p. 39), output off at CS# high at once (tOZ, tDSZ: no minimum), an
-- optional stall of ROW_STALL clocks when a linear read crosses a row (p. 13: "may stop RWDS transitions ... when
-- crossing memory array boundaries").
-- The model drives weak levels ('H', 'L', 'W') so that a host driving the same line at the same time is seen.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use work.hyperram_dev_pkg.all;
use work.hyperram_dev_mem.all;

entity hyperram_dev is
  generic (
    T_VCS     : time := 150 us;    -- p. 34 Table 9.5
    RESET_VCS : boolean := true;   -- tVCS also after a hardware reset (Figure 9.6, the stricter reading)
    TRP       : time := 200 ns;    -- p. 36 Table 9.8
    TRH       : time := 200 ns;
    TRPH      : time := 400 ns;
    TCSHI     : time := 10 ns;     -- p. 39 Table 10.3 (3.0 V, 100 MHz)
    TRWR      : time := 40 ns;
    TCSS      : time := 3 ns;
    TDSV      : time := 12 ns;
    TIS       : time := 1 ns;
    TIH       : time := 1 ns;
    TACC      : time := 40 ns;
    TRFH      : time := 40 ns;
    TCSM      : time := 4 us;      -- industrial temperature
    TCKD_MIN  : time := 1 ns;
    TCKD_MAX  : time := 7 ns;
    TX_PRE    : time := 0.8 ns;    -- DQ invalid this long before an RWDS edge (tDSH)
    TX_POST   : time := 0.8 ns;    -- and valid this long after it (tDSS)
    REFRESH   : natural := 8;      -- variable latency: one transaction in REFRESH has a refresh due (0: never)
    ROW_STALL : natural := 0;
    SEED      : positive := 11;
    QUIET     : boolean := false   -- no report per violation (the planted-fault runs count them)
  );
  port (
    cs_n    : in    std_logic;
    ck      : in    std_logic;
    reset_n : in    std_logic;
    dq      : inout std_logic_vector(7 downto 0) := (others => 'Z');
    rwds    : inout std_logic := 'Z'
  );
end entity;

architecture model of hyperram_dev is
  function b2i(b : boolean) return natural is
  begin
    if b then return 1; else return 0; end if;
  end function;

  function weak(v : std_logic_vector) return std_logic_vector is
    variable r : std_logic_vector(v'range);
  begin
    for i in v'range loop
      case v(i) is when '0' => r(i) := 'L'; when '1' => r(i) := 'H'; when others => r(i) := 'W'; end case;
    end loop;
    return r;
  end function;
begin
  process
    constant CR0_DEF : std_logic_vector(15 downto 0) := x"8F1F";   -- p. 19 - 20 Table 5.4 defaults
    constant CR1_DEF : std_logic_vector(15 downto 0) := x"0002";   -- p. 23 Table 5.8
    constant ID0     : std_logic_vector(15 downto 0) := x"0C83";   -- 13 row bits (01100), 9 column bits (1000), ISSI (0011): p. 17 - 18
    constant ID1     : std_logic_vector(15 downto 0) := x"0000";   -- HyperRAM
    variable cr0, cr1 : std_logic_vector(15 downto 0);
    variable s1, s2 : positive := SEED;
    variable rnd : real;
    variable t_rdy, t_csr, t_cs, t_rf, t_ca, t_lat : time := 0 ns;
    variable in_rst : boolean := false;
    variable ca : std_logic_vector(47 downto 0);
    variable ok, rise, abort : boolean;
    variable lat2 : boolean;
    variable lc, pulse, cnt : natural;
    variable wa : natural;
    variable bt : std_logic_vector(7 downto 0);
    variable ba, ma : std_logic_vector(7 downto 0);
    variable mk : std_logic;
    variable tck, tpre : time;
    variable drv_rwds : std_logic;
    variable wrap_words : natural;
    variable stall : natural;
    variable rd, regs, linear : boolean;
    variable v : std_logic_vector(15 downto 0);
    variable half : natural;

    procedure viol(msg : string) is
    begin
      dev_mem.violation;
      if not QUIET then
        report "hyperram_dev: " & msg severity error;
      end if;
    end procedure;

    -- the next CK edge, or CS# rising (abort), or RESET# changing (abort)
    procedure edge(r : out boolean; ab : out boolean) is
    begin
      wait on ck, cs_n, reset_n;
      ab := cs_n'event or reset_n'event;
      r := ck = '1';
    end procedure;

    procedure check_setup(nm : string; le : time) is
    begin
      if le < TIS then viol(nm & " changed " & time'image(le) & " before a CK edge (tIS)"); end if;
    end procedure;

    impure function lat_clocks return natural is
    begin
      case cr0(7 downto 4) is
        when "0000" => return 5;
        when "0001" => return 6;
        when "1110" => return 3;
        when "1111" => return 4;
        when others => viol("CR0 latency code reserved"); return 6;
      end case;
    end function;

    impure function rword(w : natural) return std_logic_vector is
    begin
      if regs then
        case w mod 2**12 is
          when 16#000# => return ID0;
          when 16#001# => return ID1;
          when 16#800# => return cr0;
          when 16#801# => return cr1;
          when others => viol("register read of an unknown address"); return x"FFFF";
        end case;
      end if;
      return dev_mem.read_ab(w, 0) & dev_mem.read_ab(w, 1);
    end function;

    impure function next_wa(w : natural) return natural is
      variable n : natural;
    begin
      if linear then return (w + 1) mod 2**22; end if;
      n := (w / wrap_words) * wrap_words;
      return n + ((w + 1) mod wrap_words);
    end function;
  begin
    cr0 := CR0_DEF; cr1 := CR1_DEF;
    t_rdy := T_VCS; t_csr := -1 us; t_rf := -1 us;
    dq <= (others => 'Z'); rwds <= 'Z';
    loop
      wait on cs_n, reset_n;
      -- ---- RESET# ----
      if reset_n'event then
        if reset_n = '0' then
          t_rf := now; in_rst := true; cr0 := CR0_DEF; cr1 := CR1_DEF;
          dq <= (others => 'Z'); rwds <= 'Z';
        elsif reset_n = '1' and in_rst then
          in_rst := false;
          if now - t_rf < TRP then viol("RESET# low " & time'image(now - t_rf) & " (tRP)"); end if;
          if now + TRH > t_rdy then t_rdy := now + TRH; end if;
          if t_rf + TRPH > t_rdy then t_rdy := t_rf + TRPH; end if;
          if RESET_VCS and now + T_VCS > t_rdy then t_rdy := now + T_VCS; end if;
        end if;
        next;
      end if;
      if cs_n /= '0' then
        if cs_n = '1' and ck = '1' then viol("CS# rose with CK high"); end if;
        next;
      end if;
      -- ---- a transaction: CS# fell ----
      t_cs := now;
      if now < t_rdy or reset_n /= '1' then viol("CS# low during power-up or reset (tVCS / tRH / tRPH)"); end if;
      if ck /= '0' then viol("CS# fell with CK high"); end if;
      if now - t_csr < TCSHI then viol("CS# high " & time'image(now - t_csr) & " (tCSHI)"); end if;
      -- RWDS during CA: the refresh indication (p. 20 5.2.1.4, p. 22 5.2.1.3)
      uniform(s1, s2, rnd);
      lat2 := cr0(3) = '1' or (REFRESH > 0 and rnd * real(REFRESH) < 1.0);
      drv_rwds := 'H' when lat2 else 'L';
      rwds <= 'W', drv_rwds after TDSV;
      abort := false;
      for e in 0 to 5 loop
        edge(rise, abort);
        exit when abort;
        if rise /= (e mod 2 = 0) then viol("CK edge out of order in CA"); end if;
        if e = 0 and now - t_cs < TCSS then viol("CS# to CK " & time'image(now - t_cs) & " (tCSS)"); end if;
        if e = 3 then
          t_ca := now;
          if now - t_csr < TRWR then viol("CA[23:16] " & time'image(now - t_csr) & " behind CS# high (tRWR)"); end if;
        end if;
        check_setup("DQ", dq'last_event);
        bt := to_x01(dq);
        if is_x(bt) then viol("DQ unknown at a CA edge"); end if;
        if now - t_cs >= TDSV and rwds /= drv_rwds then viol("RWDS driven by the host during CA"); end if;
        ca(47 - 8 * e downto 40 - 8 * e) := bt;
        wait for TIH;
        if dq'last_event < TIH then viol("DQ changed " & time'image(dq'last_event) & " behind a CA edge (tIH)"); end if;
      end loop;
      if abort then
        viol("CS# high or RESET# during CA");
      else
        rd := ca(47) = '1'; regs := ca(46) = '1'; linear := ca(45) = '1';
        wa := to_integer(unsigned(ca(37 downto 16))) * 8 + to_integer(unsigned(ca(2 downto 0)));
        if ca(44 downto 38) /= "0000000" or ca(15 downto 3) /= (12 downto 0 => '0') then
          viol("CA: an address bit beyond the device or a reserved bit set");
        end if;
        case cr0(1 downto 0) is
          when "00" => wrap_words := 64; when "01" => wrap_words := 32; when "10" => wrap_words := 8;
          when others => wrap_words := 16;
        end case;
        if not linear and cr0(2) = '0' then viol("hybrid wrapped burst: not modelled"); end if;
        if not rd and regs then
          -- ---- register write: zero latency, one word, RWDS not driven by the host (p. 18) ----
          dev_mem.count(3);
          rwds <= 'Z' after 1 ns;
          if not linear then viol("register write with CA[45] = 0"); end if;
          edge(rise, abort);
          if not abort then
            check_setup("DQ", dq'last_event); v(15 downto 8) := to_x01(dq);
            wait for TIH; if dq'last_event < TIH then viol("DQ (tIH)"); end if;
            if rwds = '0' or rwds = '1' then viol("RWDS driven by the host in a register write"); end if;
            edge(rise, abort);
          end if;
          if not abort then
            check_setup("DQ", dq'last_event); v(7 downto 0) := to_x01(dq);
            wait for TIH; if dq'last_event < TIH then viol("DQ (tIH)"); end if;
            if is_x(v) then viol("register data unknown"); end if;
            case wa mod 2**12 is
              when 16#800# =>
                if v(11 downto 8) /= "1111" then viol("CR0 reserved bits 11-8 not written 1"); end if;
                if v(15) = '0' then viol("CR0[15] = 0: deep power down"); end if;
                cr0 := v; cnt := lat_clocks;                                     -- the latency code checked now
              when 16#801# =>
                if v(15 downto 2) /= (13 downto 0 => '0') then viol("CR1 reserved bits not 0"); end if;
                cr1 := v;
              when others => viol("register write to a read-only or unknown register");
            end case;
            -- nothing more may come: one word per register write
            loop
              edge(rise, abort);
              exit when abort;
              if rise then viol("more than one word in a register write"); end if;
            end loop;
          else
            viol("register write ended before its data");
          end if;
        else
          -- ---- memory read / write, register read: the latency count from CA[23:16] ----
          if rd then dev_mem.count(4 * b2i(regs)); else dev_mem.count(2); end if;
          lc := lat_clocks;
          cnt := lc * (1 + b2i(lat2));
          if rd then
            rwds <= 'L' after TCKD_MIN;                -- low through the latency (p. 29 Table 8.1)
          else
            rwds <= 'Z' after 1 ns;                    -- released to the host for the mask
          end if;
          uniform(s1, s2, rnd);
          tck := TCKD_MIN + (TCKD_MAX - TCKD_MIN) * rnd;
          tpre := tck - TX_PRE;                          -- (from the CK edge at the earliest)
          if tpre < 0 ns then tpre := 0 ns; end if;
          pulse := 3; half := 0; stall := 0; abort := false;
          -- CK pulses 4 .. 2 + cnt: latency; the falling edge of pulse 2 + L ends tACC, of 2 + 2 L tRFH
          -- (to the falling edge of pulse 2 + cnt; the data's first edge is the rise of pulse 3 + cnt)
          while not abort loop
            edge(rise, abort);
            exit when abort;
            if rise then
              pulse := pulse + 1;
              if rd and pulse >= 5 and dq /= "ZZZZZZZZ" then viol("DQ driven by the host in a read's latency"); end if;
            else
              if pulse = 2 + lc then
                if now - t_ca < TACC then viol("initial latency " & time'image(now - t_ca) & " (tACC)"); end if;
                t_lat := now;
              elsif pulse = 2 + 2 * lc and lat2 then
                if now - t_lat < TRFH then viol("additional latency " & time'image(now - t_lat) & " (tRFH)"); end if;
              end if;
              if pulse = 2 + cnt and not rd and rwds /= '0' then
                viol("RWDS not driven low by the host at the end of the latency (the mask's preamble)");
              end if;
              exit when pulse = 2 + cnt;
            end if;
          end loop;
          -- data: pulse 3 + cnt on (one word per pulse) until CS# rises
          if not abort then
            loop
              edge(rise, abort);
              exit when abort;
              if rd then
                if rise and stall > 0 then
                  stall := stall - 1;                  -- the device holds RWDS low: no word in this clock
                elsif stall > 0 then
                  null;
                else
                  v := rword(wa);
                  if rise then
                    dq <= transport weak("WWWWWWWW") after tpre;
                    dq <= transport weak(v(15 downto 8)) after tck + TX_POST;
                    rwds <= transport 'H' after tck;
                  else
                    dq <= transport weak("WWWWWWWW") after tpre;
                    dq <= transport weak(v(7 downto 0)) after tck + TX_POST;
                    rwds <= transport 'L' after tck;
                    if linear and ROW_STALL > 0 and wa mod 512 = 511 then stall := ROW_STALL; end if;
                    wa := next_wa(wa);
                    if half = 0 then half := 1; else dev_mem.count(1); end if;
                  end if;
                end if;
              else
                -- write: byte and mask on each edge (p. 15 3.4)
                check_setup("DQ", dq'last_event); check_setup("RWDS", rwds'last_event);
                bt := to_x01(dq); mk := to_x01(rwds);
                wait for TIH;
                if dq'last_event < TIH or rwds'last_event < TIH then viol("DQ / RWDS (tIH) in a write"); end if;
                if mk = 'X' then viol("RWDS (the mask) unknown"); end if;
                if mk = '0' and is_x(bt) then viol("written data unknown"); end if;
                if regs then viol("register read with write data?"); end if;
                if mk = '0' then dev_mem.write_ab(wa, b2i(not rise), bt); end if;
                if not rise then wa := next_wa(wa); end if;
              end if;
            end loop;
          else
            viol("CS# high or RESET# in the latency");
          end if;
        end if;
      end if;
      -- ---- CS# high (or RESET#) ----
      if reset_n'event and reset_n = '0' then
        t_rf := now; in_rst := true; cr0 := CR0_DEF; cr1 := CR1_DEF;
      end if;
      dq <= (others => 'Z'); rwds <= 'Z';            -- tOZ, tDSZ have no minimum
      if cs_n = '1' then
        if ck /= '0' then viol("CS# rose with CK high"); end if;
        if now - t_cs > TCSM then viol("CS# low " & time'image(now - t_cs) & " (tCSM)"); end if;
        t_csr := now;
      end if;
    end loop;
  end process;
end architecture;
