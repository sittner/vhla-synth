-- Copyright (C) 2026 Sascha Ittner
-- Copyright (C) 2024, 2025 nukeykt (Nuked-MT32: the arithmetic is transcribed from its la32.cpp)
-- SPDX-License-Identifier: GPL-2.0-or-later
-- The LA32 (MB87136A) core: the machine of the cycle table (hdl/la32/README.md, docs/la32_registers.md "The machine
-- of our own"). One slot = 96 clocks, 32 slots per frame. The control ROM (la32_gen_pkg.UROM, generated from
-- model/tools/la32/la32sched.h) gives one operation per resource and clock; every operation below is the
-- transcription of its case in la32sched.h's exec(). One multiplier (14 x 8 signed), one adder (27 bits), the
-- register file (192 x 16, CPU port A, machine port B), the state RAM (96 x 26), the exp / log-sine ROM (1024 x 16,
-- one port; it and the state RAM are read through the block RAM's output register), the ring store (2 x 32 x 14),
-- 8 accumulators, the saturating output latch. The schedule as built is the reference's table retimed (README 4.1,
-- "The schedule as built"; gen_ctl.py check 4: the same data flow).
-- Temporaries live in the physical registers of their bus (groups A adder, E exp stage; M the product copies, L the
-- log-sine copies) at the indices of the generated allocation; the aliases below name them as the reference does.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.la32_gen_pkg.all;
use work.la32_pkg.all;

entity la32 is
  generic (
    SKIP        : boolean := false                    -- test only: skip the clocks whose word is empty (README workaround 1)
  );
  port (
    clk         : in  std_logic;
    rst         : in  std_logic;                      -- synchronous; registers only (README 1.3)
    ce          : in  std_logic;                      -- the machine advances one clock (top level: '1')
    frame_start : in  std_logic;                      -- sampled with ce: the next clock is slot 0, clock 0
    -- CPU byte port (the LA32 offset (A & 3F) | ((A >> 8) & 7) << 6)
    cpu_cs      : in  std_logic;
    cpu_wr      : in  std_logic;                      -- one clock: the write
    cpu_addr    : in  unsigned(8 downto 0);
    cpu_din     : in  std_logic_vector(7 downto 0);
    cpu_dout    : out std_logic_vector(7 downto 0);   -- the status byte below 1C0, FFH above
    int_n       : out std_logic;
    -- PCM memory port (the memory and its controller are outside)
    pcm_req     : out std_logic;                      -- one clock (slot clocks 6 and 8) with pcm_addr
    pcm_addr    : out unsigned(18 downto 0);          -- word address (byte address bits 19-1)
    pcm_valid   : in  std_logic;                      -- the answers in request order, by clock 80 / 81
    pcm_data    : in  std_logic_vector(15 downto 0);  -- low byte = even address
    -- the four output words, saturated, two's complement, latched at the end of slot 31
    la_word     : out la32_words_t;
    dbg         : out la32_dbg_t
  );
end entity;

architecture rtl of la32 is
  -- ---- control ----
  signal uw      : uw_t := (others => '0');
  attribute max_fanout : integer;
  attribute max_fanout of uw : signal is 16;                     -- replicated: the adder's operand selects fan out
  signal clk_n   : unsigned(6 downto 0) := to_unsigned(95, 7);
  signal slot    : unsigned(4 downto 0) := (others => '1');
  signal run     : std_logic := '0';
  signal rf_prev, ls_prev, ls_prev2, st_prev, pow_prev, mul_prev : natural range 0 to 15 := 0;   -- the read of the clock before
  signal prod_q  : unsigned(21 downto 0) := (others => '0');       -- the multiplier's product register

  -- ---- memories ----
  type rf_t is array (0 to 191) of std_logic_vector(15 downto 0);
  shared variable rfm : rf_t := (others => (others => '0'));
  signal rf_q    : std_logic_vector(15 downto 0) := (others => '0');
  signal rfa_we  : std_logic;
  signal rfa_addr : unsigned(7 downto 0);
  signal rfa_hit : std_logic;                                      -- the CPU's word meets a port-B access of its address
  signal rfa_dly : std_logic := '0';                               -- that word, committed one clock later
  signal rfa_dad : unsigned(7 downto 0) := (others => '0');
  signal rfa_dd  : std_logic_vector(15 downto 0) := (others => '0');
  signal cpu_clr : std_logic;                                      -- a high-byte write below 1C0 in this clock (INTF)
  signal pa_we   : std_logic;                                      -- port A's one write
  signal pa_addr : unsigned(7 downto 0);
  signal pa_data : std_logic_vector(15 downto 0);
  signal rfb_en, rfb_we : std_logic;
  signal rfb_addr : unsigned(7 downto 0);
  type st_t is array (0 to 95) of std_logic_vector(25 downto 0);
  signal stm     : st_t := (others => (others => '0'));
  signal st_q, st_q2 : std_logic_vector(25 downto 0) := (others => '0');   -- latch, output register
  signal st_re, st_we : std_logic;
  signal st_raddr, st_waddr : unsigned(6 downto 0);
  signal st_wdata : std_logic_vector(25 downto 0);
  signal rom_q, rom_q2 : std_logic_vector(15 downto 0) := (others => '0');   -- exp / log-sine ROM: latch, output register
  signal rom_en  : std_logic;
  signal rom_addr : unsigned(9 downto 0);
  signal pow_en, ls_en : std_logic;
  signal pow_v   : unsigned(15 downto 0);            -- the exp ROM operand: index = bits 11-3, low = 2-0, shift = 15-12
  signal ls_ix   : unsigned(8 downto 0);
  type ring_t is array (0 to 63) of std_logic_vector(13 downto 0);
  signal ringm   : ring_t := (others => (others => '0'));
  signal ring_rd : std_logic_vector(13 downto 0);
  signal ring_ra, ring_wa : unsigned(5 downto 0);
  signal ring_we : std_logic;

  -- ---- registers ----
  signal cr0, cr1 : unsigned(7 downto 0) := (others => '0');
  signal cr3     : unsigned(7 downto 0) := (others => '0');
  signal latch_l : std_logic_vector(7 downto 0) := (others => '0');
  signal w46     : unsigned(7 downto 0) := (others => '0');
  signal sm0, sm1, sm2 : unsigned(14 downto 0) := (others => '0');
  signal intf    : std_logic := '0';
  signal intv    : unsigned(7 downto 0) := (others => '0');
  signal int_q   : std_logic := '1';                               -- the /INT pin: INTF taken at every slot start (1.2)
  signal ctrl, wave, rw0, rw1 : unsigned(15 downto 0) := (others => '0');   -- copies of the register file reads
  signal rz0, rd0, rz1, rd1 : std_logic := '0';                    -- the ramp words' rate flags (zero, down), with the copy
  signal rcen, sflip : std_logic := '0';
  signal rcsel   : unsigned(1 downto 0) := (others => '0');
  signal pwlo    : unsigned(2 downto 0) := (others => '0');   -- the exp ROM's low bits and shift: stages beside the
  signal pwhi, pwhi2 : unsigned(3 downto 0) := (others => '0');   -- ROM's latch and output register
  signal pwi     : unsigned(3 downto 0) := (others => '0');   -- the interpolation step (powdrom * low) >> 3, beside the
                                                              -- output register (taken from the latch)
  signal st0, st1, t14c, l3c, l4c, zs, z1, z2, smc : std_logic := '0';
  signal rc0, rc1 : std_logic := '0';                              -- the ramp adds' carry (bit 26 of the raw sum)
  signal t31     : unsigned(12 downto 0) := (others => '0');
  signal fl      : unsigned(9 downto 0) := (others => '0');
  signal t45     : unsigned(13 downto 0) := (others => '0');
  signal t44     : unsigned(7 downto 0) := (others => '0');
  signal ph      : unsigned(17 downto 0) := (others => '0');
  signal end1, end2 : std_logic := '0';
  signal pa      : unsigned(18 downto 0) := (others => '0');
  -- the PCM words: from the answer to the deadline (clock 80 / 81) the bits the decode reads (14, 13-8, 6-0), from the
  -- deadline on the decoded word (T23 / T25's A operand); one register each (bit 15 is read by nothing, bit 7 = pd1s)
  signal d1, d2  : unsigned(13 downto 0) := (others => '0');
  signal pd1s, pd2s : std_logic := '0';                            -- their sign bits (bit 7: the exp stage's inversion)
  signal pgot1, pgot2, pptr, late, preq2 : std_logic := '0';
  signal rs      : unsigned(13 downto 0) := (others => '0');
  signal bank    : std_logic := '0';
  type acc_t is array (0 to 7) of unsigned(20 downto 0);
  signal acc     : acc_t := (others => (others => '0'));
  -- the adder's operand registers (loaded in the clock before the operation)
  signal xa, xb  : unsigned(26 downto 0) := (others => '0');
  signal xc      : std_logic := '0';
  -- the late multiplexers' selects and masks, registered in the clock before (one-hot; FA / FB choose late or XA / XB)
  signal la_w2, la_d1, la_d2, la_ph : std_logic := '0';
  signal lb_pph, lb_pr0, lb_pr1, lb_t21, lb_pm, lb_p7, lb_p13 : std_logic := '0';
  signal lb_invp, lb_invq, lb_clr3 : std_logic := '0';
  signal la_x, lb_x : std_logic := '0';                 -- the operand register's own term (FA / FB of the next word = 0)
  attribute max_fanout of la_x, lb_x, la_w2, la_d1, la_d2, la_ph, lb_pph, lb_pr0, lb_pr1, lb_t21, lb_pm, lb_p7, lb_p13,
                          lb_invp, lb_invq, lb_clr3 : signal is 8;
  signal words   : la32_words_t := (others => (others => '0'));

  type a_arr is array (0 to NA - 1) of unsigned(WA - 1 downto 0);
  type m_arr is array (0 to NM - 1) of unsigned(WM - 1 downto 0);
  type e_arr is array (0 to NE - 1) of unsigned(WE - 1 downto 0);
  type l_arr is array (0 to NL - 1) of unsigned(WL - 1 downto 0);
  signal ar : a_arr := (others => (others => '0'));
  signal mr : m_arr := (others => (others => '0'));
  signal er : e_arr := (others => (others => '0'));
  signal lr : l_arr := (others => (others => '0'));
  -- physical registers, not a memory (each is loaded from its bus and read through the aliases below)
  attribute ram_style : string;
  attribute ram_style of ar : signal is "registers";
  attribute ram_style of mr : signal is "registers";
  attribute ram_style of er : signal is "registers";
  attribute ram_style of lr : signal is "registers";
  -- the reference's names
  alias phase : unsigned(25 downto 0) is ar(A_PHASE)(25 downto 0);
  alias nv0   : unsigned(25 downto 0) is ar(A_NV0)(25 downto 0);
  alias nv1   : unsigned(25 downto 0) is ar(A_NV1)(25 downto 0);
  alias t9    : unsigned(13 downto 0) is ar(A_T9)(13 downto 0);
  alias t5c   : unsigned(13 downto 0) is ar(A_T5)(13 downto 0);   -- T5 = "10" & t5c(13 downto 2): the clamp, unshifted
  alias ph2   : unsigned(17 downto 0) is ar(A_PH2)(17 downto 0);
  alias t12   : unsigned(13 downto 0) is ar(A_T12)(13 downto 0);
  alias t27   : unsigned(13 downto 0) is ar(A_T27)(13 downto 0);
  alias t22   : unsigned(13 downto 0) is ar(A_T22)(13 downto 0);
  alias t30   : unsigned(13 downto 0) is ar(A_T30)(13 downto 0);
  alias t50   : unsigned(13 downto 0) is ar(A_T50)(13 downto 0);
  alias l2    : unsigned(16 downto 0) is ar(A_L2)(16 downto 0);
  alias t32   : unsigned(13 downto 0) is ar(A_T32)(13 downto 0);
  alias l3    : unsigned(18 downto 0) is ar(A_L3)(18 downto 0);
  alias l4    : unsigned(18 downto 0) is ar(A_L4)(18 downto 0);
  alias t34   : unsigned(13 downto 0) is ar(A_T34)(13 downto 0);
  alias t52   : unsigned(13 downto 0) is ar(A_T52)(13 downto 0);
  alias t53   : unsigned(13 downto 0) is ar(A_T53)(13 downto 0);
  alias t56   : unsigned(13 downto 0) is ar(A_T56)(13 downto 0);
  alias t46   : unsigned(13 downto 0) is ar(A_T46)(13 downto 0);
  alias t49   : unsigned(13 downto 0) is ar(A_T49)(13 downto 0);
  alias pre   : unsigned(15 downto 0) is ar(A_PRE)(15 downto 0);
  alias t24   : unsigned(13 downto 0) is ar(A_T24)(13 downto 0);
  alias t26   : unsigned(13 downto 0) is ar(A_T26)(13 downto 0);
  alias oor   : unsigned(15 downto 0) is ar(A_OOR)(15 downto 0);
  alias ot2   : unsigned(16 downto 0) is ar(A_OT2)(16 downto 0);
  alias smt4r : unsigned(13 downto 0) is ar(A_SMT4)(13 downto 0);  -- SMT4 = ~SMC . FF00H | smt4r(13 downto 6): the raw sum
  alias smt5  : unsigned(14 downto 0) is ar(A_SMT5)(14 downto 0);
  alias m2    : unsigned(21 downto 0) is mr(M_M2)(21 downto 0);
  alias m3    : unsigned(21 downto 0) is mr(M_M3)(21 downto 0);
  alias m4    : unsigned(21 downto 0) is mr(M_M4)(21 downto 0);
  alias pph   : unsigned(18 downto 0) is er(E_PPH)(18 downto 0);
  alias pr0   : unsigned(18 downto 0) is er(E_PR0)(18 downto 0);
  alias pr1   : unsigned(18 downto 0) is er(E_PR1)(18 downto 0);
  alias p1    : unsigned(18 downto 0) is er(E_P1)(18 downto 0);
  alias t21u  : unsigned(18 downto 0) is er(E_T21)(18 downto 0);   -- T21 = t21u(18 downto 4): the exp output, unshifted
  alias w1    : unsigned(19 downto 0) is er(E_W1)(19 downto 0);
  alias w2    : unsigned(19 downto 0) is er(E_W2)(19 downto 0);
  alias ls1c  : unsigned(12 downto 0) is lr(L_LS1)(12 downto 0);
  alias ls3c  : unsigned(12 downto 0) is lr(L_LS3)(12 downto 0);

  signal dbg_st  : dbg_st_t := (others => (others => '0'));
  signal dbg_acc : dbg_acc_t := (others => (others => '0'));
  signal dbg_ring : std_logic := '0';

  -- ---- decoded micro-word ----
  signal f_gl    : natural range 0 to 63;
  signal f_pq    : std_logic;
  signal go      : std_logic;                      -- the machine runs this clock
  function fld(w : uw_t; lo, wd : natural) return natural is
  begin
    return to_integer(unsigned(w(lo + wd - 1 downto lo)));
  end function;
  -- the adder's decode, registered with the micro-word (decoded from the ROM word in the clock before)
  constant AS_ST : natural := 1;  constant AS_WAVEH : natural := 2;  constant AS_WAVEL : natural := 3;
  constant AS_PH : natural := 4;  constant AS_T9 : natural := 5;     constant AS_NV0H : natural := 6;
  constant AS_NT5 : natural := 7; constant AS_NV1H : natural := 8;   constant AS_RES : natural := 9;
  constant AS_NPH : natural := 10; constant AS_T30 : natural := 11;  constant AS_M2 : natural := 12;
  constant AS_M4 : natural := 13; constant AS_L8 : natural := 14;    constant AS_T50 : natural := 15;
  constant AS_T52 : natural := 16; constant AS_T34 : natural := 17;  constant AS_T53 : natural := 18;
  constant AS_T46 : natural := 19; constant AS_W2 : natural := 20;   constant AS_PD1 : natural := 21;
  constant AS_PD2 : natural := 22; constant AS_O1 : natural := 23;   constant AS_OT5 : natural := 24;
  constant AS_ACCA : natural := 25; constant AS_ACCB : natural := 26; constant AS_OUT : natural := 27;
  constant AS_NC1 : natural := 28; constant AS_C1 : natural := 29;
  constant BS_PPH : natural := 1; constant BS_P0 : natural := 2;     constant BS_P1 : natural := 3;
  constant BS_SM1 : natural := 4; constant BS_SM0 : natural := 5;    constant BS_NV0H : natural := 6;
  constant BS_3FFE : natural := 7; constant BS_T12 : natural := 8;   constant BS_T18 : natural := 9;
  constant BS_NLS : natural := 10; constant BS_T21 : natural := 11;  constant BS_T31 : natural := 12;
  constant BS_PRODM : natural := 13; constant BS_T32 : natural := 14; constant BS_T34 : natural := 15;
  constant BS_T40 : natural := 16; constant BS_T55 : natural := 17;  constant BS_T43 : natural := 18;
  constant BS_T48 : natural := 19; constant BS_W1 : natural := 20;   constant BS_T27 : natural := 21;
  constant BS_T22 : natural := 22; constant BS_PROD7 : natural := 23; constant BS_PROD13 : natural := 24;
  constant BS_NPROD7 : natural := 25; constant BS_OT2 : natural := 26; constant BS_TG : natural := 27;
  constant BS_SMT4 : natural := 28;
  constant CS_1 : natural := 1; constant CS_W1 : natural := 2; constant CS_P6 : natural := 3; constant CS_NP6 : natural := 4;
  constant CS_SMC : natural := 5;
  -- output functions of the result bus: raw (0), floor0 (clamp_b and the PCM ops' 'c ? t : 0' are the same function),
  -- clamp_a; OF_HELD = raw with the phase operands gated by the hold bit (T12 / T31 have their own logic, the
  -- accumulators take the raw sum)
  constant OF_FLOOR : natural := 1; constant OF_CLA : natural := 2; constant OF_HELD : natural := 3;
  type add_ctl_t is record
    asel, bsel : natural range 0 to 31;
    csel : natural range 0 to 7;
    ofn  : natural range 0 to 15;
  end record;
  function add_dec(op : natural) return add_ctl_t is
  begin
    case op is
      when ADD_PHASE => return (AS_ST, BS_PPH, 0, OF_HELD);
      when ADD_R0    => return (AS_ST, BS_P0, 0, 0);
      when ADD_R1    => return (AS_ST, BS_P1, 0, 0);
      when ADD_T9    => return (AS_WAVEH, BS_SM1, 0, OF_CLA);
      when ADD_T5    => return (AS_WAVEL, BS_SM0, 0, OF_CLA);
      when ADD_PH2   => return (AS_PH, 0, CS_1, 0);
      when ADD_T12   => return (AS_T9, BS_NV0H, 0, 0);
      when ADD_T27   => return (AS_NV0H, BS_3FFE, CS_1, OF_FLOOR);
      when ADD_T14   => return (AS_NT5, BS_T12, CS_1, 0);
      when ADD_T22   => return (AS_NV1H, BS_3FFE, CS_1, OF_FLOOR);
      when ADD_T30   => return (AS_NV1H, BS_T18, CS_1, OF_FLOOR);
      when ADD_T50   => return (AS_RES, BS_NLS, CS_1, OF_FLOOR);
      when ADD_L2    => return (AS_NPH, BS_T21, CS_1, 0);
      when ADD_T32   => return (AS_T30, BS_T31, CS_1, OF_FLOOR);
      when ADD_L3    => return (AS_M2, BS_PRODM, 0, 0);
      when ADD_L4    => return (AS_M4, BS_PRODM, 0, 0);
      when ADD_T34   => return (AS_L8, BS_T32, CS_1, OF_FLOOR);
      when ADD_T52   => return (AS_T50, BS_T34, CS_1, OF_FLOOR);
      when ADD_T53   => return (AS_T52, BS_T40, CS_1, OF_FLOOR);
      when ADD_T56   => return (AS_T34, BS_T55, CS_1, OF_FLOOR);
      when ADD_T46   => return (AS_T53, BS_T43, CS_1, OF_FLOOR);
      when ADD_T49   => return (AS_T46, BS_T48, CS_1, OF_FLOOR);
      when ADD_PREW  => return (AS_W2, BS_W1, CS_W1, 0);
      when ADD_T23   => return (AS_PD1, BS_T27, CS_1, OF_FLOOR);
      when ADD_T25_I => return (AS_PD2, BS_T27, CS_1, OF_FLOOR);
      when ADD_T25_2 => return (AS_PD2, BS_T22, CS_1, OF_FLOOR);
      when ADD_PREI  => return (AS_O1, BS_PROD7, 0, 0);
      when ADD_OOR   => return (AS_OT5, BS_PROD13, 0, 0);
      when ADD_ACC_A => return (AS_ACCA, BS_PROD7, CS_P6, 0);
      when ADD_OT2   => return (AS_OUT, BS_NPROD7, CS_NP6, 0);
      when ADD_ACC_B => return (AS_ACCB, BS_OT2, 0, 0);
      when ADD_SM3   => return (AS_NC1, BS_TG, CS_1, 0);
      when ADD_SM5   => return (AS_C1, BS_SMT4, CS_SMC, 0);
      when others    => return (0, 0, 0, 0);
    end case;
  end function;
  signal ad : add_ctl_t := (0, 0, 0, 0);                -- the decode of the next clock's word (the operand registers)
  signal adc : add_ctl_t := (0, 0, 0, 0);               -- the decode of this clock's word (late selects, carry, output)
  signal wn : uw_t := (others => '0');                  -- the next clock's word (the ROM is read two clocks ahead)
  signal ra : unsigned(6 downto 0) := (others => '0');  -- the ROM's read address: the clock two ahead
  signal cls : unsigned(1 downto 0);                    -- the class: 0 synth, 1 PCM interpolating, 2 PCM two-level
  type mul_ctl_t is record
    a, b : natural range 0 to 7;
    c    : std_logic;                               -- b = 7: OT6's low bits of PRE (else the pan factor)
  end record;
  function mul_dec(op : natural) return mul_ctl_t is
  begin
    case op is
      when MUL_M2 => return (1, 1, '0');  when MUL_M3 => return (1, 2, '0');
      when MUL_M4 => return (2, 1, '0');  when MUL_M5 => return (2, 2, '0');
      when MUL_T42 => return (3, 3, '0'); when MUL_O1 => return (4, 4, '0'); when MUL_O2 => return (5, 5, '0');
      when MUL_OT5 => return (6, 6, '0'); when MUL_OT6 => return (6, 7, '1'); when MUL_PAN => return (7, 7, '0');
      when others => return (0, 0, '0');
    end case;
  end function;
  signal md : mul_ctl_t := (0, 0, '0');
  attribute max_fanout of ad : signal is 16;
  attribute max_fanout of adc : signal is 16;
  attribute max_fanout of md : signal is 16;
  signal q_smu, q_sml, q_last, ring_on : boolean;
  signal slot_m1 : unsigned(4 downto 0);           -- slot - 1 (5-bit decrement: ring partner, smoothing target)
  signal ls_q    : unsigned(12 downto 0);

  function w271_of(cfg : unsigned(3 downto 0)) return unsigned is
    variable w278, w283, w284, w285, w286 : boolean;
    variable m : unsigned(6 downto 0) := (others => '0');
  begin
    w278 := cfg(0) = '1'; w283 := cfg(1) = '1'; w284 := cfg(2) = '1';
    w285 := not (w284 or w283); w286 := not (w284 and w283);
    if not w278 and w285 then m(0) := '1'; end if;
    if w285 then m(1) := '1'; end if;
    if not (w283 and w278) and not w284 then m(2) := '1'; end if;
    if not w284 then m(3) := '1'; end if;
    if not (w284 and w278) and w286 then m(4) := '1'; end if;
    if w286 then m(5) := '1'; end if;
    if not (w284 and w283 and w278) then m(6) := '1'; end if;
    return m;
  end function;
  function b2s(b : boolean) return std_logic is
  begin
    if b then return '1'; else return '0'; end if;
  end function;
  function sx(v : unsigned; n : natural) return unsigned is   -- sign extension
  begin
    return unsigned(resize(signed(v), n));
  end function;
  function clamp_a(t : unsigned(14 downto 0)) return unsigned is
    variable o : unsigned(13 downto 0);
  begin
    o := "0" & t(12 downto 0);
    if t(14) = '1' and t(13) = '1' then o(12 downto 0) := (others => '1'); end if;
    if t(14) = '0' and t(13) = '0' then o := (others => '0'); end if;
    o(13) := t(14);
    return o;
  end function;
  function clamp_b(t : unsigned(14 downto 0)) return unsigned is
    variable o : unsigned(13 downto 0);
  begin
    o := "0" & t(12 downto 0);
    if t(14) = '0' then o := (others => '0'); end if;
    if t(14) = '1' and t(13) = '1' then o(13) := '1'; end if;
    return o;
  end function;
  function floor0(t : unsigned(14 downto 0)) return unsigned is
  begin
    if t(14) = '1' then return t(13 downto 0); else return to_unsigned(0, 14); end if;
  end function;
  function sat16(x : unsigned(20 downto 0)) return signed is
    variable s : signed(20 downto 0) := signed(x);
  begin
    if s < -32768 then return to_signed(-32768, 16);
    elsif s > 32767 then return to_signed(32767, 16);
    else return s(15 downto 0); end if;
  end function;
begin
  -- ---------------------------------------------------------------------------------------------------------------
  -- decode
  f_gl  <= fld(uw, F_GL_LO, F_GL_W);
  f_pq  <= uw(F_PQ_LO);
  go      <= ce and run;
  q_smu   <= slot(2 downto 0) = "001" or slot(2 downto 0) = "010" or slot(2 downto 0) = "011";
  q_sml   <= slot(2 downto 0) = "111";
  q_last  <= slot = 31;
  ring_on <= ctrl(5) = '1' and not (ctrl(7) = '1' and ctrl(6) = '1');
  slot_m1 <= slot - 1;
  cls     <= "00" when ctrl(7) = '0' else "01" when ctrl(6) = '1' else "10";

  -- ---------------------------------------------------------------------------------------------------------------
  -- memory addresses (from the word, the counters and registers; the latches of the clock before)
  maddr : process (all)
    variable e : unsigned(4 downto 0);
    variable f : unsigned(2 downto 0);
    variable v : unsigned(15 downto 0);
    variable e2 : unsigned(11 downto 0);
    variable ix, ix1 : unsigned(10 downto 0);
    variable l1 : unsigned(15 downto 0);
    variable b9 : std_logic;
    variable f_rf, f_str, f_stw, f_pow, f_exs, f_ls, f_mul, f_add : natural range 0 to 63;
  begin
    f_rf  := fld(uw, F_RF_LO, F_RF_W);   f_str := fld(uw, F_STR_LO, F_STR_W); f_stw := fld(uw, F_STW_LO, F_STW_W);
    f_pow := fld(uw, F_POW_LO, F_POW_W); f_exs := fld(uw, F_EXS_LO, F_EXS_W); f_ls  := fld(uw, F_LS_LO, F_LS_W);
    f_mul := fld(uw, F_MUL_LO, F_MUL_W); f_add := fld(uw, F_ADD_LO, F_ADD_W);
    -- register file, port B
    rfb_en <= '0'; rfb_we <= '0'; f := "000"; e := slot;
    case f_rf is
      when RF_RD_PITCH => rfb_en <= go; f := "011";
      when RF_RD_CTRL  => rfb_en <= go; f := "100";
      when RF_RD_WAVE  => rfb_en <= go; f := "001";
      when RF_RD_RW0   => rfb_en <= go; f := "000";
      when RF_RD_RW1   => rfb_en <= go; f := "010";
      when RF_RD_TG    => if q_smu then rfb_en <= go; end if;
                          f := "101"; e := slot_m1(4 downto 3) & '0' & slot_m1(1 downto 0);
      when RF_WR_SM    => if q_smu then rfb_en <= go; rfb_we <= go; end if;
                          f := "101"; e := slot(4 downto 3) & '1' & slot(1 downto 0);
      when RF_RD_SM0 | RF_RD_SM1 | RF_RD_SM2 =>
                          if q_sml then rfb_en <= go; end if;
                          f := "101";
                          e := (slot(4) xor slot(3)) & (not slot(3)) & '1' & to_unsigned(f_rf - RF_RD_SM0 + 1, 2);
      when others => null;
    end case;
    rfb_addr <= f & e;
    -- state RAM: read (latch), write (from the adder's registers)
    st_re <= '0'; st_raddr <= (others => '0');
    case f_str is
      when STR_PH => st_re <= go; st_raddr <= "10" & slot;
      when STR_V0 => st_re <= go; st_raddr <= "00" & slot;
      when STR_V1 => st_re <= go; st_raddr <= "01" & slot;
      when others => null;
    end case;
    st_we <= '0'; st_waddr <= (others => '0'); st_wdata <= (others => '0');
    case f_stw is
      when STW_PH => st_we <= go; st_waddr <= "10" & slot; st_wdata <= std_logic_vector(phase);
      when STW_R0 => st_we <= go; st_waddr <= "00" & slot; st_wdata <= std_logic_vector(nv0);
      when STW_R1 => st_we <= go; st_waddr <= "01" & slot; st_wdata <= std_logic_vector(nv1);
      when others => null;
    end case;
    -- exp ROM operand
    v := (others => '0'); pow_en <= go;
    case f_pow is
      when POW_PH => v := unsigned(rf_q);                                    -- PITCH (latch)
      when POW_R0 | POW_R1 => v := unsigned(rf_q(6 downto 0)) & "000000000";   -- RW (latch) << 9
      when POW_P1 => v := "1" & t12(12 downto 0) & "00";
      when POW_P2 =>
        if t14c = '1' then e2 := not t5c(13 downto 2); else e2 := not t12(11 downto 0); end if;   -- ~T5(11:0)
        v := "11" & e2 & "11";
      when POW_W1S => v := t56 & "00";
      when POW_W2S => v := t49 & "00";
      when POW_W1P => v := t24 & "00";
      when POW_W2P => v := t26 & "00";
      when others => pow_en <= '0';
    end case;
    pow_v <= v;
    -- log-sine ROM index
    ls_en <= go; ls_ix <= (others => '0');
    case f_ls is
      when LS_1 =>
        l1 := not phase(18 downto 3);
        b9 := not l1(14);
        if b9 = '1' then ls_ix <= l1(13 downto 5) xor "111111111"; else ls_ix <= l1(13 downto 5); end if;
      when LS_2 =>
        if t12(12 downto 10) = "000" then ls_ix <= t12(9 downto 1); else ls_ix <= (others => '1'); end if;
      when LS_3 | LS_4 =>
        if f_ls = LS_3 then ix := l3(11 downto 1); else ix := l4(11 downto 1); end if;
        if ix(9) = '1' then ls_ix <= ix(8 downto 0) xor "111111111"; else ls_ix <= ix(8 downto 0); end if;
      when others => ls_en <= '0';
    end case;
    -- ring store: partner = slot - 1 of the previous frame's bank; own = slot of this frame's bank
    ring_ra <= (not bank) & slot_m1;
    ring_wa <= bank & slot;
    ring_we <= go when f_gl = GL_RG_W else '0';
  end process;

  -- register file: port A (CPU, the high byte commits the word), port B (machine; keeps its output on a write).
  -- The two ports never meet at one address in one clock (README 1.3, 2.3): a CPU word whose clock has a port-B access
  -- of the same address (a read in clocks 0-4, 59, 65-67, the working copy's write in 64) is committed in the next
  -- clock, so the machine's read returns the old word and the machine's write is overwritten by the CPU's: the CPU's
  -- access counts as made after the machine's in its clock. Port B never touches one address in two clocks running
  -- (the table: gen_ctl.py --report), so the deferred word meets nothing (the assertion). One comparator, 25 FF; the
  -- block RAM's own collision behaviour (its write mode as inferred) is never used.
  rfa_we   <= '1' when cpu_cs = '1' and cpu_wr = '1' and cpu_addr(0) = '1' and cpu_addr(8 downto 7) /= "11" else '0';
  rfa_addr <= cpu_addr(8 downto 6) & cpu_addr(5 downto 1);
  rfa_hit  <= rfa_we when rfb_en = '1' and rfb_addr = rfa_addr else '0';
  cpu_clr  <= '1' when cpu_cs = '1' and cpu_wr = '1' and cpu_addr(0) = '1' and cpu_addr(8 downto 6) /= "111" else '0';
  -- port A: one write (the deferred word, or the CPU's word of this clock); Vivado's true-dual-port template, one write
  -- statement per port (two would not map onto one port of the block RAM)
  pa_we   <= rfa_dly or (rfa_we and not rfa_hit);
  pa_addr <= rfa_dad when rfa_dly = '1' else rfa_addr;
  pa_data <= rfa_dd when rfa_dly = '1' else cpu_din & latch_l;
  rf_a : process (clk)
  begin
    if rising_edge(clk) then
      if pa_we = '1' then
        rfm(to_integer(pa_addr)) := pa_data;
      end if;
    end if;
  end process;
  rf_defer : process (clk)
  begin
    if rising_edge(clk) then
      -- a CPU write in the clock of a deferred commit waits too, and may then meet port B (README 1.3: the port takes no
      -- two words in consecutive clocks; the CPU's writes are about 50 clocks apart)
      rfa_dly <= rfa_we and (rfa_hit or rfa_dly);
      if rfa_we = '1' then rfa_dad <= rfa_addr; rfa_dd <= cpu_din & latch_l; end if;
      -- pragma translate_off
      assert not (rfa_dly = '1' and rfb_en = '1' and rfb_addr = rfa_dad)
        report "la32: a deferred CPU word meets a port-B access of its address: the CPU port takes no two words in " &
               "consecutive clocks; the uPD78312's bus cannot produce them" severity failure;
      -- pragma translate_on
    end if;
  end process;
  rf_b : process (clk)
  begin
    if rising_edge(clk) then
      if rfb_en = '1' then
        if rfb_we = '1' then
          rfm(to_integer(rfb_addr)) := "0" & std_logic_vector(smt5);
        else
          rf_q <= rfm(to_integer(rfb_addr));
        end if;
      end if;
    end if;
  end process;

  st_ram : process (clk)
  begin
    if rising_edge(clk) then
      if st_we = '1' then stm(to_integer(st_waddr)) <= st_wdata; end if;
      if st_re = '1' then st_q <= stm(to_integer(st_raddr)); end if;
      if go = '1' then st_q2 <= st_q; end if;                    -- the block RAM's output register
    end if;
  end process;

  -- the exp ROM (0-511) and the log-sine ROM (512-1023): one single-port block RAM, read through its output register;
  -- the table never reads both in one clock (gen_ctl.py, UNIT_MERGE)
  rom_en   <= pow_en or ls_en;
  rom_addr <= ('0' & pow_v(11 downto 3)) when pow_en = '1' else ('1' & ls_ix);
  roms : process (clk)
  begin
    if rising_edge(clk) then
      if rom_en = '1' then rom_q <= TROM(to_integer(rom_addr)); end if;
      if go = '1' then rom_q2 <= rom_q; end if;                  -- the block RAM's output register
    end if;
  end process;
  ls_q <= unsigned(rom_q2(12 downto 0));                           -- the output register (latency 2)

  ring_ram : process (clk)
  begin
    if rising_edge(clk) then
      if ring_we = '1' then ringm(to_integer(ring_wa)) <= std_logic_vector(pre(13 downto 0)); end if;
    end if;
  end process;
  ring_rd <= ringm(to_integer(ring_ra));

  -- ---------------------------------------------------------------------------------------------------------------
  -- the machine
  machine : process (clk)
    variable a, b, s : unsigned(26 downto 0);
    variable cin : unsigned(0 downto 0);
    variable ma : unsigned(13 downto 0);
    variable mb : unsigned(7 downto 0);
    variable prod : unsigned(21 downto 0);
    variable x : unsigned(12 downto 0);
    variable y28 : unsigned(27 downto 0);
    variable y : unsigned(19 downto 0);
    variable inv : boolean;
    variable rw, p : unsigned(25 downto 0);
    variable dest : unsigned(7 downto 0);
    variable zero, sgn, held, cmp, neg, stop, status, flag, got : boolean;
    variable nv : unsigned(25 downto 0);
    variable t13 : unsigned(13 downto 0);
    variable t12v : unsigned(12 downto 0);
    variable t31v : unsigned(12 downto 0);
    variable t18 : unsigned(14 downto 0);
    variable c1 : unsigned(14 downto 0);
    variable t4 : unsigned(15 downto 0);
    variable pdv : unsigned(15 downto 0);
    variable pq : unsigned(13 downto 0);
    variable d : unsigned(13 downto 0);
    variable wa : unsigned(19 downto 0);
    variable m : unsigned(6 downto 0);
    variable phv : unsigned(17 downto 0);
    variable bb : unsigned(7 downto 0);
    variable ch : natural range 0 to 7;
    variable iv : unsigned(7 downto 0);
    variable pan1 : unsigned(6 downto 0);
    -- GL_FL
    variable l3s, l4s : unsigned(18 downto 0);
    variable w403, w408, w404, w409, w326, w417, w402, w419, w407, w418, w429, w413, w430 : boolean;
    variable w467, w464, sign1, sign2 : boolean;
    variable ix1, ix3, ix4 : unsigned(10 downto 0);
    variable l1 : unsigned(15 downto 0);
    variable t44v : unsigned(7 downto 0);
    variable t45v : unsigned(13 downto 0);
    variable w348 : unsigned(15 downto 0);
    variable w352, w353, w354, w355 : boolean;
    variable t40, t43, t48, t55 : unsigned(13 downto 0);
    variable flv : unsigned(9 downto 0);
    variable res : unsigned(25 downto 0);
    type src_t is array (0 to 31) of unsigned(26 downto 0);
    variable asrc, bsrc : src_t;
    variable w : uw_t;
    -- DEC
    variable w49, w50, w51, w52, w53, w60, w61, w59, w62, w63, w64, w65, w66, w70, w71, w72, w73 : boolean;
    variable w47, w48 : unsigned(1 downto 0);
    variable sv : unsigned(4 downto 0);
    variable rbit : std_logic;
    variable nc : natural range 0 to 95;
    variable fa, fb : boolean;

    variable f_rf, f_str, f_stw, f_pow, f_exs, f_ls, f_mul, f_add, f_rt : natural range 0 to 63;
    procedure du(idx : natural; v : unsigned) is      -- debug: an unsigned register of the reference
    begin
      dbg.r(idx) <= std_logic_vector(resize(v, 32));
    end procedure;
    procedure dub(idx : natural; v : std_logic) is    -- debug: a one-bit register
    begin
      dbg.r(idx) <= (0 => v, others => '0');
    end procedure;
    procedure ds(idx : natural; v : unsigned) is      -- debug: a signed register (the reference's int32 as uint32)
    begin
      dbg.r(idx) <= std_logic_vector(resize(signed(v), 32));
    end procedure;
  begin
    if rising_edge(clk) then
        f_rf  := fld(uw, F_RF_LO, F_RF_W);   f_str := fld(uw, F_STR_LO, F_STR_W); f_stw := fld(uw, F_STW_LO, F_STW_W);
      f_pow := fld(uw, F_POW_LO, F_POW_W); f_exs := fld(uw, F_EXS_LO, F_EXS_W); f_ls  := fld(uw, F_LS_LO, F_LS_W);
      f_mul := fld(uw, F_MUL_LO, F_MUL_W); f_add := fld(uw, F_ADD_LO, F_ADD_W);
      f_rt  := fld(uw, F_RT_LO, F_RT_W); held := w46(0) = '1';
      -- ---- the CPU port (independent of ce) ----
      if cpu_cs = '1' and cpu_wr = '1' then
        if cpu_addr(8 downto 6) = "111" then
          case to_integer(cpu_addr(1 downto 0)) is
            when 0 => cr0 <= unsigned(cpu_din);
            when 1 => cr1 <= unsigned(cpu_din);
            when 3 => cr3 <= unsigned(cpu_din) and x"F3";
            when others => null;                     -- 1C2: read by nothing, not stored
          end case;
        elsif cpu_addr(0) = '0' then
          latch_l <= cpu_din;
        else
          intf <= '0';                               -- any high-byte write below 1C0 (counts as before a test in this clock)
          int_q <= '1';                              -- /INT rises in the clear's clock
        end if;
      end if;
      -- ---- the PCM answers (in request order): only stored; decoded at the deadline (GL_PCMD1 / GL_PCMD2 below) ----
      if pcm_valid = '1' then
        pdv := unsigned(pcm_data);
        pq := pdv(14 downto 8) & pdv(6 downto 0);
        if pptr = '0' then d1 <= pq; pd1s <= pdv(7); pgot1 <= '1'; du(D_PD1, pdv);
        else d2 <= pq; pd2s <= pdv(7); pgot2 <= '1'; du(D_PD2, pdv); end if;
        pptr <= not pptr;
      end if;

      if go = '1' then
        -- ---- the memories' copies (loaded in the clock after the read) and the latches' debug values ----
        case rf_prev is
          when RF_RD_PITCH => du(D_PITCH, unsigned(rf_q));
          when RF_RD_CTRL  => ctrl <= unsigned(rf_q); du(D_CTRL, unsigned(rf_q));
          when RF_RD_WAVE  => wave <= unsigned(rf_q); du(D_WAVE, unsigned(rf_q));
          when RF_RD_RW0   => rw0 <= unsigned(rf_q); du(D_RW0, unsigned(rf_q));
                              rz0 <= b2s(rf_q(6 downto 0) = "0000000"); rd0 <= b2s(rf_q(6 downto 0) /= "0000000" and rf_q(7) = '1');
          when RF_RD_RW1   => rw1 <= unsigned(rf_q); du(D_RW1, unsigned(rf_q));
                              rz1 <= b2s(rf_q(6 downto 0) = "0000000"); rd1 <= b2s(rf_q(6 downto 0) /= "0000000" and rf_q(7) = '1');
          when RF_RD_TG    => du(D_TG, unsigned(rf_q));
          when RF_RD_SM0   => sm0 <= unsigned(rf_q(14 downto 0));
          when RF_RD_SM1   => sm1 <= unsigned(rf_q(14 downto 0));
          when RF_RD_SM2   => sm2 <= unsigned(rf_q(14 downto 0));
          when others => null;
        end case;
        case st_prev is
          when STR_PH => du(D_PH26, unsigned(st_q));
          when STR_V0 => du(D_V0, unsigned(st_q));
          when STR_V1 => du(D_V1, unsigned(st_q));
          when others => null;
        end case;
        case ls_prev is                              -- debug: the latch, one clock after the read
          when LS_1 => du(D_LS1, unsigned(rom_q(12 downto 0)));
          when LS_2 => du(D_LS2, unsigned(rom_q(12 downto 0)));
          when LS_3 => du(D_LS3, unsigned(rom_q(12 downto 0)));
          when LS_4 => du(D_LS4, unsigned(rom_q(12 downto 0)));
          when others => null;
        end case;
        case ls_prev2 is                             -- the copies: the output register, two clocks after the read
          when LS_1 => ls1c <= ls_q;
          when LS_3 => ls3c <= ls_q;
          when others => null;
        end case;
        case mul_prev is                             -- the product copies (read after the next product)
          when MUL_M2 => m2 <= prod_q;
          when MUL_M3 => m3 <= prod_q;
          when MUL_M4 => m4 <= prod_q;
          when others => null;
        end case;
        if pow_prev /= 0 then
          du(D_PWO, unsigned(rom_q(11 downto 0))); du(D_PWD, unsigned(rom_q(15 downto 12)));
        end if;
        rf_prev <= 0;
        if rfb_en = '1' and rfb_we = '0' then rf_prev <= f_rf; end if;
        st_prev <= f_str; ls_prev <= f_ls; ls_prev2 <= ls_prev; pow_prev <= f_pow; mul_prev <= 0;
        pwhi2 <= pwhi;
        pwi <= resize(shift_right(unsigned(rom_q(15 downto 12)) * pwlo, 3), 4);

        -- ---- exp ROM: the pipeline register (index -> ROM; low bits and shift kept) ----
        if f_pow /= 0 then
          pwlo <= pow_v(2 downto 0); pwhi <= pow_v(15 downto 12);
          du(D_PWLO, pow_v(2 downto 0)); du(D_PWHI, pow_v(15 downto 12));
        end if;

        -- ---- exp stage: p = powrom + (powdrom * low) >> 3, | 1000H, << shift, >> 9; the output inversion ----
        if f_exs /= 0 then
        x := resize(unsigned(rom_q2(11 downto 0)), 13) + resize(pwi, 13);
        x(12) := '1';
        y28 := shift_left(resize(x, 28), to_integer(pwhi2));
        y := resize(y28(27 downto 9), 20);
        inv := false;
        case f_exs is
          when EXS_W1S => inv := (sflip xor fl(8)) = '1';
          when EXS_W2S => inv := zs = '0' and (sflip xor fl(9)) = '1';
          when EXS_W1P => inv := z1 = '0' and (sflip xor pd1s) = '1';
          when EXS_W2P => inv := z2 = '0' and (sflip xor pd2s) = '1';
          when others => null;
        end case;
        if inv then y := not y; end if;
        case f_exs is
          when EXS_PH  => pph <= y(18 downto 0); du(D_PPH, y(18 downto 0));
          when EXS_R0  => pr0 <= y(18 downto 0); du(D_PR0, y(18 downto 0));
          when EXS_R1  => pr1 <= y(18 downto 0); du(D_PR1, y(18 downto 0));
          when EXS_P1  => p1 <= y(18 downto 0); du(D_P1, y(18 downto 0));
          when EXS_P2  => t21u <= y(18 downto 0); du(D_T21, y(18 downto 4));
          when EXS_W1S | EXS_W1P => w1 <= y; du(D_W1, y);
          when EXS_W2S | EXS_W2P => w2 <= y; du(D_W2, y);
          when others => null;
        end case;
        end if;

        -- ---- the multiplier: one 14 x 8 signed product ----
        if f_mul /= 0 then
        ma := (others => '0'); mb := (others => '0');
        case md.a is
          when 1 => ma := phase(18) & phase(18) & phase(17 downto 6);        -- M2, M3
          when 2 => ma := l2(16 downto 3);                                   -- M4, M5
          when 3 => ma := t45;
          when 4 => ma := w1(19 downto 6);
          when 5 => ma := w2(19 downto 6);
          when 6 => ma := rs;                                                -- OT5, OT6
          when 7 => if ring_on then ma := oor(13 downto 0); else ma := pre(13 downto 0); end if;   -- PAN
          when others => null;
        end case;
        case md.b is
          when 1 => mb := "0" & p1(10 downto 4);                             -- M2, M4
          when 2 => mb := "0" & p1(17 downto 11);                            -- M3, M5
          when 3 => mb := t44;
          when 4 => mb := "0" & not phase(7 downto 1);                       -- O1
          when 5 => mb := "0" & phase(7 downto 1);                           -- O2
          when 6 => mb := pre(13) & pre(13 downto 7);                        -- OT5
          when 7 =>                                                          -- OT6 (md.c) or PAN
            if md.c = '1' then mb := "0" & pre(6 downto 0); else
            pan1 := (others => '0');
            if ctrl(2) = '1' then pan1 := pan1 or "1001001"; end if;
            if ctrl(1) = '1' then pan1 := pan1 or "0100100"; end if;
            if ctrl(0) = '1' then pan1 := pan1 or "0010010"; end if;
            mb := "0" & pan1; end if;
          when others => null;
        end case;
        prod := unsigned(signed(ma) * signed(mb));
        if (f_mul /= MUL_OT5 and f_mul /= MUL_OT6) or ring_on then
          prod_q <= prod; mul_prev <= f_mul;
        end if;
        case f_mul is
          when MUL_M2  => ds(D_M2, prod);
          when MUL_M3  => ds(D_M3, prod);
          when MUL_M4  => ds(D_M4, prod);
          when MUL_M5  => ds(D_M5, prod);
          when MUL_T42 => ds(D_T42, prod);
          when MUL_O1  => ds(D_O1, prod);
          when MUL_O2  => ds(D_O2, prod);
          when MUL_OT5 => if ring_on then ds(D_OT5, prod); end if;
          when MUL_OT6 => if ring_on then ds(D_OT6, prod); end if;
          when MUL_PAN => ds(D_OT1, prod);
          when others => null;
        end case;
        end if;

        -- ---- the adder. In the clock before an operation its operand registers XA, XB, XC are loaded through one
        -- multiplexer tree each (the next word's decode, ad); in the operation's clock a side whose micro-word bit FA / FB
        -- is set takes its late source instead (a value made in the clock before: the exp stage, the product register,
        -- the PCM words, the address glue); then the 27-bit sum, one result bus through the output function, loaded by
        -- the operation's destination ----
        if ad.asel /= 0 then
        c1 := sm0;
        if slot(1 downto 0) = "10" then c1 := sm1; elsif slot(1 downto 0) = "11" then c1 := sm2; end if;
        ch := to_integer(ctrl(4 downto 3));
        asrc := (others => (others => '0'));
        -- AS_ST
        if not (held and ad.ofn = OF_HELD) then asrc(AS_ST) := resize(unsigned(st_q2), 27); end if;
        -- AS_WAVEH
        asrc(AS_WAVEH) := resize(wave(15 downto 8) & "000000", 27);
        -- AS_WAVEL
        asrc(AS_WAVEL) := resize(wave(7 downto 0) & "000000", 27);
        -- AS_PH
        asrc(AS_PH) := resize(ph, 27);
        -- AS_T9
        asrc(AS_T9) := resize(t9, 27);
        -- AS_NV0H
        asrc(AS_NV0H) := resize(nv0(25 downto 12), 27);
        -- AS_NT5
        asrc(AS_NT5) := resize(not ("10" & t5c(13 downto 2)), 27);         -- ~T5
        -- AS_NV1H
        asrc(AS_NV1H) := resize(nv1(25 downto 12), 27);
        -- AS_RES
        t13 := "0" & ctrl(12 downto 8) & "00000000";       -- the resonance amount
        if ctrl(12 downto 8) /= 0 then t13(13) := '1'; end if;
        asrc(AS_RES) := resize(t13, 27);
        -- AS_NPH
        asrc(AS_NPH) := resize("1" & not phase(18 downto 3), 27);        -- + 10000H: bit 16 flips
        -- AS_T30
        asrc(AS_T30) := resize(t30, 27);
        -- AS_M2
        asrc(AS_M2) := resize(sx(m2(21 downto 8), 18), 27);
        -- AS_M4
        asrc(AS_M4) := resize(sx(prod_q(21 downto 8), 18), 27);          -- M4 (the product register)
        -- AS_L8
        if ctrl(6) = '1' then t13 := "1" & not ls1c; else t13 := (others => '1'); end if;
        asrc(AS_L8) := resize(t13, 27);
        -- AS_T50
        asrc(AS_T50) := resize(t50, 27);
        -- AS_T52
        asrc(AS_T52) := resize(t52, 27);
        -- AS_T34
        asrc(AS_T34) := resize(t34, 27);
        -- AS_T53
        asrc(AS_T53) := resize(t53, 27);
        -- AS_T46
        asrc(AS_T46) := resize(t46, 27);
        -- AS_W2
        asrc(AS_W2) := sx(w2(19 downto 5), 27);
        -- AS_PD1, AS_PD2: always late (below)
        -- AS_O1
        asrc(AS_O1) := sx(prod_q(21 downto 7), 27);                       -- O1 (the product register)
        -- AS_OT5
        asrc(AS_OT5) := sx(prod_q(21 downto 6), 27);                      -- OT5 (the product register)
        -- AS_ACCA
        asrc(AS_ACCA) := sx(acc(ch), 27);
        -- AS_ACCB
        asrc(AS_ACCB) := sx(acc(ch + 4), 27);
        -- AS_OUT
        if ring_on then asrc(AS_OUT) := sx(oor, 27); else asrc(AS_OUT) := sx(pre, 27); end if;
        -- AS_NC1
        asrc(AS_NC1) := resize(not c1(14 downto 1), 27);
        -- AS_C1
        asrc(AS_C1) := resize(c1, 27);
        xa <= asrc(ad.asel);                        -- one multiplexer tree on the registered select
        bsrc := (others => (others => '0'));
        -- BS_PPH
        if not held then bsrc(BS_PPH) := resize(pph, 27); end if;     -- held: the phase is 0
        -- BS_P0: the rate, inverted (down) or bit 3 off (hold)
        p := resize(pr0, 26);
        if rw0(6 downto 0) = 0 then p(3) := '0'; elsif rw0(7) = '1' then p := not p; end if;
        bsrc(BS_P0) := resize(p, 27);
        -- BS_P1: the rate, inverted (down) or bit 3 off (hold)
        p := resize(pr1, 26);
        if rw1(6 downto 0) = 0 then p(3) := '0'; elsif rw1(7) = '1' then p := not p; end if;
        bsrc(BS_P1) := resize(p, 27);
        -- BS_SM1
        bsrc(BS_SM1) := resize(sm1(14 downto 2) & "0", 27);
        -- BS_SM0
        bsrc(BS_SM0) := resize(sm0(14 downto 2) & "0", 27);
        -- BS_NV0H
        bsrc(BS_NV0H) := resize(nv0(25 downto 12), 27);
        -- BS_3FFE
        bsrc(BS_3FFE) := to_unsigned(16#3ffe#, 27);
        -- BS_T12
        bsrc(BS_T12) := resize(t12, 27);
        -- BS_T18
        if ctrl(5) = '1' and slot(0) = '1' then t18 := to_unsigned(16#7ffe#, 15); else t18 := sm2; end if;
        bsrc(BS_T18) := resize(t18(14 downto 2) & "0", 27);
        -- BS_NLS
        bsrc(BS_NLS) := resize("1" & not ls_q, 27);                     -- LS2
        -- BS_T21
        bsrc(BS_T21) := resize(t21u(18 downto 4), 27);
        -- BS_T31
        bsrc(BS_T31) := resize(t31 & "0", 27);
        -- BS_PRODM
        bsrc(BS_PRODM) := resize(prod_q(18 downto 1), 27);                -- M3, M5
        -- BS_T32
        bsrc(BS_T32) := resize(t32, 27);
        -- BS_T34
        bsrc(BS_T34) := resize(t34, 27);
        -- BS_T40
        t40 := (others => '0');
        if fl(1) = '0' or fl(0) = '0' then t40 := (not ls3c) & "0"; end if;
        if fl(2) = '1' then t40 := "1" & not ls3c; end if;
        if fl(3) = '1' then t40 := (others => '1'); end if;
        bsrc(BS_T40) := resize(t40, 27);
        -- BS_T55
        t55 := (others => '0');
        if not (fl(5) = '1' and fl(7) = '1') then t55 := t55 or ("1" & not ls_q); end if;
        if not (fl(0) = '1' and fl(1) = '1') then t55 := t55 or ("1" & not ls3c); end if;
        if (fl(2) = '1' and fl(4) = '1') or (fl(3) = '1' and fl(6) = '1') then t55 := (others => '1'); end if;
        bsrc(BS_T55) := resize(t55, 27);
        -- BS_T43
        t43 := "0000" & not prod_q(10 downto 1);                -- T42
        if prod_q(21 downto 15) = 0 then t43(13 downto 10) := not prod_q(14 downto 11); end if;
        bsrc(BS_T43) := resize(t43, 27);
        -- BS_T48
        t48 := (others => '0');
        if not (fl(7) = '1' and fl(5) = '1') then t48 := (not ls_q) & "0"; end if;
        if fl(4) = '1' then t48 := (others => '1'); end if;
        if fl(6) = '1' then t48 := "1" & not ls_q; end if;
        bsrc(BS_T48) := resize(t48, 27);
        -- BS_W1
        bsrc(BS_W1) := sx(w1(19 downto 6), 27);
        -- BS_T27
        bsrc(BS_T27) := resize(t27, 27);
        -- BS_T22
        bsrc(BS_T22) := resize(t22, 27);
        -- BS_PROD7
        bsrc(BS_PROD7) := sx(prod_q(21 downto 7), 27);                    -- O2, OT1
        -- BS_PROD13
        bsrc(BS_PROD13) := sx(prod_q(21 downto 13), 27);                  -- OT6
        -- BS_NPROD7
        bsrc(BS_NPROD7) := sx(not prod_q(21 downto 7), 27);               -- ~OT1
        -- BS_OT2
        bsrc(BS_OT2) := sx(ot2, 27);
        -- BS_TG
        bsrc(BS_TG) := resize(unsigned(rf_q(15 downto 3)) & "0", 27);  -- TG (the register file's latch)
        -- BS_SMT4
        t4 := x"00" & smt4r(13 downto 6);                         -- SMT4
        if smc = '0' then t4(15 downto 8) := x"FF"; end if;
        bsrc(BS_SMT4) := resize(t4, 27);
        xb <= bsrc(ad.bsel);                        -- one multiplexer tree on the registered select
        -- the late selects of the next operation, gated by its micro-word bits FA / FB (the word in wn)
        fa := wn(F_FA_LO) = '1'; fb := wn(F_FB_LO) = '1';
        la_x <= b2s(not fa);
        la_w2 <= b2s(fa and ad.asel = AS_W2); la_d1 <= b2s(fa and ad.asel = AS_PD1); la_d2 <= b2s(fa and ad.asel = AS_PD2);
        la_ph <= b2s(fa and ad.asel = AS_PH);
        lb_x <= b2s(not fb);
        lb_pph <= b2s(fb and ad.bsel = BS_PPH and not held);   -- held: the phase operand is 0
        lb_pr0 <= b2s(fb and ad.bsel = BS_P0); lb_pr1 <= b2s(fb and ad.bsel = BS_P1);
        lb_t21 <= b2s(fb and ad.bsel = BS_T21);
        lb_pm <= b2s(fb and ad.bsel = BS_PRODM); lb_p13 <= b2s(fb and ad.bsel = BS_PROD13);
        lb_p7 <= b2s(fb and (ad.bsel = BS_PROD7 or ad.bsel = BS_NPROD7));
        lb_invq <= b2s(fb and ad.bsel = BS_NPROD7);
        lb_invp <= b2s(fb and ((ad.bsel = BS_P0 and rd0 = '1') or (ad.bsel = BS_P1 and rd1 = '1')));   -- the rate going down
        lb_clr3 <= b2s(fb and ((ad.bsel = BS_P0 and rz0 = '1') or (ad.bsel = BS_P1 and rz1 = '1'))); -- speed 0: bit 3 off
        case ad.csel is
          when CS_1 => xc <= '1';
          when CS_W1 => xc <= w1(5);
          when CS_SMC => xc <= smc;
          when others => xc <= '0';
        end case;
        end if;

        if f_add /= 0 then
        ch := to_integer(ctrl(4 downto 3));
        -- the operands: one-hot AND-OR of the operand register and the late sources (selects registered, FA / FB in them)
        a := (xa and (26 downto 0 => la_x)) or
             (sx(w2(19 downto 5), 27) and (26 downto 0 => la_w2)) or (resize(d1, 27) and (26 downto 0 => la_d1)) or
             (resize(d2, 27) and (26 downto 0 => la_d2)) or (resize(ph, 27) and (26 downto 0 => la_ph));
        b := (xb and (26 downto 0 => lb_x)) or
             (resize(pph, 27) and (26 downto 0 => lb_pph)) or (resize(pr0, 27) and (26 downto 0 => lb_pr0)) or
               (resize(pr1, 27) and (26 downto 0 => lb_pr1)) or (resize(t21u(18 downto 4), 27) and (26 downto 0 => lb_t21)) or
               (resize(prod_q(18 downto 1), 27) and (26 downto 0 => lb_pm)) or
               (sx(prod_q(21 downto 7), 27) and (26 downto 0 => lb_p7)) or
               (sx(prod_q(21 downto 13), 27) and (26 downto 0 => lb_p13));
        if lb_clr3 = '1' then b(3) := '0'; end if;                            -- the rate with speed 0
        b(25 downto 0) := b(25 downto 0) xor (25 downto 0 => lb_invp);        -- the rate going down
        b := b xor (26 downto 0 => lb_invq);                                  -- ~OT1
        cin(0) := xc;
        if adc.csel = CS_P6 then cin(0) := prod_q(6); elsif adc.csel = CS_NP6 then cin(0) := not prod_q(6); end if;
        s := a + b + cin;
        -- the output function: one result bus
        res := s(25 downto 0);                               -- raw (OF_HELD: raw, the operands were gated)
        case adc.ofn is
          when OF_CLA   => res := resize(clamp_a(s(14 downto 0)), 26);
          when OF_FLOOR => res := resize(floor0(s(14 downto 0)), 26);
          when others => null;
        end case;
        case f_add is
          when ADD_PHASE => phase <= res; du(D_PHASE, res);
          when ADD_R0 => nv0 <= res; rc0 <= s(26);           -- the raw sum (the ramp test: next clock, rt)
          when ADD_R1 => nv1 <= res; rc1 <= s(26);
          when ADD_T9 => t9 <= res(13 downto 0); du(D_T9, res(13 downto 0));
          when ADD_T5 => t5c <= res(13 downto 0); du(D_T5, "10" & res(13 downto 2));
          when ADD_PH2 => ph2 <= res(17 downto 0); du(D_PH2, res(17 downto 0));
          when ADD_T12 =>                                     -- T12 and T31: their own output logic (not the bus)
            t31v := s(12 downto 0);
            if s(13) = '1' or s(14) = '1' then t31v := (others => '1'); end if;
            t12v := s(12 downto 0);
            if s(14) = '1' or s(13 downto 10) = "1111" then t12v := to_unsigned(16#1bff#, 13); end if;
            if s(14) = '0' and s(13) = '0' then t12v := (others => '0'); end if;
            t12 <= "1" & t12v; t31 <= t31v; du(D_T12, "1" & t12v); du(D_T31, t31v);
          when ADD_T27 => t27 <= res(13 downto 0); du(D_T27, res(13 downto 0));
          when ADD_T14 => t14c <= s(14); du(D_T14C, s(14 downto 14));
          when ADD_T22 => t22 <= res(13 downto 0); du(D_T22, res(13 downto 0));
          when ADD_T30 => t30 <= res(13 downto 0); du(D_T30, res(13 downto 0));
          when ADD_T50 => t50 <= res(13 downto 0); du(D_T50, res(13 downto 0));
          when ADD_L2 => l2 <= res(16 downto 0); du(D_L2, res(16 downto 0));
          when ADD_T32 => t32 <= res(13 downto 0); du(D_T32, res(13 downto 0));
          when ADD_L3 =>
            l3 <= res(18 downto 0); l3c <= s(16) xor a(16) xor b(16);
            du(D_L3, res(18 downto 0)); dub(D_L3C, (s(16) xor a(16) xor b(16)));
          when ADD_L4 =>
            l4 <= res(18 downto 0); l4c <= s(16) xor a(16) xor b(16);
            du(D_L4, res(18 downto 0)); dub(D_L4C, (s(16) xor a(16) xor b(16)));
          when ADD_T34 => t34 <= res(13 downto 0); du(D_T34, res(13 downto 0));
          when ADD_T52 => t52 <= res(13 downto 0); du(D_T52, res(13 downto 0));
          when ADD_T53 => t53 <= res(13 downto 0); du(D_T53, res(13 downto 0));
          when ADD_T56 => t56 <= res(13 downto 0); du(D_T56, res(13 downto 0));
          when ADD_T46 => t46 <= res(13 downto 0); du(D_T46, res(13 downto 0));
          when ADD_T49 =>
            t49 <= res(13 downto 0); du(D_T49, res(13 downto 0));
            zs <= b2s(s(13 downto 11) = "000" or s(14) = '0');
            dub(D_ZS, b2s(s(13 downto 11) = "000" or s(14) = '0'));
          when ADD_PREW | ADD_PREI => pre <= res(15 downto 0); ds(D_PRE, res(15 downto 0));
          when ADD_T23 =>
            zero := (s(13 downto 11) = "000" or s(14) = '0') and ctrl(6) = '1';
            t24 <= res(13 downto 0); z1 <= b2s(zero); du(D_T24, res(13 downto 0)); dub(D_Z1, b2s(zero));
          when ADD_T25_I | ADD_T25_2 =>
            zero := s(13 downto 11) = "000" or s(14) = '0';
            t26 <= res(13 downto 0); z2 <= b2s(zero); du(D_T26, res(13 downto 0)); dub(D_Z2, b2s(zero));
          when ADD_OOR => if ring_on then oor <= res(15 downto 0); ds(D_OOR, res(15 downto 0)); end if;
          -- the ring bit on an even slot: the slot adds nothing (Nuked-MT32 5dc6688, not measured by us; README 4.2)
          when ADD_ACC_A =>                                    -- the raw sum, not the bus
            if not (ctrl(5) = '1' and slot(0) = '0') then acc(ch) <= s(20 downto 0); end if;
          when ADD_OT2 => ot2 <= res(16 downto 0); ds(D_OT2, res(16 downto 0));
          when ADD_ACC_B =>
            if ctrl(2 downto 0) /= "111" and not (ctrl(5) = '1' and slot(0) = '0') then acc(ch + 4) <= s(20 downto 0); end if;
          when ADD_SM3 =>
            if q_smu then
              smt4r <= res(13 downto 0); smc <= s(14); du(D_SMC, s(14 downto 14));
              t4 := x"00" & s(13 downto 6);
              if s(14) = '0' then t4(15 downto 8) := x"FF"; end if;
              du(D_SMT4, t4);
            end if;
          when ADD_SM5 => if q_smu then smt5 <= res(14 downto 0); du(D_SMT5, res(14 downto 0)); end if;
          when others => null;
        end case;
        end if;

        -- ---- the ramp test (field rt): the target compare, stop, status, snap, hold, the 1C3 level; one per ramp, each
        -- on its own registers (the field only loads the result) ----
        for r in 0 to 1 loop
          if r = 0 then rw := resize(rw0, 26); s := rc0 & nv0; else rw := resize(rw1, 26); s := rc1 & nv1; end if;
          dest := rw(15 downto 8);
          zero := rw(6 downto 0) = 0;
          neg := not zero and rw(7) = '1';                -- bit 25 of the (inverted) rate
          cmp := s(25 downto 18) >= dest;
          if neg then stop := s(26) = '0' or not cmp; else stop := s(26) = '1' or cmp; end if;
          status := not held and not zero and stop;
          nv := (others => '0');
          nv(15 downto 0) := s(15 downto 0);
          if not status and not held then nv(25 downto 16) := s(25 downto 16); end if;
          if r = 1 and held then nv(25 downto 22) := nv(25 downto 22) or cr3(7 downto 4); end if;
          if status then nv(25 downto 18) := nv(25 downto 18) or dest; nv(15 downto 0) := (others => '0'); end if;
          if r = 0 and f_rt = RT_R0 then
            nv0 <= nv; st0 <= b2s(status); du(D_NV0, nv); dub(D_ST0, b2s(status));
          elsif r = 1 and f_rt = RT_R1 then
            nv1 <= nv; st1 <= b2s(status); du(D_NV1, nv); dub(D_ST1, b2s(status));
          end if;
        end loop;

        -- ---- glue ----
        case f_gl is
          when GL_DEC =>
            w49 := cr0(2 * to_integer(slot(4 downto 3)) + 1) = '1';
            w50 := cr0(2 * to_integer(slot(4 downto 3))) = '1';
            w51 := true; w52 := true; w53 := true;
            case to_integer(cr1(5 downto 4)) is
              when 0 => w51 := not w50; w52 := not w49; w53 := true;
              when 1 => w51 := cr1(2) = '0'; w52 := cr1(3) = '0'; w53 := slot(4 downto 3) = "00";
              when 2 => w51 := cr1(2) = '0'; w52 := cr1(3) = '0'; w53 := slot(3) = '0';
              when others => w51 := cr1(2) = '1'; w52 := (cr1(2) xor cr1(3)) = '0'; w53 := slot(4) = '0';
            end case;
            w47 := cr1(3 downto 2);
            if w53 then w47 := "11"; end if;
            if w49 then w48 := "00"; else w48 := w47 xor "11"; end if;
            w65 := slot(1) = '1' or slot(0) = '1';
            w66 := slot(2) = '1' or slot(1) = '1' or slot(0) = '1';
            w64 := not ((w65 and w47 = "10") or w47 = "11" or (slot(0) = '1' and w47 = "01"));
            w71 := w51 and not w52; w72 := not w51 and w52; w73 := not w51 and not w52;
            w70 := not ((w72 and slot(0) = '1') or (w71 and w65) or (w73 and w66));
            w63 := not ((w64 and not w53) or (w70 and w53));
            rcen <= b2s(not w63); rcsel <= w48;
            dub(D_RCEN, b2s(not w63)); du(D_RCSEL, w48);
            sv := slot + 2;
            w60 := sv(4 downto 1) /= 0; w61 := sv(4) = '0' or sv(3 downto 1) = "000";
            w59 := not ((w60 and w61) or cr1(5) = '0' or cr1(4) = '0');
            w62 := (sv(2) xor sv(1)) = '1';
            sflip <= b2s(not ((w59 or w62) and (not w59 or sv(1) = '1')));
            dub(D_SFLIP, b2s(not ((w59 or w62) and (not w59 or sv(1) = '1'))));
          when GL_RST =>                             -- PITCH from the register file's latch
            if rcen = '1' then
              case to_integer(rcsel) is
                when 0 => rbit := b2s(rf_q(15 downto 12) = "1111");
                when 1 => rbit := w46(1);
                when 2 => rbit := w46(3);
                when others => rbit := w46(7);
              end case;
              w46 <= w46(6 downto 0) & rbit;
            end if;
          when GL_INT_R0 | GL_INT_R1 | GL_INT_E1 | GL_INT_E2 =>
            case f_gl is
              when GL_INT_R0 => flag := st0 = '1'; iv := "110" & slot;
              when GL_INT_R1 => flag := st1 = '1'; iv := "111" & slot;
              when GL_INT_E1 => flag := end1 = '1'; iv := "010" & (slot + 1);
              when others    => flag := end2 = '1'; iv := "011" & (slot + 1);
            end case;
            if flag and (intf = '0' or cpu_clr = '1') then intf <= '1'; intv <= iv; end if;   -- a clear in this clock: before
          when GL_PCMA =>
            phv := phase(25 downto 8);
            m := w271_of(ctrl(15 downto 12));
            bb := wave(15 downto 8);
            flag := (phv(17 downto 11) and m) /= 0 and ctrl(15) = '0';
            wa := (others => '0');
            wa(11 downto 1) := phv(10 downto 0);
            wa(18 downto 12) := (m and bb(6 downto 0)) or ((not m) and phv(17 downto 11));
            wa(19) := bb(7);
            ph <= phv; end1 <= b2s(flag); pa <= wa(19 downto 1);
            du(D_PH, phv); dub(D_END1, b2s(flag)); du(D_WA1, wa);
            pgot1 <= '0'; pgot2 <= '0'; pptr <= '0'; preq2 <= '0';
          when GL_PCMB_I | GL_PCMB_2 =>
            if f_gl = GL_PCMB_I then
              phv := ph2; m := w271_of(ctrl(15 downto 12)); flag := ctrl(15) = '1'; bb := wave(15 downto 8);
            else
              phv := ph; m := w271_of(ctrl(11 downto 8)); flag := ctrl(11) = '1'; bb := wave(7 downto 0);
            end if;
            flag := (phv(17 downto 11) and m) /= 0 and not flag;
            wa := (others => '0');
            wa(11 downto 1) := phv(10 downto 0);
            wa(18 downto 12) := (m and bb(6 downto 0)) or ((not m) and phv(17 downto 11));
            wa(19) := bb(7);
            end2 <= b2s(flag); pa <= wa(19 downto 1);
            dub(D_END2, b2s(flag)); du(D_WA2, wa);
          when GL_FL =>
            l3s := l3; l4s := l4;
            w403 := not (l3c = '1' or l3s(15 downto 10) /= 0 or m3(20 downto 17) /= 0);
            w408 := not (l3c = '0' and not ((m3(20) xor m2(21)) = '1')) and m3(20 downto 17) = "1111"
                    and l3s(15 downto 10) = "111111";
            w404 := not (l4c = '1' or l4s(15 downto 10) /= 0 or prod_q(20 downto 17) /= 0);
            w409 := not (l4c = '0' and not ((prod_q(20) xor m4(21)) = '1')) and prod_q(20 downto 17) = "1111"
                    and l4s(15 downto 10) = "111111";
            w326 := l2(16) = '1';
            w417 := not (w326 or w403); w402 := not (not w326 and w403);
            w419 := not (w408 or not w326); w407 := not (w326 and w408);
            w418 := not (w326 or w404); w429 := not (not w326 and w404);
            w413 := not (not w326 or w409); w430 := not (w326 and w409);
            l1 := not phase(18 downto 3);
            ix1 := l1(15 downto 5);
            if ix1(9) = '1' then ix1(10) := not ix1(10); end if;
            ix1(9) := not ix1(9);
            if ctrl(6) = '0' then ix1(10) := '0'; end if;
            w467 := ix1(10) = '1';
            ix3 := l3s(11 downto 1); ix4 := l4s(11 downto 1);
            if ix3(9) = '1' then ix3(8 downto 0) := not ix3(8 downto 0); end if;
            if ix4(9) = '1' then ix4(8 downto 0) := not ix4(8 downto 0); end if;
            if w326 then w464 := w467 xor (ix4(10) = '0'); else w464 := w467 xor (ix3(10) = '0'); end if;
            sign1 := w467 xor w326; sign2 := not w464;
            flv := (0 => b2s(w402), 1 => b2s(w407), 2 => b2s(w417), 3 => b2s(w419), 4 => b2s(w418),
                    5 => b2s(w429), 6 => b2s(w413), 7 => b2s(w430), 8 => b2s(sign1), 9 => b2s(sign2));
            fl <= flv; du(D_FL, flv);
            t44v := RESROM(to_integer(ctrl(15 downto 13)));
            if w326 then t44v := not t44v; end if;
            t45v := (others => '0');
            if w326 then
              t45v(8 downto 0) := l4s(13 downto 5);
              w348 := resize(prod_q(21 downto 8), 16);                              -- M5
              w348(15 downto 14) := (others => prod_q(21));
              w352 := not ((w348(12) xor m4(21)) = '1');
              w353 := not (w352 and l4s(18) = '0');
              w354 := w353 and w348(11) = '1';
              if w354 then t45v(12 downto 9) := l4s(17 downto 14); end if;
              t45v(13) := '1';
            else
              t45v(8 downto 0) := l3s(13 downto 5);
              w348 := resize(m3(21 downto 8), 16);
              w355 := not (l3s(18) = '1' or m3(19) = '1');
              if w355 then t45v(12 downto 9) := l3s(17 downto 14); else t45v(12 downto 9) := "1111"; end if;
            end if;
            t45 <= t45v; t44 <= t44v; du(D_T45, t45v); du(D_T44, t44v);
          when GL_RG_R =>                            -- the partner's entry (RG_W: the write, ring_ram)
            rs <= unsigned(ring_rd); ds(D_RS, unsigned(ring_rd));
          when GL_PCMD1 | GL_PCMD2 =>
            -- the deadline (clock 80 / 81): the word is decoded here with 1C1 bit 6 and END as they stand in this clock,
            -- whenever the memory answered (an answer in this very clock is taken from the port); the reference decodes
            -- at ADD_T23 / ADD_T25 (collide_map's observers 80 / 81). No answer: the register keeps what it holds (the
            -- last decoded word; zero from configuration) and `late` is set (simulation only)
            pdv := unsigned(pcm_data);
            if f_gl = GL_PCMD1 then
              pq := d1; flag := end1 = '1'; got := pgot1 = '1';
              if pcm_valid = '1' and pptr = '0' then pq := pdv(14 downto 8) & pdv(6 downto 0); pd1s <= pdv(7); got := true; end if;
            else
              pq := d2; flag := end2 = '1'; got := pgot2 = '1';
              if pcm_valid = '1' and pptr = '1' then pq := pdv(14 downto 8) & pdv(6 downto 0); pd2s <= pdv(7); got := true; end if;
            end if;
            d := (others => '0');                    -- T23 / T25's A operand: END, 1C1 bit 6
            if not flag then
              if cr1(6) = '1' then d := pq(13) & pq(6 downto 0) & pq(12 downto 7);
              elsif pq(5 downto 0) /= 0 then d(13) := '1'; end if;
            end if;
            if not got then late <= '1';
            elsif f_gl = GL_PCMD1 then d1 <= d;
            else d2 <= d; end if;
          when GL_OUTL =>
            if q_last then
              words(0) <= sat16(acc(6)); words(1) <= sat16(acc(0));
              words(2) <= sat16(acc(2)); words(3) <= sat16(acc(4));
              for k in 0 to 7 loop dbg_acc(k) <= signed(acc(k)); end loop;
              acc <= (others => (others => '0'));
              bank <= not bank;
            end if;
          when others => null;
        end case;
        if f_pq = '1' then
          if preq2 = '0' then du(D_PA1, pa & "0"); else du(D_PA2, pa & "0"); end if;   -- debug: first or second request
          preq2 <= '1';
        end if;
        -- debug: the slot's state words, the ring stage, the accumulators at the frame end
        if st_we = '1' then dbg_st(to_integer(st_waddr(6 downto 5))) <= st_wdata; end if;
        if clk_n = 87 then dbg_ring <= b2s(ring_on); end if;
      end if;

      -- ---- control: counters and the micro-word (read one clock ahead) ----
      if ce = '1' then
        if frame_start = '1' then
          run <= '1'; clk_n <= (others => '0'); slot <= (others => '0');
          if cpu_clr = '0' then int_q <= not intf; end if;       -- a slot start: /INT shows INTF (a clear wins)
          uw <= UROM(0); wn <= UROM(1);                          -- words 0-4: the same in every class
          if SKIP then ra <= to_unsigned(NEXTC(1), 7); else ra <= to_unsigned(2, 7); end if;
          adc <= add_dec(fld(UROM(0), F_ADD_LO, F_ADD_W)); ad <= add_dec(fld(UROM(1), F_ADD_LO, F_ADD_W));
          md <= mul_dec(fld(UROM(0), F_MUL_LO, F_MUL_W));
        elsif run = '1' then
          if SKIP then nc := NEXTC(to_integer(clk_n));
          elsif clk_n = 95 then nc := 0;
          else nc := to_integer(clk_n) + 1; end if;
          clk_n <= to_unsigned(nc, 7);
          if nc = 0 then
            slot <= slot + 1;
            if cpu_clr = '0' then int_q <= not intf; end if;     -- a slot start: /INT shows INTF (a clear wins)
          end if;
          -- the word after next, at the read address ra (its own counter, two clocks ahead); the class: CTRL b7, b6,
          -- known from clock 3 = the read of word 5
          w := UROM(to_integer(cls & ra));
          if SKIP then ra <= to_unsigned(NEXTC(to_integer(ra)), 7);
          elsif ra = 95 then ra <= (others => '0'); else ra <= ra + 1; end if;
          uw <= wn; wn <= w;
          adc <= ad; ad <= add_dec(fld(w, F_ADD_LO, F_ADD_W)); md <= mul_dec(fld(wn, F_MUL_LO, F_MUL_W));
        end if;
      end if;

      if rst = '1' then
        uw <= (others => '0'); wn <= (others => '0'); ra <= (others => '0'); ad <= (0, 0, 0, 0); adc <= (0, 0, 0, 0); md <= (0, 0, '0'); clk_n <= to_unsigned(95, 7); slot <= (others => '1'); run <= '0';
        rf_prev <= 0; st_prev <= 0; ls_prev <= 0; ls_prev2 <= 0; pow_prev <= 0; mul_prev <= 0;
        cr0 <= (others => '0'); cr1 <= (others => '0'); cr3 <= (others => '0'); latch_l <= (others => '0');
        w46 <= (others => '0'); sm0 <= (others => '0'); sm1 <= (others => '0'); sm2 <= (others => '0');
        intf <= '0'; intv <= (others => '0'); bank <= '0'; int_q <= '1';
        acc <= (others => (others => '0')); words <= (others => (others => '0'));
        pptr <= '0'; pgot1 <= '0'; pgot2 <= '0'; late <= '0';
        dbg.r <= (others => (others => '0'));       -- debug only (the reference's temporaries start at 0)
      end if;
    end if;
  end process;

  cpu_dout <= std_logic_vector(intv) when cpu_addr(8 downto 6) /= "111" else x"FF";
  int_n    <= int_q;
  pcm_req  <= f_pq and go;
  pcm_addr <= pa;
  la_word  <= words;

  dbg.st <= dbg_st; dbg.ring <= dbg_ring; dbg.acc <= dbg_acc; dbg.pcm_late <= late;
  dbg.w46 <= w46; dbg.sm0 <= sm0; dbg.sm1 <= sm1; dbg.sm2 <= sm2; dbg.intf <= intf; dbg.intv <= intv;
  dbg.slot <= slot; dbg.clk_n <= clk_n; dbg.run <= run;
end architecture;
