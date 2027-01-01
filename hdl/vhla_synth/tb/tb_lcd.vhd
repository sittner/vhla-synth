-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_lcd: vhla_synth_lcd against the carrier's parts (hdl/vhla_synth/README.md 5.1): a 74HCT595 with RCLK on the
-- LCD's E line and an HD44780 that takes RS and D0-D7 at E's fall. The input is d550_ga's: RS and the byte, E high
-- from 1 to 7 crystal cycles behind them, the next byte 62.5 us later (most of them 10 us: a short run, and a harder one). All 256 bytes with RS 0 and 1 must arrive, one E
-- pulse each, and none may be written before the first one (the 595 powers up with an unknown byte: 'X' here).
-- Times checked: the 595's of TI's SN74HCT595 data sheet (SCLS880A, 6.5-6.7, 4.5 V, -40 ... 125 degC), the LCD's write
-- cycle of the HD44780U's (Vcc 4.5-5.5 V). SKEW: how far the '126 and the board put E and RS behind SER and SRCLK.
-- FAULT (the bench's own test): 1 SER and SRCLK exchanged, 2 E inverted, 3 the byte's bits in reverse order.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tb_lcd is
  generic (FAULT : natural := 0; SKEW : time := 40 ns);
end entity;

architecture sim of tb_lcd is
  constant T    : time := 10.1725 ns;
  constant XT   : time := 83.333 ns;                   -- a crystal cycle
  signal clk    : std_logic := '0';
  signal stop   : boolean := false;
  signal d, din : std_logic_vector(7 downto 0) := x"00";
  signal rs, e  : std_logic := '0';
  signal p_rs, p_e, p_ser, p_sck : std_logic;          -- the FPGA's pins
  signal b_rs, b_e, ser, sck : std_logic := '0';       -- at the parts
  signal sr, q  : std_logic_vector(7 downto 0) := (others => 'X');
  signal n_got, n_bad, n_t595, n_tlcd : natural := 0;
  signal x_rs   : std_logic := '0';
  signal x_d    : std_logic_vector(7 downto 0) := x"00";
  signal n_sent : natural := 0;
begin
  clk <= not clk after T / 2 when not stop else '0';

  g_in : for i in 0 to 7 generate
    din(i) <= d(7 - i) when FAULT = 3 else d(i);
  end generate;
  dut : entity work.vhla_synth_lcd
    port map (clk => clk, d => din, rs => rs, e => e, lcd_rs => p_rs, lcd_e => p_e, lcd_ser => p_ser, lcd_sck => p_sck);
  ser  <= p_sck when FAULT = 1 else p_ser;
  sck  <= p_ser when FAULT = 1 else p_sck;
  b_e  <= transport not p_e after SKEW when FAULT = 2 else p_e after SKEW;
  b_rs <= transport p_rs after SKEW;

  -- the 74HCT595: /SRCLR high, /OE low
  hct595 : process (sck, b_e, ser)
    variable t_ser, t_ckr, t_ckf : time := 0 ns;
    procedure chk(ok : boolean; s : string) is
    begin
      if not ok then
        n_t595 <= n_t595 + 1;
        report "74HCT595: " & s severity error;
      end if;
    end procedure;
  begin
    if ser'event then t_ser := now; end if;
    if rising_edge(sck) then
      chk(now - t_ser >= 25 ns, "SER to SRCLK set-up");
      chk(now - t_ckf >= 20 ns, "SRCLK low too short");
      sr <= sr(6 downto 0) & ser;                      -- QA = bit 0 takes SER
      t_ckr := now;
    elsif falling_edge(sck) then
      chk(now - t_ckr >= 20 ns, "SRCLK high too short");
      t_ckf := now;
    end if;
    if rising_edge(b_e) then
      chk(now - t_ckr >= 20 ns, "SRCLK to RCLK set-up");
      q <= (others => 'X'), sr after 65 ns;            -- tpd 50 ns + tt 15 ns
    end if;
  end process;

  -- the HD44780's write cycle
  lcd : process (b_e, b_rs, q)
    variable t_er, t_ef, t_rs, t_q : time := 0 ns;
    procedure chk(ok : boolean; s : string) is
    begin
      if not ok then
        n_tlcd <= n_tlcd + 1;
        report "HD44780: " & s severity error;
      end if;
    end procedure;
  begin
    if b_rs'event then
      chk(b_e = '0' and (t_ef = 0 ns or now - t_ef >= 10 ns), "RS moved with E high or inside tAH");
      t_rs := now;
    end if;
    if q'event then
      chk(t_ef = 0 ns or now - t_ef >= 10 ns, "data hold tH");
      t_q := now;
    end if;
    if rising_edge(b_e) then
      chk(now - t_rs >= 40 ns, "RS set-up tAS");
      chk(t_er = 0 ns or now - t_er >= 500 ns, "E cycle time");
      t_er := now;
    elsif falling_edge(b_e) then
      chk(now - t_er >= 230 ns, "E pulse width");
      chk(now - t_q >= 80 ns, "data set-up tDSW");
      t_ef := now;
      n_got <= n_got + 1;
      if n_got + 1 /= n_sent or b_rs /= x_rs or q /= x_d then
        n_bad <= n_bad + 1;
        if n_bad < 5 then
          report "the LCD took RS " & std_logic'image(b_rs) & " " & to_hstring(q) & ", sent RS " &
                 std_logic'image(x_rs) & " " & to_hstring(x_d) severity error;
        end if;
      end if;
    end if;
  end process;

  stim : process
    variable t0 : time;
  begin
    wait for 5 us;
    for r in 0 to 1 loop
      for i in 0 to 255 loop
        wait until rising_edge(clk);
        t0 := now;
        d <= std_logic_vector(to_unsigned(i, 8)); rs <= std_logic(to_unsigned(r, 1)(0));
        x_d <= std_logic_vector(to_unsigned(i, 8)); x_rs <= std_logic(to_unsigned(r, 1)(0));
        n_sent <= n_sent + 1;
        wait for XT; wait until rising_edge(clk); e <= '1';
        wait for 6 * XT; wait until rising_edge(clk); e <= '0';
        if i < 4 then
          wait for 750 * XT - (now - t0);              -- the gate array's byte period
        else
          wait for 10 us - (now - t0);                 -- closer than it ever sends
        end if;
      end loop;
    end loop;
    if n_got = 512 and n_bad = 0 and n_t595 + n_tlcd = 0 then
      report "TB PASS: 512 bytes at the LCD, no timing violation" severity note;
    else
      report "TB FAIL: " & integer'image(n_got) & " of 512 bytes, " & integer'image(n_bad) & " wrong, " &
             integer'image(n_t595 + n_tlcd) & " timing violations" severity error;
      stop <= true;
      wait for 1 ns;
      report "tb_lcd failed" severity failure;         -- a non-zero exit
    end if;
    stop <= true;
    wait;
  end process;
end architecture;
