-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Gates 1 and 2: the LA32 core slot for slot against the scheduled reference's LA32_DUMP (docs/la32_registers.md "The
-- scheduled reference"), fed through a FIFO by hdl/la32/tools/tbrun.py. The dump's lines in order:
--   W OFF VAL    a byte write the reference applied here (la32sim's trace): made through the CPU port while the machine
--                stands (ce low), one per clock, between the two slots it fell between
--   Z            the core's reset (la32sim's rst) between two slots; the next slot starts at a frame start again
--   M OFF VAL C  a byte write inside the next slot (la32sim's slotm, tbrun.py collide): made through the CPU port with the
--                machine running, in the slot's clock C (the clock whose number dbg.clk_n shows; SKIP must be off)
--   S ...        after the next slot (96 clocks at ce high): the slot's state words, W46, SM0-2, INTF / INTV (INTV also
--                as a read of offset 000), PRE, the output after the ring stage, the ring operand, the /INT pin
-- And a property (docs/la32_registers.md "/INT step"): /INT never falls less than 2 CPU states (33 clocks at ce high)
-- behind its rise, the time the CPU's noise remover on INTE0 needs to see it high (cpu.md 6.9).
--   R ...        (dumps with ':regs') every temporary of the reference after the slot, against the debug record
--   F ...        after slot 31: the 8 accumulators and the four output words (la_word, saturated)
-- The lines are read by characters (GHDL 5's readline / hread leak memory, the reverb session's finding).
-- PCM memory: the two images (PCMA, PCMB: 256 KiB each, at byte addresses 40000 / 80000); each request answered at the
-- latest clock the core allows (word 1 in clock 80, word 2 in 81), with PCM_EARLY in the clock after the request, with
-- PCM_LAT > 0 PCM_LAT clocks behind its request (word 2: PCM_LAT2 if > 0), with PCM_NONE never (the core then holds the
-- words it has: the deadlines missed are counted, not failed, and at least one must be seen).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_gen_pkg.all;
use work.la32_pkg.all;

entity tb_la32_dump is
  generic (
    DUMP      : string := "";
    PCMA      : string := "roms/pcm/D50-PCM-ROM-A-IC30.bin";
    PCMB      : string := "roms/pcm/D50-PCM-ROM-B-IC29.bin";
    PCM_EARLY : boolean := false;
    SKIP      : boolean := false;     -- the core skips the clocks whose word is empty (49 of 96 run)
    RESYNC    : boolean := false;     -- frame_start also in the last clock of every frame (as the top level gives it)
    PCM_LAT   : natural := 0;         -- > 0: each answer PCM_LAT clocks behind its request (the joined design's ~20)
    PCM_LAT2  : natural := 0;         -- > 0: word 2's answer PCM_LAT2 clocks behind its request (else PCM_LAT)
    PCM_NONE  : boolean := false;     -- the memory never answers
    MAXERR    : positive := 10
  );
end entity;

architecture sim of tb_la32_dump is
  signal clk       : std_logic := '0';
  signal rst       : std_logic := '1';
  signal ce        : std_logic := '0';
  signal frame_start : std_logic := '0';
  signal cpu_cs, cpu_wr : std_logic := '0';
  signal cpu_addr  : unsigned(8 downto 0) := (others => '0');
  signal cpu_din, cpu_dout : std_logic_vector(7 downto 0);
  signal int_n     : std_logic;
  signal pcm_req, pcm_valid : std_logic := '0';
  signal pcm_addr  : unsigned(18 downto 0);
  signal pcm_data  : std_logic_vector(15 downto 0) := (others => '0');
  signal la_word   : la32_words_t;
  signal dbg       : la32_dbg_t;
  signal running   : boolean := true;
  signal loaded    : boolean := false;
  signal short_hi  : natural := 0;                    -- /INT high for fewer than 33 clocks at ce high (the property)

  function clk_after(c : unsigned(6 downto 0)) return natural is      -- the clock after c as the core runs it
  begin
    if SKIP then return NEXTC(to_integer(c)); elsif c = 95 then return 0; else return to_integer(c) + 1; end if;
  end function;
  function count_clks return natural is
    variable n : natural := 0;
  begin
    for c in 0 to 95 loop
      if not SKIP or c = 0 or NEXTC(c - 1) = c then n := n + 1; end if;
    end loop;
    return n;
  end function;
  constant SLOT_CLKS : natural := count_clks;
  type pcm_t is array (0 to 524287) of natural range 0 to 65535;
  shared variable pcm : pcm_t;
begin
  clk <= not clk after 5 ns when running;

  dut : entity work.la32
    generic map (SKIP => SKIP)
    port map (clk => clk, rst => rst, ce => ce, frame_start => frame_start, cpu_cs => cpu_cs, cpu_wr => cpu_wr,
              cpu_addr => cpu_addr, cpu_din => cpu_din, cpu_dout => cpu_dout, int_n => int_n,
              pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid, pcm_data => pcm_data,
              la_word => la_word, dbg => dbg);

  -- the property: /INT's high time in clocks at ce high, from its rise to its fall
  hi_p : process (clk)
    variable n : natural := 0;
    variable prev : std_logic := '1';
  begin
    if rising_edge(clk) then
      if int_n = '0' and prev = '1' and n < 33 and n > 0 then
        short_hi <= short_hi + 1;
        report "/INT fell " & integer'image(n) & " clocks behind its rise" severity error;
      end if;
      if int_n = '1' and prev = '0' then n := 0; end if;
      if int_n = '1' and ce = '1' then n := n + 1; end if;
      prev := int_n;
    end if;
  end process;

  -- the PCM memory: requests in order, answered as the header says (PCM_EARLY, PCM_LAT / PCM_LAT2, PCM_NONE)
  pcm_mem : process
    type char_file is file of character;
    file f : char_file;
    variable c : character;
    variable lo : natural;
    type q_t is array (0 to 1) of natural;
    variable q, qt, ql : q_t;
    variable n, cyc, nreq : natural := 0;
    procedure load(name : string; base : natural) is
    begin
      file_open(f, name, read_mode);
      for i in 0 to 131071 loop
        read(f, c); lo := character'pos(c);
        read(f, c); pcm(base + i) := lo + 256 * character'pos(c);
      end loop;
      file_close(f);
    end procedure;
  begin
    for i in pcm'range loop pcm(i) := 0; end loop;
    load(PCMA, 16#20000#);                              -- byte addresses 40000-7FFFF
    load(PCMB, 16#40000#);                              -- 80000-BFFFF
    loaded <= true;
    loop
      wait until rising_edge(clk);
      cyc := cyc + 1;
      pcm_valid <= '0';
      if pcm_req = '1' and not PCM_NONE then
        q(n) := to_integer(pcm_addr); qt(n) := cyc; n := n + 1;
        if nreq mod 2 = 1 and PCM_LAT2 > 0 then ql(n - 1) := PCM_LAT2; else ql(n - 1) := PCM_LAT; end if;
        nreq := nreq + 1;                                 -- (a slot's requests: word 1, word 2; GL_PCMA restarts the pair)
      end if;
      if n > 0 then
        if (PCM_LAT > 0 and cyc - qt(0) >= ql(0)) or
           (PCM_LAT = 0 and (PCM_EARLY or (clk_after(dbg.clk_n) = 80 and n = 2) or (clk_after(dbg.clk_n) = 81 and n = 1))) then
          pcm_valid <= '1'; pcm_data <= std_logic_vector(to_unsigned(pcm(q(0)), 16));
          q(0) := q(1); qt(0) := qt(1); ql(0) := ql(1); n := n - 1;
        end if;
      end if;
    end loop;
  end process;

  run : process
    type char_file is file of character;
    file fd : char_file;
    variable buf : string(1 to 4096);
    variable len, pos : natural;
    variable frame, slots, frames, rlines, writes, errs, lates : natural := 0;
    variable started : boolean := false;
    variable v : std_logic_vector(31 downto 0);
    variable iv : integer;
    variable ref_slot : natural := 0;
    type mw_t is array (0 to 15) of natural;
    variable m_off, m_val, m_clk : mw_t;
    variable nm, mids : natural := 0;

    procedure get_line is
      variable c : character;
    begin
      len := 0;
      loop
        read(fd, c);
        exit when c = LF;
        len := len + 1; buf(len) := c;
      end loop;
      buf(len + 1) := ' ';
      pos := 1;
    end procedure;
    procedure blanks is
    begin
      while pos <= len and (buf(pos) = ' ' or buf(pos) = '=') loop pos := pos + 1; end loop;
    end procedure;
    procedure hexf(r : out std_logic_vector(31 downto 0)) is   -- one hex field of any length (up to 8 digits)
      variable x : unsigned(31 downto 0) := (others => '0');
      variable d : natural;
    begin
      blanks;
      while pos <= len and buf(pos) /= ' ' loop
        case buf(pos) is
          when '0' to '9' => d := character'pos(buf(pos)) - 48;
          when 'A' to 'F' => d := character'pos(buf(pos)) - 55;
          when 'a' to 'f' => d := character'pos(buf(pos)) - 87;
          when others => report "not a hex digit in the dump: " & buf(1 to len) severity failure;
        end case;
        x := x(27 downto 0) & to_unsigned(d, 4);
        pos := pos + 1;
      end loop;
      r := std_logic_vector(x);
    end procedure;
    procedure decf(r : out integer) is
      variable x : integer := 0;
      variable neg : boolean := false;
    begin
      blanks;
      if buf(pos) = '-' then neg := true; pos := pos + 1; end if;
      while pos <= len and buf(pos) /= ' ' loop
        x := x * 10 + character'pos(buf(pos)) - 48; pos := pos + 1;
      end loop;
      if neg then r := -x; else r := x; end if;
    end procedure;
    procedure name is                                           -- skip 'NAME=' of an R field
    begin
      blanks;
      while buf(pos) /= '=' loop pos := pos + 1; end loop;
    end procedure;
    procedure cmp(what : string; want, got : std_logic_vector) is
    begin
      if want /= got then
        errs := errs + 1;
        if errs <= MAXERR then
          report "frame " & integer'image(frame) & " slot " & integer'image(ref_slot) & " field " & what &
                 ": dump " & to_hstring(want) & ", vhdl " & to_hstring(got) severity error;
        end if;
      end if;
    end procedure;
    procedure cmpi(what : string; want, got : integer) is
    begin
      if want /= got then
        errs := errs + 1;
        if errs <= MAXERR then
          report "frame " & integer'image(frame) & " slot " & integer'image(ref_slot) & " field " & what &
                 ": dump " & integer'image(want) & ", vhdl " & integer'image(got) severity error;
        end if;
      end if;
    end procedure;
    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
    end procedure;
    function sgn(x : std_logic_vector) return integer is
    begin
      return to_integer(signed(x));
    end function;
  begin
    file_open(fd, DUMP, read_mode);
    wait until loaded;
    for i in 1 to 4 loop tick; end loop;
    rst <= '0';
    tick;
    while not endfile(fd) loop
      get_line;
      exit when errs >= MAXERR;
      if len = 0 or buf(1) = '#' then
        next;
      elsif buf(1) = 'X' then
        report "the script sets the state directly ('ram'): not replayable" severity failure;
      elsif buf(1) = 'W' then                                  -- a write between two slots, the machine stands
        pos := 2;
        hexf(v); cpu_addr <= unsigned(v(8 downto 0));
        hexf(v); cpu_din <= v(7 downto 0);
        cpu_cs <= '1'; cpu_wr <= '1';
        tick;
        cpu_cs <= '0'; cpu_wr <= '0';
        writes := writes + 1;
      elsif buf(1) = 'Z' then                                  -- the core's reset between two slots
        rst <= '1'; tick; rst <= '0';
        started := false;                                      -- (it waits for a frame start again)
      elsif buf(1) = 'M' then                                  -- a write inside the next slot, at its clock
        assert not SKIP report "M lines need the real cadence (SKIP off)" severity failure;
        assert nm < 16 report "more than 16 M lines in one slot" severity failure;
        pos := 2;
        hexf(v); m_off(nm) := to_integer(unsigned(v(8 downto 0)));
        hexf(v); m_val(nm) := to_integer(unsigned(v(7 downto 0)));
        decf(iv); m_clk(nm) := iv;
        nm := nm + 1;
      elsif buf(1) = 'S' then                                  -- run the next slot, then compare
        if not started then
          frame_start <= '1'; ce <= '1';
          tick;
          frame_start <= '0';
          started := true;
        end if;
        ce <= '1';
        if nm = 0 and RESYNC and slots mod 32 = 31 then          -- the frame start in the frame's last clock (no SKIP)
          wait for (SLOT_CLKS - 1) * 10 ns;
          frame_start <= '1';
          tick;
          frame_start <= '0';
        elsif nm = 0 then
          wait for (SLOT_CLKS - 1) * 10 ns;                      -- 96 (49) edges (one wait: the simulation's speed)
          tick;
        else                                                   -- clock by clock, the M writes in their clocks
          for k in 0 to SLOT_CLKS - 1 loop
            cpu_cs <= '0'; cpu_wr <= '0';
            for j in 0 to nm - 1 loop
              if m_clk(j) = to_integer(dbg.clk_n) then
                cpu_addr <= to_unsigned(m_off(j), 9); cpu_din <= std_logic_vector(to_unsigned(m_val(j), 8));
                cpu_cs <= '1'; cpu_wr <= '1'; mids := mids + 1;
              end if;
            end loop;
            tick;
          end loop;
          cpu_cs <= '0'; cpu_wr <= '0';
          nm := 0;
        end if;
        ce <= '0';
        cpu_addr <= (others => '0');
        wait for 1 ns;
        pos := 2;
        decf(iv); cmpi("frame", iv, frame);
        decf(iv); ref_slot := iv;
        cmpi("slot", iv, slots mod 32);
        hexf(v); cmp("ramp0", v(25 downto 0), dbg.st(0));
        hexf(v); cmp("ramp1", v(25 downto 0), dbg.st(1));
        hexf(v); cmp("phase", v(25 downto 0), dbg.st(2));
        hexf(v); cmp("w46", v(7 downto 0), std_logic_vector(dbg.w46));
        hexf(v); cmp("sm0", v(14 downto 0), std_logic_vector(dbg.sm0));
        hexf(v); cmp("sm1", v(14 downto 0), std_logic_vector(dbg.sm1));
        hexf(v); cmp("sm2", v(14 downto 0), std_logic_vector(dbg.sm2));
        decf(iv); cmpi("intf", iv, to_integer(unsigned'("" & dbg.intf)));
        hexf(v); cmp("intv", v(7 downto 0), std_logic_vector(dbg.intv));
        cmp("status read", v(7 downto 0), cpu_dout);
        decf(iv); cmpi("pre", iv, sgn(dbg.r(D_PRE)));
        decf(iv);
        if dbg.ring = '1' then cmpi("oo", iv, sgn(dbg.r(D_OOR))); else cmpi("oo", iv, sgn(dbg.r(D_PRE))); end if;
        decf(iv); cmpi("rs", iv, sgn(dbg.r(D_RS)));
        decf(iv); cmpi("/INT", iv, 1 - to_integer(unsigned'("" & int_n)));
        if dbg.pcm_late = '1' and PCM_NONE then
          lates := lates + 1;                                  -- (the flag stays set: slots after the first miss)
        elsif dbg.pcm_late = '1' then
          errs := errs + 1;
          report "frame " & integer'image(frame) & " slot " & integer'image(ref_slot) & ": a PCM answer came late" severity error;
        end if;
        slots := slots + 1;
      elsif buf(1) = 'R' then
        pos := 2;
        for k in 0 to NT - 1 loop
          name; hexf(v);
          cmp("R" & integer'image(k), v(DW(k) - 1 downto 0), dbg.r(k)(DW(k) - 1 downto 0));
        end loop;
        rlines := rlines + 1;
      elsif buf(1) = 'F' then
        pos := 2;
        decf(iv); cmpi("F frame", iv, frame);
        for k in 0 to 7 loop decf(iv); cmpi("acc" & integer'image(k), iv, to_integer(dbg.acc(k))); end loop;
        for k in 0 to 3 loop decf(iv); cmpi("word" & integer'image(k), iv, to_integer(la_word(k))); end loop;
        frame := frame + 1; frames := frames + 1;
      else
        report "unknown dump line: " & buf(1 to len) severity failure;
      end if;
    end loop;
    if short_hi > 0 then
      report integer'image(short_hi) & " times /INT high for fewer than 33 clocks before it fell" severity error;
      errs := errs + short_hi;
    end if;
    if PCM_NONE and lates = 0 and slots > 0 then
      report "PCM_NONE: the memory never answered, but the core saw no missed deadline" severity error;
      errs := errs + 1;
    end if;
    if errs = 0 and slots /= 32 * frames then
      report "the dump ends inside a frame (" & integer'image(slots) & " slots)" severity error;
      errs := errs + 1;
    end if;
    if errs = 0 then
      report "PASS " & integer'image(frames) & " frames, " & integer'image(slots) & " slots, " & integer'image(rlines) &
             " R lines, " & integer'image(writes) & " writes, " & integer'image(mids) & " mid-slot writes, " &
             integer'image(lates) & " slots after a missed PCM deadline";
    else
      report "FAIL " & integer'image(errs) & " differences (first " & integer'image(MAXERR) & " shown) after " &
             integer'image(slots) & " slots" severity failure;
    end if;
    running <= false;
    wait;
  end process;
end architecture;
