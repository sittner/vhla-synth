-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_s5int: the LA32's /INT into the CPU's INTE0, the two blocks joined as the full design joins them (hdl/vhla_synth/README.md 7.4,
-- the board's hang reproduced): upd78312_chip (the mask ROM's reset path, /EA high) and the LA32 core at the real clock
-- ratio (98.304 MHz, the crystal enable 125 / 1024, a frame start every 3 072 clocks), running tb/s5int.asm (the
-- firmware's interrupt pattern, cut to two ramps). The board: ROM 2000H - BFFFH = IMG, RAM C000H - DFFFH, the LA32 at
-- E000H - E7FFH (offset (A & 3F) | ((A >> 8) & 7) << 6, a write strobe of one clock at the end of the CPU's write
-- strobe, as d550_bus gives it), everything else reads FFH; P2.1 = INTE0 = the LA32's /INT; the PCM port answers zeros.
-- LOG, one line per event:
--   R k v       the program's result for round k (1 answered, 2 hung: tb/s5int.asm)
--   C t         a high-byte write below 1C0 (a clear of the pending request) at clock t
--   I t         the LA32's INTF rose (a report was made in a test) at clock t
--   H t n       /INT rose at clock t - n and fell at clock t: it was high for n clocks
--   E t         EXIF0's set pulse (the CPU's INTE0 took an edge) at clock t
--   W t o v     (WLOG) every write to the LA32: clock, offset, byte; B t a v every external bus write
--   END t       the program's end marker (or NCLK clocks)
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.la32_pkg.all;
use work.upd78312_maskrom_pkg.all;                -- the mask ROM image, generated into the work directory

entity tb_s5int is
  generic (IMG : string := "s5int.hex"; LOG : string := "s5int.log"; NCLK : natural := 20000000; WLOG : boolean := false);
end entity;

architecture sim of tb_s5int is
  signal clk : std_logic := '0';
  signal reset_n : std_logic := '0';
  signal xtal : std_logic := '0';
  signal bus_a : unsigned(15 downto 0);
  signal bus_as, bus_we, bus_rd, bus_wr, ce, hce, lg_ale : std_logic;
  signal bus_dout, bus_din, lg_a : unsigned(7 downto 0);
  signal din_m : unsigned(7 downto 0) := x"FF";
  signal pc : unsigned(15 downto 0);
  type v8 is array (0 to 3) of std_logic_vector(7 downto 0);
  signal pin, pout, poe : v8;
  signal board : v8 := (x"FF", x"FF", x"7F", x"F0");
  signal done : boolean := false;
  type mem_t is array (0 to 65535) of unsigned(7 downto 0);
  shared variable mem : mem_t;
  signal x_a : unsigned(7 downto 0);
  signal x_wd : unsigned(15 downto 0);
  signal x_we, x_wide, x_re, x_rst, x_e3, x_e6 : std_logic;
  signal x_tbc : unsigned(19 downto 0);
  -- the LA32
  signal la_rst : std_logic := '1';
  signal fs, la_cs, la_wr, int_n, pcm_req, pcm_valid : std_logic := '0';
  signal la_addr : unsigned(8 downto 0) := (others => '0');
  signal la_din, la_dout : std_logic_vector(7 downto 0) := (others => '0');
  signal pcm_addr : unsigned(18 downto 0);
  signal la_word : la32_words_t;
  signal dbg : la32_dbg_t;
  signal wr_d : std_logic := '0';
  signal wa : unsigned(15 downto 0) := (others => '0');
  signal wd : unsigned(7 downto 0) := (others => '0');
  signal tclk : natural := 0;
  type q_t is array (0 to 3) of natural;
begin
  clk <= not clk after 5 ns when not done;

  -- the crystal enable (12 MHz in 98.304 MHz: 125 / 1024) and the frame start (the last clock of every 3 072)
  xg : process (clk)
    variable acc : natural := 0;
    variable fc : natural := 0;
  begin
    if rising_edge(clk) then
      tclk <= tclk + 1;
      if acc + 125 >= 1024 then acc := acc + 125 - 1024; xtal <= '1'; else acc := acc + 125; xtal <= '0'; end if;
      if fc = 3071 then fc := 0; fs <= '1'; else fc := fc + 1; fs <= '0'; end if;
      if fs = '1' then la_rst <= '0'; end if;
    end if;
  end process;

  pl : for i in 0 to 3 generate
    bl : for j in 0 to 7 generate
      pin(i)(j) <= int_n when i = 2 and j = 1 else pout(i)(j) when poe(i)(j) = '1' else board(i)(j);
    end generate;
  end generate;

  dut : entity work.upd78312_chip
    generic map (MROM_INIT => true, MROM_IMG => MASKROM_IMG)
    port map (clk => clk, reset_n => reset_n, xtal_ce => xtal, ea_n => '1', bus_a => bus_a, bus_as => bus_as,
              bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din,
              bus_wait => '0', p0_in => pin(0), p1_in => pin(1), p2_in => pin(2), p3_in => pin(3), p0_out => pout(0),
              p1_out => pout(1), p2_out => pout(2), p3_out => pout(3), p0_oe => poe(0), p1_oe => poe(1),
              p2_oe => poe(2), p3_oe => poe(3), an0 => x"00", an1 => x"99", an2 => x"99", an3 => x"00",
              ad_start => open, ad_busy => "0000", x_a => x_a, x_wd => x_wd, x_we => x_we, x_wide => x_wide,
              x_re => x_re, x_rd => x"FFFF", x_flag => (others => '0'), x_pwm => "00", x_frcc => open,
              x_rst => x_rst, x_tbc => x_tbc, x_e3 => x_e3, x_e6 => x_e6, state_ce => ce,
              h_ce => hce, lg_ale => lg_ale, lg_a => lg_a, dbg_pc => pc);

  la : entity work.la32
    port map (clk => clk, rst => la_rst, ce => '1', frame_start => fs, cpu_cs => la_cs, cpu_wr => la_wr,
              cpu_addr => la_addr, cpu_din => la_din, cpu_dout => la_dout, int_n => int_n, pcm_req => pcm_req,
              pcm_addr => pcm_addr, pcm_valid => pcm_valid, pcm_data => (others => '0'), la_word => la_word, dbg => dbg);

  -- the PCM port: each request answered 20 clocks behind it (the joined design's order of magnitude)
  pcm : process (clk)
    variable q : q_t := (others => 0);
  begin
    if rising_edge(clk) then
      pcm_valid <= '0';
      for i in 0 to 3 loop
        if q(i) = 1 then pcm_valid <= '1'; end if;
        if q(i) > 0 then q(i) := q(i) - 1; end if;
      end loop;
      if pcm_req = '1' then
        for i in 0 to 3 loop
          if q(i) = 0 then q(i) := 20; exit; end if;
        end loop;
      end if;
    end if;
  end process;

  -- the bus: memory, the LA32's port (reads combinational in the offset; a write strobe of one clock at the end of the
  -- CPU's write strobe, with the address and data it held)
  bus_din <= unsigned(la_dout) when bus_a >= x"E000" and bus_a < x"E800" else din_m;
  la_addr <= (wa(10 downto 8) & wa(5 downto 0)) when la_cs = '1' else (bus_a(10 downto 8) & bus_a(5 downto 0));
  memp : process
    file fi : text;
    variable ln : line;
    variable b : std_logic_vector(7 downto 0);
    variable a : natural;
  begin
    file_open(fi, IMG, read_mode);
    for i in 0 to 65535 loop
      readline(fi, ln);
      hread(ln, b);
      mem(i) := unsigned(b);
    end loop;
    file_close(fi);
    for i in 0 to 40 loop wait until rising_edge(clk); end loop;
    reset_n <= '1';
    loop
      wait until rising_edge(clk);
      exit when done;
      a := to_integer(bus_a);
      if a < 16#C000# then din_m <= mem(a); elsif a < 16#E000# then din_m <= mem(a); else din_m <= x"FF"; end if;
      if bus_wr = '1' and a >= 16#C000# and a < 16#E000# then mem(a) := bus_dout; end if;
      la_cs <= '0'; la_wr <= '0';
      if bus_wr = '1' then wa <= bus_a; wd <= bus_dout; end if;
      if wr_d = '1' and bus_wr = '0' and wa >= x"E000" and wa < x"E800" then
        la_cs <= '1'; la_wr <= '1'; la_din <= std_logic_vector(wd);
      end if;
      wr_d <= bus_wr;
    end loop;
    wait;
  end process;

  -- the log
  lg : process
    file fl : text open write_mode is LOG;
    variable l : line;
    variable ip : std_logic := '1';
    variable fp : std_logic := '0';
    variable rise : natural := 0;
    variable k : natural := 0;
    alias exif_pr is << signal .tb_s5int.dut.ext.pr : std_logic_vector(2 downto 0) >>;
  begin
    wait until reset_n = '1';
    loop
      wait until rising_edge(clk);
      if la_cs = '1' and la_wr = '1' and WLOG then
        write(l, "W " & integer'image(tclk) & " " & integer'image(to_integer(la_addr)) & " " &
                 integer'image(to_integer(unsigned(la_din)))); writeline(fl, l);
      end if;
      if la_cs = '1' and la_wr = '1' and la_addr(0) = '1' and la_addr(8 downto 6) /= "111" then
        write(l, "C " & integer'image(tclk)); writeline(fl, l);
      end if;
      if int_n = '1' and ip = '0' then rise := tclk; end if;
      if int_n = '0' and ip = '1' and rise > 0 then
        write(l, "H " & integer'image(tclk) & " " & integer'image(tclk - rise)); writeline(fl, l);
      end if;
      ip := int_n;
      if dbg.intf = '1' and fp = '0' then write(l, "I " & integer'image(tclk)); writeline(fl, l); end if;
      fp := dbg.intf;
      if exif_pr(0) = '1' and ce = '1' then
        write(l, "E " & integer'image(tclk)); writeline(fl, l);
      end if;
      if bus_wr = '0' and wr_d = '1' and WLOG then
        write(l, "B " & integer'image(tclk) & " " & integer'image(to_integer(wa)) & " " & integer'image(to_integer(wd)));
        writeline(fl, l);
      end if;
      if bus_wr = '0' and wr_d = '1' then
        if wa = x"D000" then k := to_integer(wd); end if;
        if wa = x"D001" then write(l, "R " & integer'image(k) & " " & integer'image(to_integer(wd))); writeline(fl, l); end if;
        if wa = x"D002" then write(l, "END " & integer'image(tclk)); writeline(fl, l); done <= true; end if;
      end if;
      if tclk >= NCLK then
        write(l, "END " & integer'image(tclk) & " nclk"); writeline(fl, l);
        done <= true;
      end if;
      exit when done;
    end loop;
    wait;
  end process;
end architecture;
