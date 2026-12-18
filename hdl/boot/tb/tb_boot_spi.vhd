-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_boot_spi: the SPI master (boot_spi) against the flash model (hdl/flash_cpu/tb/fcpu_flash.vhd, the one flash model
--; its read path is the former n25q_model's) through the STARTUPE2 stand-in, at the
-- real clock (98.304 MHz) (hdl/boot/README.md 6, check 1). Cases:
--   1. a READ during the flash's power-up (t < the power-up time, 300 us: ISSI tVCE; Micron tVTR 150 us): the model must count exactly one violation for it
--   2. behind tVTR: READ 200000H and NB bytes (default 6 144) with the bytes compared to the image file, one by one
--   3. a READ that runs from the image's last bytes into the erased array (FFH)
--   4. a start while busy: not taken, overrun set, the byte in progress unharmed
-- Checks: every byte equal, no 'X' / 'U' taken, the model's violations exactly the one of case 1, the shortest SCK
-- period in READ >= 20 ns (50 MHz, the ISSI part's fC for 03h; the Micron part's fR 54 MHz), S# high between commands. Prints "tb_boot_spi: PASS" or "FAIL" lines.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;

entity tb_boot_spi is
  generic (IMG : string := "spi.bin"; NB : natural := 6144; FAULT : natural := 0);
end entity;

architecture tb of tb_boot_spi is
  constant TCLK : time := 10172527 fs;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal start, busy, sel, ovr, clr_ovr : std_logic := '0';
  signal txd, rxd : std_logic_vector(7 downto 0) := x"00";
  signal sck, cclk, cs_n, mosi, miso : std_logic;
  signal viol, nread, nrd : natural;
  signal min_per : time;
  signal fin : boolean := false;
  type mem_t is array (natural range <>) of natural range 0 to 255;
begin
  clk <= not clk after TCLK / 2 when not fin;
  dut : entity work.boot_spi
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst, start => start, txd => txd, rxd => rxd, busy => busy, sel => sel, ovr => ovr,
              clr_ovr => clr_ovr, sck => sck, cs_n => cs_n, mosi => mosi, miso => miso);
  su : entity work.startupe2_cclk port map (usrcclko => sck, cclk => cclk);
  fl : entity work.fcpu_flash
    generic map (IMG => IMG, BASE => 16#200000#, SIZE => 65536)
    port map (cs_n => cs_n, sck => cclk, mosi => mosi, miso => miso, viol => viol, nread => nread, nrd => nrd,
              min_per => min_per);

  process
    type char_file is file of character;
    file f : char_file;
    variable c : character;
    variable mem : mem_t(0 to 65535) := (others => 255);
    variable n, errs, nimg : natural := 0;
    variable lo : line;
    variable v0 : natural;

    procedure clkw(k : natural) is
    begin
      for i in 1 to k loop wait until rising_edge(clk); end loop;
    end procedure;
    procedure xfer(b : std_logic_vector(7 downto 0)) is
    begin
      while busy = '1' loop wait until rising_edge(clk); end loop;
      txd <= b; start <= '1'; wait until rising_edge(clk); start <= '0';
      wait until rising_edge(clk);
      while busy = '1' loop wait until rising_edge(clk); end loop;
    end procedure;
    procedure read_cmd(a : natural) is
    begin
      sel <= '1'; clkw(3);
      xfer(x"03");
      xfer(std_logic_vector(to_unsigned(a / 65536, 8)));
      xfer(std_logic_vector(to_unsigned((a / 256) mod 256, 8)));
      xfer(std_logic_vector(to_unsigned(a mod 256, 8)));
    end procedure;
    procedure desel is
    begin
      while busy = '1' loop wait until rising_edge(clk); end loop;
      sel <= '0'; clkw(4);
    end procedure;
    procedure fail(s : string) is
    begin
      errs := errs + 1;
      if errs <= 10 then write(lo, "tb_boot_spi: FAIL " & s); writeline(output, lo); end if;
    end procedure;
    procedure cmp(a : natural; want : natural) is
    begin
      if is_x(rxd) then fail("byte " & integer'image(a) & ": X");
      elsif to_integer(unsigned(rxd)) /= want then
        fail("byte at " & integer'image(a) & " = " & integer'image(to_integer(unsigned(rxd))) & ", the image's " &
             integer'image(want));
      end if;
    end procedure;
  begin
    file_open(f, IMG, read_mode);
    while not endfile(f) and nimg < 65536 loop read(f, c); mem(nimg) := character'pos(c); nimg := nimg + 1; end loop;
    file_close(f);
    clkw(4); rst <= '0';
    -- 1. during the power-up
    wait for 40 us; wait until rising_edge(clk);
    v0 := viol;
    read_cmd(16#200000#); xfer(x"FF"); desel;
    if viol /= v0 + 1 then fail("a READ at 40 us: " & integer'image(viol - v0) & " violations, expected 1"); end if;
    v0 := viol;
    -- 2. behind tVTR
    wait for 300 us; wait until rising_edge(clk);
    read_cmd(16#200000#);
    for i in 0 to NB - 1 loop
      xfer(x"FF"); cmp(i, mem(i)); n := n + 1;
    end loop;
    desel;
    -- 3. into the erased array
    read_cmd(16#200000# + nimg - 3);
    for i in nimg - 3 to nimg + 4 loop
      xfer(x"FF");
      if i < nimg then cmp(i, mem(i)); else cmp(i, 255); end if;
      n := n + 1;
    end loop;
    desel;
    -- 4. a start while busy
    read_cmd(16#200000# + 100);
    clr_ovr <= '1'; wait until rising_edge(clk); clr_ovr <= '0';
    txd <= x"FF"; start <= '1'; wait until rising_edge(clk); start <= '0';
    clkw(5);
    txd <= x"00"; start <= '1'; wait until rising_edge(clk); start <= '0';   -- while busy: not taken
    wait until rising_edge(clk);
    while busy = '1' loop wait until rising_edge(clk); end loop;
    cmp(100, mem(100)); n := n + 1;
    if ovr /= '1' then fail("a start while busy did not set the overrun"); end if;
    xfer(x"FF"); cmp(101, mem(101)); n := n + 1;
    desel;
    if viol /= v0 then fail(integer'image(viol - v0) & " protocol violations behind tVTR"); end if;
    if min_per < 20000 ps then fail("SCK period in READ " & time'image(min_per) & " < 20 ns (50 MHz: ISSI NORD; Micron fR 54 MHz)"); end if;
    write(lo, "tb_boot_spi: " & integer'image(n) & " bytes compared, " & integer'image(errs) & " errors; READ commands " &
          integer'image(nrd) & ", data bytes " & integer'image(nread) & ", violations " & integer'image(viol) &
          " (1 expected: case 1), shortest SCK period " & time'image(min_per) & ", " & time'image(now));
    writeline(output, lo);
    if errs = 0 then write(lo, string'("tb_boot_spi: PASS")); else write(lo, string'("tb_boot_spi: FAIL")); end if;
    writeline(output, lo);
    fin <= true;
    wait;
  end process;
end architecture;
