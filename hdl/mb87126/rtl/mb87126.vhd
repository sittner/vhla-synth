-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- MB87126 (the D-550's reverb chip) as the step machine of its control table: 128 steps per frame, one control row per
-- step (generated from model/tools/ramprog/rvprog.py's table), one multiplier, one adder, 5 accumulators, 6 operand
-- registers, a coefficient / address memory written by the CPU side, and a synchronous port to the working memory
-- (16 K x 24, outside the core). hdl/mb87126/README.md has the registers, the row, the multiplier and the schedule of one
-- step; the reference is model/emu/mb87126_step.h.
--
-- One clock (98.304 MHz), clock enables, synchronous reset, no vendor primitives. step_ce: one pulse per step (every 24
-- clocks, at least 7), high in the last clock of a step. This chip is the frame master: frame_sync is high during step 7F.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.mb87126_rom_pkg.all;
use work.mb87126_pkg.all;

entity mb87126 is
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    step_ce    : in  std_logic;
    frame_sync : out std_logic;
    -- CPU side (the gate array block): one strobe writes word 1 (address) and word 2 (coefficient) of a step
    wr         : in  std_logic;
    wr_step    : in  unsigned(6 downto 0);
    word1      : in  std_logic_vector(13 downto 0);
    word2      : in  std_logic_vector(13 downto 0);
    -- outside words (two's complement, held by their producers): the LA32's four words, read in the X slots of steps
    -- 0D / 2D / 4D / 6D; the chorus's output latches, read in the X slots of steps 1F / 5F
    la32_l2    : in  signed(15 downto 0);
    la32_l1    : in  signed(15 downto 0);
    la32_u2    : in  signed(15 downto 0);
    la32_u1    : in  signed(15 downto 0);
    chorus_l   : in  signed(15 downto 0);
    chorus_r   : in  signed(15 downto 0);
    -- the DAC bus word; y3a_stb / y3b_stb (one clock): it holds Y3a / Y3b, the chorus's lower / upper input
    dcbus      : out signed(15 downto 0);
    y3a_stb    : out std_logic;
    y3b_stb    : out std_logic;
    -- the two 20-bit DAC values (word << 4 | nibble), each with a one-clock strobe when its word store completes it
    dac_lower     : out signed(19 downto 0);
    dac_lower_stb : out std_logic;
    dac_upper     : out signed(19 downto 0);
    dac_upper_stb : out std_logic;
    -- working memory: synchronous, one access per step (address, enable and data in clock 5 of the step, read data
    -- registered in the memory and held while ram_en is low)
    ram_en     : out std_logic;
    ram_we     : out std_logic;
    ram_addr   : out unsigned(13 downto 0);
    ram_wdata  : out std_logic_vector(23 downto 0);
    ram_rdata  : in  std_logic_vector(23 downto 0);
    dbg        : out mb87126_dbg_t
  );
end entity;

architecture rtl of mb87126 is
  constant PH_IDLE : unsigned(2 downto 0) := to_unsigned(6, 3);

  -- coefficient / address memory: word 1 (bits 27-14) & word 2 (bits 13-0) per step; one RAMB18, simple dual port
  type cw_t is array (0 to 127) of std_logic_vector(27 downto 0);
  signal cwmem : cw_t := (others => (others => '0'));
  attribute ram_style : string;
  attribute ram_style of cwmem : signal is "block";

  -- sequencing
  signal ph    : unsigned(2 downto 0) := PH_IDLE;
  signal s     : unsigned(6 downto 0) := (others => '1');
  signal n     : unsigned(13 downto 0) := (others => '1');
  signal fs    : std_logic := '1';
  signal C     : std_logic_vector(ROW_W - 1 downto 0) := (others => '0');   -- control row of the step
  signal CW    : std_logic_vector(27 downto 0) := (others => '0');          -- its address and coefficient

  -- datapath
  signal acc   : acc_t := (others => (others => '0'));
  signal opr   : opr_t := (others => (others => '0'));
  signal stv   : signed(23 downto 0) := (others => '0');                     -- the stored value
  signal cell  : unsigned(13 downto 0) := (others => '0');
  signal xw    : signed(15 downto 0) := (others => '0');                     -- the outside word of the X step
  signal dc    : signed(15 downto 0) := (others => '0');
  signal nib_u, nib_l : std_logic_vector(3 downto 0) := (others => '0');
  signal dac_u, dac_l : signed(19 downto 0) := (others => '0');
  signal ya, yb, dls, dus : std_logic := '0';
  -- the multiplier (DSP48E1: A, B and P registers) and the e = 0 flag of the product in P
  signal dsp_a : signed(23 downto 0) := (others => '0');
  signal dsp_b : signed(17 downto 0) := (others => '0');
  signal dsp_p : signed(41 downto 0) := (others => '0');
  signal pe0   : std_logic := '0';
  -- the read registers of the accumulator bus and the operand bus
  signal ab_r  : signed(31 downto 0) := (others => '0');
  signal ob_r  : signed(23 downto 0) := (others => '0');

  -- row fields (README 4.3)
  alias f_mem  : std_logic_vector(1 downto 0) is C(F_MEM_H downto F_MEM_L);
  alias f_xsel : std_logic_vector(2 downto 0) is C(F_XSEL_H downto F_XSEL_L);
  alias f_ldr  : std_logic_vector(2 downto 0) is C(F_LDR_H downto F_LDR_L);
  alias f_lx   : std_logic is C(F_LX_L);
  alias f_ldw  : std_logic_vector(2 downto 0) is C(F_LDW_H downto F_LDW_L);
  alias f_srck : std_logic_vector(1 downto 0) is C(F_SRCK_H downto F_SRCK_L);
  alias f_src  : std_logic_vector(2 downto 0) is C(F_SRC_H downto F_SRC_L);
  alias f_aen  : std_logic is C(F_AEN_L);
  alias f_adst : std_logic_vector(2 downto 0) is C(F_ADST_H downto F_ADST_L);
  alias f_axk  : std_logic_vector(1 downto 0) is C(F_AXK_H downto F_AXK_L);
  alias f_axi  : std_logic_vector(2 downto 0) is C(F_AXI_H downto F_AXI_L);
  alias f_st   : std_logic_vector(2 downto 0) is C(F_ST_H downto F_ST_L);
  alias f_sat  : std_logic is C(F_SAT_L);
  alias f_dcd  : std_logic_vector(2 downto 0) is C(F_DCD_H downto F_DCD_L);
  signal ram_en_r, ram_we_r : std_logic := '0';
  signal dvalid : std_logic := '0';                                         -- debug: the step's work is done
  -- debug only
  signal dbg_opr : opr_t;
  signal dbg_p   : signed(31 downto 0);
begin
  process (clk)
    variable asel, osel, wsel : integer range 0 to 7;
    variable sb   : signed(23 downto 0);             -- ab_r through the saturator
    variable x, y : signed(31 downto 0);             -- adder inputs
    variable ci   : unsigned(0 downto 0);            -- carry-in
    variable sum  : signed(31 downto 0);
    variable we   : boolean;
    variable dcv  : signed(15 downto 0);
    variable m    : signed(11 downto 0);
    variable ns   : unsigned(6 downto 0);
    variable pq   : signed(28 downto 0);       -- the product as the adder takes it (P >> 13 or >> 21)
    variable q    : signed(41 downto 0);
  begin
    if rising_edge(clk) then
      -- CPU side: the write port (read first: a write in the clock of the read is seen by the step's next read)
      if wr = '1' then cwmem(to_integer(wr_step)) <= word1 & word2; end if;

      if step_ce = '1' then
        -- the step boundary: the control row and the coefficient / address word of the next step are read
        ns := s + 1;
        ph <= (others => '0'); dvalid <= '0';
        s  <= ns;
        if s = 127 then n <= n + 1; end if;
        if ns = 127 then fs <= '1'; else fs <= '0'; end if;
        C  <= CTRL_ROM(to_integer(ns));
        CW <= cwmem(to_integer(ns));
      elsif ph /= PH_IDLE then
        ph <= ph + 1;
        -- the read registers (clocks 0-2 read for clocks 1-3): the accumulator bus selects st (ph 0), src (ph 1),
        -- axi (ph 2), the operand bus src (ph 0, 1), axi (ph 2); the selected words are registered (ab_r, ob_r) and the
        -- one saturator sits behind ab_r
        if ph < 3 then
          case to_integer(ph) is
            when 0      => asel := to_integer(unsigned(f_st));  osel := to_integer(unsigned(f_src));
            when 1      => asel := to_integer(unsigned(f_src)); osel := to_integer(unsigned(f_src));
            when others => asel := to_integer(unsigned(f_axi)); osel := to_integer(unsigned(f_axi));
          end case;
          if asel < 5 then ab_r <= acc(asel); else ab_r <= (others => '0'); end if;
          if osel < 6 then ob_r <= opr(osel); else ob_r <= (others => '0'); end if;
        end if;
        if ph = 1 or ph = 2 or ph = 3 then
          if ab_r(31 downto 23) = (8 downto 0 => ab_r(31)) then sb := ab_r(23 downto 0);
          else sb := (23 => ab_r(31), others => not ab_r(31)); end if;
        end if;
        -- the adder: ph 1 writes the store's saturated value back (P gated off), ph 3 adds the product of the step
        -- before, its sign as the carry-in
        if ph = 1 or ph = 3 then
          if ph = 1 then
            x := resize(sb, 32); y := (others => '0'); ci := "0";
            wsel := to_integer(unsigned(f_st)); we := f_st /= "111" and f_sat = '1';
          else
            case f_axk is
              when "00"   => x := (others => '0');
              when "01"   => x := ab_r;
              when "10"   => x := resize(ob_r, 32);
              when others => x := resize(sb, 32);
            end case;
            if pe0 = '1' then pq := resize(dsp_p(41 downto 21), 29); else pq := dsp_p(41 downto 13); end if;
            y := resize(pq, 32); ci(0) := dsp_p(41);
            wsel := to_integer(unsigned(f_adst)); we := f_aen = '1';
          end if;
          if we and wsel < 5 then
            sum := x + y + signed(resize(ci, 32));
            acc(wsel) <= sum;
          end if;
        end if;

        case to_integer(ph) is
          when 0 =>                                -- (the read of st)
            dbg_opr <= opr;
          when 1 =>                                -- the store, the DAC bus, the memory address
            cell <= unsigned(CW(27 downto 14)) + n;
            if f_st /= "111" then
              stv <= sb;
              if f_sat = '1' then dcv := sb(23 downto 8); else dcv := ab_r(31) & ab_r(22 downto 8); end if;
              if f_dcd /= "000" then dc <= dcv; end if;
              case to_integer(unsigned(f_dcd)) is
                when 1 => ya <= '1';
                when 2 => nib_u <= std_logic_vector(dcv(3 downto 0));
                when 3 => dac_u <= dcv & signed(nib_u); dus <= '1';
                when 4 => yb <= '1';
                when 5 => nib_l <= std_logic_vector(dcv(3 downto 0));
                when 6 => dac_l <= dcv & signed(nib_l); dls <= '1';
                when others => null;
              end case;
            end if;
          when 2 =>                                -- the multiplier's operands; the strobes end
            ya <= '0'; yb <= '0'; dls <= '0'; dus <= '0';
            if f_srck = "10" then dsp_a <= sb; else dsp_a <= ob_r; end if;
            m := signed(CW(11 downto 0));
            case CW(13 downto 12) is
              when "00"   => dsp_b <= resize(m, 18);
              when "01"   => dsp_b <= resize(m & "00", 18);
              when "10"   => dsp_b <= resize(m & "0000", 18);
              when others => dsp_b <= m & "000000";
            end case;
          when 3 =>                                -- P: the product of this step (the add above took the one before)
            q := dsp_a * dsp_b;
            dsp_p <= q;
            if CW(13 downto 12) = "00" then pe0 <= '1'; pq := resize(q(41 downto 21), 29);
            else pe0 <= '0'; pq := q(41 downto 13); end if;
            if f_srck /= "00" then dbg_p <= resize(pq, 32) + signed(resize(unsigned'("" & q(41)), 32));   -- debug
            else dbg_p <= (others => '0'); end if;
          when 4 =>                                -- the bus word of the step before into its operand register
            if unsigned(f_ldr) < 6 then
              if f_lx = '1' then opr(to_integer(unsigned(f_ldr))) <= xw & x"FF";
              else opr(to_integer(unsigned(f_ldr))) <= signed(ram_rdata); end if;
            end if;
            if f_mem = "01" or f_mem = "10" then ram_en_r <= '1'; end if;     -- the memory access in clock 5
            if f_mem = "10" then ram_we_r <= '1'; else ram_we_r <= '0'; end if;
          when others =>                           -- 5: the stored value into its register; memory; outside word
            dvalid <= '1';
            ram_en_r <= '0';
            if unsigned(f_ldw) < 6 then opr(to_integer(unsigned(f_ldw))) <= stv; end if;
            if f_mem = "11" then
              case to_integer(unsigned(f_xsel)) is
                when 0 => xw <= la32_l2;
                when 1 => xw <= la32_l1;
                when 2 => xw <= la32_u2;
                when 3 => xw <= la32_u1;
                when 4 => xw <= chorus_l;
                when 5 => xw <= chorus_r;
                when others => xw <= x"7FFF";      -- nobody drives: all ones (7FFFFF with the low byte)
              end case;
            end if;
        end case;
      end if;

      if rst = '1' then
        ph <= PH_IDLE; s <= (others => '1'); n <= (others => '1'); fs <= '1';
        C <= (others => '0'); CW <= (others => '0');
        acc <= (others => (others => '0')); opr <= (others => (others => '0'));
        stv <= (others => '0'); cell <= (others => '0'); xw <= (others => '0'); dc <= (others => '0');
        nib_u <= (others => '0'); nib_l <= (others => '0'); dac_u <= (others => '0'); dac_l <= (others => '0');
        ya <= '0'; yb <= '0'; dls <= '0'; dus <= '0';
        dsp_p <= (others => '0'); pe0 <= '0'; ram_en_r <= '0';
      end if;
    end if;
  end process;

  ram_en    <= ram_en_r;
  ram_we    <= ram_we_r;
  ram_addr  <= cell;
  ram_wdata <= std_logic_vector(stv);

  frame_sync    <= fs;
  dcbus         <= dc;
  y3a_stb       <= ya;
  y3b_stb       <= yb;
  dac_lower     <= dac_l;
  dac_lower_stb <= dls;
  dac_upper     <= dac_u;
  dac_upper_stb <= dus;

  ------------------------------------------------------------------------------------------------------------------
  -- debug view (the state after the step, valid from clock 6 of the step)
  process (all)
  begin
    dbg.valid <= dvalid;
    dbg.s     <= s;
    dbg.n     <= n;
    dbg.acc   <= acc;
    dbg.opr   <= dbg_opr;
    dbg.p     <= dbg_p;
    dbg.mop   <= unsigned(f_mem);
    if f_mem /= "00" then dbg.cell <= cell; else dbg.cell <= (others => '0'); end if;
    case f_mem is
      when "10"   => dbg.data <= std_logic_vector(stv);
      when "01"   => dbg.data <= ram_rdata;
      when "11"   => dbg.data <= std_logic_vector(xw) & x"FF";
      when others => dbg.data <= (others => '0');
    end case;
    dbg.dc    <= std_logic_vector(dc);
    dbg.dacl  <= std_logic_vector(dac_l);
    dbg.dacu  <= std_logic_vector(dac_u);
    dbg.cw    <= CW;
  end process;
end architecture;
