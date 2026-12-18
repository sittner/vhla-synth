-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_boot_bus: d550_bus's boot decode and hold register, and the gate array's read-to-clear race (hdl/boot/README.md
-- 6, check 1; hdl/d550/README.md 1.2). d550_bus + d550_ga + d550_card, the CPU's cycles played with the core's edges
-- at PH clocks per phase (m = 0; state_ce in the last clock of every phase that ends at an S), a HyperRAM responder
-- (HY_LAT clocks), the targets' bytes from the bench.
--   A. boot mode: /EA low; 0000-1FFF the boot ROM; 8000-BFFF the banks (the tone RAM with its store strobe for the
--      flash CPU's counter, in the clock of the HyperRAM write's request); FC00-FC0F the boot devices, FC80-FCFF none;
--      FC10-FC1F the command channel (its read strobe once per read, after the byte was taken); the card window from
--      the flash CPU's card base, register and writable bit (docs/system.md 6.2, 7.7: the address, the store strobe,
--      a read-only card's write dropped, "no card": FFH and F8H at bank 3 BFFF); outside boot mode FC00-FC0F none, the
--      channel still there, /EA the P0.4 net; an outside device (xt_sel) only where the decode finds none
--   B. the hold register: a target whose byte changes in the clocks between the S that starts the last state and the
--      core's take at H: the byte taken must be the one at that S
--   C. the race: an LCD send's report set at every clock offset around a read of F9BF (61 offsets): the reports the
--      reads return must be exactly one per send, none left pending, INT2 high at the end
-- Prints "tb_boot_bus: PASS" or the failures; generics FAULT (d550_bus) and GA_FAULT (d550_ga: 1 = the clear before
-- the fix) for the planted faults.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.d550_pkg.all;

entity tb_boot_bus is
  generic (PH : positive := 4; FAULT : natural := 0; GA_FAULT : natural := 0; HY_LAT : natural := 30);
end entity;

architecture tb of tb_boot_bus is
  signal clk : std_logic := '0';
  signal fin : boolean := false;
  signal rst : std_logic := '1';
  signal boot : std_logic := '1';
  signal s_ce, ga_smp : std_logic := '0';
  signal bus_a : unsigned(15 downto 0) := (others => '0');
  signal bus_as, bus_we, bus_rd, bus_wr, bus_wait : std_logic := '0';
  signal bus_dout, bus_din : std_logic_vector(7 downto 0) := x"00";
  signal p0 : std_logic_vector(7 downto 0) := x"28";
  signal pm0_4 : std_logic := '1';
  signal ea_n : std_logic;
  signal sel : target_t;
  signal addr, eprom_a, card_a : unsigned(15 downto 0);
  signal wdata, ga_rdata, card_status : std_logic_vector(7 downto 0);
  signal rd_stb, wr_stb, eprom_rd, work_we, la32_we, la32_re, cho_cs, cho_wr, cho_rd, ga_wr, ga_rd : std_logic;
  signal bdev_wr, bdev_rd, chan_wr, chan_rd, cnt_tone, cnt_card : std_logic;
  signal boot_a, work_a : unsigned(12 downto 0);
  signal la32_a, ga_a : unsigned(8 downto 0);
  signal cho_a : unsigned(2 downto 0);
  signal bdev_a, chan_a : unsigned(3 downto 0);
  signal c_mnt, c_wrt : std_logic := '0';
  signal c_base, card_b : unsigned(5 downto 0) := (others => '0');
  signal card_bank : unsigned(2 downto 0);
  signal card_is_st, card_hy_rd, card_hy_wr : std_logic;
  signal hy_req, hy_we, hy_valid : std_logic := '0';
  signal hy_addr : unsigned(22 downto 0);
  signal hy_wdata, hy_rdata : std_logic_vector(7 downto 0) := x"00";
  signal xt_sel : std_logic := '0';
  signal la32_rd : std_logic_vector(7 downto 0) := x"00";
  signal int2_n : std_logic;
  signal xtal_ce, step_ce, frame_sync : std_logic := '0';
  signal dbg : d550_ga_dbg_t;
  -- the bench's view of the strobes (counted in the process below)
  signal n_bw, n_br, n_cw, n_cr, n_st, n_sc, n_stbad : natural := 0;
  signal last_bda, last_cha : unsigned(3 downto 0);
  signal hy_last_a : unsigned(22 downto 0);
  signal hy_last_w : std_logic;
  signal hy_last_d : std_logic_vector(7 downto 0);
  signal n_hy : natural := 0;
begin
  clk <= not clk after 5 ns when not fin;
  xtal_ce <= '1';
  -- the targets: boot ROM byte = A(7:0) xor 3CH; EPROM byte = A(7:0) xor 5AH (A = eprom_a); LA32 la32_rd; boot
  -- devices bdev_a & 'A'; the channel chan_a & 'C'

  bus0 : entity work.d550_bus
    generic map (FAULT => FAULT)
    port map (clk => clk, rst => rst, boot => boot, state_ce => s_ce, bus_a => bus_a, bus_as => bus_as,
              bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din,
              bus_wait => bus_wait, p0 => p0, pm0_4 => pm0_4, ea_n => ea_n, sel => sel, addr => addr, wdata => wdata,
              rd_stb => rd_stb, wr_stb => wr_stb, eprom_a => eprom_a, eprom_rd => eprom_rd,
              eprom_rdata => std_logic_vector(eprom_a(7 downto 0) xor x"5A"), boot_a => boot_a,
              boot_rdata => std_logic_vector(boot_a(7 downto 0) xor x"3C"), work_a => work_a, work_we => work_we,
              work_rdata => x"11", la32_a => la32_a, la32_we => la32_we, la32_re => la32_re, la32_rdata => la32_rd,
              cho_cs => cho_cs, cho_wr => cho_wr, cho_rd => cho_rd, cho_a => cho_a, cho_rdata => x"7F",
              ga_a => ga_a, ga_wr => ga_wr, ga_rd => ga_rd, ga_rdata => ga_rdata, ga_smp => ga_smp,
              bdev_a => bdev_a, bdev_wr => bdev_wr,
              bdev_rd => bdev_rd, bdev_rdata => std_logic_vector(bdev_a) & x"A", chan_a => chan_a, chan_wr => chan_wr,
              chan_rd => chan_rd, chan_rdata => std_logic_vector(chan_a) & x"C", xt_sel => xt_sel, xt_rdata => x"E7",
              card_bank => card_bank, card_a => card_a, card_is_st => card_is_st, card_hy_rd => card_hy_rd,
              card_hy_wr => card_hy_wr, card_status => card_status, card_base => card_b, hy_req => hy_req,
              hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata, hy_valid => hy_valid, hy_rdata => hy_rdata,
              dirty_tone => open, dirty_card => open, cnt_tone => cnt_tone, cnt_card => cnt_card);
  card0 : entity work.d550_card
    port map (mounted => c_mnt, writable => c_wrt, base_in => c_base, bank => card_bank, a => card_a,
              is_status => card_is_st, hy_rd => card_hy_rd, hy_wr => card_hy_wr, base => card_b,
              status => card_status);
  ga0 : entity work.d550_ga
    generic map (T_LCD_FIX => 80, T_LCD_BYTE => 8, T_E_ON => 1, T_E_OFF => 4, FAULT => GA_FAULT)
    port map (clk => clk, rst => rst, xtal_ce => xtal_ce, step_ce => step_ce, frame_sync => frame_sync,
              cpu_wr => ga_wr, cpu_rd => ga_rd, cpu_smp => ga_smp, cpu_a => ga_a, cpu_din => wdata, cpu_dout => ga_rdata,
              int2_n => int2_n, rv_wr => open, rv_step => open, rv_word1 => open, rv_word2 => open, lcd_d => open,
              lcd_rs => open, lcd_e => open, key_scan => open, key_ld_n => open, key_clk => open, key_q => '1',
              dbg => dbg);

  -- the strobes and the HyperRAM responder (HY_LAT clocks; its byte: address bits 7-0 xor C3H)
  process (clk)
    variable due : integer := -1;
    variable a : unsigned(22 downto 0);
  begin
    if rising_edge(clk) then
      hy_valid <= '0';
      if hy_req = '1' then
        n_hy <= n_hy + 1; hy_last_a <= hy_addr; hy_last_w <= hy_we; hy_last_d <= hy_wdata;
        if hy_we = '0' then due := HY_LAT; a := hy_addr; end if;
      elsif due > 0 then
        due := due - 1;
      elsif due = 0 then
        hy_valid <= '1'; hy_rdata <= std_logic_vector(a(7 downto 0) xor x"C3"); due := -1;
      end if;
      if bdev_wr = '1' then n_bw <= n_bw + 1; last_bda <= bdev_a; end if;
      if bdev_rd = '1' then n_br <= n_br + 1; last_bda <= bdev_a; end if;
      if chan_wr = '1' then n_cw <= n_cw + 1; last_cha <= chan_a; end if;
      if chan_rd = '1' then n_cr <= n_cr + 1; last_cha <= chan_a; end if;
      if cnt_tone = '1' then n_st <= n_st + 1; end if;
      if cnt_card = '1' then n_sc <= n_sc + 1; end if;
      if (cnt_tone = '1' or cnt_card = '1') and (hy_req /= '1' or hy_we /= '1') then n_stbad <= n_stbad + 1; end if;
    end if;
  end process;

  process
    variable errs, nchk : natural := 0;
    variable lo : line;
    variable got : std_logic_vector(7 downto 0);
    variable c0 : natural;
    variable n04 : natural;

    procedure fail(s : string) is
    begin
      errs := errs + 1;
      if errs <= 20 then write(lo, "tb_boot_bus: FAIL " & s); writeline(output, lo); end if;
    end procedure;
    procedure chk(ok : boolean; s : string) is
    begin
      nchk := nchk + 1;
      if not ok then fail(s); end if;
    end procedure;
    -- one phase: PH clocks; se: it ends at an S (state_ce in its last clock); chg: the LA32 byte changes in the
    -- clocks of this phase after the first (case B)
    procedure phase(se : boolean; chg : boolean := false) is
    begin
      for i in 1 to PH loop
        if se and i = PH then s_ce <= '1'; else s_ce <= '0'; end if;
        if chg and i > 1 then la32_rd <= std_logic_vector(unsigned(la32_rd) + 1); end if;
        wait until rising_edge(clk);
      end loop;
      s_ce <= '0';
    end procedure;
    -- one external cycle with the core's edges (hdl/d550/README.md 1.2); a read returns the byte taken at H
    procedure cyc(a : unsigned(15 downto 0); w : boolean; d : std_logic_vector(7 downto 0);
                  r : out std_logic_vector(7 downto 0); chg : boolean := false) is
      variable k : natural := 0;
    begin
      bus_a <= a; bus_as <= '1'; bus_we <= '1' when w else '0'; bus_dout <= d;
      phase(false);
      bus_as <= '0';
      phase(true);
      bus_rd <= '0' when w else '1'; bus_wr <= '1' when w else '0';
      phase(false);
      -- T3's second phase: bus_wait seen in its last clock
      for i in 1 to PH loop
        if i = PH then s_ce <= '1'; end if;
        wait for 1 ps;
        if i = PH and bus_wait = '1' then k := k + 1; end if;
        wait until rising_edge(clk);
      end loop;
      s_ce <= '0';
      while k > 0 and k < 100 loop
        phase(false);
        for i in 1 to PH loop
          if i = PH then s_ce <= '1'; end if;
          wait for 1 ps;
          if i = PH and bus_wait = '0' then k := 0; end if;
          wait until rising_edge(clk);
        end loop;
        s_ce <= '0';
        if k > 0 then k := k + 1; end if;
      end loop;
      -- the last state's first half: the byte taken in its last clock (H)
      for i in 1 to PH loop
        if chg and i > 1 then la32_rd <= std_logic_vector(unsigned(la32_rd) + 1); end if;
        if i = PH then wait for 1 ps; r := bus_din; end if;
        wait until rising_edge(clk);
      end loop;
      bus_rd <= '0'; bus_wr <= '0';
      phase(true);
      phase(false); phase(true);                     -- the next T1
    end procedure;
    procedure wr(a : natural; d : natural) is
      variable r : std_logic_vector(7 downto 0);
    begin
      cyc(to_unsigned(a, 16), true, std_logic_vector(to_unsigned(d, 8)), r);
    end procedure;
    procedure rd(a : natural; r : out std_logic_vector(7 downto 0)) is
    begin
      cyc(to_unsigned(a, 16), false, x"00", r);
    end procedure;
  begin
    for i in 1 to 4 loop wait until rising_edge(clk); end loop;
    rst <= '0';
    -- ---- A. boot mode -------------------------------------------------------------------------------------------
    boot <= '1'; pm0_4 <= '1';
    wait until rising_edge(clk);
    chk(ea_n = '0', "boot mode: /EA not low");
    rd(16#0000#, got); chk(got = x"3C", "boot ROM 0000: " & to_hstring(got));
    rd(16#1F5A#, got); chk(got = x"66", "boot ROM 1F5A: " & to_hstring(got));
    rd(16#2345#, got); chk(got = x"1F", "EPROM 2345 in boot mode: " & to_hstring(got));
    -- the banks in boot mode: the tone RAM, its store strobe with the write's request
    p0 <= x"40";                                       -- bank 1
    c0 := n_hy;
    wr(16#8123#, 16#A7#);
    chk(n_hy = c0 + 1 and hy_last_a = 16#104123# and hy_last_w = '1' and hy_last_d = x"A7" and n_st = 1 and n_sc = 0,
        "boot mode, bank 1: write -> HyperRAM " & to_hstring(hy_last_a) & ", store strobes " & integer'image(n_st));
    rd(16#BFFE#, got);
    chk(hy_last_a = 16#107FFE# and hy_last_w = '0' and got = x"3D" and n_st = 1,
        "boot mode, bank 1: read HyperRAM 107FFE: " & to_hstring(got));
    -- the card window: the flash CPU's base and register
    c_mnt <= '1'; c_wrt <= '1'; c_base <= to_unsigned(16#15#, 6); p0 <= x"80";       -- bank 2, card 21
    c0 := n_hy;
    wr(16#9234#, 16#5E#);
    chk(n_hy = c0 + 1 and hy_last_a = 16#2A9234# and hy_last_w = '1' and n_sc = 1 and n_st = 1,
        "card base 15H: write -> HyperRAM " & to_hstring(hy_last_a) & ", store strobes " & integer'image(n_sc));
    p0 <= x"C0";                                       -- bank 3
    rd(16#BFFE#, got);
    chk(hy_last_a = 16#2AFFFE# and hy_last_w = '0', "card base 15H, bank 3: read HyperRAM " & to_hstring(hy_last_a));
    rd(16#BFFF#, got); chk(got = x"FF", "card writable: status " & to_hstring(got));
    c_base <= to_unsigned(63, 6); p0 <= x"80";
    rd(16#8000#, got);
    chk(hy_last_a = 16#3F8000#, "card base 63: read HyperRAM " & to_hstring(hy_last_a));
    c_wrt <= '0';
    c0 := n_hy;
    wr(16#8001#, 16#11#);
    chk(n_hy = c0 and n_sc = 1, "a read-only card: the write must be dropped, no store strobe");
    p0 <= x"C0";
    rd(16#BFFF#, got); chk(got = x"FE", "card read-only: status " & to_hstring(got));
    c_mnt <= '0';
    c0 := n_hy;
    rd(16#BFFF#, got); chk(got = x"F8", "no card: status " & to_hstring(got));
    rd(16#9000#, got); chk(got = x"FF" and n_hy = c0, "no card: the window reads FFH, no HyperRAM read");
    wr(16#9000#, 16#22#); chk(n_hy = c0 and n_sc = 1, "no card: the write dropped");
    chk(n_stbad = 0, "a store strobe without its HyperRAM write's request");
    p0 <= x"28";
    -- the boot devices
    c0 := n_bw;
    wr(16#FC05#, 2); chk(n_bw = c0 + 1 and last_bda = 5, "FC05 write");
    rd(16#FC0E#, got); chk(got = x"EA", "FC0E read: " & to_hstring(got));
    c0 := n_br;
    rd(16#FCA7#, got); chk(got = x"FF" and n_br = c0, "FCA7 (no alias any more) read: " & to_hstring(got));
    c0 := n_bw;
    wr(16#FC90#, 7); chk(n_bw = c0, "FC90 write must be dropped");
    -- the command channel
    c0 := n_cr;
    rd(16#FC11#, got); chk(got = x"1C" and n_cr = c0 + 1 and last_cha = 1, "FC11 (channel) read: " & to_hstring(got));
    c0 := n_cw;
    wr(16#FC10#, 16#14#); chk(n_cw = c0 + 1 and last_cha = 0, "FC10 (channel) write");
    rd(16#FC1F#, got); chk(got = x"FC", "FC1F (channel) read: " & to_hstring(got));
    rd(16#FC20#, got); chk(got = x"FF", "FC20 read: " & to_hstring(got));
    xt_sel <= '1';
    rd(16#FC03#, got); chk(got = x"3A", "FC03 with xt_sel: the boot device first: " & to_hstring(got));
    rd(16#FD00#, got); chk(got = x"E7", "FD00 with xt_sel: the outside device: " & to_hstring(got));
    xt_sel <= '0';
    -- outside boot mode
    boot <= '0'; pm0_4 <= '0'; p0 <= x"08";
    wait until rising_edge(clk);
    chk(ea_n = '0', "boot 0: /EA = P0.4 (0)");
    p0 <= x"18"; wait until rising_edge(clk);
    chk(ea_n = '1', "boot 0: /EA = P0.4 (1)");
    p0 <= x"28"; pm0_4 <= '1';
    c0 := n_br;
    rd(16#FC00#, got); chk(got = x"FF" and n_br = c0, "boot 0: FC00 none");
    c0 := n_bw;
    wr(16#FC07#, 16#A5#); chk(n_bw = c0, "boot 0: FC07 write must be dropped");
    c0 := n_cr;
    rd(16#FC1A#, got); chk(got = x"AC" and n_cr = c0 + 1, "boot 0: FC1A (channel) read: " & to_hstring(got));
    rd(16#8123#, got); chk(got = x"79", "boot 0: 8123 bank 4 = EPROM 8123: " & to_hstring(got));
    c0 := n_hy;
    wr(16#A000#, 1); chk(n_hy = c0, "boot 0: an EPROM write must be dropped");
    -- ---- B. the hold register --------------------------------------------------------------------------------------
    la32_rd <= x"40";
    cyc(x"E001", false, x"00", got, true);
    chk(got = x"40", "hold: the byte at the S (40H), taken " & to_hstring(got));
    -- ---- C. the race: an LCD report around a read of F9BF ----------------------------------------------------------
    for k in 0 to 60 loop
      wr(16#F840#, 16#01#);
      wr(16#F87F#, 0);                               -- the send: its report 80 + 8 crystal cycles behind
      for i in 1 to 30 + k loop wait until rising_edge(clk); end loop;
      n04 := 0;
      for j in 1 to 4 loop
        rd(16#F9BF#, got);
        if got = x"04" then n04 := n04 + 1; end if;
        for i in 1 to 40 loop wait until rising_edge(clk); end loop;
      end loop;
      chk(n04 = 1 and dbg.ip_l = '0' and int2_n = '1',
          "race, offset " & integer'image(k) & ": " & integer'image(n04) & " reports read, pending " &
          std_logic'image(dbg.ip_l) & ", INT2 " & std_logic'image(int2_n));
    end loop;
    write(lo, "tb_boot_bus: " & integer'image(nchk) & " checks, " & integer'image(errs) & " failed");
    writeline(output, lo);
    if errs = 0 then write(lo, string'("tb_boot_bus: PASS")); else write(lo, string'("tb_boot_bus: FAIL")); end if;
    writeline(output, lo);
    fin <= true;
    wait;
  end process;
end architecture;
