-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- MB87137 (the D-550's chorus chip) as the machine of its program ROM: one 40-bit word per step, 128 steps per frame,
-- one multiplier, one adder, the registers the words name, a coefficient memory (80-DF), 32 working cells, and a
-- synchronous port to the delay memory (4 lines x 1024 x 16, outside the core). hdl/mb87137/README.md has the word's
-- fields, the datapath and the schedule of one step; the reference is model/emu/mb87137_rom.h.
--
-- One clock (98.304 MHz), clock enables, synchronous reset, no vendor primitives. step_ce: one pulse per step (every 24
-- clocks, 128 per frame, at least 7), high in the last clock of a step. frame_sync (input, sampled with step_ce): the next step is
-- word 00 (the chip's frame follows SIN, the reverb chip's sync: the reverb core is the frame master).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.mb87137_rom_pkg.all;
use work.mb87137_pkg.all;

entity mb87137 is
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    step_ce    : in  std_logic;
    frame_sync : in  std_logic;
    -- CPU port (F000-F007): one-clock strobes; a write commits with cpu_wr (F001 = the register commit)
    cpu_cs     : in  std_logic;
    cpu_wr     : in  std_logic;
    cpu_rd     : in  std_logic;
    cpu_addr   : in  unsigned(2 downto 0);
    cpu_din    : in  std_logic_vector(7 downto 0);
    cpu_dout   : out std_logic_vector(7 downto 0);
    -- input words (two's complement) and their strobes: lower at step 52 (word 3C), upper at step 116 (word 7C)
    x_lo       : in  signed(15 downto 0);
    x_lo_stb   : in  std_logic;
    x_up       : in  signed(15 downto 0);
    x_up_stb   : in  std_logic;
    -- output words (two's complement), loaded at the end of word 7F; the reverb chip reads L at its step 21H, R at 61H
    out_l      : out signed(15 downto 0);
    out_r      : out signed(15 downto 0);
    -- delay memory: synchronous, one access per step (address and enable in clock 1 of the step, read data in clock 2)
    ram_en     : out std_logic;
    ram_we     : out std_logic;
    ram_addr   : out unsigned(11 downto 0);
    ram_wdata  : out std_logic_vector(15 downto 0);
    ram_rdata  : in  std_logic_vector(15 downto 0);
    dbg        : out mb87137_dbg_t
  );
end entity;

architecture rtl of mb87137 is
  constant PH_IDLE : unsigned(2 downto 0) := to_unsigned(6, 3);    -- the step's work is done: the memories are free

  -- memories
  type creg_t is array (0 to 127) of std_logic_vector(11 downto 0);    -- 80-FF; E0-FF are never written
  type cell_t is array (0 to 31) of std_logic_vector(15 downto 0);     -- row (3 bits) & column (2 bits)
  function cell_init return cell_t is
    variable c : cell_t := (others => (others => '0'));
  begin
    for row in 0 to 3 loop                -- LFO start phases of blocks 80-B0 (the interpreter's reset state)
      c(row * 4 + 0) := x"8000"; c(row * 4 + 1) := std_logic_vector(to_unsigned(6881, 16));
      c(row * 4 + 2) := x"4000"; c(row * 4 + 3) := x"8000";
    end loop;
    return c;
  end function;
  signal creg  : creg_t := (others => (others => '0'));
  signal cells : cell_t := cell_init;

  -- sequencing
  signal ph       : unsigned(2 downto 0) := PH_IDLE;
  signal a        : unsigned(6 downto 0) := (others => '1');
  signal n        : unsigned(9 downto 0) := (others => '1');
  signal W        : std_logic_vector(39 downto 0) := (others => '0');
  signal bc, lb   : unsigned(2 downto 0);

  -- datapath registers
  signal FV       : std_logic_vector(11 downto 0);
  signal CV       : signed(15 downto 0);
  signal acc      : signed(20 downto 0);                  -- A
  signal B        : signed(18 downto 0);
  signal D        : std_logic_vector(11 downto 0);
  signal L, R     : signed(20 downto 0);
  signal P        : signed(17 downto 0);
  signal MD       : signed(17 downto 0);
  signal Q, WD    : signed(15 downto 0);
  signal G        : std_logic_vector(10 downto 0);
  signal TI       : unsigned(9 downto 0);
  signal TF       : std_logic_vector(7 downto 0);
  signal IV       : std_logic;
  signal OL, OR_r : signed(15 downto 0);
  signal XL, XU   : signed(15 downto 0);
  signal dsp_a    : signed(17 downto 0);
  signal dsp_b    : signed(12 downto 0);
  signal dsp_m    : signed(30 downto 0);

  -- CPU port
  signal sel      : std_logic_vector(7 downto 0);
  signal hi       : std_logic_vector(3 downto 0);
  signal pw       : std_logic;                            -- write latch full
  signal pw_addr  : std_logic_vector(7 downto 0);
  signal pw_data  : std_logic_vector(11 downto 0);
  signal rq       : std_logic;                            -- read latch load requested
  signal rq_src   : unsigned(2 downto 0);
  signal rd2      : std_logic;                            -- second clock of a program-word read: the ROM output is the selected word
  signal latch    : std_logic_vector(7 downto 0);

  -- word fields (README 4.1; bit i of the control word is W(i + 8))
  signal n7, n5   : std_logic_vector(3 downto 0);
  signal f        : std_logic_vector(6 downto 0);
  signal fetch    : std_logic;
  -- decoded
  signal fa       : unsigned(6 downto 0);                 -- coefficient address of the fetch
  signal row      : unsigned(2 downto 0);
  signal col      : unsigned(1 downto 0);
  signal cell_rd, cell_wr, ram_rd, ram_wr : std_logic;
  signal pk       : unsigned(1 downto 0);
  signal q_next   : signed(15 downto 0);
  signal sum      : signed(20 downto 0);
  signal prod     : signed(17 downto 0);
  signal take, serve : std_logic;
  -- memory ports
  signal rom_a    : unsigned(7 downto 0);                 -- the one ROM's read address
  signal rom_q    : std_logic_vector(39 downto 0);        -- its output register
  signal creg_addr : unsigned(6 downto 0);
  signal creg_q   : std_logic_vector(11 downto 0);
  signal cell_addr : unsigned(4 downto 0);
  signal cell_q   : std_logic_vector(15 downto 0);
  signal ram_a    : unsigned(11 downto 0);
  signal ram_pos  : unsigned(9 downto 0);
  signal second   : unsigned(0 downto 0);
  -- debug only
  signal dbg_raddr : std_logic_vector(11 downto 0);
  signal dbg_rdata : std_logic_vector(15 downto 0);
begin
  ------------------------------------------------------------------------------------------------------------------
  -- word decode
  n7    <= W(39 downto 36);
  n5    <= W(31 downto 28);
  f     <= W(6 downto 0);
  fetch <= '1' when f /= "0000000" else '0';

  -- fetch address: f / 2 = 11xxxx Dx, 10xxxx register x of the block counter's block, 01..xx rate x of the LFO block
  fa <= "101" & unsigned(f(4 downto 1)) when f(6 downto 5) = "11" else
        bc & unsigned(f(4 downto 1))    when f(6) = '1' else
        lb & "00" & unsigned(f(2 downto 1));

  -- cell address: row code (bits 3-1) and the two column bits (bit 0, bit 7 of the last byte)
  with W(11 downto 9) select row <=
    "110" when "110",
    "111" when "111",
    bc    when "010",
    lb    when "001",
    "000" when others;
  col     <= W(8) & W(7);
  cell_rd <= '1' when n5 = "1001" or n5 = "1010" or n7 = "1010" or n7 = "1011" or n7 = "0100" else '0';
  cell_wr <= W(12);
  ram_rd  <= W(14) when n7 = "0010" else '0';
  ram_wr  <= W(14) and W(16);

  -- product of the word
  pk <= ('1' & f(0)) when n7 = "0100" else
        "01" when n7 = "1011" or n7 = "0111" else
        "0" & W(14) when n7 = "0010" else
        "0" & W(34) when n7 = "1110" or n7 = "1100" or n7 = "1010" or n7 = "1000" or n7 = "0110" or n7 = "0000" else
        "00";

  -- Q: A as the word finds it, limited to 16 bits (bit 13) or its low 16 bits
  q_next <= x"7FFF" when W(21) = '1' and acc(20) = '0' and acc(19 downto 15) /= "00000" else
            x"8000" when W(21) = '1' and acc(20) = '1' and acc(19 downto 15) /= "11111" else
            acc(15 downto 0);

  -- the adder: X + Y by the adder code, the product of the word before
  process (all)
    variable x, y : signed(20 downto 0);
  begin
    x := (others => '0');
    y := resize(P, 21);
    case n5 is
      when "0001" => x := acc;
      when "1100" => x := L;
      when "1011" => x := R;
      when "1001" | "1010" => x := resize(CV, 21);
      when "0110" => x := resize(B, 21);
      when "0101" => x := resize(signed(D) & x"00", 21);
      when others => null;
    end case;
    case n5 is
      when "0101" => if IV = '1' then y := resize(not B, 21); else y := resize(B, 21); end if;
      when "1010" => y := resize(signed(std_logic_vector'('0' & FV)), 21);
      when others => null;
    end case;
    sum <= x + y;
  end process;

  -- the product register's input: the multiplier's output in the word's form
  with pk select prod <=
    resize(dsp_m(26 downto 11), 18) when "01",      -- F(c, y) = (c * y) >> 11, wrapped to 16 bits
    dsp_m(28 downto 11)             when "10",      -- (d * T) >> 9, as (d * 4T) >> 11
    resize(dsp_m(26 downto 15), 18) when others;    -- (d * V) >> 15

  ------------------------------------------------------------------------------------------------------------------
  -- memories: ROM, coefficients, cells; one port each, the CPU read port uses them in the idle clocks
  take  <= '1' when pw = '1' and ph = PH_IDLE and fetch = '0' else '0';
  serve <= '1' when rq = '1' and rd2 = '0' and ph = PH_IDLE and take = '0' and step_ce = '0' else '0';

  -- one program ROM, read synchronously into one output register: at the step boundary the word of the next step
  -- (W takes it in clock 0), in an idle clock the read port's selected word (the latch takes a byte of it in the next
  -- clock)
  rom_a     <= (others => '0') when step_ce = '1' and frame_sync = '1' else
               '0' & (a + 1)   when step_ce = '1' else unsigned(sel);
  creg_addr <= unsigned(pw_addr(6 downto 0)) when take = '1' else
               unsigned(sel(6 downto 0))     when serve = '1' else fa;
  creg_q    <= creg(to_integer(creg_addr));
  cell_addr <= unsigned(sel(6 downto 4)) & unsigned(sel(1 downto 0)) when serve = '1' else row & col;
  cell_q    <= cells(to_integer(cell_addr));

  -- delay memory: the read address = frame position + tap (+ 1 for the tap's second word), the write address = frame position
  second(0) <= not W(19);
  ram_pos   <= n when ram_wr = '1' else n + TI + second;
  ram_a     <= W(13) & W(17) & ram_pos;
  ram_addr  <= ram_a;
  ram_en    <= (ram_rd or ram_wr) when ph = 1 else '0';
  ram_we    <= ram_wr when ph = 1 else '0';
  ram_wdata <= std_logic_vector(WD);

  ------------------------------------------------------------------------------------------------------------------
  process (clk)
    variable mc   : signed(17 downto 0);
    variable coef : signed(12 downto 0);
    variable t    : signed(15 downto 0);
  begin
    if rising_edge(clk) then
      -- sequencing
      if step_ce = '1' then
        ph <= (others => '0');
        if frame_sync = '1' then a <= (others => '0'); else a <= a + 1; end if;
        if frame_sync = '1' or a = 127 then n <= n + 1; end if;
      elsif ph /= PH_IDLE then
        ph <= ph + 1;
      end if;

      if step_ce = '1' or (serve = '1' and rq_src >= 2) then
        rom_q <= PROG_ROM(to_integer(rom_a));
      end if;
      if ph = 0 then W <= rom_q; end if;

      if ph = 1 then
        FV <= creg_q;
        CV <= signed(cell_q);
        dbg_raddr <= std_logic_vector(ram_a);
        dbg_rdata <= std_logic_vector(WD);
      end if;

      -- operands (clock 2): the multiplier's A / B registers
      if ph = 2 then
        if ram_rd = '1' then dbg_rdata <= ram_rdata; end if;
        case n7 is
          when "1110" => mc := resize(XL, 18);
          when "1100" => mc := resize(XU, 18);
          when "1010" | "1011" => mc := resize(CV, 18);
          when "0010" => mc := resize(signed(ram_rdata), 18);
          when "0111" | "0110" => mc := resize(q_next, 18);
          when "1000" => mc := P;
          when "0100" =>
            if f(0) = '1' then                                   -- unipolar triangle V = P xor (P >> 15)
              t := CV xor (15 downto 0 => CV(15));
              mc := resize(t, 18);
            else                                                 -- triangle T = P xor 7FFF where bits 15, 14 differ; x 4
              t := CV;
              if CV(15) /= CV(14) then t := CV xor x"7FFF"; end if;
              mc := t & "00";
            end if;
          when others => mc := MD;
        end case;
        case n7 is
          when "0111" => coef := signed(std_logic_vector'("00" & G));
          when "1011" => coef := to_signed(2047, 13);
          when "0010" =>                                          -- interpolation weight: fraction (complemented in the first word) x 8
            if W(19) = '1' then coef := signed(std_logic_vector'("00" & (not TF) & W(34) & W(34) & W(34)));
            else coef := signed(std_logic_vector'("00" & TF & W(34) & W(34) & W(34))); end if;
          when others => coef := resize(signed(FV), 13);
        end case;
        dsp_a <= mc;
        dsp_b <= coef;
      end if;
      if ph = 3 then dsp_m <= dsp_a * dsp_b; end if;            -- clock 3

      -- commit (clock 4): every register from the values at the start of the step
      if ph = 4 then
        if pk /= "00" then P <= prod; end if;
        case n5 is
          when "1111" | "1000" | "0001" | "1100" | "1011" | "1001" | "0101" | "1010" => acc <= sum;
          when "1110" | "0110" => B <= sum(18 downto 0);
          when "0010" => D <= FV;
          when others => null;
        end case;
        if W(27 downto 24) = "0001" then L <= acc; end if;
        if W(23) = '1' then R <= acc; end if;
        if W(22) = '1' then G <= not std_logic_vector(P(10 downto 0)); end if;
        Q  <= q_next;
        WD <= Q;
        if n7 = "1000" then MD <= P; elsif n7 = "0110" then MD <= resize(q_next, 18); end if;
        if W(19 downto 18) = "01" then
          TI <= unsigned(acc(17 downto 8));
          TF <= std_logic_vector(acc(7 downto 0));
        end if;
        IV <= W(33);
        if cell_wr = '1' then cells(to_integer(cell_addr)) <= std_logic_vector(Q); end if;
        if W(19 downto 18) = "11" then bc <= "00" & W(20); elsif W(20) = '1' then bc <= bc + 1; end if;
        if n7 = "0001" then
          if lb = 4 then lb <= (others => '0'); else lb <= lb + 1; end if;
        end if;
        if a = 127 then OL <= L(15 downto 0); OR_r <= R(15 downto 0); end if;
      end if;

      -- input latches
      if x_lo_stb = '1' then XL <= x_lo; end if;
      if x_up_stb = '1' then XU <= x_up; end if;

      -- CPU port: F007 = address, F000 = data high, F001 = data low and commit; reads of F000-F006 return the latch
      -- and then load it from their own source (in an idle clock). One write latch and one read request; of two before
      -- their take / completion the later wins (hdl/mb87137/README.md 4.4). The take and the completion come first, so a
      -- commit in the take clock, or a read request in the completing clock, is a new pending one
      if take = '1' then
        pw <= '0';
        if pw_addr(7) = '1' and pw_addr(6 downto 5) /= "11" then creg(to_integer(creg_addr)) <= pw_data; end if;
      end if;
      if cpu_cs = '1' and cpu_wr = '1' then
        case to_integer(cpu_addr) is
          when 7 => sel <= cpu_din;
          when 0 => hi <= cpu_din(3 downto 0);
          when 1 => pw <= '1'; pw_addr <= sel; pw_data <= hi & cpu_din;
          when others => null;
        end case;
      end if;
      rd2 <= '0';
      if serve = '1' and rq_src >= 2 then
        rd2 <= '1';                                              -- the ROM reads the selected word in this clock
      elsif (rd2 = '1' and rq_src >= 2) or serve = '1' then     -- rd2 with rq_src < 2: an F000 / F001 request came
        -- in the serve clock and replaced the ROM one; it waits for its own serve (its cells / registers are not read now)
        rq <= '0';
        case to_integer(rq_src) is
          when 0 =>
            if sel(7) = '0' then latch <= cell_q(15 downto 8);
            elsif sel(6 downto 5) = "11" then latch <= x"0F";
            else latch <= "0000" & creg_q(11 downto 8); end if;
          when 1 =>
            if sel(7) = '0' then latch <= cell_q(7 downto 0);
            elsif sel(6 downto 5) = "11" then latch <= x"FF";
            else latch <= creg_q(7 downto 0); end if;
          when 2 => latch <= rom_q(39 downto 32);
          when 3 => latch <= rom_q(31 downto 24);
          when 4 => latch <= rom_q(23 downto 16);
          when 5 => latch <= rom_q(15 downto 8);
          when others => latch <= rom_q(7 downto 0);
        end case;
      end if;
      if cpu_cs = '1' and cpu_rd = '1' and cpu_addr /= 7 then rq <= '1'; rq_src <= cpu_addr; end if;

      if rst = '1' then
        ph <= PH_IDLE; a <= (others => '1'); n <= (others => '1'); W <= (others => '0');
        bc <= (others => '0'); lb <= to_unsigned(4, 3);
        acc <= (others => '0'); B <= (others => '0'); D <= (others => '0'); L <= (others => '0'); R <= (others => '0');
        P <= (others => '0'); MD <= (others => '0'); Q <= (others => '0'); WD <= (others => '0'); G <= (others => '0');
        TI <= (others => '0'); TF <= (others => '0'); IV <= '0'; OL <= (others => '0'); OR_r <= (others => '0');
        XL <= (others => '0'); XU <= (others => '0');
        sel <= (others => '0'); hi <= (others => '0'); pw <= '0'; rq <= '0'; rd2 <= '0'; latch <= x"FF";
      end if;
    end if;
  end process;

  cpu_dout <= ('0' & latch(6 downto 0)) when cpu_addr = 7 else latch;   -- F007: status (bit 7 = busy, never set) and the latch
  out_l <= OL;
  out_r <= OR_r;

  ------------------------------------------------------------------------------------------------------------------
  -- debug view (the state after the word, sampled by the testbench in clock 5)
  dbg.valid <= '1' when ph = 5 else '0';
  dbg.a     <= a;
  dbg.n     <= n;
  dbg.acc   <= acc;
  dbg.b     <= B;
  dbg.d     <= D;
  dbg.pk    <= pk;
  dbg.coef  <= std_logic_vector(dsp_b(11 downto 0));
  dbg.mc    <= std_logic_vector(CV) when pk(1) = '1' else std_logic_vector(dsp_a(15 downto 0));
  dbg.p     <= P;
  dbg.l     <= L;
  dbg.r     <= R;
  dbg.q     <= std_logic_vector(Q);
  dbg.wd    <= std_logic_vector(WD);
  dbg.g     <= G;
  dbg.cop   <= cell_wr & cell_rd;
  dbg.ca    <= std_logic_vector(row) & "00" & std_logic_vector(col);
  dbg.cd    <= cell_q;
  dbg.rop   <= ram_wr & ram_rd;
  dbg.raddr <= dbg_raddr;
  dbg.rdata <= dbg_rdata;
  dbg.ol    <= std_logic_vector(OL);
  dbg.orr   <= std_logic_vector(OR_r);
  dbg.fv    <= FV;
end architecture;
