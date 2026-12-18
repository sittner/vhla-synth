-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- stage2_test: the second-stage top level's test block (hdl/stage2/README.md 6). Stage 2 only, outside d550_bus: it is
-- not a part of the D-550 and the full top level does not have it.
--
-- 1. The boot's outcome (as stage1_test: FD20-FD27).
-- 2. The PCM watch: the LA32's own requests on the HyperRAM unit's PCM port and the unit's answers, in request order:
--    the deadlines (word 1 within 74 clocks of its request, word 2 within 73: hdl/la32/README.md 1.2,
--    docs/system.md 7.8), the order (an answer nobody asked for, none within 200 clocks, a third open request), the
--    largest latencies, the pairs answered. The data are the PCM ROMs: judged by the sound words (3).
-- 3. The LA32's clock enable and the capture of its output words: in free run (the instrument's form, the reset
--    state) the LA32 runs every clock. In stepped mode it runs only the frames the host asks for: its ce changes only
--    in the clock behind a frame start (fs = the stand-in's frame_sync and step_ce, the LA32's frame_start), so it
--    always stands between slot 31 and slot 0 and the CPU's writes made while it stands act from the next frame's
--    clock 0, as the reference's writes between frames (hdl/la32/README.md 1.3). With capture on, the four words of
--    every frame the LA32 ran (la_word, latched at its slot 31 clock 95, taken in the clock behind fs) go into a
--    CRC32 (zlib, the words in order 0 - 3, each low byte first) and the first 256 frames into a buffer (1 024 words).
--    The LA32's rst can be held from here (FD02 bit 2): its registers then start from the reset values, as a fresh
--    reference does (the memories are written by the host's preamble: hdl/stage2/README.md 6.2).
-- 4. The build identity (BUILD_ID, generated at build time: FD35-FD38) and the LA32's /INT falls.
-- 5. The registers FD00-FD3F (an address range d550_bus leaves undecoded; claimed through xt_sel). A read of FD00 takes
--    the snapshot FD02-FD1F show, a read of FD28 the snapshot FD28-FD30 show (a multi-byte value read whole):
--      FD00 53H ('S')   FD01 32H ('2')
--      FD02 control (R / W): bit 0 stepped mode (0 free run, the reset state), bit 1 capture on, bit 2 the LA32 held
--           in reset (registers only)
--      FD03 write: bit 0 clear the PCM counters and flags and the CPU's HyperRAM counters; bit 1 clear the capture
--           (CRC32 := FFFFFFFFH, frames := 0, the buffer's write pointer := 0)
--      FD04 status: bit 0 HyperRAM ready, 1 boot done, 2 the controller's err (sticky), 3 a run pending or under way
--           (stepped mode), 4 PCM deadline miss,
--           5 PCM order error (sticky flags 4-5 until FD03 bit 0), 6 the LA32 runs (its ce now), 7 /INT low
--      FD05 the test's card register (R / W: bit 0 mounted, bit 1 writable; a write loads d550_card)
--      FD06 / FD07 the largest PCM latency of word 1 / word 2 (clocks from the request to the answer, saturating)
--      FD08-FD0A pairs answered (24 bits)   FD0B 00H   FD0C deadline misses   FD0D order errors (saturating)
--      FD0E / FD0F CR0 as the controller read it back (high, low)
--      FD10-FD19 the CPU's HyperRAM reads by their wait states 0 .. 4+ (16 bits each)   FD1A / FD1B its writes
--      FD1C the CPU's largest answer time (clocks)   FD1D 00H   FD1E / FD1F ID0 (high, low)   (as stage1_test)
--      FD20-FD27 the boot (as stage1_test: frames to done, FC0A, FC09, FC06 bits 7-4, 42H, 01H)
--      FD28-FD2B the CRC32 (low byte first; the final value: the register xor FFFFFFFFH)
--      FD2C-FD2E frames captured (24 bits)   FD2F / FD30 frames left to run (R)
--      FD2F / FD30 write: the frames to run in stepped mode (FD2F low first, the write of FD30 loads them; taken at
--           the next frame start)
--      FD31 / FD32 the buffer's read index (W; 10 bits: frame * 4 + word)   FD33 / FD34 the word at the index (R, low
--           / high; a read of FD34 moves the index on)
--      FD35-FD38 the build identity (BUILD_ID, low byte first)   FD39 the LA32's /INT falls (saturating)
--      FD3A-FD3F FFH
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_pkg.all;

entity stage2_test is
  generic (
    BUILD_ID : std_logic_vector(31 downto 0) := x"00000000";
    STALE    : boolean := false                        -- the board plant 2: the words taken one clock early
  );
  port (
    clk, rst   : in  std_logic;
    fs         : in  std_logic;                        -- the LA32's frame_start (frame_sync and step_ce)
    -- the CPU's bus (the core's)
    bus_a      : in  unsigned(15 downto 0);
    bus_as, bus_we, bus_rd, bus_wr, bus_wait, state_ce : in std_logic;
    bus_dout   : in  std_logic_vector(7 downto 0);
    sel        : out std_logic;                        -- the address is FD00-FD3F (live: d550_bus's xt_sel)
    dout       : out std_logic_vector(7 downto 0);
    c_req, c_we: in  std_logic;                        -- the CPU's HyperRAM client port as d550_bus drives it
    hy_valid   : in  std_logic;
    -- the PCM port as the LA32 drives it and the unit answers (watched)
    pcm_req    : in  std_logic;
    pcm_valid  : in  std_logic;
    -- the LA32
    la_ce      : out std_logic;
    la_rst     : out std_logic;
    la_word    : in  la32_words_t;
    la_int_n   : in  std_logic;
    -- status
    hy_ready, hy_err : in std_logic;
    id0, cr0rb : in  std_logic_vector(15 downto 0);
    boot       : in  std_logic;
    b_status   : in  std_logic_vector(3 downto 0);
    b_settings : in  std_logic_vector(7 downto 0);
    b_card     : in  std_logic_vector(1 downto 0);
    card_stb, card_mnt, card_wrt : out std_logic;
    ok         : out std_logic
  );
end entity;

architecture rtl of stage2_test is
  -- the boot
  signal bt_done : std_logic := '0';
  signal bt_fr   : unsigned(23 downto 0) := (others => '0');
  signal bt_cnt  : unsigned(11 downto 0) := (others => '0');
  -- the PCM watch
  type ent_t is record v : std_logic; age : unsigned(7 downto 0); n2 : std_logic; end record;
  constant ENT0 : ent_t := ('0', (others => '0'), '0');
  signal q0, q1  : ent_t := ENT0;
  signal second  : std_logic := '0';                   -- the next request is a pair's second word
  signal npair   : unsigned(23 downto 0) := (others => '0');
  signal max1, max2, miss, oerr : unsigned(7 downto 0) := (others => '0');
  signal f_m, f_o : std_logic := '0';
  -- the CPU's HyperRAM accesses
  signal hr_act, lat_act : std_logic := '0';
  signal hr_k    : unsigned(2 downto 0) := (others => '0');
  signal lat, cmax : unsigned(7 downto 0) := (others => '0');
  type h16_t is array (0 to 5) of unsigned(15 downto 0);
  signal hist    : h16_t := (others => (others => '0'));
  signal rd_d, wr_d, as_d : std_logic := '0';
  -- the LA32's clock enable, the capture
  signal ctl     : std_logic_vector(2 downto 0) := "000";
  signal ce_q    : std_logic := '0';
  signal left    : unsigned(15 downto 0) := (others => '0');
  signal nreq    : unsigned(15 downto 0) := (others => '0');
  signal nlo     : std_logic_vector(7 downto 0) := (others => '0');
  signal npend   : std_logic := '0';
  signal cap_go  : std_logic := '0';                   -- the clock behind an fs in which the LA32 ran
  signal crc     : std_logic_vector(31 downto 0) := (others => '1');
  signal sh      : std_logic_vector(63 downto 0) := (others => '0');
  signal nbits   : unsigned(6 downto 0) := (others => '0');
  signal frames  : unsigned(23 downto 0) := (others => '0');
  type buf_t is array (0 to 1023) of std_logic_vector(15 downto 0);
  signal buf     : buf_t;
  signal bwa     : unsigned(10 downto 0) := (others => '0');   -- the write pointer (bit 10: full)
  signal bwk     : unsigned(1 downto 0) := (others => '0');
  signal bwr     : std_logic := '0';
  signal bwd     : std_logic_vector(15 downto 0);
  signal bra     : unsigned(9 downto 0) := (others => '0');
  signal brq     : std_logic_vector(15 downto 0) := (others => '0');
  signal words_q, la_d, la_c : la32_words_t := (others => (others => '0'));
  signal ints    : unsigned(7 downto 0) := (others => '0');
  signal int_d   : std_logic := '1';
  -- the registers
  signal card    : std_logic_vector(1 downto 0) := "00";
  signal cstb    : std_logic := '0';
  signal wa      : unsigned(5 downto 0) := (others => '0');
  signal wsel    : std_logic := '0';
  signal wd      : std_logic_vector(7 downto 0) := (others => '0');
  signal ra_q    : unsigned(5 downto 0) := (others => '0');
  signal rsel    : std_logic := '0';
  type snap_t is array (0 to 31) of std_logic_vector(7 downto 0);
  signal snap    : snap_t := (others => (others => '0'));
  type snap2_t is array (0 to 8) of std_logic_vector(7 downto 0);
  signal snap2   : snap2_t := (others => (others => '0'));
  signal st      : std_logic_vector(7 downto 0);
  signal is_t    : std_logic;
  signal tdout   : std_logic_vector(7 downto 0);
  signal busy    : std_logic;
  signal wstb, clr_pcm, clr_cap : boolean;

  function b2s(b : boolean) return std_logic is begin if b then return '1'; else return '0'; end if; end function;
  -- one bit of the reflected CRC32 (EDB88320H)
  function crc_bit(c : std_logic_vector(31 downto 0); b : std_logic) return std_logic_vector is
  begin
    if (c(0) xor b) = '1' then
      return ('0' & c(31 downto 1)) xor x"EDB88320";
    else
      return '0' & c(31 downto 1);
    end if;
  end function;
begin
  is_t <= '1' when bus_a(15 downto 6) = "1111110100" else '0';   -- FD00-FD3F
  sel  <= is_t;
  wstb <= wsel = '1' and wr_d = '1' and bus_wr = '0';
  clr_pcm <= wstb and wa = 3 and wd(0) = '1';
  clr_cap <= wstb and wa = 3 and wd(1) = '1';

  -- ---- the boot: done, its time in frames ---------------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      if boot = '1' then
        if bt_cnt = 3071 then bt_cnt <= (others => '0'); bt_fr <= bt_fr + 1; else bt_cnt <= bt_cnt + 1; end if;
      else
        bt_done <= '1';
      end if;
      if rst = '1' then
        bt_done <= '0'; bt_fr <= (others => '0'); bt_cnt <= (others => '0');
      end if;
    end if;
  end process;

  -- ---- the PCM watch: the LA32's requests, the unit's answers in request order --------------------------------------
  process (clk)
    variable a, b : ent_t;
    procedure sat(signal c : inout unsigned(7 downto 0)) is
    begin
      if c /= 255 then c <= c + 1; end if;
    end procedure;
  begin
    if rising_edge(clk) then
      a := q0; b := q1;
      if a.v = '1' and a.age /= 255 then a.age := a.age + 1; end if;
      if b.v = '1' and b.age /= 255 then b.age := b.age + 1; end if;
      if pcm_valid = '1' then
        if a.v = '0' then
          f_o <= '1'; sat(oerr);
        else
          if a.n2 = '0' then
            if q0.age > 74 then f_m <= '1'; sat(miss); end if;
            if q0.age > max1 then max1 <= q0.age; end if;
          else
            if q0.age > 73 then f_m <= '1'; sat(miss); end if;
            if q0.age > max2 then max2 <= q0.age; end if;
            npair <= npair + 1;
          end if;
          a := b; b := ENT0;
        end if;
      elsif a.v = '1' and a.age = 200 then
        f_o <= '1'; sat(oerr);
        a := ENT0; b := ENT0;
      end if;
      if pcm_req = '1' then                            -- requests come in pairs (slot clocks 6 and 8)
        if a.v = '0' then
          a := ('1', to_unsigned(1, 8), second);
        elsif b.v = '0' then
          b := ('1', to_unsigned(1, 8), second);
        else
          f_o <= '1'; sat(oerr);
        end if;
        second <= not second;
      end if;
      q0 <= a; q1 <= b;
      if ctl(2) = '1' then second <= '0'; end if;     -- the LA32 in reset: its next request is a pair's first
      if clr_pcm then
        f_m <= '0'; f_o <= '0'; max1 <= (others => '0'); max2 <= (others => '0');
        miss <= (others => '0'); oerr <= (others => '0'); npair <= (others => '0');
      end if;
      if rst = '1' then
        q0 <= ENT0; q1 <= ENT0; second <= '0'; f_m <= '0'; f_o <= '0'; max1 <= (others => '0');
        max2 <= (others => '0'); miss <= (others => '0'); oerr <= (others => '0'); npair <= (others => '0');
      end if;
    end if;
  end process;

  -- ---- the CPU's HyperRAM accesses (as stage1_test) ------------------------------------------------------------------
  process (clk)
    variable k : natural range 0 to 4;
  begin
    if rising_edge(clk) then
      rd_d <= bus_rd; wr_d <= bus_wr; as_d <= bus_as;
      if bt_done = '1' and c_req = '1' and c_we = '0' then
        hr_act <= '1'; hr_k <= (others => '0'); lat_act <= '1'; lat <= (others => '0');
      else
        if hr_act = '1' and state_ce = '1' and bus_rd = '1' and bus_wait = '1' and hr_k /= 7 then
          hr_k <= hr_k + 1;
        end if;
        if hr_act = '1' and rd_d = '1' and bus_rd = '0' then
          hr_act <= '0';
          k := 4 when hr_k >= 4 else to_integer(hr_k);
          hist(k) <= hist(k) + 1;
        end if;
        if lat_act = '1' then
          if hy_valid = '1' then
            lat_act <= '0';
            if lat + 1 > cmax then cmax <= lat + 1; end if;
          elsif lat /= 254 then
            lat <= lat + 1;
          end if;
        end if;
      end if;
      if bt_done = '1' and c_req = '1' and c_we = '1' then
        hist(5) <= hist(5) + 1;
      end if;
      if clr_pcm then
        hist <= (others => (others => '0')); cmax <= (others => '0');
      end if;
      if rst = '1' then
        hr_act <= '0'; lat_act <= '0'; hist <= (others => (others => '0')); cmax <= (others => '0');
      end if;
    end if;
  end process;

  -- ---- the LA32's clock enable and the capture -----------------------------------------------------------------------
  process (clk)
    variable n : unsigned(15 downto 0);
  begin
    if rising_edge(clk) then
      cap_go <= '0';
      -- the frames to run: loaded by the write of FD30, taken at the next fs; ce changes only behind an fs
      if fs = '1' then
        n := left;
        if npend = '1' then n := nreq; npend <= '0'; end if;
        if ctl(0) = '0' then
          ce_q <= '1'; left <= n;                      -- free run
        elsif n /= 0 then
          ce_q <= '1'; left <= n - 1;
        else
          ce_q <= '0'; left <= n;
        end if;
        cap_go <= ce_q and ctl(1);                     -- the LA32 ran this fs clock (its slot 31 clock 95)
      end if;
      -- the capture: the words latched at the end of the fs clock
      la_d <= la_word;
      if cap_go = '1' then
        words_q <= la_c;
        sh <= std_logic_vector(la_c(3)) & std_logic_vector(la_c(2)) & std_logic_vector(la_c(1)) &
              std_logic_vector(la_c(0));
        nbits <= to_unsigned(64, 7);
        frames <= frames + 1;
        if bwa(10) = '0' then bwr <= '1'; bwk <= "00"; end if;
      elsif nbits /= 0 then                            -- one bit a clock, LSB first: word 0's low byte first (zlib)
        crc <= crc_bit(crc, sh(0));
        sh <= '0' & sh(63 downto 1);
        nbits <= nbits - 1;
      end if;
      -- the buffer: the frame's four words, one a clock (bwr: a word to write in this clock)
      if bwr = '1' and cap_go = '0' then
        bwa <= bwa + 1;
        bwk <= bwk + 1;
        if bwk = 3 then bwr <= '0'; end if;
      end if;
      if wstb and wa = 47 then nlo <= wd; end if;
      if wstb and wa = 48 then nreq <= unsigned(wd) & unsigned(nlo); npend <= '1'; end if;
      if clr_cap then
        crc <= (others => '1'); frames <= (others => '0'); nbits <= (others => '0'); bwa <= (others => '0');
        bwr <= '0';
      end if;
      if rst = '1' then
        ce_q <= '0'; left <= (others => '0'); npend <= '0'; cap_go <= '0'; crc <= (others => '1');
        frames <= (others => '0'); nbits <= (others => '0'); bwa <= (others => '0'); bwr <= '0';
      end if;
    end if;
  end process;
  la_ce  <= ce_q;
  la_rst <= ctl(2);
  la_c   <= la_d when STALE else la_word;
  bwd    <= std_logic_vector(words_q(to_integer(bwk)));

  -- the buffer's memory (one RAMB18): written behind each captured frame, read at the index
  process (clk)
  begin
    if rising_edge(clk) then
      if bwr = '1' and cap_go = '0' then buf(to_integer(bwa(9 downto 0))) <= bwd; end if;
      brq <= buf(to_integer(bra));
    end if;
  end process;

  -- ---- the LA32's /INT falls ------------------------------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      int_d <= la_int_n;
      if int_d = '1' and la_int_n = '0' and ints /= 255 then ints <= ints + 1; end if;
      if clr_pcm then ints <= (others => '0'); end if;
      if rst = '1' then ints <= (others => '0'); int_d <= '1'; end if;
    end if;
  end process;

  -- ---- the registers ------------------------------------------------------------------------------------------------
  -- stepped: a run pending or under way, or the last frame's CRC32 not yet complete (64 clocks behind its end)
  busy <= ctl(0) and (npend or ce_q or cap_go or b2s(left /= 0) or b2s(nbits /= 0));
  st <= (not la_int_n) & ce_q & f_o & f_m & busy & hy_err & bt_done & hy_ready;
  process (clk)
  begin
    if rising_edge(clk) then
      cstb <= '0';
      if bus_wr = '1' then                             -- the write's address and data, taken in every bus_wr clock
        wa <= bus_a(5 downto 0); wsel <= is_t; wd <= bus_dout;
      end if;
      if bus_rd = '1' then                             -- likewise the read's (the strobe moves the buffer's index)
        ra_q <= bus_a(5 downto 0); rsel <= is_t;
      end if;
      if wstb then
        case to_integer(wa) is
          when 2 => ctl <= wd(2 downto 0);
          when 5 => card <= wd(1 downto 0); cstb <= '1';
          when 49 => bra(7 downto 0) <= unsigned(wd);
          when 50 => bra(9 downto 8) <= unsigned(wd(1 downto 0));
          when others => null;
        end case;
        wsel <= '0';
      end if;
      if rsel = '1' and rd_d = '1' and bus_rd = '0' then   -- the read strobe (bus_rd falls)
        if ra_q = 52 then bra <= bra + 1; end if;
        rsel <= '0';
      end if;
      -- a read of FD00 / FD28: the snapshots, taken at the address strobe
      if is_t = '1' and bus_as = '1' and as_d = '0' and bus_we = '0' and bus_a(5 downto 0) = 0 then
        snap(4) <= st; snap(5) <= "000000" & card;
        snap(6) <= std_logic_vector(max1); snap(7) <= std_logic_vector(max2);
        snap(8) <= std_logic_vector(npair(7 downto 0)); snap(9) <= std_logic_vector(npair(15 downto 8));
        snap(10) <= std_logic_vector(npair(23 downto 16));
        snap(11) <= x"00"; snap(12) <= std_logic_vector(miss); snap(13) <= std_logic_vector(oerr);
        snap(14) <= cr0rb(15 downto 8); snap(15) <= cr0rb(7 downto 0);
        for i in 0 to 5 loop
          snap(16 + 2 * i) <= std_logic_vector(hist(i)(7 downto 0));
          snap(17 + 2 * i) <= std_logic_vector(hist(i)(15 downto 8));
        end loop;
        snap(28) <= std_logic_vector(cmax); snap(29) <= x"00";
        snap(30) <= id0(15 downto 8); snap(31) <= id0(7 downto 0);
      end if;
      if is_t = '1' and bus_as = '1' and as_d = '0' and bus_we = '0' and bus_a(5 downto 0) = 40 then
        for i in 0 to 3 loop snap2(i) <= not crc(8 * i + 7 downto 8 * i); end loop;
        snap2(4) <= std_logic_vector(frames(7 downto 0)); snap2(5) <= std_logic_vector(frames(15 downto 8));
        snap2(6) <= std_logic_vector(frames(23 downto 16));
        snap2(7) <= std_logic_vector(left(7 downto 0)); snap2(8) <= std_logic_vector(left(15 downto 8));
      end if;
      if rst = '1' then
        ctl <= "000"; card <= "00"; wsel <= '0'; rsel <= '0'; bra <= (others => '0');
      end if;
    end if;
  end process;
  card_stb <= cstb;
  card_mnt <= card(0);
  card_wrt <= card(1);

  with to_integer(bus_a(4 downto 0)) select tdout <=
    x"53" when 0,
    x"32" when 1,
    "00000" & ctl when 2,
    x"00" when 3,
    st when 4,
    "000000" & card when 5,
    snap(to_integer(bus_a(4 downto 0))) when others;
  process (all)
    variable k : natural range 0 to 31;
  begin
    k := to_integer(bus_a(4 downto 0));
    if bus_a(5) = '0' then
      dout <= tdout;
    else
      case k is
        when 0 => dout <= std_logic_vector(bt_fr(7 downto 0));
        when 1 => dout <= std_logic_vector(bt_fr(15 downto 8));
        when 2 => dout <= std_logic_vector(bt_fr(23 downto 16));
        when 3 => dout <= "000000" & b_card;
        when 4 => dout <= b_settings;
        when 5 => dout <= "0000" & b_status;
        when 6 => dout <= x"42";
        when 7 => dout <= x"01";
        when 8 to 16 => dout <= snap2(k - 8);
        when 17 => dout <= std_logic_vector(bra(7 downto 0));
        when 18 => dout <= "000000" & std_logic_vector(bra(9 downto 8));
        when 19 => dout <= brq(7 downto 0);
        when 20 => dout <= brq(15 downto 8);
        when 21 => dout <= BUILD_ID(7 downto 0);
        when 22 => dout <= BUILD_ID(15 downto 8);
        when 23 => dout <= BUILD_ID(23 downto 16);
        when 24 => dout <= BUILD_ID(31 downto 24);
        when 25 => dout <= std_logic_vector(ints);
        when others => dout <= x"FF";
      end case;
    end if;
  end process;

  ok <= hy_ready and bt_done and not (hy_err or f_m or f_o);
end architecture;
