-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- audio_out: 20 Hz high pass (19.93 Hz: the pole 1 - 1/256, README 4.1), 3 : 2 polyphase interpolator (one multiplier for both channels), I2S, XSMT
-- (hdl/audio_out/README.md 4.1 - 4.3). One clock (98.304 MHz), synchronous reset of the registers; the sample buffer
-- and the coefficient ROM are inferred block RAM. No vendor primitive.
--
-- Contract (README 1.2): the DAC words of frame k (k = 0, 1, ... counted from the end of rst) are strobed inside
-- clocks [3072 k, 3072 k + 3060]; LOWER and UPPER each once. Anything else sets sync_err.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.audio_out_coef_pkg.all;

entity audio_out is
  generic (
    BHALF : positive := 16   -- system clocks per half bit clock in 48 kHz mode (raw: 1.5 x); 16 in the clone. A
                             -- smaller value only shortens the simulation of long runs (README, workaround 1)
  );
  port (
    clk           : in  std_logic;
    rst           : in  std_logic;                      -- synchronous; the mode bits are taken while it is high
    dac_lower     : in  signed(19 downto 0);
    dac_lower_stb : in  std_logic;
    dac_upper     : in  signed(19 downto 0);
    dac_upper_stb : in  std_logic;
    mode_raw      : in  std_logic;                      -- FC09 bit 0: raw 32 kHz, the DAC words as they are
    mode_nooffs   : in  std_logic;                      -- FC09 bit 1: no half-sample offset of UPPER (48 kHz mode)
    boot_done     : in  std_logic;
    gain          : in  unsigned(16 downto 0) := to_unsigned(65536, 17);   -- the volume, Q1.16 (README 4.5): 65536 =
                                                        -- unity (the words unchanged); above it is taken as 65536
    i2s_bck       : out std_logic;
    i2s_lrck      : out std_logic;
    i2s_dout      : out std_logic;
    mclk          : out std_logic;                      -- 256 fs (12.288 / 8.192 MHz), for a transmitter that needs it
    xsmt          : out std_logic;                      -- the DAC's soft mute: low until boot_done
    sync_err      : out std_logic                       -- sticky: a DAC word outside its frame (README 1.2)
  );
end entity;

architecture rtl of audio_out is
  constant TAPS : natural := COEF_TAPS;                 -- 48 taps per phase
  constant RND  : signed(47 downto 0) := to_signed(2 ** 16, 48);

  -- mode (taken at reset)
  signal raw_m, nooff_m : std_logic := '0';
  -- I2S counters: bc = clock in the bit (0 .. 31 / 47), bitn = bit in the frame (0 .. 63), mc = master clock phase
  signal bc    : integer range 0 to 63 := 0;
  signal bitn  : integer range 0 to 63 := 0;
  signal mc    : integer range 0 to 15 := 0;
  signal sh    : std_logic_vector(62 downto 0) := (others => '0');
  signal bck_r, lrck_r, dout_r, mclk_r, xsmt_r : std_logic := '0';
  signal first_p : std_logic := '1';                    -- the first period after reset (raw-mode check)
  -- input latches
  signal xin_l, xin_u : signed(19 downto 0) := (others => '0');
  signal pend_l, pend_u : std_logic := '0';
  signal cnt_l, cnt_u : unsigned(1 downto 0) := (others => '0');   -- strobes in this period (raw-mode check)
  -- high pass: state Y (21 integer + 12 fractional bits), the previous input x1, per channel
  type y_arr is array (0 to 1) of signed(32 downto 0);
  type x_arr is array (0 to 1) of signed(19 downto 0);
  signal ys : y_arr := (others => (others => '0'));
  signal x1 : x_arr := (others => (others => '0'));
  signal hs  : unsigned(1 downto 0) := "00";            -- 0 idle, 1 sum, 2 state, 3 buffer write
  signal hch : std_logic := '0';
  signal t_r : signed(25 downto 0) := (others => '0');  -- |t| <= |Y| / 2^8 + 1 < 2^25
  signal s_r : signed(34 downto 0) := (others => '0');
  -- sample buffer: 2 channels x 64 words x 25 bits (21 integer + 4 fractional)
  type buf_t is array (0 to 127) of signed(24 downto 0);
  signal buf : buf_t := (others => (others => '0'));
  attribute ram_style : string;
  attribute ram_style of buf : signal is "block";
  signal b_we : std_logic := '0';
  signal b_wa : unsigned(6 downto 0) := (others => '0');
  signal ysw  : signed(32 downto 0);
  signal b_wd : signed(24 downto 0);                    -- (Y + 2^7) >> 8 of the channel just updated
  type c_arr is array (0 to 1) of unsigned(5 downto 0);
  signal wcnt : c_arr := (others => (others => '0'));   -- words written since reset (modulo 64): the write pointer
  signal full : std_logic_vector(0 to 1) := "00";       -- 64 or more words written since reset
  -- the output word being computed: n = 6 k + p for LOWER (UPPER: n - 3 q)
  signal kl : unsigned(5 downto 0) := (others => '1'); -- k of LOWER for the next computation (m = 1: k = -1)
  signal pl : unsigned(2 downto 0) := (others => '0');
  type k_arr is array (0 to 1) of unsigned(5 downto 0);
  type p_arr is array (0 to 1) of unsigned(2 downto 0);
  signal mk : k_arr := (others => (others => '0'));
  type d_arr is array (0 to 1) of unsigned(1 downto 0);
  signal mdiff : d_arr := (others => (others => '0'));  -- newest written word - k (0 ... 2; more = sync_err)
  signal mp : p_arr := (others => (others => '0'));
  -- MAC issue and pipeline
  signal run  : std_logic := '0';
  signal ich  : std_logic := '0';
  signal ij   : unsigned(5 downto 0) := (others => '0');
  signal ba_r : unsigned(6 downto 0) := (others => '0');
  signal ca_r : unsigned(8 downto 0) := (others => '0');
  signal e0, e1, e2, e3 : std_logic := '0';          -- pipeline stage valid (clock enables)
  signal v0, f0, l0, c0 : std_logic := '0';
  signal v1, f1, l1, c1 : std_logic := '0';
  signal f2, l2, c2 : std_logic := '0';
  signal f3, l3, c3 : std_logic := '0';
  signal l4, c4 : std_logic := '0';
  signal buf_q  : signed(24 downto 0) := (others => '0');
  signal coef_q : signed(17 downto 0) := (others => '0');
  attribute rom_style : string;
  signal a_r : signed(24 downto 0) := (others => '0');
  signal b_r : signed(17 downto 0) := (others => '0');
  signal m_r : signed(42 downto 0) := (others => '0');
  signal p_r : signed(47 downto 0) := (others => '0');
  type w_arr is array (0 to 1) of signed(23 downto 0);
  signal res : w_arr := (others => (others => '0'));
  signal err : std_logic := '0';
  -- the volume (README 4.5): the words taken at the frame's load, one product each in the clocks after it
  signal g_r : unsigned(16 downto 0) := (others => '0');
  signal ma_l, ma_u : signed(23 downto 0) := (others => '0');
  signal mv  : signed(41 downto 0) := (others => '0');
  signal vs  : unsigned(1 downto 0) := "00";            -- 0 idle; 1: LOWER's product; 2: write it, UPPER's product; 3: write it

  function sat24(p : signed(47 downto 0)) return signed is
    variable r : signed(30 downto 0) := p(47 downto 17);
  begin
    if r > 2 ** 23 - 1 then return to_signed(2 ** 23 - 1, 24);
    elsif r < -(2 ** 23) then return to_signed(-(2 ** 23), 24);
    else return r(23 downto 0); end if;
  end function;
begin
  ysw  <= ys(1) when hch = '1' else ys(0);
  b_wd <= resize(shift_right(ysw + 128, 8), 25);
  i2s_bck <= bck_r; i2s_lrck <= lrck_r; i2s_dout <= dout_r; mclk <= mclk_r; xsmt <= xsmt_r; sync_err <= err;

  process (clk)
    variable bmax, mmax : integer range 0 to 63;
    variable pstart : boolean;
    variable fr : std_logic_vector(63 downto 0);
    variable wl, wu : signed(23 downto 0);
    variable ysel : signed(32 downto 0);
    variable y5 : signed(35 downto 0);
    variable d : signed(20 downto 0);
    variable hxv : signed(19 downto 0);
    variable yn : signed(34 downto 0);
    variable ch : integer range 0 to 1;
    variable ku : unsigned(5 downto 0);
    variable pu : unsigned(2 downto 0);
    variable dl, du : unsigned(5 downto 0);
    variable age : unsigned(5 downto 0);
  begin
    if rising_edge(clk) then
      -- XSMT is not reset by rst: the rst pulse after the boot must not toggle the DAC's soft mute (README 4.3)
      -- (each register below is assigned only when it changes: the same circuit, fewer events in simulation)
      if xsmt_r /= boot_done then xsmt_r <= boot_done; end if;
      if raw_m = '1' then bmax := 3 * BHALF - 1; mmax := 3 * BHALF / 4 - 1;
      else bmax := 2 * BHALF - 1; mmax := BHALF / 2 - 1; end if;
      pstart := bc = 0 and bitn = 0;

      -- I2S: counters, clocks, the 64-bit frame (README 4.3)
      if bc = bmax then
        bc <= 0;
        if bitn = 63 then bitn <= 0; else bitn <= bitn + 1; end if;
      else
        bc <= bc + 1;
      end if;
      if mc = mmax then mc <= 0; else mc <= mc + 1; end if;
      -- BCK high for bc > bmax / 2, MCLK high for mc > mmax / 2, LRCK = bitn >= 32 (all registered)
      if bc = bmax / 2 + 1 then bck_r <= '1'; elsif bc = 0 then bck_r <= '0'; end if;
      if mc = mmax / 2 + 1 then mclk_r <= '1'; elsif mc = 0 then mclk_r <= '0'; end if;
      if bc = 0 and bitn = 32 then lrck_r <= '1'; elsif bc = 0 and bitn = 0 then lrck_r <= '0'; end if;
      if bc = 0 then
        if bitn = 0 then
          if raw_m = '1' then wl := xin_l & "0000"; wu := xin_u & "0000";
          else wl := res(0); wu := res(1); end if;
          ma_l <= wl; ma_u <= wu; vs <= "01";
          if gain > 65536 then g_r <= to_unsigned(65536, 17); else g_r <= gain; end if;
          fr := '0' & std_logic_vector(wl) & "0000000" & '0' & std_logic_vector(wu) & "0000000";
          dout_r <= fr(63); sh <= fr(62 downto 0);
        else
          dout_r <= sh(62); sh <= sh(61 downto 0) & '0';
        end if;
      end if;

      -- the volume: w' = (w g + 2^15) >> 16 (no saturation: g <= 2^16). The frame was loaded with w; the slot's
      -- first bit is the one bit clock of delay (0), so w' overwrites the word fields in the clocks 2 and 3 after the
      -- load, before the first shift at clock 2 BHALF >= 4 (README 4.5)
      case vs is
        when "01" => mv <= ma_l * signed('0' & g_r); vs <= "10";
        when "10" =>
          sh(62 downto 39) <= std_logic_vector(resize(shift_right(mv + 2 ** 15, 16), 24));
          mv <= ma_u * signed('0' & g_r); vs <= "11";
        when "11" =>
          sh(30 downto 7) <= std_logic_vector(resize(shift_right(mv + 2 ** 15, 16), 24));
          vs <= "00";
        when others => null;
      end case;

      -- input latches; raw mode: one strobe per channel and period
      if pstart then cnt_l <= "00"; cnt_u <= "00"; first_p <= '0'; end if;
      if dac_lower_stb = '1' then
        xin_l <= dac_lower; pend_l <= '1';
        if pstart then cnt_l <= "01"; elsif cnt_l /= "11" then cnt_l <= cnt_l + 1; end if;
      end if;
      if dac_upper_stb = '1' then
        xin_u <= dac_upper; pend_u <= '1';
        if pstart then cnt_u <= "01"; elsif cnt_u /= "11" then cnt_u <= cnt_u + 1; end if;
      end if;
      if pstart and raw_m = '1' and first_p = '0' and (cnt_l /= "01" or cnt_u /= "01") then err <= '1'; end if;

      -- high pass, one channel at a time, no product: t = (Y + (Y >= 0 ? 255 : 0)) >> 8 (README 4.1)
      if b_we = '1' then b_we <= '0'; end if;
      case hs is
        when "00" =>
          if raw_m = '0' and pend_l = '1' and dac_lower_stb = '0' then
            hch <= '0'; pend_l <= '0'; hs <= "01";
          elsif raw_m = '0' and pend_u = '1' and dac_upper_stb = '0' then
            hch <= '1'; pend_u <= '0'; hs <= "01";
          end if;
        when "01" =>
          if hch = '0' then ch := 0; else ch := 1; end if;
          ysel := ys(ch);
          y5 := resize(ysel, 36);
          if ysel(32) = '0' then y5 := y5 + 255; end if;
          t_r <= resize(shift_right(y5, 8), 26);
          -- the input latch holds its word: the next strobe of this channel comes a frame later (README 1.2)
          if ch = 0 then hxv := xin_l; else hxv := xin_u; end if;
          d := resize(hxv, 21) - resize(x1(ch), 21);
          s_r <= resize(ysel, 35) + shift_left(resize(d, 35), 12);
          x1(ch) <= hxv;
          hs <= "10";
        when "10" =>
          if hch = '0' then ch := 0; else ch := 1; end if;
          yn := s_r - resize(t_r, 35);
          ys(ch) <= yn(32 downto 0);
          hs <= "11";
        when others =>
          if hch = '0' then ch := 0; else ch := 1; end if;
          b_we <= '1';
          b_wa <= hch & wcnt(ch);
          wcnt(ch) <= wcnt(ch) + 1;
          if wcnt(ch) = 63 then full(ch) <= '1'; end if;
          hs <= "00";
      end case;

      -- the computation of the next output pair starts with the period (README 4.3)
      if pstart and raw_m = '0' then
        if nooff_m = '0' then
          if pl >= 3 then pu := pl - 3; ku := kl; else pu := pl + 3; ku := kl - 1; end if;
        else
          pu := pl; ku := kl;
        end if;
        dl := wcnt(0) - 1 - kl; du := wcnt(1) - 1 - ku;
        if dl > 2 or du > 2 then err <= '1'; end if;
        mk(0) <= kl; mp(0) <= pl; mdiff(0) <= dl(1 downto 0);
        mk(1) <= ku; mp(1) <= pu; mdiff(1) <= du(1 downto 0);
        if pl >= 2 then pl <= pl - 2; kl <= kl + 1; else pl <= pl + 4; end if;
        run <= '1'; ich <= '0'; ij <= (others => '0');
      elsif run = '1' then
        if ij = TAPS - 1 then
          ij <= (others => '0');
          if ich = '1' then run <= '0'; end if;
          ich <= not ich;
        else
          ij <= ij + 1;
        end if;
      end if;

      -- issue: buffer address k - j of the channel, coefficient address 48 p + j; a word older than the first one
      -- written since reset reads 0
      if run = '1' then
        if ich = '0' then ch := 0; else ch := 1; end if;
        age := resize(mdiff(ch), 6) + ij;
        if ij = 0 then                                  -- a channel's first product: k, 48 p
          ba_r <= ich & mk(ch);
          ca_r <= resize(mp(ch) * to_unsigned(TAPS, 6), 9);
        else                                            -- then k - j, 48 p + j
          ba_r(5 downto 0) <= ba_r(5 downto 0) - 1;
          ca_r <= ca_r + 1;
        end if;
        if full(ch) = '1' or age < wcnt(ch) then v0 <= '1'; else v0 <= '0'; end if;
      end if;
      if run = '1' or e0 = '1' or e1 = '1' or e2 = '1' or e3 = '1' or l4 = '1' then   -- the pipeline moves
        e0 <= run; e1 <= e0; e2 <= e1; e3 <= e2;
        if ij = 0 then f0 <= run; else f0 <= '0'; end if;
        if ij = TAPS - 1 then l0 <= run; else l0 <= '0'; end if;
        c0 <= ich;
        v1 <= v0; f1 <= f0; l1 <= l0; c1 <= c0;
        f2 <= f1; l2 <= l1; c2 <= c1;
        f3 <= f2; l3 <= l2; c3 <= c2;
        l4 <= l3; c4 <= c3;
      end if;
      if l4 = '1' then
        if c4 = '0' then res(0) <= sat24(p_r); else res(1) <= sat24(p_r); end if;
      end if;

      -- the multiplier (A, B, M, P registers, enabled only while the products run): P = (first ? 2^16 : P) + A x B
      if e1 = '1' then
        if v1 = '1' then a_r <= buf_q; else a_r <= (others => '0'); end if;
        b_r <= coef_q;
      end if;
      if e2 = '1' then m_r <= b_r * a_r; end if;
      if e3 = '1' then
        if f3 = '1' then p_r <= RND + resize(m_r, 48); else p_r <= p_r + resize(m_r, 48); end if;
      end if;

      if rst = '1' then
        raw_m <= mode_raw; nooff_m <= mode_nooffs;
        bc <= 0; bitn <= 0; mc <= 0;
        sh <= (others => '0'); bck_r <= '0'; lrck_r <= '0'; dout_r <= '0'; mclk_r <= '0';
        first_p <= '1'; xin_l <= (others => '0'); xin_u <= (others => '0'); pend_l <= '0'; pend_u <= '0';
        cnt_l <= "00"; cnt_u <= "00";
        ys <= (others => (others => '0')); x1 <= (others => (others => '0')); hs <= "00";
        b_we <= '0'; wcnt <= (others => (others => '0')); full <= "00";
        kl <= (others => '1'); pl <= (others => '0');
        run <= '0'; ich <= '0'; ij <= (others => '0');
        e0 <= '0'; e1 <= '0'; e2 <= '0'; e3 <= '0';
        f0 <= '0'; l0 <= '0'; f1 <= '0'; l1 <= '0'; f2 <= '0'; l2 <= '0'; f3 <= '0'; l3 <= '0'; l4 <= '0';
        res <= (others => (others => '0'));
        vs <= "00";
        err <= '0';
      end if;
    end if;
  end process;

  -- the memories, read registered: the sample buffer (one write port for the high pass, one read port for the
  -- products) and the coefficient ROM
  process (clk) begin
    if rising_edge(clk) then
      if b_we = '1' then buf(to_integer(b_wa)) <= b_wd; end if;
      if e0 = '1' then
        buf_q <= buf(to_integer(ba_r));
        coef_q <= COEF_ROM(to_integer(ca_r));
      end if;
    end if;
  end process;
end architecture;
