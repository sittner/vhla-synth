-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- Testbench of audio_out (hdl/audio_out/README.md 2): DAC words from a file as strobes at the reverb core's
-- times, the I2S pins decoded back into words (MSB first, one bit clock after the LRCK edge, the word in the top 24
-- bits of the 32-bit slot, L = LOWER) and written to a file that tbrun.py compares with the model. Checked here:
-- the bit clock, word clock and master clock periods in system clocks (for the mode taken at the last reset), the
-- slot's low 8 bits zero, XSMT = boot_done one clock later and low before it, sync_err never set.
-- Files are binary files of VHDL integers (4 bytes): STIM = LOWER, UPPER per frame; OUTF = L, R per decoded word,
-- a reset as the pair (integer'low, integer'low).
-- One process makes the clock, the stimulus and the checks (GHDL's mcode runtime pays per process wake-up).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tb_audio_out is
  generic (
    STIM     : string  := "stim.bin";
    OUTF     : string  := "out.bin";
    FRAMES   : natural := 100;          -- 32 kHz frames of stimulus (two silent frames follow)
    MODE_RAW : natural := 0;
    MODE_NOOFFS : natural := 0;
    BHALF    : positive := 16;          -- the DUT's generic: 16 = the clone; smaller only for long runs
    L_AT     : integer := 74;           -- strobe clocks inside the frame (at BHALF = 16; scaled with BHALF);
    U_AT     : integer := 1610;         -- -1 = a pseudo-random clock in [0, frame - 12]
    FLIP_AT  : integer := -1;           -- frame at which the mode inputs are inverted (no reset)
    RESET_AT : integer := -1;           -- frame at whose start rst is raised for 16 clocks (the frames restart at 0)
    BOOT_AT  : integer := 2;            -- frame at which boot_done rises
    GAIN     : natural := 65536;        -- the volume input (Q1.16) from the start
    GAIN2    : natural := 65536;        -- and from clock GAIN_CLK of frame GAIN_AT on (at BHALF = 16; scaled)
    GAIN_AT  : integer := -1;
    GAIN_CLK : natural := 1000
  );
end entity;

architecture sim of tb_audio_out is
  type ifile is file of integer;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal dl, du : signed(19 downto 0) := (others => '0');
  signal dls, dus : std_logic := '0';
  signal m_raw, m_noof, boot : std_logic := '0';
  signal bck, lrck, dout, mclk, xsmt, serr : std_logic;
  signal gn : unsigned(16 downto 0) := to_unsigned(GAIN, 17);
begin
  dut : entity work.audio_out_wrap
    generic map (BHALF => BHALF)
    port map (clk => clk, rst => rst, dac_lower => dl, dac_lower_stb => dls, dac_upper => du, dac_upper_stb => dus,
              mode_raw => m_raw, mode_nooffs => m_noof, boot_done => boot, gain => gn, i2s_bck => bck, i2s_lrck => lrck,
              i2s_dout => dout, mclk => mclk, xsmt => xsmt, sync_err => serr);

  tb : process
    constant FR : integer := 192 * BHALF;                 -- clocks per 32 kHz frame
    file fi, fo : ifile;
    variable st : file_open_status;
    variable a, b : integer := 0;
    variable fc, total, rcnt : integer := 0;
    variable lat, uat : integer;
    variable lfsr : unsigned(15 downto 0) := x"ACE1";
    variable raw_now, noof_now : std_logic;
    variable in_rst : boolean := true;
    variable did_reset : boolean := false;
    variable exp_b : integer;
    -- decoder state
    variable sr : std_logic_vector(31 downto 0) := (others => '0');
    variable bck_p, lrck_p, lr_at_rise, mclk_p : std_logic := '0';
    variable rst_p : std_logic := '1';
    variable lword : integer := 0;
    variable t_bck, t_lr, t_mc : integer := -1;
    variable n_words, n_bck, n_lr, n_mc, n_lowbits, n_xsmt, n_xbefore : natural := 0;
    variable started : boolean := false;
    variable clkn : integer := 0;
    variable e : natural := 0;
    variable stop : boolean := false;
    impure function nxt return integer is
    begin
      lfsr := lfsr(14 downto 0) & (lfsr(15) xor lfsr(13) xor lfsr(12) xor lfsr(10));
      return to_integer(lfsr) mod (FR - 11);
    end function;
  begin
    file_open(st, fi, STIM, read_mode);
    assert st = open_ok report "cannot open " & STIM severity failure;
    file_open(st, fo, OUTF, write_mode);
    assert st = open_ok report "cannot open " & OUTF severity failure;
    raw_now := '1' when MODE_RAW = 1 else '0';
    noof_now := '1' when MODE_NOOFFS = 1 else '0';
    m_raw <= raw_now; m_noof <= noof_now;
    exp_b := 3 * BHALF when raw_now = '1' else 2 * BHALF;
    rst <= '1'; rcnt := 16;
    lat := L_AT * BHALF / 16; uat := U_AT * BHALF / 16;
    while not stop loop
      clk <= '1'; wait for 5 ns;
      -- ---- after the rising edge: the checks of what the DUT drives now ----
      clkn := clkn + 1;
      -- xsmt is boot_done registered: after this edge it equals the boot_done the edge sampled
      if xsmt /= boot then e := e + 1; report "xsmt is not boot_done registered" severity error; end if;
      if boot = '0' then n_xbefore := n_xbefore + 1; end if;
      n_xsmt := n_xsmt + 1;
      if serr = '1' then e := e + 1; report "sync_err set" severity error; stop := true; end if;
      if rst = '1' then
        if rst_p = '0' then write(fo, integer'low); write(fo, integer'low); end if;
        started := false; t_bck := -1; t_lr := -1; t_mc := -1;
      else
        if mclk = '1' and mclk_p = '0' then
          if t_mc >= 0 and BHALF mod 4 = 0 and clkn - t_mc /= exp_b / 4 then
            e := e + 1; report "mclk period " & integer'image(clkn - t_mc) severity error; end if;
          if t_mc >= 0 then n_mc := n_mc + 1; end if;
          t_mc := clkn;
        end if;
        if bck = '1' and bck_p = '0' then
          if t_bck >= 0 and clkn - t_bck /= exp_b then
            e := e + 1; report "bck period " & integer'image(clkn - t_bck) severity error; end if;
          if t_bck >= 0 then n_bck := n_bck + 1; end if;
          t_bck := clkn;
          sr := sr(30 downto 0) & dout;
          if started and lrck /= lr_at_rise then
            -- the bit just taken is the last of the slot of the previous LRCK level
            if sr(7 downto 0) /= x"00" then n_lowbits := n_lowbits + 1; end if;
            if lr_at_rise = '0' then
              lword := to_integer(signed(sr(31 downto 8)));
            else
              write(fo, lword); write(fo, to_integer(signed(sr(31 downto 8))));
              n_words := n_words + 1;
            end if;
          end if;
          started := true;
          lr_at_rise := lrck;
        end if;
        if lrck /= lrck_p then
          if t_lr >= 0 and clkn - t_lr /= 32 * exp_b then
            e := e + 1; report "lrck half period " & integer'image(clkn - t_lr) severity error; end if;
          if t_lr >= 0 then n_lr := n_lr + 1; end if;
          t_lr := clkn;
        end if;
      end if;
      rst_p := rst; bck_p := bck; lrck_p := lrck; mclk_p := mclk;
      -- ---- the stimulus the DUT samples at the next rising edge ----
      if dls = '1' then dls <= '0'; end if;
      if dus = '1' then dus <= '0'; end if;
      if in_rst then
        rcnt := rcnt - 1;
        if rcnt = 0 then
          rst <= '0'; in_rst := false; fc := 0;
          exp_b := 3 * BHALF when raw_now = '1' else 2 * BHALF;   -- the mode the DUT took during rst
        end if;
      else
        if fc = 0 then
          if total = FRAMES + 2 then stop := true; end if;
          if RESET_AT >= 0 and total = RESET_AT and not did_reset then
            rst <= '1'; rcnt := 16; in_rst := true; did_reset := true;
          end if;
          if FLIP_AT >= 0 and total = FLIP_AT then
            raw_now := not raw_now; noof_now := not noof_now;
            m_raw <= raw_now; m_noof <= noof_now;
          end if;
          if total = BOOT_AT then boot <= '1'; end if;
          if not in_rst then
            if total < FRAMES and not endfile(fi) then read(fi, a); read(fi, b); else a := 0; b := 0; end if;
            if L_AT < 0 then lat := nxt; end if;
            if U_AT < 0 then uat := nxt; end if;
          end if;
        end if;
        if not in_rst then
          if fc = lat then dl <= to_signed(a, 20); dls <= '1'; end if;
          if fc = uat then du <= to_signed(b, 20); dus <= '1'; end if;
          if GAIN_AT >= 0 and total = GAIN_AT and fc = GAIN_CLK * BHALF / 16 then gn <= to_unsigned(GAIN2, 17); end if;
          if fc = FR - 1 then fc := 0; total := total + 1; else fc := fc + 1; end if;
        end if;
      end if;
      clk <= '0'; wait for 5 ns;
    end loop;
    file_close(fo);
    if n_lowbits /= 0 then e := e + 1; end if;
    if n_xbefore = 0 and BOOT_AT > 0 then e := e + 1; report "xsmt never checked low" severity error; end if;
    report "words " & integer'image(n_words) & "; bck periods " & integer'image(n_bck) & ", lrck half periods " &
           integer'image(n_lr) & ", mclk periods " & integer'image(n_mc) & " checked; slots with low bits set " &
           integer'image(n_lowbits) & "; xsmt checked " & integer'image(n_xsmt) & " clocks (" &
           integer'image(n_xbefore) & " before boot_done); sync_err 0";
    if e = 0 then report "TB PASS" severity note; else report "TB FAIL " & integer'image(e) severity failure; end if;
    wait;
  end process;
end architecture;
