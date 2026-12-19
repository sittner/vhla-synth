-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_s5fw: the full design running the D-550's firmware from its reset (hdl/vhla_synth/README.md 7.2; driven and
-- judged by hdl/vhla_synth/tools/s5fw.py). vhla_synth_clkgen + vhla_synth_pads + vhla_synth_core (everything vhla_synth_top holds but the
-- vendor primitives) at the real clock and crystal enable, on the HyperRAM I/O layer's stand-in and the device model
-- (hdl/hyperram/tb, protocol checks armed); the mask ROM and the EPROM image in their block RAMs from the start (the
-- core's simulation generics MROM_INIT / EP_INIT: build_fw.sh generates the packages from the image files), the tone
-- RAM image, both PCM ROMs and the EPROM's 0000-1FFF written into the HyperRAM model at time 0 (docs/system.md 6.2), and the
-- boot ROM replaced by tb/s5simboot.asm (the wait for the HyperRAM, FC09, FC0A, done): the boot's copy is left out
-- (3.7 s; the board gate runs it). No MIDI, no key (QH high), no flash (MISO high). The debug port's stream (dbg_tx) is
-- decoded by a receiver here and its bytes written to OUTF, one per line; the run ends SIM_US microseconds behind time 0.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.vhla_synth_pkg.all;
use work.hyperram_dev_mem.all;
use work.upd78312_maskrom_pkg.all;                -- the mask ROM image (build_fw.sh generates it; never committed)

entity tb_s5fw is
  generic (
    OUTF   : string := "dbg.txt";
    TONEF  : string := "";                             -- the tone RAM image (32 KiB; "": FFH, the emulator's default)
    EPROMF : string := "eprom.bin";                    -- the EPROM image: its 0000-1FFF into the HyperRAM at 110000H
    PCMAF  : string := "pcma.bin";
    PCMBF  : string := "pcmb.bin";
    SIM_US : natural := 1000
  );
end entity;

architecture sim of tb_s5fw is
  constant TCLK : time := 10172527 fs;                 -- 98.304 MHz
  signal clk : std_logic := '0';
  signal fin : boolean := false;
  signal locked : std_logic := '0';
  signal rst, rst_snd, rst_cfg, done_p, boot, xtal_ce, step_ce, rxd, txd, ok, dbg_tx : std_logic;
  signal spi_sck, spi_cs_n, spi_mosi : std_logic;
  signal boot_leds : std_logic_vector(1 downto 0);
  signal lcd_d : std_logic_vector(7 downto 0);
  signal lcd_rs, lcd_e : std_logic;
  signal key_s : std_logic_vector(4 downto 0);
  signal key_ld_n, key_clk, l_ch, l_mo, l_mi, i_bck, i_lr, i_do, i_xs : std_logic;
  signal hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : std_logic;
  signal hr_dq_a, hr_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal pin_ck, pin_cs_n, pin_rst_n, pin_rwds : std_logic;
  signal pin_dq : std_logic_vector(7 downto 0);
  signal dbg : core_dbg_t;
  signal loaded : boolean := false;
begin
  clk <= not clk after TCLK / 2 when not fin;
  locked <= '1' after 200 ns;

  u_cg : entity work.vhla_synth_clkgen
    port map (clk => clk, locked => locked, restart => done_p, rst => rst, rst_snd => rst_snd, rst_cfg => rst_cfg,
              xtal_ce => xtal_ce, step_ce => step_ce);
  u_pads : entity work.vhla_synth_pads port map (clk => clk, rxd_pin => '1', rxd => rxd);
  u_core : entity work.vhla_synth_core
    generic map (MROM_INIT => true, MROM_IMG => MASKROM_IMG, EP_INIT => true, BUILD_ID => x"5F5F5F5F", FCPU => false)   -- no flash here: the block out (README 7.2)
    port map (clk => clk, rst => rst, rst_snd => rst_snd, rst_cfg => rst_cfg, xtal_ce => xtal_ce, step_ce => step_ce,
              i2s_bck => i_bck, i2s_lrck => i_lr, i2s_dout => i_do, dac_xsmt => i_xs, done => done_p, boot => boot,
              boot_leds => boot_leds, spi_sck => spi_sck, spi_cs_n => spi_cs_n, spi_mosi => spi_mosi, spi_miso => '1',
              rxd => rxd, txd => txd, lcd_d => lcd_d, lcd_rs => lcd_rs, lcd_e => lcd_e, hr_cs_n => hr_cs_n,
              hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe, hr_rwds_oe => hr_rwds_oe,
              hr_rwds_a => hr_rwds_a, hr_rwds_b => hr_rwds_b, hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, s_rwds => s_rwds,
              s_dq => s_dq, key_scan => key_s, key_ld_n => key_ld_n, key_clk => key_clk, key_q => '1',
              led_chase => l_ch, led_mono => l_mo, led_midi => l_mi, dbg_tx => dbg_tx, ok => ok, dbg => dbg);
  pins : entity work.hyperram_pins
    port map (clk => clk, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq, pin_ck => pin_ck, pin_cs_n => pin_cs_n,
              pin_rst_n => pin_rst_n, pin_dq => pin_dq, pin_rwds => pin_rwds);
  dev : entity work.hyperram_dev
    generic map (TCKD_MIN => 1000 ps, TCKD_MAX => 7000 ps, TX_PRE => 1.58 ns, ROW_STALL => 2)
    port map (cs_n => pin_cs_n, ck => pin_ck, reset_n => pin_rst_n, dq => pin_dq, rwds => pin_rwds);

  -- the HyperRAM's contents at time 0 (docs/system.md 6.2: PCM A 040000H, PCM B 080000H, the tone RAM 100000H)
  process
    type cf_t is file of character;
    procedure load(f : string; base, len : natural) is
      file fh : cf_t;
      variable c : character;
      variable st : file_open_status;
    begin
      file_open(st, fh, f, read_mode);
      assert st = open_ok report "tb_s5fw: cannot open " & f severity failure;
      for a in 0 to len - 1 loop
        read(fh, c);
        dev_mem.write_ab((base + a) / 2, (base + a) mod 2, std_logic_vector(to_unsigned(character'pos(c), 8)));
      end loop;
      file_close(fh);
    end procedure;
  begin
    load(PCMAF, 16#040000#, 16#40000#);
    load(PCMBF, 16#080000#, 16#40000#);
    load(EPROMF, 16#110000#, 16#2000#);
    if TONEF = "" then
      for a in 0 to 16#7FFF# loop dev_mem.write_ab((16#100000# + a) / 2, a mod 2, x"FF"); end loop;
    else
      load(TONEF, 16#100000#, 16#8000#);
    end if;
    loaded <= true;
    wait;
  end process;

  -- the debug port's receiver (107 clocks a bit: vhla_synth_dbg's DIV), the bytes into OUTF; the end at SIM_US
  process
    file fo : text open write_mode is OUTF;
    variable l : line;
    variable v : natural;
  begin
    loop
      wait until (rising_edge(clk) and dbg_tx = '0') or now >= SIM_US * 1 us;
      exit when now >= SIM_US * 1 us;
      for i in 1 to 53 loop wait until rising_edge(clk); end loop;
      v := 0;
      for b in 0 to 7 loop
        for i in 1 to 107 loop wait until rising_edge(clk); end loop;
        if dbg_tx = '1' then v := v + 2 ** b; end if;
      end loop;
      for i in 1 to 107 loop wait until rising_edge(clk); end loop;
      if dbg_tx /= '1' then write(l, string'("framing")); writeline(fo, l); end if;
      write(l, v); writeline(fo, l);
    end loop;
    write(l, "end us " & integer'image(now / 1 us) & " hr_violations " & integer'image(dev_mem.violations) &
             " pc " & to_hstring(dbg.pc) & " ok " & std_logic'image(ok));
    writeline(fo, l);
    fin <= true;
    wait;
  end process;
end architecture;
