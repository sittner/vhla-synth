-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_s5dbg: the debug port alone (hdl/vhla_synth/README.md 7.1; driven and judged by hdl/vhla_synth/tools/s5unit.py).
-- vhla_synth_dbg with the frame structure of the design (step_ce in clock 23 of every 24, frame_sync during step 7F, the
-- crystal enable + 125 mod 1024 per clock), the events of a stimulus file at their clocks, the chain's words as
-- functions of the frame (s5unit.py computes the same), a made-up I2S stream (BCK = clk / 8, 32 bits a slot), the
-- serial lines RxD / TxD from the stimulus' bytes (384 crystal cycles a bit); dbg_tx decoded by a receiver here, its
-- bytes written to the output file. Stimulus lines: CLOCK KIND A B C (decimal); KIND 1 LA32 (offset, data), 2 chorus
-- (A2-A0, data), 3 tone RAM (P0.6 & A13-A0, data), 4 card, 5 reverb word (step, w1, w2), 6 LCD (rs, data), 7 P0 (latch,
-- enables), 8 a byte on RxD, 9 a byte on TxD, 10 boot (level A). rst is high in clocks 0 .. NRST - 1.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.la32_pkg.all;

entity tb_s5dbg is
  generic (
    STIM   : string := "stim.txt";
    OUTF   : string := "out.txt";
    LOG2N  : positive := 12;
    DIV    : positive := 4;
    NRST   : natural := 10;
    NCLK   : natural := 100000
  );
end entity;

architecture sim of tb_s5dbg is
  signal clk : std_logic := '0';
  signal n   : natural := 0;
  signal rst, rst_cfg : std_logic := '1';
  signal xtal_ce, step_ce, frame_sync, boot : std_logic := '0';
  signal acc : natural := 0;
  signal la_we, cho_wr, nv_tone, nv_card, rv_wr, lcd_e, lcd_rs : std_logic := '0';
  signal addr : unsigned(15 downto 0) := (others => '0');
  signal la32_a : unsigned(8 downto 0) := (others => '0');
  signal cho_a : unsigned(2 downto 0) := (others => '0');
  signal wdata, lcd_d, p0, p0oe : std_logic_vector(7 downto 0) := (others => '0');
  signal rv_step : unsigned(6 downto 0) := (others => '0');
  signal rv_word1, rv_word2 : std_logic_vector(13 downto 0) := (others => '0');
  signal rxd, txd : std_logic := '1';
  signal la_word : la32_words_t := (others => (others => '0'));
  signal dcbus, ch_l, ch_r : signed(15 downto 0) := (others => '0');
  signal y3a, y3b : std_logic := '0';
  signal dac_l, dac_u : signed(19 downto 0) := (others => '0');
  signal bck, lrck, dout : std_logic := '0';
  signal dbg_tx, ovf : std_logic;
  type q_t is array (0 to 255) of natural;
  signal rxq, txq : q_t;
  signal rxw, txw : natural := 0;
  signal done : boolean := false;
  function h(x : natural; k : natural) return integer is   -- the chain's made-up words: s5unit.py's h()
  begin
    return ((x * 7919 + k * 104729 + 12345) mod 65536) - 32768;
  end function;
begin
  clk <= not clk after 5 ns when not done;

  process (clk)
    variable t, f : natural;
  begin
    if rising_edge(clk) then
      n <= n + 1;
      rst <= '1' when n + 1 < NRST else '0';
      rst_cfg <= '1' when n + 1 < 3 else '0';
      if acc + 125 >= 1024 then acc <= acc + 125 - 1024; xtal_ce <= '1'; else acc <= acc + 125; xtal_ce <= '0'; end if;
      -- the frame structure of the next clock (n + 1): t = clocks since rst's end
      if n + 1 >= NRST then
        t := n + 1 - NRST; f := t / 3072;
        step_ce <= '1' when t mod 24 = 23 else '0';
        frame_sync <= '1' when t mod 3072 >= 3048 else '0';
        y3a <= '1' when t mod 3072 = 1000 else '0';
        y3b <= '1' when t mod 3072 = 2000 else '0';
        if t mod 3072 = 1000 then dcbus <= to_signed(h(f, 4), 16); end if;
        if t mod 3072 = 2000 then dcbus <= to_signed(h(f, 5), 16); end if;
        if t mod 3072 = 500 then dac_l <= to_signed(h(f, 8) * 8 + 3, 20); end if;
        if t mod 3072 = 1500 then dac_u <= to_signed(h(f, 10) * 8 - 3, 20); end if;
        if t mod 3072 = 0 and t > 0 then           -- the frame f - 1 has ended in the clock before
          for k in 0 to 3 loop la_word(k) <= to_signed(h(f - 1, k), 16); end loop;
          ch_l <= to_signed(h(f - 1, 6), 16); ch_r <= to_signed(h(f - 1, 7), 16);
        end if;
        -- I2S: BCK = clk / 8, LRCK toggles every 32 BCK periods (behind its fall), DOUT a bit of slot word w
        bck <= '1' when t mod 8 >= 4 else '0';
        lrck <= '1' when (t / 256) mod 2 = 1 else '0';
        if (t / 8) mod 32 < 16 and ((h(t / 256, 11) + 32768) / 2 ** (15 - (t / 8) mod 32)) mod 2 = 1 then
          dout <= '1';
        else
          dout <= '0';
        end if;
      end if;
    end if;
  end process;

  -- the stimulus (every line of one clock in that clock)
  process
    file fs : text open read_mode is STIM;
    variable l : line;
    variable c, k, a, b, d, cnext : integer;
    variable have : boolean := false;
    variable e_off : integer := -1;
  begin
    while not endfile(fs) or have loop
      if not have then
        readline(fs, l); read(l, c); read(l, k); read(l, a); read(l, b); read(l, d); have := true;
      end if;
      while n < c loop
        wait until rising_edge(clk);
        la_we <= '0'; cho_wr <= '0'; nv_tone <= '0'; nv_card <= '0'; rv_wr <= '0';
        if e_off >= 0 and n >= e_off then lcd_e <= '0'; e_off := -1; end if;
      end loop;
      cnext := c;
      while have and c = cnext loop                    -- applied for the clock c + 1 (the edge ending clock c)
        case k is
          when 1 => la_we <= '1'; addr <= x"E000" or to_unsigned((a mod 64) + (a / 64) * 256, 16);
                    la32_a <= to_unsigned(a, 9);         -- d550_bus's offset of that address
                    wdata <= std_logic_vector(to_unsigned(b, 8));
          when 2 => cho_wr <= '1'; addr <= x"F000" or to_unsigned(a, 16); cho_a <= to_unsigned(a, 3);
                    wdata <= std_logic_vector(to_unsigned(b, 8));
          when 3 | 4 =>
            if k = 3 then nv_tone <= '1'; else nv_card <= '1'; end if;
            p0(6) <= '1' when a >= 16384 else '0'; addr <= x"8000" or to_unsigned(a mod 16384, 16);
            wdata <= std_logic_vector(to_unsigned(b, 8));
          when 5 => rv_wr <= '1'; rv_step <= to_unsigned(a, 7); rv_word1 <= std_logic_vector(to_unsigned(b, 14));
                    rv_word2 <= std_logic_vector(to_unsigned(d, 14));
          when 6 => lcd_e <= '1'; lcd_rs <= std_logic(to_unsigned(a, 1)(0));
                    lcd_d <= std_logic_vector(to_unsigned(b, 8)); e_off := c + 4;   -- E high for 4 clocks
          when 7 => p0 <= std_logic_vector(to_unsigned(a, 8)); p0oe <= std_logic_vector(to_unsigned(b, 8));
          when 8 => rxq(rxw mod 256) <= a; rxw <= rxw + 1;
          when 9 => txq(txw mod 256) <= a; txw <= txw + 1;
          when 10 => boot <= std_logic(to_unsigned(a, 1)(0));
          when others => null;
        end case;
        have := false;
        if not endfile(fs) then
          readline(fs, l); read(l, c); read(l, k); read(l, a); read(l, b); read(l, d); have := true;
        end if;
      end loop;
      wait until rising_edge(clk);
      la_we <= '0'; cho_wr <= '0'; nv_tone <= '0'; nv_card <= '0'; rv_wr <= '0';
      if e_off >= 0 and n >= e_off then lcd_e <= '0'; e_off := -1; end if;
    end loop;
    wait;
  end process;

  p_rx : process
    variable r : natural := 0;
    variable bits : std_logic_vector(9 downto 0);
  begin
    wait until rising_edge(clk);
    if r < rxw then
      bits := '1' & std_logic_vector(to_unsigned(rxq(r mod 256) mod 256, 8)) & '0';
      r := r + 1;
      for i in 0 to 9 loop
        rxd <= bits(i);
        for x in 1 to 384 loop wait until rising_edge(clk) and xtal_ce = '1'; end loop;
      end loop;
    end if;
  end process;
  p_tx : process
    variable r : natural := 0;
    variable bits : std_logic_vector(9 downto 0);
  begin
    wait until rising_edge(clk);
    if r < txw then
      bits := '1' & std_logic_vector(to_unsigned(txq(r mod 256) mod 256, 8)) & '0';
      r := r + 1;
      for i in 0 to 9 loop
        txd <= bits(i);
        for x in 1 to 384 loop wait until rising_edge(clk) and xtal_ce = '1'; end loop;
      end loop;
    end if;
  end process;

  u_dut : entity work.vhla_synth_dbg
    generic map (BUILD_ID => x"12345678", DIV => DIV, LOG2N => LOG2N)
    port map (clk => clk, rst => rst, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce,
              frame_sync => frame_sync, boot => boot, settings => x"02", la_we => la_we, addr => addr, wdata => wdata,
              la32_a => la32_a, cho_a => cho_a,
              cho_wr => cho_wr, nv_tone => nv_tone, nv_card => nv_card, p0 => p0, p0oe => p0oe, rv_wr => rv_wr,
              rv_step => rv_step, rv_word1 => rv_word1, rv_word2 => rv_word2, lcd_e => lcd_e, lcd_rs => lcd_rs,
              lcd_d => lcd_d, rxd => rxd, txd => txd, la_word => la_word, dcbus => dcbus, y3a_stb => y3a,
              y3b_stb => y3b, ch_out_l => ch_l, ch_out_r => ch_r, dac_lower => dac_l, dac_upper => dac_u,
              i2s_bck => bck, i2s_lrck => lrck, i2s_dout => dout, dbg_tx => dbg_tx, ovf => ovf);

  -- the receiver of dbg_tx (DIV clocks a bit), its bytes into the output file; the end after NCLK clocks
  process
    file fo : text open write_mode is OUTF;
    variable l : line;
    variable v : natural;
  begin
    loop
      wait until rising_edge(clk) and (dbg_tx = '0' or n >= NCLK);
      exit when n >= NCLK;
      for i in 1 to DIV / 2 loop wait until rising_edge(clk); end loop;
      v := 0;
      for b in 0 to 7 loop
        for i in 1 to DIV loop wait until rising_edge(clk); end loop;
        if dbg_tx = '1' then v := v + 2 ** b; end if;
      end loop;
      for i in 1 to DIV loop wait until rising_edge(clk); end loop;
      if dbg_tx /= '1' then write(l, string'("framing")); writeline(fo, l); end if;
      write(l, v); writeline(fo, l);
    end loop;
    write(l, string'("end ovf=")); write(l, std_logic'image(ovf)); writeline(fo, l);
    done <= true;
    wait;
  end process;
end architecture;
