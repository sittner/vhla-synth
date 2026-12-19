-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vhla_synth_dbg: the full design's debug port (hdl/vhla_synth/README.md 6; TEST ONLY: the instrument has none of it). It
-- watches signals the instrument's blocks already have and sends one record per event on a pin of its own (dbg_tx,
-- J9-5, ball A5) as a serial stream, 8N1 at clk / DIV (918.7 kbit/s with DIV = 107: a 921 600 baud USB-serial adapter, 0.3 %
-- off). It drives nothing inside the design: no block reads its outputs (the pin, and ovf for LED C14).
--
-- The time base: fclk = the clock in the frame (0 - 3071), fcnt = the frame (24 bits), both 0 in the first clock behind
-- rst (the first clock of the reverb's step 00 of frame 0: docs/system.md 7.1 step 4, hdl/vhla_synth/PARTS.md 3); a frame
-- end (frame_sync and step_ce) outside boot mode must fall on fclk = 3071, else the sticky flag perr (in every BLK).
--
-- The records (hdl/vhla_synth/tools/s5dbg.py decodes them; its selftest and the unit bench tb_s5dbg.vhd check both sides):
-- byte 0 = 1 T3 T2 T1 T0 p p p (the type and the first 3 payload bits), then bytes 0 p p p p p p p; the payload's fields
-- MSB first, zeros at the end. t = f8 & c: f8 = fcnt(7:0), c = fclk (12 bits) at the event; EPOCH carries fcnt(23:8) and
-- comes in front of every record whose fcnt(23:8) differs from the last EPOCH sent, also a record sent late behind a
-- younger one (the priority below): the frame is EPOCH * 256 + f8, exactly.
--   0 START  8 bytes  nrst 8 (rst ends since the configuration), boot 1, settings 8 (FC09), build id 32
--   1 EPOCH  3        fcnt(23:8) 16
--   2 LA32   6        t 20, offset 9 ((A & 3F) | ((A >> 8) & 7) << 6), data 8: a CPU write to E000-E7FF (the strobe)
--   3 RVW    9        t 20, step 7, word1 14, word2 14: a reverb word presented to the core (d550_ga, in step 7F)
--   4 CHO    5        t 20, A2-A0 3, data 8: a CPU write to F000-F007 (the strobe)
--   5 LCD    5        t 20, RS 1, D 8: a byte the gate array put on the LCD pins (taken at E's fall)
--   6 P0     6        t 20, P0 latch 8, P0 output enables 8: when bits 0-4 of either change
--   7 NV     7        t 20, card 1, P0.6 & A13-A0 15, data 8: a CPU write into the window with the tone RAM or a
--                     writable card selected (d550_bus's dirty strobes)
--   8 MRX    5        t 20, byte 8, stop bit low 1: a byte on RxD (MIDI IN behind the pad), t = its stop bit's middle
--   9 MTX    5        the same on TxD (MIDI OUT, the CPU's pin register)
--  10 BLK   30        k 14 (sent behind frame 1024 k - 1), perr 1, ovf 1, the running CRC32 (zlib, final value, from
--                     frame 0 of the run) of the LA32's words, the reverb's outputs, the chorus's outputs (the chain's
--                     record, hdl/vhla_synth/PARTS.md 4), of the I2S slots at the pad registers, and the slots' count 24;
--                     crc_s 32: the CRC32 (zlib) of the bytes put into the FIFO from the first byte of the START or BLK
--                     record before this one up to the byte before this one's first (the receiver's check that the link
--                     lost, added or changed no byte: s5dbg.py damage)
--  11 OVF    3        records lost 16 (saturating, since the configuration); sent when a record fits again
--  12 FILL   3        the FIFO's fill high-water mark 16: the most bytes ever waiting in it (wp - rp, taken every
--                     clock) since the configuration; sent behind every BLK (no BLK in boot mode: the boot's fill is
--                     in the first FILL behind done). A record of n bytes is dropped only at a fill above 2^LOG2N - n
-- A record that finds less room in the FIFO than its length is dropped and counted (ovf: sticky, also on LED C14); a
-- second event of one source before the first was sent likewise (at most one count a clock). Pipelined for timing: the
-- events of a clock are registered with their time first (stage A), the next record is chosen in one clock and built in
-- the next, then sent one byte a clock into the FIFO.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_pkg.all;

entity vhla_synth_dbg is
  generic (
    BUILD_ID : std_logic_vector(31 downto 0) := x"00000000";
    DIV      : positive := 107;                        -- clocks per bit of dbg_tx
    LOG2N    : positive := 12                          -- the FIFO: 2 ** LOG2N bytes (4 KiB, one RAMB36)
  );
  port (
    clk, rst, rst_cfg : in std_logic;                  -- rst: the system's (the time base); rst_cfg: the FIFO, counts
    xtal_ce, step_ce, frame_sync : in std_logic;
    boot       : in  std_logic;
    settings   : in  std_logic_vector(7 downto 0);
    la_we      : in  std_logic;                        -- d550_bus's one-clock strobes, its latched address and data
    addr       : in  unsigned(15 downto 0);
    la32_a     : in  unsigned(8 downto 0);             -- d550_bus's LA32 offset and chorus address (d550_wrap's ports)
    cho_a      : in  unsigned(2 downto 0);
    wdata      : in  std_logic_vector(7 downto 0);
    cho_wr     : in  std_logic;
    nv_tone, nv_card : in std_logic;
    p0, p0oe   : in  std_logic_vector(7 downto 0);
    rv_wr      : in  std_logic;
    rv_step    : in  unsigned(6 downto 0);
    rv_word1, rv_word2 : in std_logic_vector(13 downto 0);
    lcd_e, lcd_rs : in std_logic;
    lcd_d      : in  std_logic_vector(7 downto 0);
    rxd, txd   : in  std_logic;
    la_word    : in  la32_words_t;
    dcbus      : in  signed(15 downto 0);
    y3a_stb, y3b_stb : in std_logic;
    ch_out_l, ch_out_r : in signed(15 downto 0);
    dac_lower, dac_upper : in signed(19 downto 0);
    i2s_bck, i2s_lrck, i2s_dout : in std_logic;
    dbg_tx     : out std_logic;
    ovf        : out std_logic
  );
end entity;

architecture rtl of vhla_synth_dbg is
  function crc_bit(c : std_logic_vector(31 downto 0); b : std_logic) return std_logic_vector is
  begin
    if (c(0) xor b) = '1' then return ('0' & c(31 downto 1)) xor x"EDB88320"; else return '0' & c(31 downto 1); end if;
  end function;
  function w16(s : signed) return std_logic_vector is begin return std_logic_vector(resize(s, 16)); end function;
  function crc_byte(c : std_logic_vector(31 downto 0); d : std_logic_vector(7 downto 0)) return std_logic_vector is
    variable r : std_logic_vector(31 downto 0) := c;
  begin
    for i in 0 to 7 loop r := crc_bit(r, d(i)); end loop;  -- LSB first (zlib)
    return r;
  end function;

  constant RW : natural := 210;                        -- 7 bits a byte of the longest record (BLK, 30 bytes)
  type nb_t is array (0 to 12) of natural;
  constant NB : nb_t := (8, 3, 6, 9, 5, 5, 6, 7, 5, 5, 30, 3, 3);
  function pack(t : natural; f : std_logic_vector) return std_logic_vector is
    variable r : std_logic_vector(RW - 1 downto 0) := (others => '0');
    variable g : std_logic_vector(f'length - 1 downto 0) := f;
  begin
    r(RW - 1 downto RW - 4) := std_logic_vector(to_unsigned(t, 4));
    r(RW - 5 downto RW - 4 - f'length) := g;
    return r;
  end function;

  -- time
  signal fclk  : unsigned(11 downto 0) := (others => '0');
  signal fcnt  : unsigned(23 downto 0) := (others => '0');
  signal perr, rst_d : std_logic := '0';
  signal nrst  : unsigned(7 downto 0) := (others => '0');
  signal tnow  : std_logic_vector(19 downto 0);

  -- the sources' pending records (fields only), the serializer, the FIFO's write side
  type src_t is record
    p : std_logic; t : std_logic_vector(19 downto 0); e : unsigned(15 downto 0); f : std_logic_vector(34 downto 0);
    k : natural range 0 to 15;
  end record;
  constant SRC0 : src_t := ('0', (others => '0'), (others => '0'), (others => '0'), 0);
  type srcs_t is array (0 to 5) of src_t;              -- 0 CPU write, 1 reverb word, 2 LCD, 3 P0, 4 MRX, 5 MTX
  signal s : srcs_t := (others => SRC0);
  signal p_start, p_blk, p_ovf, ovf_q, p_fill : std_logic := '0';
  signal fill, hwm : unsigned(LOG2N downto 0) := (others => '0');   -- the fill (registered) and its high-water mark
  signal lost  : unsigned(15 downto 0) := (others => '0');
  signal lcd_e_d : std_logic := '0';
  signal a_cw, a_rv, a_lcd, a_p0, a_mrx, a_mtx, a_blk, a_start : std_logic := '0';
  signal a_cwk : natural range 0 to 15 := 0;
  signal a_t   : std_logic_vector(19 downto 0) := (others => '0');
  signal a_e   : unsigned(15 downto 0) := (others => '0');
  signal a_cwf : std_logic_vector(23 downto 0) := (others => '0');
  signal a_rvf : std_logic_vector(34 downto 0) := (others => '0');
  signal a_lcdf, a_mrxf, a_mtxf : std_logic_vector(8 downto 0) := (others => '0');
  signal a_p0f : std_logic_vector(15 downto 0) := (others => '0');
  signal sel_v : std_logic := '0';
  signal sel_k : natural range 0 to 15 := 0;
  signal sel_i : natural range 0 to 5 := 0;
  signal p0_last : std_logic_vector(9 downto 0) := (others => '0');
  signal epoch : unsigned(15 downto 0) := (others => '0');
  signal ob    : std_logic_vector(RW - 1 downto 0) := (others => '0');
  signal onb   : natural range 0 to 30 := 0;
  signal crc_s : std_logic_vector(31 downto 0) := (others => '1');   -- the bytes since the last START or BLK record
  signal first : std_logic := '0';
  type mem_t is array (0 to 2 ** LOG2N - 1) of std_logic_vector(7 downto 0);
  signal mem   : mem_t;
  signal wp, rp : unsigned(LOG2N downto 0) := (others => '0');
  signal fwe   : std_logic := '0';
  signal fwa   : unsigned(LOG2N - 1 downto 0) := (others => '0');
  signal fwd, frd : std_logic_vector(7 downto 0) := (others => '0');

  -- the transmitter
  signal tx_sh : std_logic_vector(9 downto 0) := (others => '1');
  signal tx_n  : natural range 0 to 10 := 0;
  signal tx_c  : natural range 0 to DIV - 1 := 0;
  signal tx_rd : std_logic := '0';
  signal wp1, wp2 : unsigned(LOG2N downto 0) := (others => '0');   -- wp two clocks late: the byte is in mem then

  -- the serial sniffers (12 MHz / 31 250 = 384 crystal cycles a bit; samples in the bits' middles)
  type uart_t is record
    run : std_logic; c : natural range 0 to 383; n : natural range 0 to 9; sh : std_logic_vector(7 downto 0);
    prev : std_logic; stb : std_logic; ferr : std_logic;
  end record;
  constant UART0 : uart_t := ('0', 0, 0, x"00", '1', '0', '0');
  signal urx, utx : uart_t := UART0;
  function sniff(u : uart_t; line, ce : std_logic) return uart_t is
    variable v : uart_t := u;
  begin
    v.stb := '0';
    if v.run = '0' then
      if u.prev = '1' and line = '0' then v.run := '1'; v.c := 0; v.n := 0; end if;
    elsif ce = '1' then
      if u.c = 383 then v.c := 0; else v.c := u.c + 1; end if;
      if u.c = 191 then                                -- a bit's middle
        if u.n = 0 then
          if line = '1' then v.run := '0'; end if;     -- not a start bit: a glitch
          v.n := 1;
        elsif u.n <= 8 then
          v.sh := line & u.sh(7 downto 1); v.n := u.n + 1;
        else
          v.stb := '1'; v.ferr := not line; v.run := '0';
        end if;
      end if;
    end if;
    v.prev := line;
    return v;
  end function;

  -- the chain's CRC32 and the I2S decoder (hdl/vhla_synth/PARTS.md 4, 5)
  signal crc_l, crc_r, crc_c, crc_i, crc_id : std_logic_vector(31 downto 0) := (others => '1');
  signal sh_l  : std_logic_vector(63 downto 0) := (others => '0');
  signal sh_r  : std_logic_vector(95 downto 0) := (others => '0');
  signal sh_c  : std_logic_vector(31 downto 0) := (others => '0');
  signal nbits : unsigned(6 downto 0) := (others => '0');
  signal y3a_q, y3b_q : signed(15 downto 0) := (others => '0');
  signal cap, blk_due, blk_stb : std_logic := '0';
  signal blk_k : unsigned(13 downto 0) := (others => '0');
  signal blk_f : std_logic_vector(151 downto 0) := (others => '0');
  signal bck_d, started, lr_at : std_logic := '0';
  signal i_sr, i_sh : std_logic_vector(31 downto 0) := (others => '0');
  signal i_nb  : unsigned(5 downto 0) := (others => '0');
  signal i_cnt, i_done : unsigned(23 downto 0) := (others => '0');
begin
  tnow <= std_logic_vector(fcnt(7 downto 0)) & std_logic_vector(fclk);

  -- ---- time ----------------------------------------------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      rst_d <= rst;
      if fclk = 3071 then fclk <= (others => '0'); fcnt <= fcnt + 1; else fclk <= fclk + 1; end if;
      if frame_sync = '1' and step_ce = '1' and fclk /= 3071 and boot = '0' then perr <= '1'; end if;
      if rst = '1' then fclk <= (others => '0'); fcnt <= (others => '0'); perr <= '0'; end if;
      if rst_d = '1' and rst = '0' then nrst <= nrst + 1; end if;
      if rst_cfg = '1' then nrst <= (others => '0'); end if;
    end if;
  end process;

  -- ---- the serial sniffers -------------------------------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      urx <= sniff(urx, rxd, xtal_ce);
      utx <= sniff(utx, txd, xtal_ce);
      if rst_cfg = '1' then urx <= UART0; utx <= UART0; end if;
    end if;
  end process;

  -- ---- the chain's CRC32 per frame, the block records ----------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      cap <= '0'; blk_stb <= '0';
      if y3a_stb = '1' then y3a_q <= dcbus; end if;
      if y3b_stb = '1' then y3b_q <= dcbus; end if;
      if frame_sync = '1' and step_ce = '1' and boot = '0' then cap <= '1'; end if;
      if cap = '1' then                                -- the frame that ended in the clock before (fcnt is the next one)
        sh_l <= w16(la_word(3)) & w16(la_word(2)) & w16(la_word(1)) & w16(la_word(0));
        sh_r <= std_logic_vector(resize(dac_upper(19 downto 16), 16)) & std_logic_vector(dac_upper(15 downto 0)) &
                std_logic_vector(resize(dac_lower(19 downto 16), 16)) & std_logic_vector(dac_lower(15 downto 0)) &
                w16(y3b_q) & w16(y3a_q);
        sh_c <= w16(ch_out_r) & w16(ch_out_l);
        nbits <= to_unsigned(96, 7);
        if fcnt(9 downto 0) = 0 then blk_due <= '1'; blk_k <= fcnt(23 downto 10); end if;
      elsif nbits /= 0 then                            -- one bit a clock per CRC, LSB first (zlib)
        if nbits > 32 then crc_l <= crc_bit(crc_l, sh_l(0)); sh_l <= '0' & sh_l(63 downto 1); end if;
        if nbits > 64 then crc_c <= crc_bit(crc_c, sh_c(0)); sh_c <= '0' & sh_c(31 downto 1); end if;
        crc_r <= crc_bit(crc_r, sh_r(0)); sh_r <= '0' & sh_r(95 downto 1);
        nbits <= nbits - 1;
      elsif blk_due = '1' then
        blk_due <= '0'; blk_stb <= '1';
        blk_f <= not crc_l & not crc_r & not crc_c & not crc_id & std_logic_vector(i_done);
      end if;
      if rst = '1' or boot = '1' then
        crc_l <= (others => '1'); crc_r <= (others => '1'); crc_c <= (others => '1'); nbits <= (others => '0');
        blk_due <= '0'; cap <= '0';
      end if;
    end if;
  end process;

  -- the I2S decoder on the pad registers (hdl/vhla_synth/PARTS.md 5): a slot ends at the BCK rise whose LRCK differs from the last
  process (clk)
    variable w : std_logic_vector(31 downto 0);
  begin
    if rising_edge(clk) then
      bck_d <= i2s_bck;
      if i2s_bck = '1' and bck_d = '0' then
        w := i_sr(30 downto 0) & i2s_dout;
        i_sr <= w;
        if started = '1' and i2s_lrck /= lr_at then i_sh <= w; i_nb <= to_unsigned(32, 6); i_cnt <= i_cnt + 1; end if;
        started <= '1'; lr_at <= i2s_lrck;
      end if;
      if i_nb /= 0 then
        crc_i <= crc_bit(crc_i, i_sh(0)); i_sh <= '0' & i_sh(31 downto 1); i_nb <= i_nb - 1;
        if i_nb = 1 then crc_id <= crc_bit(crc_i, i_sh(0)); i_done <= i_cnt; end if;
      end if;
      if rst = '1' or boot = '1' then
        started <= '0'; lr_at <= '0'; crc_i <= (others => '1'); crc_id <= (others => '1'); i_nb <= (others => '0');
        i_cnt <= (others => '0'); i_done <= (others => '0');
      end if;
    end if;
  end process;

  -- ---- the sources: the events of a clock registered with its time (stage A), then put into their pending records -----
  process (clk)
    variable pv : std_logic_vector(9 downto 0);
  begin
    if rising_edge(clk) then
      a_cw <= '0'; a_rv <= '0'; a_lcd <= '0'; a_p0 <= '0'; a_mrx <= '0'; a_mtx <= '0'; a_blk <= '0'; a_start <= '0';
      a_t <= tnow; a_e <= fcnt(23 downto 8);
      if rst_d = '1' and rst = '0' then a_start <= '1'; end if;
      if la_we = '1' then
        a_cw <= '1'; a_cwk <= 2;
        a_cwf <= std_logic_vector(la32_a) & wdata & "0000000";
      elsif cho_wr = '1' then
        a_cw <= '1'; a_cwk <= 4; a_cwf <= std_logic_vector(cho_a) & wdata & "0000000000000";
      elsif nv_tone = '1' or nv_card = '1' then
        a_cw <= '1'; a_cwk <= 7; a_cwf <= nv_card & p0(6) & std_logic_vector(addr(13 downto 0)) & wdata;
      end if;
      if rv_wr = '1' then a_rv <= '1'; a_rvf <= std_logic_vector(rv_step) & rv_word1 & rv_word2; end if;
      lcd_e_d <= lcd_e;
      if lcd_e_d = '1' and lcd_e = '0' then a_lcd <= '1'; a_lcdf <= lcd_rs & lcd_d; end if;
      pv := p0(4 downto 0) & p0oe(4 downto 0);
      if pv /= p0_last then p0_last <= pv; a_p0 <= '1'; a_p0f <= p0 & p0oe; end if;
      if urx.stb = '1' then a_mrx <= '1'; a_mrxf <= urx.sh & urx.ferr; end if;
      if utx.stb = '1' then a_mtx <= '1'; a_mtxf <= utx.sh & utx.ferr; end if;
      if blk_stb = '1' then a_blk <= '1'; end if;
      if rst_cfg = '1' then p0_last <= (others => '0'); end if;
    end if;
  end process;

  -- ---- the pending records and the serializer: a choice by priority in one clock (sel), the record built from it in
  -- the next (ob), then one byte a clock into the FIFO ---------------------------------------------------------------
  process (clk)
    variable v : srcs_t;
    variable lose : boolean;
    variable room : unsigned(LOG2N downto 0);
    variable rec : std_logic_vector(RW - 1 downto 0);
    variable n : natural range 0 to 30;
    variable pick : integer range -1 to 5;
    procedure put(i : natural; k : natural; f : std_logic_vector) is
      variable g : std_logic_vector(f'length - 1 downto 0) := f;
    begin
      if v(i).p = '1' then
        lose := true;
      else
        v(i).p := '1'; v(i).t := a_t; v(i).e := a_e; v(i).k := k;
        v(i).f := (others => '0'); v(i).f(34 downto 35 - f'length) := g;
      end if;
    end procedure;
  begin
    if rising_edge(clk) then
      v := s; lose := false; fwe <= '0';
      if a_start = '1' then p_start <= '1'; end if;
      if a_cw = '1' then put(0, a_cwk, a_cwf); end if;
      if a_rv = '1' then put(1, 3, a_rvf); end if;
      if a_lcd = '1' then put(2, 5, a_lcdf); end if;
      if a_p0 = '1' then put(3, 6, a_p0f); end if;
      if a_mrx = '1' then put(4, 8, a_mrxf); end if;
      if a_mtx = '1' then put(5, 9, a_mtxf); end if;
      if a_blk = '1' then
        if p_blk = '1' then lose := true; else p_blk <= '1'; end if;
      end if;

      room := to_unsigned(2 ** LOG2N, LOG2N + 1) - (wp - rp);
      if onb /= 0 then
        fwe <= '1'; fwa <= wp(LOG2N - 1 downto 0); fwd <= first & ob(RW - 1 downto RW - 7); wp <= wp + 1;
        crc_s <= crc_byte(crc_s, first & ob(RW - 1 downto RW - 7));
        ob <= ob(RW - 8 downto 0) & "0000000"; onb <= onb - 1; first <= '0';
      elsif sel_v = '1' then                           -- build the chosen record
        sel_v <= '0';
        rec := (others => '0'); n := 0;
        case sel_k is
          when 0 => rec := pack(0, std_logic_vector(nrst) & boot & settings & BUILD_ID); n := NB(0);
          when 11 => rec := pack(11, std_logic_vector(lost)); n := NB(11);
          when 10 => rec := pack(10, std_logic_vector(blk_k) & perr & ovf_q & blk_f & not crc_s); n := NB(10);
          when 12 => rec := pack(12, std_logic_vector(resize(hwm, 16))); n := NB(12);
          when 1 => rec := pack(1, std_logic_vector(s(sel_i).e)); n := NB(1);
          when others => rec := pack(s(sel_i).k, s(sel_i).t & s(sel_i).f); n := NB(s(sel_i).k);
        end case;
        if room < n then
          if sel_k /= 1 then lose := true; end if;    -- an epoch without room waits (its record's source with it)
          n := 0;
        end if;
        case sel_k is
          when 0 => p_start <= '0';
          when 11 => if n /= 0 then p_ovf <= '0'; end if;
          when 10 => p_blk <= '0'; if n /= 0 then p_fill <= '1'; end if;   -- the mark behind the block
          when 12 => p_fill <= '0';                     -- (no room: dropped and counted, as a BLK)
          when 1 => if n /= 0 then epoch <= s(sel_i).e; end if;
          when others => v(sel_i).p := '0';
        end case;
        if n /= 0 then ob <= rec; onb <= n; first <= '1'; end if;
        if n /= 0 and (sel_k = 0 or sel_k = 10) then crc_s <= (others => '1'); end if;   -- this record begins the next span
      else                                             -- choose: START, OVF, the sources in order, BLK
        pick := -1;
        for i in 5 downto 0 loop
          if s(i).p = '1' then pick := i; end if;
        end loop;
        if p_start = '1' then sel_v <= '1'; sel_k <= 0;
        elsif p_ovf = '1' then sel_v <= '1'; sel_k <= 11;
        elsif pick >= 0 then
          sel_v <= '1'; sel_i <= pick;
          if s(pick).e /= epoch then sel_k <= 1; else sel_k <= 2; end if;   -- 2: the source's own record
        elsif p_blk = '1' then sel_v <= '1'; sel_k <= 10;
        elsif p_fill = '1' then sel_v <= '1'; sel_k <= 12;
        end if;
      end if;
      if lose then
        ovf_q <= '1'; p_ovf <= '1';
        if lost /= x"FFFF" then lost <= lost + 1; end if;
      end if;
      s <= v;
      fill <= wp - rp;                                 -- the high-water mark (one clock behind: the same maximum)
      if fill > hwm then hwm <= fill; end if;
      if rst_cfg = '1' then
        s <= (others => SRC0); p_start <= '0'; p_blk <= '0'; p_ovf <= '0'; ovf_q <= '0'; lost <= (others => '0');
        p_fill <= '0'; fill <= (others => '0'); hwm <= (others => '0');
        onb <= 0; wp <= (others => '0'); epoch <= (others => '0'); sel_v <= '0'; crc_s <= (others => '1');
      end if;
    end if;
  end process;

  -- ---- the FIFO's memory and the transmitter -------------------------------------------------------------------------
  process (clk)
  begin
    if rising_edge(clk) then
      if fwe = '1' then mem(to_integer(fwa)) <= fwd; end if;
      frd <= mem(to_integer(rp(LOG2N - 1 downto 0)));
    end if;
  end process;

  process (clk)
  begin
    if rising_edge(clk) then
      wp1 <= wp; wp2 <= wp1;
      if tx_n = 0 then
        if tx_rd = '1' then                            -- frd holds the byte at rp (read in the clock before)
          tx_rd <= '0'; tx_sh <= '1' & frd & '0'; tx_n <= 10; tx_c <= 0; rp <= rp + 1;
        elsif rp /= wp2 then
          tx_rd <= '1';
        end if;
      elsif tx_c = DIV - 1 then
        tx_c <= 0; tx_sh <= '1' & tx_sh(9 downto 1); tx_n <= tx_n - 1;
      else
        tx_c <= tx_c + 1;
      end if;
      if rst_cfg = '1' then
        tx_n <= 0; tx_rd <= '0'; tx_sh <= (others => '1'); rp <= (others => '0'); wp1 <= (others => '0');
        wp2 <= (others => '0');
      end if;
    end if;
  end process;
  dbg_tx <= tx_sh(0) when tx_n /= 0 else '1';
  ovf    <= ovf_q;
end architecture;
