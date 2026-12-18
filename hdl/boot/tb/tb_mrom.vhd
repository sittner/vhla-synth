-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_mrom: the CPU core's internal ROM as a loadable block RAM (hdl/boot/README.md 6, check 1; hdl/upd78312/README.md
-- 1.1): upd78312_core with MROM_INIT = false (all zero at configuration), the real crystal enable (98.304 MHz, + 125
-- mod 1024), a minimal board: external memory 0000-7FFF from EXT (read only), 8000-FFFF a RAM.
--   1. /EA low: the core runs EXT (a loop); the bench writes all 8 192 bytes of PAT through the second port (mrom_we /
--      mrom_wa / mrom_wd, one byte every 80 clocks: more than one state, the port's rule), every address once, in a
--      shuffled order (both bytes of every word, the high byte first in half of the words)
--   2. /RESET with /EA high: the core starts PAT's reset vector from the internal ROM; PAT's program (mrom_test.asm)
--      reads 0000-1FFF through the RA port (data reads: the word and its byte select) and writes it to 8000-9FFF
--   3. the bench compares 8000-9FFF with PAT, and the second port's read word (mrom_rq at mrom_ra) for 64 addresses
-- Prints "tb_mrom: PASS" or the differences.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;

entity tb_mrom is
  generic (PAT : string := "mrom_pat.bin"; EXT : string := "mrom_ext.bin");
end entity;

architecture tb of tb_mrom is
  constant TCLK : time := 10172527 fs;
  type mem_t is array (natural range <>) of std_logic_vector(7 downto 0);
  signal clk : std_logic := '0';
  signal fin : boolean := false;
  signal reset_n, ea_n : std_logic := '0';
  signal xtal_ce : std_logic := '0';
  signal acc : natural := 0;
  signal bus_a : unsigned(15 downto 0);
  signal bus_as, bus_we, bus_rd, bus_wr : std_logic;
  signal bus_dout : unsigned(7 downto 0);
  signal bus_din : unsigned(7 downto 0) := x"FF";
  signal mrom_we : std_logic := '0';
  signal mrom_wa, mrom_ra : unsigned(12 downto 0) := (others => '0');
  signal mrom_wd : unsigned(7 downto 0) := (others => '0');
  signal mrom_rq : unsigned(15 downto 0);
  signal state_ce, h_ce : std_logic;
  signal ram : mem_t(0 to 32767) := (others => x"00");
  signal ext_m : mem_t(0 to 32767) := (others => x"FF");
  signal endmark : boolean := false;
begin
  clk <= not clk after TCLK / 2 when not fin;
  process (clk)
  begin
    if rising_edge(clk) then
      acc <= (acc + 125) mod 1024;
      xtal_ce <= '1' when acc + 125 >= 1024 else '0';   -- 375 enables per 3 072 clocks, gaps of 8 or 9
    end if;
  end process;

  dut : entity work.upd78312_core
    generic map (MROM_INIT => false)
    port map (clk => clk, reset_n => reset_n, xtal_ce => xtal_ce, nmi_n => '1', ea_n => ea_n, bus_a => bus_a,
              bus_as => bus_as, bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout,
              bus_din => bus_din, bus_wait => '0', p_a => open, p_wd => open, p_we => open, p_wide => open,
              p_re => open, p_rd => x"FFFF", p_flag => (others => '0'), p_rst => open, p_tbc => open, p_e3 => open,
              p_e6 => open, state_ce => state_ce, h_ce => h_ce, lg_ale => open, lg_a => open, dbg_pc => open,
              mrom_we => mrom_we, mrom_wa => mrom_wa, mrom_wd => mrom_wd, mrom_ra => mrom_ra, mrom_rq => mrom_rq);

  -- the board: reads from EXT (0000-7FFF) or the RAM (8000-FFFF), held for the whole cycle; writes into the RAM at the
  -- end of the write (bus_wr falling)
  bus_din <= unsigned(ext_m(to_integer(bus_a(14 downto 0)))) when bus_a(15) = '0' else
             unsigned(ram(to_integer(bus_a(14 downto 0))));
  process (clk)
    variable wr_d : std_logic := '0';
    variable a_d : unsigned(15 downto 0);
    variable d_d : unsigned(7 downto 0);
  begin
    if rising_edge(clk) then
      if wr_d = '1' and bus_wr = '0' then
        if a_d(15) = '1' then ram(to_integer(a_d(14 downto 0))) <= std_logic_vector(d_d); end if;
        if a_d = x"C000" and d_d = x"5A" then endmark <= true; end if;
      end if;
      wr_d := bus_wr;
      if bus_wr = '1' then a_d := bus_a; d_d := bus_dout; end if;
    end if;
  end process;

  process
    type char_file is file of character;
    file f : char_file;
    variable c : character;
    variable pm : mem_t(0 to 8191) := (others => x"00");
    variable em : mem_t(0 to 32767) := (others => x"FF");
    variable n, errs, k : natural := 0;
    variable lo : line;
    variable perm : natural;
    procedure clkw(m : natural) is
    begin
      for i in 1 to m loop wait until rising_edge(clk); end loop;
    end procedure;
    procedure fail(s : string) is
    begin
      errs := errs + 1;
      if errs <= 10 then write(lo, "tb_mrom: FAIL " & s); writeline(output, lo); end if;
    end procedure;
  begin
    file_open(f, PAT, read_mode);
    n := 0; while not endfile(f) and n < 8192 loop read(f, c); pm(n) := std_logic_vector(to_unsigned(character'pos(c), 8)); n := n + 1; end loop;
    file_close(f);
    file_open(f, EXT, read_mode);
    n := 0; while not endfile(f) and n < 32768 loop read(f, c); em(n) := std_logic_vector(to_unsigned(character'pos(c), 8)); n := n + 1; end loop;
    file_close(f);
    ext_m <= em;
    -- 1. /EA low, the external loop, the writes
    ea_n <= '0'; reset_n <= '0'; clkw(400); reset_n <= '1'; clkw(2000);
    for i in 0 to 8191 loop
      perm := (i * 2741 + 1013) mod 8192;          -- 2741 odd: a permutation of 0 ... 8191
      mrom_wa <= to_unsigned(perm, 13); mrom_wd <= unsigned(pm(perm)); mrom_we <= '1';
      wait until rising_edge(clk);
      mrom_we <= '0';
      clkw(79);
    end loop;
    clkw(200);
    -- the second port's read word
    for i in 0 to 63 loop
      k := (i * 131) mod 4096;
      mrom_ra <= to_unsigned(2 * k, 13);
      wait until rising_edge(clk) and h_ce = '1';
      wait until rising_edge(clk);
      if std_logic_vector(mrom_rq) /= pm(2 * k + 1) & pm(2 * k) then
        fail("the second port's word at " & integer'image(2 * k));
      end if;
    end loop;
    -- 2. /RESET, /EA high: the internal ROM's program
    reset_n <= '0'; clkw(400); ea_n <= '1'; clkw(10); reset_n <= '1';
    wait until endmark for 200 ms;
    if not endmark then fail("the program in the internal ROM did not finish"); end if;
    -- 3. compare
    n := 0;
    for i in 0 to 8191 loop
      if ram(i) /= pm(i) then
        n := n + 1;
        if n <= 8 then fail("byte " & integer'image(i) & ": read " & to_hstring(ram(i)) & ", written " & to_hstring(pm(i))); end if;
      end if;
    end loop;
    write(lo, "tb_mrom: 8192 bytes written through the port, read back through the RA port: " & integer'image(n) &
          " differ; 64 words of the second port; " & time'image(now));
    writeline(output, lo);
    if errs = 0 then write(lo, string'("tb_mrom: PASS")); else write(lo, string'("tb_mrom: FAIL")); end if;
    writeline(output, lo);
    fin <= true;
    wait;
  end process;
end architecture;
