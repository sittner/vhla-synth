-- Copyright (C) 2026 Sascha Ittner
-- Copyright (C) 2024, 2025 nukeykt (Nuked-MT32: the arithmetic is transcribed from its la32.cpp)
-- SPDX-License-Identifier: GPL-2.0-or-later
-- The LA32 core's control ROM, register allocation, debug indices and the exp / log-sine ROM (README 4.3 - 4.6).
-- A source of the design (committed), written by hdl/la32/tools/gen_ctl.py from model/tools/la32/la32sched.h and
-- model/emu/la32/la32_rom.h; the checks the core relies on ran when it was written (gen_ctl.py --report).
-- make check-la32-pkg requires this file to be what the generator gives, byte for byte. Do not edit it: change
-- the sources, then make write-chip-pkgs.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package la32_gen_pkg is
  constant UW_BITS : natural := 38;
  constant F_RF_LO : natural := 0;  constant F_RF_W : natural := 4;
  constant F_STR_LO : natural := 4;  constant F_STR_W : natural := 2;
  constant F_STW_LO : natural := 6;  constant F_STW_W : natural := 2;
  constant F_POW_LO : natural := 8;  constant F_POW_W : natural := 4;
  constant F_EXS_LO : natural := 12;  constant F_EXS_W : natural := 4;
  constant F_LS_LO : natural := 16;  constant F_LS_W : natural := 3;
  constant F_MUL_LO : natural := 19;  constant F_MUL_W : natural := 4;
  constant F_ADD_LO : natural := 23;  constant F_ADD_W : natural := 6;
  constant F_GL_LO : natural := 29;  constant F_GL_W : natural := 4;
  constant F_PQ_LO : natural := 33;  constant F_PQ_W : natural := 1;
  constant F_RT_LO : natural := 34;  constant F_RT_W : natural := 2;
  constant F_FA_LO : natural := 36;  constant F_FA_W : natural := 1;
  constant F_FB_LO : natural := 37;  constant F_FB_W : natural := 1;
  constant RF_RD_PITCH : natural := 1;
  constant RF_RD_CTRL : natural := 2;
  constant RF_RD_WAVE : natural := 3;
  constant RF_RD_RW0 : natural := 4;
  constant RF_RD_RW1 : natural := 5;
  constant RF_RD_TG : natural := 6;
  constant RF_WR_SM : natural := 7;
  constant RF_RD_SM0 : natural := 8;
  constant RF_RD_SM1 : natural := 9;
  constant RF_RD_SM2 : natural := 10;
  constant STR_PH : natural := 1;
  constant STR_V0 : natural := 2;
  constant STR_V1 : natural := 3;
  constant STW_PH : natural := 1;
  constant STW_R0 : natural := 2;
  constant STW_R1 : natural := 3;
  constant POW_PH : natural := 1;
  constant POW_R0 : natural := 2;
  constant POW_R1 : natural := 3;
  constant POW_P1 : natural := 4;
  constant POW_P2 : natural := 5;
  constant POW_W1S : natural := 6;
  constant POW_W2S : natural := 7;
  constant POW_W1P : natural := 8;
  constant POW_W2P : natural := 9;
  constant EXS_PH : natural := 1;
  constant EXS_R0 : natural := 2;
  constant EXS_R1 : natural := 3;
  constant EXS_P1 : natural := 4;
  constant EXS_P2 : natural := 5;
  constant EXS_W1S : natural := 6;
  constant EXS_W2S : natural := 7;
  constant EXS_W1P : natural := 8;
  constant EXS_W2P : natural := 9;
  constant LS_1 : natural := 1;
  constant LS_2 : natural := 2;
  constant LS_3 : natural := 3;
  constant LS_4 : natural := 4;
  constant MUL_M2 : natural := 1;
  constant MUL_M3 : natural := 2;
  constant MUL_M4 : natural := 3;
  constant MUL_M5 : natural := 4;
  constant MUL_T42 : natural := 5;
  constant MUL_O1 : natural := 6;
  constant MUL_O2 : natural := 7;
  constant MUL_OT5 : natural := 8;
  constant MUL_OT6 : natural := 9;
  constant MUL_PAN : natural := 10;
  constant ADD_PHASE : natural := 1;
  constant ADD_R0 : natural := 2;
  constant ADD_R1 : natural := 3;
  constant ADD_T9 : natural := 4;
  constant ADD_T5 : natural := 5;
  constant ADD_PH2 : natural := 6;
  constant ADD_T12 : natural := 7;
  constant ADD_T27 : natural := 8;
  constant ADD_T14 : natural := 9;
  constant ADD_T22 : natural := 10;
  constant ADD_T30 : natural := 11;
  constant ADD_T50 : natural := 12;
  constant ADD_L2 : natural := 13;
  constant ADD_T32 : natural := 14;
  constant ADD_L3 : natural := 15;
  constant ADD_L4 : natural := 16;
  constant ADD_T34 : natural := 17;
  constant ADD_T52 : natural := 18;
  constant ADD_T53 : natural := 19;
  constant ADD_T56 : natural := 20;
  constant ADD_T46 : natural := 21;
  constant ADD_T49 : natural := 22;
  constant ADD_PREW : natural := 23;
  constant ADD_T23 : natural := 24;
  constant ADD_T25_I : natural := 25;
  constant ADD_T25_2 : natural := 26;
  constant ADD_PREI : natural := 27;
  constant ADD_OOR : natural := 28;
  constant ADD_ACC_A : natural := 29;
  constant ADD_OT2 : natural := 30;
  constant ADD_ACC_B : natural := 31;
  constant ADD_SM3 : natural := 32;
  constant ADD_SM5 : natural := 33;
  constant GL_DEC : natural := 1;
  constant GL_RST : natural := 2;
  constant GL_PCMA : natural := 3;
  constant GL_PCMB_I : natural := 4;
  constant GL_PCMB_2 : natural := 5;
  constant GL_INT_R0 : natural := 6;
  constant GL_INT_R1 : natural := 7;
  constant GL_INT_E1 : natural := 8;
  constant GL_INT_E2 : natural := 9;
  constant GL_FL : natural := 10;
  constant GL_RG_R : natural := 11;
  constant GL_RG_W : natural := 12;
  constant GL_PCMD1 : natural := 13;
  constant GL_PCMD2 : natural := 14;
  constant GL_OUTL : natural := 15;
  constant PQ_PCMQ1 : natural := 1;
  constant RT_R0 : natural := 1;
  constant RT_R1 : natural := 2;
  subtype uw_t is std_logic_vector(UW_BITS - 1 downto 0);
  type urom_t is array (0 to 511) of uw_t;          -- address = class (2 bits) & clock (7 bits)
  constant UROM : urom_t := (
    0 => "00000000100000000000000000000000000001",
    1 => "00000001000000000000000000000100010010",
    2 => "00000000000000000000000000000000000011",
    3 => "00000000000000000000000001000000000100",
    4 => "10000000000000100000000000001000100101",
    5 => "00000000000010000000000000001101110000",
    6 => "00000000000010100000000010000000000000",
    7 => "10000000000001000000000011000000000000",
    8 => "10010000000001100000000000000000000000",
    9 => "00100011000000000000000000000010000000",
    10 => "00000011100011100000000000000011000000",
    11 => "00000000000101100000000000010000000000",
    12 => "00000000000100100000100000000000000000",
    13 => "00000000000111000000000100010100000000",
    14 => "00000000000000000010010000000000000000",
    15 => "00000000000110000100000101000000000000",
    16 => "10000000000110100000000000000000000000",
    17 => "00000000000111100110000000000000000000",
    18 => "00000000001000101000110000000000000000",
    19 => "10000000001000000000000000000000000000",
    20 => "00000101001001000001000000000000000000",
    21 => "00000000000000001010000000000000000000",
    22 => "00000000001001100000000000000000000000",
    23 => "00000000001010000000000000000000000000",
    24 => "00000000001010100000000000011000000000",
    26 => "00000000001011000000000110000000000000",
    27 => "00000000000000000000000000011100000000",
    29 => "00000000000000000000000111000000000000",
    30 => "01000000001011100000000000000000000000",
    59 => "00000000000000000000000000000000000110",
    61 => "00000000010000000000000000000000000000",
    63 => "00000000010000100000000000000000000000",
    64 => "00000000000000000000000000000000000111",
    65 => "00000000000000000000000000000000001000",
    66 => "00000000000000000000000000000000001001",
    67 => "00000000000000000000000000000000001010",
    87 => "00000101100000000000000000000000000000",
    88 => "00000110000000010000000000000000000000",
    89 => "00000000000000010010000000000000000000",
    90 => "10000000001110000000000000000000000000",
    91 => "00000000000000010100000000000000000000",
    92 => "10000000001111000000000000000000000000",
    93 => "00000000001110100000000000000000000000",
    94 => "00000000001111100000000000000000000000",
    95 => "00000111100000000000000000000000000000",
    128 => "00000000100000000000000000000000000001",
    129 => "00000001000000000000000000000100010010",
    130 => "00000000000000000000000000000000000011",
    131 => "00000000000000000000000001000000000100",
    132 => "10000000000000100000000000001000100101",
    133 => "00000001100000000000000000001101110000",
    134 => "01001000000011000000000010000000000000",
    135 => "10000010000001000000000011000000000000",
    136 => "10011000000001100000000000000000000000",
    137 => "00100011000000000000000000000010000000",
    138 => "00000011100100000000000000000011000000",
    139 => "00000100000101000000000000000000000000",
    140 => "00000100100000000000000000000000000000",
    187 => "00000000000000000000000000000000000110",
    189 => "00000000010000000000000000000000000000",
    191 => "00000000010000100000000000000000000000",
    192 => "00000000000000000000000000000000000111",
    193 => "00000000000000000000000000000000001000",
    194 => "00000000000000000000000000000000001001",
    195 => "00000000000000000000000000000000001010",
    208 => "00000110100000000000000000000000000000",
    209 => "01000111001100000000000000000000000000",
    210 => "01000000001100100000000000100000000000",
    211 => "00000000000000000000000000100100000000",
    212 => "00000000000000000000001000000000000000",
    213 => "00000000000000001100001001000000000000",
    214 => "00000000000000001110000000000000000000",
    215 => "10000101101101100000000000000000000000",
    216 => "00000110000000000000000000000000000000",
    219 => "00000000000000010100000000000000000000",
    220 => "10000000001111000000000000000000000000",
    221 => "00000000001110100000000000000000000000",
    222 => "00000000001111100000000000000000000000",
    223 => "00000111100000000000000000000000000000",
    256 => "00000000100000000000000000000000000001",
    257 => "00000001000000000000000000000100010010",
    258 => "00000000000000000000000000000000000011",
    259 => "00000000000000000000000001000000000100",
    260 => "10000000000000100000000000001000100101",
    261 => "00000001100000000000000000001101110000",
    262 => "00001000000000000000000010000000000000",
    263 => "10000010100001000000000011000000000000",
    264 => "10011000000001100000000000000000000000",
    265 => "00100011000000000000000000000010000000",
    266 => "00000011100100000000000000000011000000",
    267 => "00000100000101000000000000000000000000",
    268 => "00000100100000000000000000000000000000",
    315 => "00000000000000000000000000000000000110",
    317 => "00000000010000000000000000000000000000",
    319 => "00000000010000100000000000000000000000",
    320 => "00000000000000000000000000000000000111",
    321 => "00000000000000000000000000000000001000",
    322 => "00000000000000000000000000000000001001",
    323 => "00000000000000000000000000000000001010",
    336 => "00000110100000000000000000000000000000",
    337 => "01000111001100000000000000000000000000",
    338 => "01000000001101000000000000100000000000",
    339 => "00000000000000000000000000100100000000",
    340 => "00000000000000000000001000000000000000",
    341 => "00000000000000000000001001000000000000",
    342 => "01000000001011100000000000000000000000",
    343 => "00000101100000000000000000000000000000",
    344 => "00000110000000010000000000000000000000",
    345 => "00000000000000010010000000000000000000",
    346 => "10000000001110000000000000000000000000",
    347 => "00000000000000010100000000000000000000",
    348 => "10000000001111000000000000000000000000",
    349 => "00000000001110100000000000000000000000",
    350 => "00000000001111100000000000000000000000",
    351 => "00000111100000000000000000000000000000",
    others => (others => '0'));
  constant NA : natural := 6;    -- physical registers of group A, widths [26, 26, 26, 17, 14, 14]
  constant WA : natural := 26;
  constant NM : natural := 3;    -- physical registers of group M, widths [22, 22, 22]
  constant WM : natural := 22;
  constant NE : natural := 2;    -- physical registers of group E, widths [20, 20]
  constant WE : natural := 20;
  constant NL : natural := 1;    -- physical registers of group L, widths [13]
  constant WL : natural := 13;
  constant A_OOR : natural := 0;
  constant A_OT2 : natural := 0;
  constant A_PHASE : natural := 0;
  constant A_PRE : natural := 0;
  constant A_T46 : natural := 0;
  constant A_T49 : natural := 0;
  constant A_T52 : natural := 0;
  constant A_T53 : natural := 0;
  constant A_L3 : natural := 1;
  constant A_NV0 : natural := 1;
  constant A_PH2 : natural := 1;
  constant A_SMT4 : natural := 1;
  constant A_SMT5 : natural := 1;
  constant A_T12 : natural := 1;
  constant A_T24 : natural := 1;
  constant A_T26 : natural := 1;
  constant A_T56 : natural := 1;
  constant A_L4 : natural := 2;
  constant A_NV1 : natural := 2;
  constant A_T22 : natural := 2;
  constant A_T30 : natural := 2;
  constant A_T32 : natural := 2;
  constant A_L2 : natural := 3;
  constant A_T27 : natural := 3;
  constant A_T9 : natural := 3;
  constant A_T5 : natural := 4;
  constant A_T50 : natural := 4;
  constant A_T34 : natural := 5;
  constant E_P1 : natural := 0;
  constant E_PPH : natural := 0;
  constant E_PR0 : natural := 0;
  constant E_PR1 : natural := 0;
  constant E_W1 : natural := 0;
  constant E_T21 : natural := 1;
  constant E_W2 : natural := 1;
  constant L_LS1 : natural := 0;
  constant L_LS3 : natural := 0;
  constant M_M2 : natural := 0;
  constant M_M3 : natural := 1;
  constant M_M4 : natural := 2;
  constant NT : natural := 88;
  constant D_PITCH : natural := 0;
  constant D_CTRL : natural := 1;
  constant D_WAVE : natural := 2;
  constant D_RW0 : natural := 3;
  constant D_RW1 : natural := 4;
  constant D_PH26 : natural := 5;
  constant D_V0 : natural := 6;
  constant D_V1 : natural := 7;
  constant D_RCEN : natural := 8;
  constant D_RCSEL : natural := 9;
  constant D_SFLIP : natural := 10;
  constant D_PWO : natural := 11;
  constant D_PWD : natural := 12;
  constant D_PWLO : natural := 13;
  constant D_PWHI : natural := 14;
  constant D_PPH : natural := 15;
  constant D_PR0 : natural := 16;
  constant D_PR1 : natural := 17;
  constant D_PHASE : natural := 18;
  constant D_NV0 : natural := 19;
  constant D_ST0 : natural := 20;
  constant D_NV1 : natural := 21;
  constant D_ST1 : natural := 22;
  constant D_T5 : natural := 23;
  constant D_T9 : natural := 24;
  constant D_T12 : natural := 25;
  constant D_T31 : natural := 26;
  constant D_P1 : natural := 27;
  constant D_T14C : natural := 28;
  constant D_T21 : natural := 29;
  constant D_T30 : natural := 30;
  constant D_T32 : natural := 31;
  constant D_L2 : natural := 32;
  constant D_M2 : natural := 33;
  constant D_M3 : natural := 34;
  constant D_M4 : natural := 35;
  constant D_M5 : natural := 36;
  constant D_L3 : natural := 37;
  constant D_L3C : natural := 38;
  constant D_L4 : natural := 39;
  constant D_L4C : natural := 40;
  constant D_LS1 : natural := 41;
  constant D_LS2 : natural := 42;
  constant D_LS3 : natural := 43;
  constant D_LS4 : natural := 44;
  constant D_FL : natural := 45;
  constant D_T45 : natural := 46;
  constant D_T44 : natural := 47;
  constant D_T50 : natural := 48;
  constant D_T34 : natural := 49;
  constant D_T52 : natural := 50;
  constant D_T53 : natural := 51;
  constant D_T56 : natural := 52;
  constant D_T42 : natural := 53;
  constant D_T46 : natural := 54;
  constant D_T49 : natural := 55;
  constant D_ZS : natural := 56;
  constant D_W1 : natural := 57;
  constant D_W2 : natural := 58;
  constant D_PRE : natural := 59;
  constant D_PH : natural := 60;
  constant D_END1 : natural := 61;
  constant D_WA1 : natural := 62;
  constant D_PH2 : natural := 63;
  constant D_END2 : natural := 64;
  constant D_WA2 : natural := 65;
  constant D_PA1 : natural := 66;
  constant D_PA2 : natural := 67;
  constant D_T27 : natural := 68;
  constant D_T22 : natural := 69;
  constant D_PD1 : natural := 70;
  constant D_PD2 : natural := 71;
  constant D_T24 : natural := 72;
  constant D_Z1 : natural := 73;
  constant D_T26 : natural := 74;
  constant D_Z2 : natural := 75;
  constant D_O1 : natural := 76;
  constant D_O2 : natural := 77;
  constant D_RS : natural := 78;
  constant D_OT5 : natural := 79;
  constant D_OT6 : natural := 80;
  constant D_OOR : natural := 81;
  constant D_OT1 : natural := 82;
  constant D_OT2 : natural := 83;
  constant D_TG : natural := 84;
  constant D_SMT4 : natural := 85;
  constant D_SMC : natural := 86;
  constant D_SMT5 : natural := 87;
  type nat_array is array (natural range <>) of natural;
  constant DW : nat_array(0 to NT - 1) := (16, 16, 16, 16, 16, 26, 26, 26, 1, 2, 1, 12, 4, 3, 4, 19, 19, 19, 26, 26, 1, 26, 1, 14, 14, 14, 13, 19, 1, 15, 14, 14, 17, 22, 22, 22, 22, 19, 1, 19, 1, 13, 13, 13, 13, 12, 14, 8, 14, 14, 14, 14, 14, 22, 14, 14, 1, 20, 20, 16, 18, 1, 20, 18, 1, 20, 20, 20, 14, 14, 16, 16, 14, 1, 14, 1, 22, 22, 14, 22, 22, 16, 22, 17, 16, 16, 1, 15);
  type trom_t is array (0 to 1023) of std_logic_vector(15 downto 0);
  -- 0-511: powrom (bits 11-0) and powdrom (bits 15-12) at one address; 512-1023: the log-sine ROM (bits 12-0)
  constant TROM : trom_t := (
    x"6000", x"5006", x"600B", x"5011", x"6016", x"501C", x"6021", x"6027",
    x"502D", x"6032", x"5038", x"603D", x"6043", x"5049", x"604E", x"6054",
    x"505A", x"605F", x"6065", x"506B", x"6070", x"6076", x"607C", x"5082",
    x"6087", x"608D", x"5093", x"6098", x"609E", x"60A4", x"60AA", x"50B0",
    x"60B5", x"60BB", x"60C1", x"60C7", x"50CD", x"60D2", x"60D8", x"60DE",
    x"60E4", x"60EA", x"60F0", x"50F6", x"60FB", x"6101", x"6107", x"610D",
    x"6113", x"6119", x"611F", x"6125", x"612B", x"6131", x"6137", x"613D",
    x"6143", x"6149", x"614F", x"6155", x"615B", x"6161", x"6167", x"616D",
    x"6173", x"6179", x"617F", x"6185", x"618B", x"6191", x"6197", x"619D",
    x"61A3", x"71A9", x"61B0", x"61B6", x"61BC", x"61C2", x"61C8", x"71CE",
    x"61D5", x"61DB", x"61E1", x"61E7", x"71ED", x"61F4", x"61FA", x"6200",
    x"6206", x"720C", x"6213", x"6219", x"721F", x"6226", x"622C", x"6232",
    x"7238", x"623F", x"6245", x"724B", x"6252", x"7258", x"625F", x"6265",
    x"726B", x"6272", x"6278", x"727E", x"6285", x"728B", x"6292", x"7298",
    x"629F", x"72A5", x"62AC", x"62B2", x"72B8", x"62BF", x"72C5", x"72CC",
    x"62D3", x"72D9", x"62E0", x"72E6", x"62ED", x"72F3", x"62FA", x"7300",
    x"7307", x"630E", x"7314", x"631B", x"7321", x"7328", x"632F", x"7335",
    x"733C", x"6343", x"7349", x"7350", x"6357", x"735D", x"7364", x"736B",
    x"6372", x"7378", x"737F", x"7386", x"638D", x"7393", x"739A", x"73A1",
    x"73A8", x"63AF", x"73B5", x"73BC", x"73C3", x"73CA", x"73D1", x"73D8",
    x"73DF", x"63E6", x"73EC", x"73F3", x"73FA", x"7401", x"7408", x"740F",
    x"7416", x"741D", x"7424", x"742B", x"7432", x"7439", x"7440", x"7447",
    x"744E", x"7455", x"745C", x"7463", x"746A", x"7471", x"8478", x"7480",
    x"7487", x"748E", x"7495", x"749C", x"74A3", x"74AA", x"84B1", x"74B9",
    x"74C0", x"74C7", x"74CE", x"84D5", x"74DD", x"74E4", x"74EB", x"84F2",
    x"74FA", x"7501", x"8508", x"7510", x"7517", x"751E", x"8525", x"752D",
    x"8534", x"753C", x"7543", x"854A", x"7552", x"7559", x"8560", x"7568",
    x"856F", x"7577", x"857E", x"7586", x"858D", x"7595", x"859C", x"75A4",
    x"85AB", x"75B3", x"85BA", x"75C2", x"85C9", x"75D1", x"85D8", x"75E0",
    x"85E7", x"85EF", x"75F7", x"85FE", x"8606", x"760E", x"8615", x"761D",
    x"8624", x"862C", x"8634", x"763C", x"8643", x"864B", x"7653", x"865A",
    x"8662", x"866A", x"8672", x"767A", x"8681", x"8689", x"8691", x"8699",
    x"76A1", x"86A8", x"86B0", x"86B8", x"86C0", x"86C8", x"86D0", x"86D8",
    x"86E0", x"86E8", x"86F0", x"76F8", x"86FF", x"8707", x"870F", x"8717",
    x"871F", x"9727", x"8730", x"8738", x"8740", x"8748", x"8750", x"8758",
    x"8760", x"8768", x"8770", x"8778", x"9780", x"8789", x"8791", x"8799",
    x"87A1", x"87A9", x"97B1", x"87BA", x"87C2", x"87CA", x"97D2", x"87DB",
    x"87E3", x"97EB", x"87F4", x"87FC", x"8804", x"980C", x"8815", x"981D",
    x"8826", x"882E", x"9836", x"883F", x"9847", x"8850", x"8858", x"9860",
    x"8869", x"9871", x"887A", x"9882", x"888B", x"9893", x"889C", x"98A4",
    x"88AD", x"98B5", x"98BE", x"88C7", x"98CF", x"88D8", x"98E0", x"98E9",
    x"88F2", x"98FA", x"9903", x"890C", x"9914", x"991D", x"8926", x"992E",
    x"9937", x"9940", x"8949", x"9951", x"995A", x"9963", x"996C", x"9975",
    x"897E", x"9986", x"998F", x"9998", x"99A1", x"99AA", x"99B3", x"99BC",
    x"99C5", x"89CE", x"99D6", x"99DF", x"99E8", x"99F1", x"99FA", x"9A03",
    x"9A0C", x"9A15", x"AA1E", x"9A28", x"9A31", x"9A3A", x"9A43", x"9A4C",
    x"9A55", x"9A5E", x"9A67", x"AA70", x"9A7A", x"9A83", x"9A8C", x"9A95",
    x"AA9E", x"9AA8", x"9AB1", x"9ABA", x"AAC3", x"9ACD", x"9AD6", x"AADF",
    x"9AE9", x"9AF2", x"AAFB", x"9B05", x"9B0E", x"AB17", x"9B21", x"AB2A",
    x"9B34", x"AB3D", x"9B47", x"9B50", x"AB59", x"9B63", x"AB6C", x"9B76",
    x"AB7F", x"AB89", x"9B93", x"AB9C", x"9BA6", x"ABAF", x"9BB9", x"ABC2",
    x"ABCC", x"9BD6", x"ABDF", x"ABE9", x"9BF3", x"ABFC", x"AC06", x"AC10",
    x"9C1A", x"AC23", x"AC2D", x"AC37", x"9C41", x"AC4A", x"AC54", x"AC5E",
    x"AC68", x"AC72", x"AC7C", x"9C86", x"AC8F", x"AC99", x"ACA3", x"ACAD",
    x"ACB7", x"ACC1", x"ACCB", x"ACD5", x"ACDF", x"ACE9", x"ACF3", x"ACFD",
    x"AD07", x"AD11", x"AD1B", x"BD25", x"AD30", x"AD3A", x"AD44", x"AD4E",
    x"AD58", x"AD62", x"BD6C", x"AD77", x"AD81", x"AD8B", x"BD95", x"ADA0",
    x"ADAA", x"ADB4", x"BDBE", x"ADC9", x"ADD3", x"BDDD", x"ADE8", x"BDF2",
    x"ADFD", x"AE07", x"BE11", x"AE1C", x"BE26", x"AE31", x"BE3B", x"AE46",
    x"BE50", x"AE5B", x"BE65", x"AE70", x"BE7A", x"AE85", x"BE8F", x"BE9A",
    x"AEA5", x"BEAF", x"BEBA", x"AEC5", x"BECF", x"BEDA", x"AEE5", x"BEEF",
    x"BEFA", x"BF05", x"AF10", x"BF1A", x"BF25", x"BF30", x"BF3B", x"AF46",
    x"BF50", x"BF5B", x"BF66", x"BF71", x"BF7C", x"BF87", x"BF92", x"BF9D",
    x"BFA8", x"BFB3", x"BFBE", x"BFC9", x"BFD4", x"BFDF", x"BFEA", x"BFF5",
    x"1FFF", x"1F0E", x"1C1B", x"1A2A", x"18B7", x"178E", x"1698", x"15C4",
    x"150B", x"1467", x"13D3", x"134D", x"12D2", x"1260", x"11F7", x"1194",
    x"1138", x"10E1", x"108F", x"1041", x"0FF8", x"0FB1", x"0F6E", x"0F2E",
    x"0EF1", x"0EB6", x"0E7D", x"0E47", x"0E12", x"0DDF", x"0DAE", x"0D7E",
    x"0D50", x"0D24", x"0CF8", x"0CCE", x"0CA6", x"0C7E", x"0C57", x"0C31",
    x"0C0D", x"0BE9", x"0BC6", x"0BA4", x"0B82", x"0B62", x"0B42", x"0B23",
    x"0B04", x"0AE6", x"0AC9", x"0AAC", x"0A90", x"0A74", x"0A59", x"0A3F",
    x"0A24", x"0A0B", x"09F2", x"09D9", x"09C0", x"09A9", x"0991", x"097A",
    x"0963", x"094D", x"0937", x"0921", x"090B", x"08F6", x"08E2", x"08CD",
    x"08B9", x"08A5", x"0891", x"087E", x"086B", x"0858", x"0845", x"0833",
    x"0821", x"080F", x"07FE", x"07EC", x"07DB", x"07CA", x"07B9", x"07A9",
    x"0798", x"0788", x"0778", x"0768", x"0759", x"0749", x"073A", x"072B",
    x"071C", x"070D", x"06FE", x"06F0", x"06E2", x"06D4", x"06C6", x"06B8",
    x"06AA", x"069C", x"068F", x"0682", x"0674", x"0667", x"065A", x"064E",
    x"0641", x"0634", x"0628", x"061C", x"0610", x"0603", x"05F7", x"05EC",
    x"05E0", x"05D4", x"05C9", x"05BD", x"05B2", x"05A7", x"059C", x"0591",
    x"0586", x"057B", x"0570", x"0565", x"055B", x"0550", x"0546", x"053C",
    x"0531", x"0527", x"051D", x"0513", x"0509", x"04FF", x"04F6", x"04EC",
    x"04E2", x"04D9", x"04D0", x"04C6", x"04BD", x"04B4", x"04AB", x"04A1",
    x"0498", x"048F", x"0487", x"047E", x"0475", x"046C", x"0464", x"045B",
    x"0453", x"044A", x"0442", x"043A", x"0431", x"0429", x"0421", x"0419",
    x"0411", x"0409", x"0401", x"03F9", x"03F2", x"03EA", x"03E2", x"03DB",
    x"03D3", x"03CC", x"03C4", x"03BD", x"03B5", x"03AE", x"03A7", x"03A0",
    x"0398", x"0391", x"038A", x"0383", x"037C", x"0375", x"036F", x"0368",
    x"0361", x"035A", x"0353", x"034D", x"0346", x"0340", x"0339", x"0333",
    x"032C", x"0326", x"031F", x"0319", x"0313", x"030D", x"0306", x"0300",
    x"02FA", x"02F4", x"02EE", x"02E8", x"02E2", x"02DC", x"02D6", x"02D1",
    x"02CB", x"02C5", x"02BF", x"02BA", x"02B4", x"02AE", x"02A9", x"02A3",
    x"029E", x"0298", x"0293", x"028D", x"0288", x"0282", x"027D", x"0278",
    x"0273", x"026D", x"0268", x"0263", x"025E", x"0259", x"0254", x"024F",
    x"024A", x"0245", x"0240", x"023B", x"0236", x"0231", x"022C", x"0228",
    x"0223", x"021E", x"0219", x"0215", x"0210", x"020B", x"0207", x"0202",
    x"01FE", x"01F9", x"01F5", x"01F0", x"01EC", x"01E7", x"01E3", x"01DF",
    x"01DA", x"01D6", x"01D2", x"01CE", x"01C9", x"01C5", x"01C1", x"01BD",
    x"01B9", x"01B5", x"01B1", x"01AD", x"01A9", x"01A5", x"01A1", x"019D",
    x"0199", x"0195", x"0191", x"018D", x"018A", x"0186", x"0182", x"017E",
    x"017A", x"0177", x"0173", x"016F", x"016C", x"0168", x"0165", x"0161",
    x"015E", x"015A", x"0157", x"0153", x"0150", x"014C", x"0149", x"0145",
    x"0142", x"013F", x"013B", x"0138", x"0135", x"0132", x"012E", x"012B",
    x"0128", x"0125", x"0122", x"011E", x"011B", x"0118", x"0115", x"0112",
    x"010F", x"010C", x"0109", x"0106", x"0103", x"0100", x"00FD", x"00FB",
    x"00F8", x"00F5", x"00F2", x"00EF", x"00EC", x"00EA", x"00E7", x"00E4",
    x"00E1", x"00DF", x"00DC", x"00D9", x"00D7", x"00D4", x"00D1", x"00CF",
    x"00CC", x"00CA", x"00C7", x"00C5", x"00C2", x"00C0", x"00BD", x"00BB",
    x"00B8", x"00B6", x"00B4", x"00B1", x"00AF", x"00AD", x"00AA", x"00A8",
    x"00A6", x"00A3", x"00A1", x"009F", x"009D", x"009B", x"0098", x"0096",
    x"0094", x"0092", x"0090", x"008E", x"008C", x"008A", x"0088", x"0086",
    x"0084", x"0082", x"0080", x"007E", x"007C", x"007A", x"0078", x"0076",
    x"0074", x"0072", x"0070", x"006E", x"006D", x"006B", x"0069", x"0067",
    x"0066", x"0064", x"0062", x"0060", x"005F", x"005D", x"005B", x"005A",
    x"0058", x"0057", x"0055", x"0053", x"0052", x"0050", x"004F", x"004D",
    x"004C", x"004A", x"0049", x"0047", x"0046", x"0045", x"0043", x"0042",
    x"0040", x"003F", x"003E", x"003C", x"003B", x"003A", x"0038", x"0037",
    x"0036", x"0035", x"0033", x"0032", x"0031", x"0030", x"002F", x"002E",
    x"002C", x"002B", x"002A", x"0029", x"0028", x"0027", x"0026", x"0025",
    x"0024", x"0023", x"0022", x"0021", x"0020", x"001F", x"001E", x"001D",
    x"001C", x"001B", x"001A", x"001A", x"0019", x"0018", x"0017", x"0016",
    x"0016", x"0015", x"0014", x"0013", x"0013", x"0012", x"0011", x"0010",
    x"0010", x"000F", x"000E", x"000E", x"000D", x"000D", x"000C", x"000B",
    x"000B", x"000A", x"000A", x"0009", x"0009", x"0008", x"0008", x"0007",
    x"0007", x"0006", x"0006", x"0006", x"0005", x"0005", x"0005", x"0004",
    x"0004", x"0004", x"0003", x"0003", x"0003", x"0002", x"0002", x"0002",
    x"0002", x"0001", x"0001", x"0001", x"0001", x"0001", x"0001", x"0001",
    x"0000", x"0000", x"0000", x"0000", x"0000", x"0000", x"0000", x"0000");
  -- the next clock whose word is not empty in some class (the core's test generic SKIP; README workaround 1)
  constant NEXTC : nat_array(0 to 95) := (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 59, 60, 61, 62, 63, 64, 65, 66, 67, 80, 80, 80, 80, 80, 80, 80, 80, 80, 80, 80, 80, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 0);
  type res_t is array (0 to 7) of unsigned(7 downto 0);
  constant RESROM : res_t := (x"7F", x"40", x"30", x"20", x"14", x"0C", x"08", x"04");
end package;
