-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- d550_ga: the gate array IC28's ports as the firmware sees them (docs/system.md 4.1, 7.7; the specification is the
-- emulator's board model, model/emu/d550.cpp). hdl/d550/README.md 4.1 lists where the model decides from something a
-- circuit does not have and the register that does it here.
--   F800-F804  the reverb word: F800 step (clears the status bits), F801-F804 the two words; the F804 write takes the
--              word (odd parity over the five bytes) or refuses it (even), and arms the answer
--   F840-F87E  the LCD buffer (the address is the send's end); F87F starts a send
--   F93F       the scan latch (S0-S4 = bits 0-4) / the return lines R0-R7 as the last read through the carrier's
--              74HC165 took them (d550_keys: one read per write of F93F, T_SETTLE behind it)
--   F9BF, F97F one pending report: the reverb's status first, else 04H (an LCD send ended), else 00H; the read clears
--              the report the CPU took: d550_bus holds the byte from the S that starts the read's last state and marks
--              that load (cpu_smp); the reports pending then are noted (seen_r, seen_l), and the read strobe (behind
--              the core's take) clears the one of them the byte showed. A report set after the load is not cleared:
--              it stays pending, INT2 makes a new edge for it (hdl/d550/README.md 1.2, "the read-to-clear race");
--              every read strobe holds INT2 high for T_REL crystal cycles, also when a report is set in or right behind
--              it, so that the CPU's noise remover sees the release (hdl/d550/README.md 1.2, "INT2's release")
-- FAULT 1 (the race's planted fault): the read strobe clears the first pending report whatever the CPU took (the old
--   rule)
-- Every time is a count of xtal_ce (12 MHz, 375 per frame) behind a CPU strobe or behind the frame start (the reverb
-- core's frame_sync with step_ce: the edge into step 00).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.d550_pkg.all;

entity d550_ga is
  generic (
    T_ANS      : natural := 306;    -- the answer: crystal cycles behind the frame start (d550.cpp FX_ANS_C, 7.7)
    T_LCD_FIX  : natural := 276;    -- an LCD send: the first byte this long behind the F87F write (LCD_FIXED)
    T_LCD_BYTE : natural := 750;    -- then one byte per this many crystal cycles (lcd_byte, 62.5 us)
    T_E_ON     : natural := 1;      -- E rises this long behind a byte's RS / D (tAS >= 40 ns), [O]
    T_E_OFF    : natural := 7;      -- and falls here: high for 0.5 us (PWEH >= 230 ns), [O]
    T_REL      : natural := 32;     -- INT2 high behind every read of F9BF / F97F (docs/system.md 7.7 and 9.5)
    T_SETTLE   : natural := 394;    -- the key read: clocks from the F93F write to the 74HC165's load (4.008 us)
    KEY_DIV    : natural := 12;     -- and clocks per shift clock (8.192 MHz)
    KEY_SMP    : natural := 1;      -- the slot of its first sample (0: the planted fault of gate 3)
    FAULT      : natural := 0
  );
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    xtal_ce    : in  std_logic;
    step_ce    : in  std_logic;
    frame_sync : in  std_logic;                        -- the reverb core's: high during step 7F
    -- CPU side (d550_bus): one-clock strobes with the latched offset in F800-F9FF and data
    cpu_wr     : in  std_logic;
    cpu_rd     : in  std_logic;
    cpu_smp    : in  std_logic;                        -- d550_bus's hold register takes this block's byte (an S)
    cpu_a      : in  unsigned(8 downto 0);
    cpu_din    : in  std_logic_vector(7 downto 0);
    cpu_dout   : out std_logic_vector(7 downto 0);    -- a function of cpu_a and the reports
    int2_n     : out std_logic;                        -- INTE1 / P2.2
    -- the reverb core's word port (mb87126: wr / wr_step / word1 / word2)
    rv_wr      : out std_logic;
    rv_step    : out unsigned(6 downto 0);
    rv_word1   : out std_logic_vector(13 downto 0);
    rv_word2   : out std_logic_vector(13 downto 0);
    -- LCD (HD44780, 8 bits, R/W at ground) and the key matrix (7.4.3)
    lcd_d      : out std_logic_vector(7 downto 0);
    lcd_rs     : out std_logic;
    lcd_e      : out std_logic;
    key_scan   : out std_logic_vector(4 downto 0);
    key_ld_n   : out std_logic;                        -- the carrier's 74HC165: SH/LD
    key_clk    : out std_logic;                        -- CLK
    key_q      : in  std_logic;                        -- QH
    dbg        : out d550_ga_dbg_t
  );
end entity;

architecture rtl of d550_ga is
  -- the reverb word: F800-F803 as written, the word taken at F804, held until the next step 7F
  type bytes_t is array (0 to 3) of std_logic_vector(7 downto 0);
  signal rb       : bytes_t := (others => (others => '0'));
  signal hold_v   : std_logic := '0';
  signal hold_s   : unsigned(6 downto 0) := (others => '0');
  signal hold_w1  : std_logic_vector(13 downto 0) := (others => '0');
  signal hold_w2  : std_logic_vector(13 downto 0) := (others => '0');
  signal present  : std_logic;
  -- the answer
  signal ans_arm, ans_run : std_logic := '0';
  signal ans_cnt  : unsigned(8 downto 0) := (others => '0');
  signal ans_bits : std_logic_vector(1 downto 0) := "00";
  -- the reports
  signal ip_r, ip_l : std_logic := '0';
  signal seen_r, seen_l : std_logic := '0';          -- pending at the hold register's last load of a read
  signal st       : std_logic_vector(1 downto 0) := "00";
  signal rel_cnt  : unsigned(5 downto 0) := (others => '0');
  signal int2_q   : std_logic := '1';
  -- the LCD: the buffer as written, the snapshot of a send, the sender
  type ram_t is array (0 to 63) of std_logic_vector(7 downto 0);
  signal buf      : ram_t := (others => (others => '0'));
  signal snap     : ram_t := (others => (others => '0'));
  signal cp_run   : std_logic := '0';
  signal cp       : unsigned(5 downto 0) := (others => '0');
  signal lcd_end  : unsigned(5 downto 0) := (others => '0');
  signal lcd_endv : std_logic := '0';
  signal lcd_busy : std_logic := '0';
  signal lcd_fix  : std_logic := '0';
  signal lcd_cnt  : unsigned(9 downto 0) := (others => '0');
  signal lcd_k    : unsigned(5 downto 0) := (others => '0');   -- the byte in progress (0 also in the fixed part)
  signal rd_ix    : unsigned(5 downto 0) := (others => '0');   -- the next byte to put out
  signal send_end : unsigned(5 downto 0) := (others => '0');
  signal snap_a   : unsigned(5 downto 0);
  signal snap_q   : std_logic_vector(7 downto 0);
  signal buf_q    : std_logic_vector(7 downto 0);
  signal ld, lr, le : std_logic := '0';
  signal ldat     : std_logic_vector(7 downto 0) := (others => '0');
  -- the scan latch
  signal scan     : std_logic_vector(7 downto 0) := (others => '1');

  signal w_800, w_80x, w_804, w_buf, w_87f, w_93f, r_rep : std_logic;
  signal odd      : std_logic;
  signal key_ret  : std_logic_vector(7 downto 0);
  signal key_busy : std_logic;
begin
  -- the key returns: one read through the 74HC165 per write of F93F
  keys0 : entity work.d550_keys
    generic map (T_SETTLE => T_SETTLE, DIV => KEY_DIV, SMP_SLOT => KEY_SMP)
    port map (clk => clk, rst => rst, wr => w_93f, key_ld_n => key_ld_n, key_clk => key_clk, key_q => key_q,
              ret => key_ret, busy => key_busy);

  -- the strobes' targets (the offset in F800-F9FF)
  w_800 <= cpu_wr when cpu_a = 16#000# else '0';
  w_80x <= cpu_wr when cpu_a >= 16#000# and cpu_a <= 16#003# else '0';
  w_804 <= cpu_wr when cpu_a = 16#004# else '0';
  w_buf <= cpu_wr when cpu_a >= 16#040# and cpu_a <= 16#07E# else '0';
  w_87f <= cpu_wr when cpu_a = 16#07F# else '0';
  w_93f <= cpu_wr when cpu_a = 16#13F# else '0';
  r_rep <= cpu_rd when cpu_a = 16#1BF# or cpu_a = 16#17F# else '0';

  odd <= xor (rb(0) & rb(1) & rb(2) & rb(3) & cpu_din);

  -- the word in the reverb core's step 7F, one clock with step_ce low (hdl/mb87126/README.md 1.4): it acts from step
  -- 00 of the next frame
  present  <= hold_v and frame_sync and not step_ce;
  rv_wr    <= present;
  rv_step  <= hold_s;
  rv_word1 <= hold_w1;
  rv_word2 <= hold_w2;

  -- LCD RAMs: the buffer (written by the CPU, read by the copy), the snapshot (written by the copy, read by the sender)
  buf_q  <= buf(to_integer(cp));
  snap_a <= cp when cp_run = '1' else rd_ix;
  snap_q <= snap(to_integer(snap_a));

  process (clk)
    variable v_ipr, v_ipl : std_logic;
    variable v_st   : std_logic_vector(1 downto 0);
    variable rel    : boolean;
    variable fire_a, fire_l : boolean;
    variable v_rel  : unsigned(5 downto 0);
    variable idx    : unsigned(5 downto 0);
  begin
    if rising_edge(clk) then
      fire_a := false; fire_l := false;

      -- F800-F804
      if w_80x = '1' then
        rb(to_integer(cpu_a(1 downto 0))) <= cpu_din;
      end if;
      if present = '1' then
        hold_v <= '0';
      end if;
      if w_804 = '1' then
        if odd = '1' then                                -- taken: held for the next step 7F
          hold_v  <= '1';
          hold_s  <= unsigned(rb(0)(6 downto 0));
          hold_w1 <= rb(2)(5 downto 0) & rb(1);
          hold_w2 <= cpu_din(5 downto 0) & rb(3);
        end if;
        ans_bits <= "10" when odd = '1' else "01";
        ans_arm  <= '1';                                 -- the answer waits for the next frame start
        ans_run  <= '0';
      elsif ans_arm = '1' and frame_sync = '1' and step_ce = '1' then
        ans_arm <= '0'; ans_run <= '1'; ans_cnt <= (others => '0');
      elsif ans_run = '1' and xtal_ce = '1' then
        if ans_cnt = T_ANS - 1 then
          ans_run <= '0'; fire_a := true;
        else
          ans_cnt <= ans_cnt + 1;
        end if;
      end if;

      -- the LCD buffer and the start of a send
      if w_buf = '1' then
        idx := cpu_a(5 downto 0);
        buf(to_integer(idx)) <= cpu_din;
        lcd_end <= idx; lcd_endv <= '1';
        if lcd_busy = '1' then                           -- the end moves, never before the byte in progress
          send_end <= idx when idx > lcd_k else lcd_k;
        end if;
      end if;
      if w_87f = '1' and lcd_busy = '0' and lcd_endv = '1' then
        lcd_busy <= '1'; lcd_fix <= '1'; lcd_cnt <= (others => '0');
        lcd_k <= (others => '0'); rd_ix <= (others => '0'); send_end <= lcd_end;
        cp_run <= '1'; cp <= (others => '0');
      end if;
      if cp_run = '1' then                               -- the snapshot: 63 bytes in 63 clocks
        snap(to_integer(cp)) <= buf_q;
        if cp = 62 then
          cp_run <= '0';
        end if;
        cp <= cp + 1;
      end if;
      -- the sender
      if lcd_busy = '1' and xtal_ce = '1' then
        if lcd_fix = '1' then
          if lcd_cnt = T_LCD_FIX - 1 then                -- byte 0: the instruction
            lcd_fix <= '0'; lcd_cnt <= (others => '0');
            ldat <= snap_q; lr <= '0'; le <= '0'; rd_ix <= to_unsigned(1, 6);
          else
            lcd_cnt <= lcd_cnt + 1;
          end if;
        else
          if lcd_cnt = T_E_ON - 1 then
            le <= '1';
          elsif lcd_cnt = T_E_OFF - 1 then
            le <= '0';
          end if;
          if lcd_cnt = T_LCD_BYTE - 1 then
            lcd_cnt <= (others => '0');
            if lcd_k = send_end then                     -- the send's end: the report
              lcd_busy <= '0'; fire_l := true;
            else                                         -- the next byte: data
              lcd_k <= lcd_k + 1; rd_ix <= rd_ix + 1;
              ldat <= snap_q; lr <= '1'; le <= '0';
            end if;
          else
            lcd_cnt <= lcd_cnt + 1;
          end if;
        end if;
      end if;

      -- the scan latch
      if w_93f = '1' then
        scan <= cpu_din;
      end if;

      -- the reports and INT2
      v_ipr := ip_r; v_ipl := ip_l; v_st := st; rel := false;
      if r_rep = '1' then                                -- the report the CPU took (the reverb's first)
        if (FAULT /= 1 and seen_r = '1') or (FAULT = 1 and v_ipr = '1') then
          v_ipr := '0'; v_st := "00";
        elsif (FAULT /= 1 and seen_l = '1') or (FAULT = 1 and v_ipl = '1') then
          v_ipl := '0';
        end if;
        rel := true;                                     -- every read: INT2 high for T_REL, whatever is pending or set
      end if;                                            -- meanwhile (a report left or new gets its edge behind it)
      if cpu_smp = '1' then                              -- what the byte the CPU takes shows
        seen_r <= ip_r; seen_l <= ip_l;
      end if;
      if w_800 = '1' then
        v_st := "00";                                    -- F800 clears the status bits, not INT2
      end if;
      if fire_a then                                     -- a new report: not seen by a read in progress
        v_st := ans_bits; v_ipr := '1'; seen_r <= '0';
      end if;
      if fire_l then
        v_ipl := '1'; seen_l <= '0';
      end if;
      v_rel := rel_cnt;
      if rel then
        v_rel := to_unsigned(T_REL, 6);
      elsif rel_cnt /= 0 and xtal_ce = '1' then
        v_rel := rel_cnt - 1;
      end if;
      ip_r <= v_ipr; ip_l <= v_ipl; st <= v_st; rel_cnt <= v_rel;
      int2_q <= '0' when (v_ipr = '1' or v_ipl = '1') and v_rel = 0 else '1';

      if rst = '1' then
        rb <= (others => (others => '0'));
        hold_v <= '0'; ans_arm <= '0'; ans_run <= '0'; ans_cnt <= (others => '0'); ans_bits <= "00";
        ip_r <= '0'; ip_l <= '0'; seen_r <= '0'; seen_l <= '0'; st <= "00"; rel_cnt <= (others => '0'); int2_q <= '1';
        cp_run <= '0'; cp <= (others => '0');
        lcd_end <= (others => '0'); lcd_endv <= '0'; lcd_busy <= '0'; lcd_fix <= '0'; lcd_cnt <= (others => '0');
        lcd_k <= (others => '0'); rd_ix <= (others => '0'); send_end <= (others => '0');
        ldat <= (others => '0'); lr <= '0'; le <= '0';
        scan <= (others => '1');
      end if;
    end if;
  end process;

  int2_n   <= int2_q;
  lcd_d    <= ldat;
  lcd_rs   <= lr;
  lcd_e    <= le;
  key_scan <= scan(4 downto 0);

  cpu_dout <= "000000" & st when (cpu_a = 16#1BF# or cpu_a = 16#17F#) and ip_r = '1' else
              x"04"         when (cpu_a = 16#1BF# or cpu_a = 16#17F#) and ip_l = '1' else
              x"00"         when (cpu_a = 16#1BF# or cpu_a = 16#17F#) else
              key_ret       when cpu_a = 16#13F# else
              x"FF";

  dbg.idle     <= not (ans_arm or ans_run or hold_v or lcd_busy or cp_run or key_busy) when rel_cnt = 0 else '0';
  dbg.ans_arm  <= ans_arm;
  dbg.ans_run  <= ans_run;
  dbg.hold_v   <= hold_v;
  dbg.ip_r     <= ip_r;
  dbg.ip_l     <= ip_l;
  dbg.lcd_busy <= lcd_busy;
  dbg.lcd_k    <= lcd_k;
  dbg.send_end <= send_end;
  dbg.scan     <= scan;
  dbg.cp_run   <= cp_run;
end architecture;
