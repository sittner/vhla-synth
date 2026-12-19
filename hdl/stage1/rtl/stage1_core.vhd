-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage1_core: the first-stage top level's middle, shaped as docs/system.md 7.2's d550_core (no vendor primitive: what
-- the joined test bench instantiates; hdl/stage1/README.md 2). Later blocks are added beside these, not re-plumbed:
--   u_cpu   upd78312_chip (hdl/upd78312): the core, the serial interface, the ports, the timer side (the external
--           interrupts INTE0 - 2 on P2.1 - P2.3, the time base and watchdog, the timer unit, the count / capture unit
--           on P3); the A/D converter's values tied (below); the open group x_* of the PWM unit tied off
--   u_d550  d550_wrap (hdl/d550): d550_bus, d550_ga (LCD sender, F9BF / INT2, the reverb word port, the key reader),
--           d550_card
--   u_rom   mem_eprom (EPROM 2000-FFFF, block RAM)       u_ram  mem_work (work RAM C000-DFFF, block RAM)
--   u_hr    hyperram (hdl/hyperram): the CPU on its CPU port, the test block's PCM generator on its PCM port, the
--           flash CPU's port at the fc_nv_* ports
--   u_test  stage1_test: the PCM traffic generator, the test registers FD00-FD3F (stage 1 only)
--   u_boot  boot (hdl/boot): the boot ROM, the boot devices FC00-FC0F, done (docs/system.md 7.4)
--   the flash CPU's side (7.4.2): the ports fc_* - the mask ROM's second port, mem_eprom's
--           port B, the HyperRAM's third port, the command channel FC10-FC1F (d550_bus's strobes; the registers are
--           the flash CPU's), the card base and register, the settings, the reboot pulse and the hold, the store
--           strobes. Nothing in this core loads the images any more: the flash CPU (joined in the full design)
--           or the bench's stand-in (tb_stage1) drives these ports; tied to their defaults (stage1_top today) the boot
--           ROM waits for "loaded" with "loading" on the LCD. The spi_* ports stay for the flash CPU's join and are
--           idle (S# high).
--   the frame stand-in: the reverb core's step counter (7 bits on step_ce, frame_sync in step 7F: hdl/mb87126/README.md
--           1.3) for d550_ga's answer timer and the LA32 slot clock of the PCM generator; no reverb core in stage 1
-- What has no block yet answers as the README's inventory says (section 1): the LA32 E000-E7FF reads FFH and its /INT
-- (INTE0) is high; the chorus F000-F007 reads 7FH (F007's measured byte: 4.1 item (7)); the reverb word port of d550_ga
-- goes nowhere (the gate array's own answer, status and INT2 work: they are d550_ga's).
-- Resets (docs/system.md 7.1): rst_cfg (the configuration's) resets the boot block, the HyperRAM controller and the
-- test block; rst (the configuration's and the done pulse's frame, stage1_clkgen) everything else; the CPU's /RESET is
-- low through rst and N_RST crystal cycles behind it. d550_ga is not held in reset in boot mode (the boot ROM writes
-- the LCD: hdl/boot/README.md 1).
-- FAULT (planted faults, README 7.3): 1 bus_wait tied low at the CPU; 2 the arbiter serves the CPU before the PCM
-- (hyperram FAULT 10); 4 the LCD's E pulse cut to 20 clocks (203 ns); 5 /EA tied low; 6 /EA tied high; 7 INT2 not
-- wired (the CPU's P2.2 tied high); the boot path's (hdl/boot/README.md 7): 8 /EA not forced low in boot mode
-- (d550_bus 2); 9 the card window without the card base (d550_bus 3); 13 the read-data hold register removed
-- (d550_bus 1); 11 the boot ROM built with BOOTFAULT = 1 (RESULT ignored: boot 11); 16 mem_eprom's ports A and B
-- crossed at the core (the flash CPU's writes land nowhere the CPU reads). (3 is
-- stage1_clkgen's; 10, 12, 14, 15 were the boot block's own load path, gone with it.)
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.vhla_synth_pkg.all;

entity stage1_core is
  generic (
    FAULT     : natural  := 0;
    T_VCS     : positive := 15000;                     -- hyperram: the device's power-up wait in clocks (150 us)
    RX_DLY    : positive := 3;
    MROM_INIT : boolean  := false;                     -- the mask ROM in the bitstream (false: loaded by the boot)
    EP_INIT   : boolean  := false;                     -- the EPROM likewise
    N_RST     : positive := 16                         -- the CPU's /RESET: crystal cycles behind rst (7.1 step 3)
  );
  port (
    clk, rst, rst_cfg, xtal_ce, step_ce : in std_logic;
    done       : out std_logic;                        -- the boot's done or fc_reboot (stage1_clkgen's restart)
    boot       : out std_logic;
    boot_leds  : out std_logic_vector(1 downto 0);     -- FC06 bits 1-0 (D14, C14) while boot = 1
    spi_sck, spi_cs_n, spi_mosi : out std_logic;       -- the configuration flash (SCK through STARTUPE2)
    spi_miso   : in  std_logic;
    rxd        : in  std_logic;                        -- MIDI IN, synchronised (vhla_synth_pads)
    txd        : out std_logic;                        -- MIDI OUT
    lcd_d      : out std_logic_vector(7 downto 0);
    lcd_rs     : out std_logic;
    lcd_e      : out std_logic;
    -- hyperram_io
    hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : out std_logic;
    hr_dq_a, hr_dq_b : out std_logic_vector(7 downto 0);
    s_rwds     : in  std_logic_vector(5 downto 0);
    s_dq       : in  std_logic_vector(47 downto 0);
    ok         : out std_logic;                        -- HyperRAM ready, boot done, no error (LED C14)
    dbg        : out core_dbg_t;
    -- the key matrix's 74HC165 (d550_wrap; stage1_top leaves it: no panel on the stage-1 board)
    key_scan   : out std_logic_vector(4 downto 0);
    key_ld_n, key_clk : out std_logic;
    key_q      : in  std_logic := '1';
    -- the flash CPU's side (docs/system.md 7.4.2; fw/flash/hw.h): the defaults are an idle flash CPU
    fc_mrom_we : in  std_logic := '0';                 -- the mask ROM's second port (MROM_BASE)
    fc_mrom_wa : in  unsigned(12 downto 0) := (others => '0');
    fc_mrom_wd : in  std_logic_vector(7 downto 0) := x"00";
    fc_mrom_ra : in  unsigned(12 downto 0) := (others => '0');
    fc_mrom_rq : out std_logic_vector(15 downto 0);
    fc_mrom_h  : out std_logic;                        -- the core's H: a held write commits, mrom_rq loads (one
                                                       -- write per H: the next waits for it)
    fc_ep_a    : in  unsigned(15 downto 0) := (others => '0');   -- mem_eprom's port B (EPROM_BASE)
    fc_ep_we   : in  std_logic := '0';
    fc_ep_d    : in  std_logic_vector(7 downto 0) := x"00";
    fc_ep_q    : out std_logic_vector(7 downto 0);
    fc_nv_req, fc_nv_we, fc_nv_n2 : in std_logic := '0';          -- the HyperRAM's third port (HR_BASE)
    fc_nv_addr : in  unsigned(21 downto 0) := (others => '0');
    fc_nv_wdata : in std_logic_vector(31 downto 0) := (others => '0');
    fc_nv_be   : in  std_logic_vector(3 downto 0) := "0000";
    fc_nv_ack, fc_nv_valid : out std_logic;
    fc_nv_rdata : out std_logic_vector(15 downto 0);
    fc_hr_ready : out std_logic;                       -- R_HR_STAT
    fc_chan_a  : out unsigned(3 downto 0);             -- the command channel FC10-FC1F: d550_bus's strobes
    fc_chan_wr, fc_chan_rd : out std_logic;
    fc_wdata   : out std_logic_vector(7 downto 0);
    fc_chan_rdata : in std_logic_vector(7 downto 0) := x"FF";
    fc_card_base : in unsigned(5 downto 0) := (others => '0');   -- R_CARD_BASE, R_CARD_REG
    fc_card_mnt, fc_card_wrt : in std_logic := '0';
    fc_settings : in std_logic_vector(7 downto 0) := x"00";       -- R_SETTINGS (FC09)
    fc_reboot  : in  std_logic := '0';                 -- R_MAIN: the pulse into the boot ROM, the hold
    fc_hold    : in  std_logic := '0';
    fc_cnt_tone, fc_cnt_card : out std_logic           -- the store strobes (R_CNT_TONE, R_CNT_CARD)
  );
end entity;

architecture rtl of stage1_core is
  function b2i(b : boolean) return natural is begin if b then return 1; else return 0; end if; end function;
  function b2l(b : boolean) return std_logic is begin if b then return '1'; else return '0'; end if; end function;
  function sel(c : boolean; a, b : natural) return natural is begin if c then return a; else return b; end if; end function;
  constant BUS_F  : natural := sel(FAULT = 8, 2, sel(FAULT = 9, 3, sel(FAULT = 13, 1, 0)));

  -- the CPU
  signal reset_n : std_logic := '0';
  signal bus_a   : unsigned(15 downto 0);
  signal bus_as, bus_we, bus_rd, bus_wr, wait_cpu : std_logic;
  signal bus_dout, bus_din : unsigned(7 downto 0);
  signal rcnt : unsigned(7 downto 0) := (others => '0');
  type v8 is array (0 to 3) of std_logic_vector(7 downto 0);
  signal pin, pout, poe : v8;
  signal state_ce, h_ce, lg_ale, ea_cpu, p22 : std_logic;
  signal lg_a, x_a : unsigned(7 downto 0);
  signal dbg_pc, x_wd : unsigned(15 downto 0);
  signal x_we, x_wide, x_re, x_rst, x_e3, x_e6 : std_logic;
  signal x_tbc : unsigned(19 downto 0);
  -- d550_wrap and the memories
  signal din_d550, eprom_q, work_q, wdata, boot_q, bdev_q : std_logic_vector(7 downto 0);
  signal eprom_a, addr : unsigned(15 downto 0);
  signal work_we, bus_wait, ea_n, int2_n, frame_sync : std_logic;
  signal c_req, c_we, hy_valid : std_logic;
  signal c_addr : unsigned(22 downto 0);
  signal c_wdata, hy_rdata : std_logic_vector(7 downto 0);
  signal card_mnt, card_wrt, t_cstb, t_cmnt, t_cwrt, t_own : std_logic;
  -- the boot path
  signal boot_i, done_i, bdev_wr : std_logic;
  signal boot_a : unsigned(12 downto 0);
  signal bdev_a : unsigned(3 downto 0);
  signal mrom_rq : unsigned(15 downto 0);
  signal ep_a, ep_b : unsigned(15 downto 0);
  signal ep_q, ep_bq : std_logic_vector(7 downto 0);
  signal b_status : std_logic_vector(3 downto 0);
  signal lcd_e_i : std_logic;
  signal e_cnt : unsigned(4 downto 0) := (others => '0');
  -- HyperRAM and the test block
  signal pcm_req, pcm_valid, ready, err, t_sel, ok_i : std_logic;
  signal pcm_addr : unsigned(18 downto 0);
  signal pcm_data, id0, cr0rb : std_logic_vector(15 downto 0);
  signal t_dout : std_logic_vector(7 downto 0);
  -- the frame stand-in
  signal fstep : unsigned(6 downto 0) := (others => '0');
  signal sc    : unsigned(4 downto 0) := (others => '0');
  signal slot_clk : unsigned(6 downto 0);
  signal slot_end : std_logic;
  -- the A/D converter's inputs: the D-550's values (docs/system.md 3.4, 9.1; as vhla_synth_core): AN1 = AN2 = 99H, AN0 =
  -- AN3 = 00H, no channel busy
  constant S1_AN0  : unsigned(7 downto 0) := x"00";
  constant S1_AN1  : unsigned(7 downto 0) := x"99";
  constant S1_AN2  : unsigned(7 downto 0) := x"99";
  constant S1_AN3  : unsigned(7 downto 0) := x"00";
  constant S1_BUSY : std_logic_vector(3 downto 0) := "0000";
begin
  -- ---- the frame stand-in: frame k starts at clock 3072 k (stage1_clkgen), step s at 24 s of it --------------------
  process (clk)
  begin
    if rising_edge(clk) then
      if step_ce = '1' then
        sc <= (others => '0'); fstep <= fstep + 1;
      else
        sc <= sc + 1;
      end if;
      if rst = '1' then
        sc <= (others => '0'); fstep <= (others => '0');
      end if;
    end if;
  end process;
  frame_sync <= '1' when fstep = 127 else '0';
  slot_clk   <= resize(fstep(1 downto 0) * to_unsigned(24, 5), 7) + sc;
  slot_end   <= step_ce when fstep(1 downto 0) = "11" else '0';

  -- ---- the CPU's /RESET: low through rst (and the flash CPU's hold: 7.4.2) and N_RST crystal cycles behind it (7.1
  -- step 3; the core resets its clock divider with /RESET and counts the crystal enable from there) ------------------
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' or fc_hold = '1' then
        rcnt <= (others => '0'); reset_n <= '0';
      elsif rcnt /= N_RST then
        if xtal_ce = '1' then rcnt <= rcnt + 1; end if;
      else
        reset_n <= '1';
      end if;
    end if;
  end process;

  -- ---- the CPU and its pins (docs/system.md 3.2, 7.3.2) -------------------------------------------------------------
  u_cpu : entity work.upd78312_chip
    generic map (MROM_INIT => MROM_INIT)
    port map (clk => clk, reset_n => reset_n, xtal_ce => xtal_ce, ea_n => ea_cpu, bus_a => bus_a, bus_as => bus_as,
              bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr, bus_dout => bus_dout, bus_din => bus_din,
              bus_wait => wait_cpu, p0_in => pin(0), p1_in => pin(1), p2_in => pin(2), p3_in => pin(3),
              p0_out => pout(0), p1_out => pout(1), p2_out => pout(2), p3_out => pout(3), p0_oe => poe(0),
              p1_oe => poe(1), p2_oe => poe(2), p3_oe => poe(3), an0 => S1_AN0, an1 => S1_AN1, an2 => S1_AN2,
              an3 => S1_AN3, ad_start => open, ad_busy => S1_BUSY, x_a => x_a, x_wd => x_wd, x_we => x_we,
              x_wide => x_wide, x_re => x_re, x_rd => x"FFFF", x_flag => (others => '0'), x_pwm => "00",
              x_frcc => open, x_rst => x_rst, x_tbc => x_tbc, x_e3 => x_e3, x_e6 => x_e6,
              state_ce => state_ce, h_ce => h_ce, lg_ale => lg_ale, lg_a => lg_a, dbg_pc => dbg_pc,
              mrom_we => fc_mrom_we, mrom_wa => fc_mrom_wa, mrom_wd => unsigned(fc_mrom_wd), mrom_ra => fc_mrom_ra,
              mrom_rq => mrom_rq);
  fc_mrom_rq <= std_logic_vector(mrom_rq);
  fc_mrom_h  <= h_ce;

  wait_cpu <= '0' when FAULT = 1 else bus_wait;
  ea_cpu   <= '0' when FAULT = 5 else '1' when FAULT = 6 else ea_n;
  p22      <= '1' when FAULT = 7 else int2_n;
  -- the levels at the pins: a driven pin its latch, else the board's (3.2, 3.3): P0, P1 pulled up (P0.4 = the /EA
  -- net, d550_bus's ea_n); P2.0 NMI high, P2.1 INTE0 = the LA32's /INT (no LA32: its idle level, high), P2.2 INTE1 =
  -- the gate array's INT2 (an edge into EXIF1 since the external interrupts are built), P2.3 INTE2 high, P2.5 RxD,
  -- P2.7 /CTS at ground, P2.4 / P2.6 their own driver or a pull-up; P3.0 - P3.3 (CI0, CTRL0, CI1, CTRL1) at ground,
  -- the rest high (P3.6 / P3.7 = CLR0 / CLR1 idle; TO0 / TO1 leave on P3.6 / P3.7's control mode, no pin). Every pin
  -- level here is a constant or a register on clk (int2_n: d550_ga's; rxd: vhla_synth_pads' two flip-flops): no other
  -- synchroniser is owed in stage 1 (the key returns and the LA32's /INT come with their pins)
  g_pin : for j in 0 to 7 generate
    pin(0)(j) <= ea_n when j = 4 else pout(0)(j) when poe(0)(j) = '1' else '1';
    pin(1)(j) <= pout(1)(j) when poe(1)(j) = '1' else '1';
    pin(3)(j) <= '0' when j < 4 else pout(3)(j) when poe(3)(j) = '1' else '1';
  end generate;
  pin(2) <= '0' & (pout(2)(6) or not poe(2)(6)) & rxd & (pout(2)(4) or not poe(2)(4)) & '1' & p22 & '1' & '1';
  txd    <= pout(2)(4) or not poe(2)(4);

  -- ---- the bus: d550_wrap (the read data held in d550_bus), the memories, the boot block, the test registers -------
  u_d550 : entity work.d550_wrap
    generic map (BUS_FAULT => BUS_F)
    port map (clk => clk, rst => rst, boot => boot_i, xtal_ce => xtal_ce, step_ce => step_ce, frame_sync => frame_sync,
              state_ce => state_ce, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we, bus_rd => bus_rd,
              bus_wr => bus_wr, bus_dout => std_logic_vector(bus_dout), bus_din => din_d550, bus_wait => bus_wait,
              p0 => pout(0), pm0_4 => not poe(0)(4), ea_n => ea_n, addr => addr, wdata => wdata, eprom_a => eprom_a,
              boot_a => boot_a, bdev_a => bdev_a, eprom_rdata => eprom_q, boot_rdata => boot_q,
              work_rdata => work_q, la32_rdata => x"FF", cho_rdata => x"7F", bdev_rdata => bdev_q,
              work_we => work_we, la32_we => open, la32_re => open, cho_cs => open, cho_wr => open, cho_rd => open,
              bdev_wr => bdev_wr, bdev_rd => open, chan_a => fc_chan_a, chan_wr => fc_chan_wr, chan_rd => fc_chan_rd,
              chan_rdata => fc_chan_rdata, xt_sel => t_sel, xt_rdata => t_dout,
              card_mounted => card_mnt, card_writable => card_wrt, card_base => fc_card_base,
              hy_req => c_req, hy_we => c_we, hy_addr => c_addr, hy_wdata => c_wdata, hy_valid => hy_valid,
              hy_rdata => hy_rdata, dirty_tone => open, dirty_card => open, cnt_tone => fc_cnt_tone,
              cnt_card => fc_cnt_card, int2_n => int2_n, rv_wr => open,
              rv_step => open, rv_word1 => open, rv_word2 => open, lcd_d => lcd_d, lcd_rs => lcd_rs, lcd_e => lcd_e_i,
              key_scan => key_scan, key_ld_n => key_ld_n, key_clk => key_clk, key_q => key_q);
  fc_wdata <= wdata;
  bus_din <= unsigned(din_d550);

  -- (FAULT 16: the ports crossed, so that the flash CPU's writes go nowhere the CPU reads)
  ep_a    <= fc_ep_a when FAULT = 16 else eprom_a;
  ep_b    <= eprom_a when FAULT = 16 else fc_ep_a;
  eprom_q <= ep_bq when FAULT = 16 else ep_q;
  fc_ep_q <= ep_q when FAULT = 16 else ep_bq;
  u_rom : entity work.mem_eprom generic map (EP_INIT => EP_INIT)
    port map (clk => clk, a => ep_a, q => ep_q, b_a => ep_b, b_we => fc_ep_we and b2l(FAULT /= 16), b_d => fc_ep_d,
              b_q => ep_bq);
  u_ram : entity work.mem_work port map (clk => clk, a => addr(12 downto 0), we => work_we, d => wdata, q => work_q);

  u_boot : entity work.boot
    generic map (FAULT => 11 * b2i(FAULT = 11))
    port map (clk => clk, rst => rst_cfg, boot_a => boot_a, boot_rdata => boot_q, bdev_a => bdev_a,
              bdev_wr => bdev_wr, wdata => wdata, bdev_rdata => bdev_q, reboot => fc_reboot, settings => fc_settings,
              card_mnt => fc_card_mnt, card_wrt => fc_card_wrt, boot => boot_i, done => done_i, hy_ready => ready,
              leds => boot_leds, status => b_status);
  boot <= boot_i;
  done <= done_i or fc_reboot;                          -- the restart (stage1_clkgen): done, or the flash CPU's reboot
  fc_hr_ready <= ready;
  spi_sck <= '0'; spi_cs_n <= '1'; spi_mosi <= '1';
  -- the card register: the flash CPU's, or the test's FD05 once the host test wrote it (its card cases; until rst)
  process (clk)
  begin
    if rising_edge(clk) then
      if t_cstb = '1' then t_own <= '1'; end if;
      if rst = '1' then t_own <= '0'; end if;
    end if;
  end process;
  card_mnt <= t_cmnt when t_own = '1' else fc_card_mnt;
  card_wrt <= t_cwrt when t_own = '1' else fc_card_wrt;

  -- the LCD's E (FAULT 4: high for 20 clocks only)
  process (clk)
  begin
    if rising_edge(clk) then
      if lcd_e_i = '0' then e_cnt <= (others => '0'); elsif e_cnt /= 31 then e_cnt <= e_cnt + 1; end if;
    end if;
  end process;
  lcd_e <= '0' when FAULT = 4 and e_cnt >= 20 else lcd_e_i;

  -- ---- HyperRAM -------------------------------------------------------------------------------------------------------
  u_hr : entity work.hyperram
    generic map (T_VCS => T_VCS, RX_DLY => RX_DLY, FAULT => 10 * b2i(FAULT = 2))
    port map (clk => clk, rst => rst_cfg, pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid,
              pcm_data => pcm_data, hy_req => c_req, hy_we => c_we, hy_addr => c_addr, hy_wdata => c_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata, nv_req => fc_nv_req, nv_we => fc_nv_we,
              nv_n2 => fc_nv_n2, nv_addr => fc_nv_addr, nv_wdata => fc_nv_wdata, nv_be => fc_nv_be, nv_ack => fc_nv_ack,
              nv_valid => fc_nv_valid, nv_rdata => fc_nv_rdata, ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq);

  u_test : entity work.stage1_test
    port map (clk => clk, rst => rst_cfg, slot_clk => slot_clk, slot_end => slot_end, bus_a => bus_a, bus_as => bus_as,
              bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr, bus_wait => bus_wait, state_ce => state_ce,
              bus_dout => std_logic_vector(bus_dout), sel => t_sel, dout => t_dout, c_req => c_req, c_we => c_we,
              hy_valid => hy_valid, pcm_req => pcm_req, pcm_addr => pcm_addr,
              pcm_valid => pcm_valid, pcm_data => pcm_data, hy_ready => ready, hy_err => err, id0 => id0,
              cr0rb => cr0rb, boot => boot_i, b_status => b_status, b_settings => fc_settings,
              b_card => fc_card_mnt & fc_card_wrt, card_stb => t_cstb, card_mnt => t_cmnt, card_wrt => t_cwrt, ok => ok_i);
  ok <= ok_i;

  dbg <= (reset_n => reset_n, bus_a => bus_a, bus_as => bus_as, bus_we => bus_we, bus_rd => bus_rd, bus_wr => bus_wr,
          bus_din => std_logic_vector(bus_din), bus_wait => wait_cpu, state_ce => state_ce, hy_req => c_req,
          hy_we => c_we, hy_valid => hy_valid, hy_addr => c_addr, hy_wdata => c_wdata, pcm_req => pcm_req,
          pcm_valid => pcm_valid, int2_n => int2_n, p2_2 => p22, ea_n => ea_cpu, ready => ready, boot => boot_i,
          ok => ok_i, pc => dbg_pc, b_status => b_status, b_settings => fc_settings,
          b_card => fc_card_mnt & fc_card_wrt, mrom_we => fc_mrom_we, mrom_wa => fc_mrom_wa, eprom_we => fc_ep_we,
          eprom_a => fc_ep_a, wdata => fc_ep_d);
end architecture;
