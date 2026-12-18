/* Copyright (C) 2026 Sascha Ittner */
/* Copyright (C) 2024, 2025 nukeykt (Nuked-MT32: the arithmetic is transcribed from its la32.cpp) */
/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * The LA32 as a scheduled machine: the cycle table of docs/la32_registers.md ("The machine of our own") executed literally.
 *
 * The arithmetic is a transcription of model/emu/la32/la32.cpp (Nuked-MT32, Copyright (C) 2024, 2025 nukeykt, with the
 * D-550 bench fixes), so this file is under the same licence: GNU General Public License version 2 or later.
 *
 * What it is: one slot = 96 clocks. Every operation is one entry of TABLE (clock, operation, condition); an operation uses
 * the resources it declares (one ROM, the multiplier, the adder, a memory port ...) and reads / writes only the named
 * registers it declares. Nothing is computed outside the table: the slot loop only runs the clocks. In clock k an operation
 * sees the registers as they were at the end of clock k - 1 (the operations of one clock are executed in table order, and
 * table_check() refuses a table in which an operation reads a register that an earlier operation of the same clock wrote).
 *
 *   table_check()   every slot type: each resource at most once per clock; every temporary read was written in an earlier
 *                   clock of the same slot; no operation depends on the slot type before CTRL is read
 *   LA32SCHED_CHECK=1   every register access and resource use of an operation against its declaration, every written
 *                   value against the register's width (slow; for the check scripts)
 *   LA32SCHED_FAULT=rom|ring   planted faults for the check: one log-sine ROM entry wrong; the ring operand taken from this
 *                   frame's bank (one slot old instead of one frame, Nuked's original)
 *   LA32_DUMP=FILE[:FROM:COUNT[:regs]]   per slot: frame, slot, the slot's state after it, the outputs; per frame the four
 *                   output words (format: la32_registers.md, "The scheduled reference")
 *
 * The interface is la32_t's (model/emu/la32/la32.h), so model/tools/la32/la32sim.cpp runs either.
 */
#pragma once
#include <stdint.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <string>
#include <vector>
#include "la32_rom.h"

namespace la32s {

// ---- registers: name, width, signed, persistent (lives from slot to slot) ----
#define LA32S_REGS(X)                                                                                                      \
	/* persistent */                                                                                                       \
	X(CR0, 8, 0, 1) X(CR1, 8, 0, 1) X(CR3, 8, 0, 1)                    /* control 1C0 / 1C1 / 1C3 (CPU) */                 \
	X(W46, 8, 0, 1)                                                     /* reset-coupling shift register */                 \
	X(SM0, 15, 0, 1) X(SM1, 15, 0, 1) X(SM2, 15, 0, 1)                  /* working copies w186-w188 of the running group */ \
	X(INTF, 1, 0, 1) X(INTV, 8, 0, 1)                                   /* interrupt pending, status byte */                \
	/* temporaries of one slot */                                                                                          \
	X(PITCH, 16, 0, 0) X(CTRL, 16, 0, 0) X(WAVE, 16, 0, 0) X(RW0, 16, 0, 0) X(RW1, 16, 0, 0)                               \
	X(PH26, 26, 0, 0) X(V0, 26, 0, 0) X(V1, 26, 0, 0)                                                                      \
	X(RCEN, 1, 0, 0) X(RCSEL, 2, 0, 0) X(SFLIP, 1, 0, 0)                                                                   \
	X(PWO, 12, 0, 0) X(PWD, 4, 0, 0) X(PWLO, 3, 0, 0) X(PWHI, 4, 0, 0)  /* exp pipeline register (POW -> EXS) */           \
	X(PPH, 19, 0, 0) X(PR0, 19, 0, 0) X(PR1, 19, 0, 0)                                                                     \
	X(PHASE, 26, 0, 0) X(NV0, 26, 0, 0) X(ST0, 1, 0, 0) X(NV1, 26, 0, 0) X(ST1, 1, 0, 0)                                   \
	X(T5, 14, 0, 0) X(T9, 14, 0, 0) X(T12, 14, 0, 0) X(T31, 13, 0, 0) X(P1, 19, 0, 0) X(T14C, 1, 0, 0) X(T21, 15, 0, 0)     \
	X(T30, 14, 0, 0) X(T32, 14, 0, 0) X(L2, 17, 0, 0)                                                                      \
	X(M2, 22, 1, 0) X(M3, 22, 1, 0) X(M4, 22, 1, 0) X(M5, 22, 1, 0)                                                        \
	X(L3, 19, 0, 0) X(L3C, 1, 0, 0) X(L4, 19, 0, 0) X(L4C, 1, 0, 0)                                                        \
	X(LS1, 13, 0, 0) X(LS2, 13, 0, 0) X(LS3, 13, 0, 0) X(LS4, 13, 0, 0)                                                    \
	X(FL, 12, 0, 0) X(T45, 14, 0, 0) X(T44, 8, 0, 0)                                                                       \
	X(T50, 14, 0, 0) X(T34, 14, 0, 0) X(T52, 14, 0, 0) X(T53, 14, 0, 0) X(T56, 14, 0, 0) X(T42, 22, 1, 0)                  \
	X(T46, 14, 0, 0) X(T49, 14, 0, 0) X(ZS, 1, 0, 0)                                                                       \
	X(W1, 20, 0, 0) X(W2, 20, 0, 0) X(PRE, 16, 1, 0)                                                                       \
	X(PH, 18, 0, 0) X(END1, 1, 0, 0) X(WA1, 20, 0, 0) X(PH2, 18, 0, 0) X(END2, 1, 0, 0) X(WA2, 20, 0, 0)                   \
	X(PA1, 20, 0, 0) X(PA2, 20, 0, 0) X(T27, 14, 0, 0) X(T22, 14, 0, 0) X(PD1, 16, 0, 0) X(PD2, 16, 0, 0)                  \
	X(T24, 14, 0, 0) X(Z1, 1, 0, 0) X(T26, 14, 0, 0) X(Z2, 1, 0, 0) X(O1, 22, 1, 0) X(O2, 22, 1, 0)                        \
	X(RS, 14, 1, 0) X(OT5, 22, 1, 0) X(OT6, 22, 1, 0) X(OOR, 16, 1, 0) X(OT1, 22, 1, 0) X(OT2, 17, 1, 0)                   \
	X(TG, 16, 0, 0) X(SMT4, 16, 0, 0) X(SMC, 1, 0, 0) X(SMT5, 15, 0, 0)

enum Reg {
#define X(n, w, s, p) n,
	LA32S_REGS(X)
#undef X
	NREG
};
struct RegInfo { const char *name; int width; bool sgn, pers; };
static const RegInfo REGS[NREG] = {
#define X(n, w, s, p) {#n, w, s != 0, p != 0},
	LA32S_REGS(X)
#undef X
};

// ---- resources ----
enum Unit : uint32_t {
	U_RF = 1 << 0,    // register file, port B: one read or write
	U_STR = 1 << 1,   // state RAM read port (ramps, phase)
	U_STW = 1 << 2,   // state RAM write port
	U_POW = 1 << 3,   // exp ROM (powrom + powdrom, one address)
	U_EXS = 1 << 4,   // exp stage: interpolation, shift, output inversion
	U_LS = 1 << 5,    // log-sine ROM
	U_MUL = 1 << 6,   // the 14 x 8 multiplier
	U_ADD = 1 << 7,   // the adder (with its operand muxes and output functions)
	U_ACC = 1 << 8,   // output accumulators: one access
	U_RGR = 1 << 9,   // ring store read port
	U_RGW = 1 << 10,  // ring store write port
	U_PCMQ = 1 << 11, // PCM port: request
	U_PCMD = 1 << 12, // PCM port: data taken
	U_LAST = 1 << 12
};
static const int NUNIT = 13;
static const char *UNIT_NAMES[NUNIT] = {"RF", "STR", "STW", "POW", "EXS", "LS", "MUL", "ADD", "ACC", "RGR", "RGW", "PCMQ", "PCMD"};

// ---- operations: name, resources, sources, destinations ----
#define LA32S_OPS(X)                                                                                                        \
	X(DEC, 0, {CR0 _ CR1}, {RCEN _ RCSEL _ SFLIP})                                                                         \
	X(RD_PITCH, U_RF, {}, {PITCH}) X(RD_CTRL, U_RF, {}, {CTRL}) X(RD_WAVE, U_RF, {}, {WAVE})                               \
	X(RD_RW0, U_RF, {}, {RW0}) X(RD_RW1, U_RF, {}, {RW1})                                                                  \
	X(STR_PH, U_STR, {}, {PH26}) X(STR_V0, U_STR, {}, {V0}) X(STR_V1, U_STR, {}, {V1})                                     \
	X(RST, 0, {RCEN _ RCSEL _ PITCH _ W46}, {W46})                                                                         \
	X(POW_PH, U_POW, {PITCH}, {PWO _ PWD _ PWLO _ PWHI})                                                                   \
	X(EXS_PH, U_EXS, {PWO _ PWD _ PWLO _ PWHI}, {PPH})                                                                     \
	X(ADD_PHASE, U_ADD, {PH26 _ PPH _ W46}, {PHASE})                                                                       \
	X(STW_PH, U_STW, {PHASE}, {})                                                                                          \
	X(POW_R0, U_POW, {RW0}, {PWO _ PWD _ PWLO _ PWHI}) X(EXS_R0, U_EXS, {PWO _ PWD _ PWLO _ PWHI}, {PR0})                   \
	X(POW_R1, U_POW, {RW1}, {PWO _ PWD _ PWLO _ PWHI}) X(EXS_R1, U_EXS, {PWO _ PWD _ PWLO _ PWHI}, {PR1})                   \
	X(ADD_R0, U_ADD, {V0 _ PR0 _ RW0 _ W46}, {NV0 _ ST0})                                                                  \
	X(ADD_R1, U_ADD, {V1 _ PR1 _ RW1 _ W46 _ CR3}, {NV1 _ ST1})                                                            \
	X(STW_R0, U_STW, {NV0}, {}) X(STW_R1, U_STW, {NV1}, {})                                                                \
	X(INT_R0, 0, {ST0 _ INTF _ INTV}, {INTF _ INTV}) X(INT_R1, 0, {ST1 _ INTF _ INTV}, {INTF _ INTV})                      \
	/* synth */                                                                                                            \
	X(ADD_T9, U_ADD, {WAVE _ SM1}, {T9}) X(ADD_T5, U_ADD, {WAVE _ SM0}, {T5})                                              \
	X(ADD_T12, U_ADD, {T9 _ NV0}, {T12 _ T31})                                                                             \
	X(POW_P1, U_POW, {T12}, {PWO _ PWD _ PWLO _ PWHI}) X(EXS_P1, U_EXS, {PWO _ PWD _ PWLO _ PWHI}, {P1})                    \
	X(ADD_T14, U_ADD, {T5 _ T12}, {T14C})                                                                                  \
	X(POW_P2, U_POW, {T14C _ T5 _ T12}, {PWO _ PWD _ PWLO _ PWHI}) X(EXS_P2, U_EXS, {PWO _ PWD _ PWLO _ PWHI}, {T21})       \
	X(ADD_T30, U_ADD, {NV1 _ SM2 _ CTRL}, {T30})                                                                           \
	X(ADD_L2, U_ADD, {PHASE _ T21}, {L2})                                                                                  \
	X(MUL_M2, U_MUL, {PHASE _ P1}, {M2}) X(MUL_M3, U_MUL, {PHASE _ P1}, {M3})                                              \
	X(MUL_M4, U_MUL, {L2 _ P1}, {M4}) X(MUL_M5, U_MUL, {L2 _ P1}, {M5})                                                    \
	X(ADD_T32, U_ADD, {T30 _ T31}, {T32})                                                                                  \
	X(LS_1, U_LS, {PHASE _ CTRL}, {LS1}) X(LS_2, U_LS, {T12}, {LS2})                                                       \
	X(ADD_L3, U_ADD, {M2 _ M3}, {L3 _ L3C}) X(ADD_L4, U_ADD, {M4 _ M5}, {L4 _ L4C})                                        \
	X(LS_3, U_LS, {L3}, {LS3}) X(LS_4, U_LS, {L4}, {LS4})                                                                  \
	X(GL_FL, 0, {L2 _ L3 _ L3C _ L4 _ L4C _ M2 _ M3 _ M4 _ M5 _ PHASE _ CTRL}, {FL _ T45 _ T44})                            \
	X(ADD_T50, U_ADD, {CTRL _ LS2}, {T50}) X(ADD_T34, U_ADD, {LS1 _ CTRL _ T32}, {T34})                                    \
	X(ADD_T52, U_ADD, {T50 _ T34}, {T52}) X(MUL_T42, U_MUL, {T45 _ T44}, {T42})                                            \
	X(ADD_T53, U_ADD, {T52 _ LS3 _ FL}, {T53}) X(ADD_T56, U_ADD, {T34 _ LS3 _ LS4 _ FL}, {T56})                            \
	X(ADD_T46, U_ADD, {T53 _ T42}, {T46}) X(ADD_T49, U_ADD, {T46 _ LS4 _ FL}, {T49 _ ZS})                                  \
	X(POW_W1S, U_POW, {T56}, {PWO _ PWD _ PWLO _ PWHI})                                                                    \
	X(EXS_W1S, U_EXS, {PWO _ PWD _ PWLO _ PWHI _ SFLIP _ FL}, {W1})                                                        \
	X(POW_W2S, U_POW, {T49}, {PWO _ PWD _ PWLO _ PWHI})                                                                    \
	X(EXS_W2S, U_EXS, {PWO _ PWD _ PWLO _ PWHI _ SFLIP _ FL _ ZS}, {W2})                                                   \
	X(ADD_PREW, U_ADD, {W1 _ W2}, {PRE})                                                                                   \
	/* PCM */                                                                                                              \
	X(GL_PCMA, 0, {PHASE _ CTRL _ WAVE}, {PH _ END1 _ WA1})                                                                \
	X(PCMQ1, U_PCMQ, {WA1}, {PA1}) X(PCMQ2, U_PCMQ, {WA2}, {PA2})                                                          \
	X(ADD_PH2, U_ADD, {PH}, {PH2})                                                                                         \
	X(GL_PCMB_I, 0, {PH2 _ CTRL _ WAVE}, {END2 _ WA2}) X(GL_PCMB_2, 0, {PH _ CTRL _ WAVE}, {END2 _ WA2})                   \
	X(INT_E1, 0, {END1 _ INTF _ INTV}, {INTF _ INTV}) X(INT_E2, 0, {END2 _ INTF _ INTV}, {INTF _ INTV})                    \
	X(ADD_T27, U_ADD, {NV0}, {T27}) X(ADD_T22, U_ADD, {NV1}, {T22})                                                        \
	X(PCMD1, U_PCMD, {PA1}, {PD1}) X(PCMD2, U_PCMD, {PA2}, {PD2})                                                          \
	X(ADD_T23, U_ADD, {PD1 _ T27 _ END1 _ CR1 _ CTRL}, {T24 _ Z1})                                                         \
	X(POW_W1P, U_POW, {T24}, {PWO _ PWD _ PWLO _ PWHI})                                                                    \
	X(EXS_W1P, U_EXS, {PWO _ PWD _ PWLO _ PWHI _ Z1 _ SFLIP _ PD1}, {W1})                                                  \
	X(ADD_T25_I, U_ADD, {PD2 _ T27 _ END2 _ CR1}, {T26 _ Z2}) X(ADD_T25_2, U_ADD, {PD2 _ T22 _ END2 _ CR1}, {T26 _ Z2})     \
	X(POW_W2P, U_POW, {T26}, {PWO _ PWD _ PWLO _ PWHI})                                                                    \
	X(EXS_W2P, U_EXS, {PWO _ PWD _ PWLO _ PWHI _ Z2 _ SFLIP _ PD2}, {W2})                                                  \
	X(MUL_O1, U_MUL, {W1 _ PHASE}, {O1}) X(MUL_O2, U_MUL, {W2 _ PHASE}, {O2})                                              \
	X(ADD_PREI, U_ADD, {O1 _ O2}, {PRE})                                                                                   \
	/* the back part: ring, pan, accumulate */                                                                             \
	X(RG_R, U_RGR, {}, {RS}) X(RG_W, U_RGW, {PRE}, {})                                                                     \
	X(MUL_OT5, U_MUL, {RS _ PRE}, {OT5}) X(MUL_OT6, U_MUL, {RS _ PRE}, {OT6}) X(ADD_OOR, U_ADD, {OT5 _ OT6}, {OOR})         \
	X(MUL_PAN, U_MUL, {PRE _ CTRL}, {OT1}) X(MUL_PAN_R, U_MUL, {OOR _ CTRL}, {OT1})                                        \
	X(ACC_A, U_ACC | U_ADD, {OT1 _ CTRL}, {})                                                                              \
	X(ADD_OT2, U_ADD, {PRE _ OT1}, {OT2}) X(ADD_OT2_R, U_ADD, {OOR _ OT1}, {OT2})                                          \
	X(ACC_B, U_ACC | U_ADD, {OT2 _ CTRL}, {})                                                                              \
	/* smoothing */                                                                                                        \
	X(RD_TG, U_RF, {}, {TG}) X(ADD_SM3, U_ADD, {SM0 _ SM1 _ SM2 _ TG}, {SMT4 _ SMC})                                       \
	X(ADD_SM5, U_ADD, {SM0 _ SM1 _ SM2 _ SMT4 _ SMC}, {SMT5}) X(WR_SM, U_RF, {SMT5}, {})                                   \
	X(RD_SM0, U_RF, {}, {SM0}) X(RD_SM1, U_RF, {}, {SM1}) X(RD_SM2, U_RF, {}, {SM2})                                       \
	/* frame end */                                                                                                        \
	X(OUTL, U_ACC, {}, {})

enum OpId {
#define X(n, u, s, d) n,
	LA32S_OPS(X)
#undef X
	NOP
};
#define _ ,
struct OpInfo { const char *name; uint32_t units; std::vector<int> src, dst; };
static const OpInfo &opinfo(int op) {
	static const std::vector<OpInfo> t = {
#define X(n, u, s, d) {#n, (uint32_t)(u), std::vector<int> s, std::vector<int> d},
		LA32S_OPS(X)
#undef X
	};
	return t[op];
}
#undef _

// ---- conditions of a table entry (all set bits must hold) ----
enum Cond {
	C_SYN = 1, C_PCM = 2, C_PI = 4, C_P2 = 8,   // slot type from CTRL: synth, PCM, PCM interpolating, PCM two-level
	C_RING = 16, C_NORING = 32,                 // the ring stage runs (ring bit, not in an interpolating PCM slot)
	C_SMU = 64, C_SML = 128, C_LAST = 256,      // smoothing update (slot 8g + 1..3), smoothing load (8g + 7), slot 31
	C_TYPE = C_SYN | C_PCM | C_PI | C_P2 | C_RING | C_NORING
};
struct Step { int clk; OpId op; int cond; };

// THE CYCLE TABLE (docs/la32_registers.md, "The cycle table")
static const Step TABLE[] = {
	{0, RD_PITCH, 0}, {0, STR_PH, 0}, {0, DEC, 0},
	{1, RD_CTRL, 0}, {1, STR_V0, 0}, {1, RST, 0}, {1, POW_PH, 0},
	{2, RD_WAVE, 0}, {2, STR_V1, 0}, {2, EXS_PH, 0},
	{3, RD_RW0, 0}, {3, ADD_PHASE, 0},
	{4, RD_RW1, 0}, {4, STW_PH, 0}, {4, POW_R0, 0}, {4, ADD_T9, C_SYN}, {4, GL_PCMA, C_PCM},
	{5, EXS_R0, 0}, {5, POW_R1, 0}, {5, ADD_T5, C_SYN}, {5, PCMQ1, C_PCM}, {5, ADD_PH2, C_PI},
	{6, EXS_R1, 0}, {6, ADD_R0, 0}, {6, GL_PCMB_I, C_PI}, {6, GL_PCMB_2, C_P2},
	{7, ADD_R1, 0}, {7, STW_R0, 0}, {7, INT_R0, 0}, {7, PCMQ2, C_PCM},
	{8, STW_R1, 0}, {8, INT_R1, 0}, {8, ADD_T12, C_SYN}, {8, ADD_T27, C_PCM},
	{9, POW_P1, C_SYN}, {9, ADD_T14, C_SYN}, {9, LS_2, C_SYN}, {9, ADD_T22, C_PCM}, {9, INT_E1, C_PCM},
	{10, EXS_P1, C_SYN}, {10, POW_P2, C_SYN}, {10, ADD_T30, C_SYN}, {10, INT_E2, C_PCM},
	{11, EXS_P2, C_SYN}, {11, ADD_T50, C_SYN},
	{12, ADD_L2, C_SYN}, {12, MUL_M2, C_SYN},
	{13, MUL_M3, C_SYN}, {13, ADD_T32, C_SYN},
	{14, MUL_M4, C_SYN}, {14, LS_1, C_SYN},
	{15, MUL_M5, C_SYN}, {15, ADD_L3, C_SYN},
	{16, ADD_L4, C_SYN}, {16, LS_3, C_SYN},
	{17, LS_4, C_SYN}, {17, GL_FL, C_SYN}, {17, ADD_T34, C_SYN},
	{18, MUL_T42, C_SYN}, {18, ADD_T52, C_SYN},
	{19, ADD_T53, C_SYN},
	{20, ADD_T56, C_SYN},
	{21, ADD_T46, C_SYN}, {21, POW_W1S, C_SYN},
	{22, ADD_T49, C_SYN}, {22, EXS_W1S, C_SYN},
	{23, POW_W2S, C_SYN},
	{24, EXS_W2S, C_SYN},
	{25, ADD_PREW, C_SYN},
	{60, RD_TG, C_SMU}, {61, ADD_SM3, C_SMU}, {62, ADD_SM5, C_SMU}, {63, WR_SM, C_SMU},
	{64, RD_SM0, C_SML}, {65, RD_SM1, C_SML}, {66, RD_SM2, C_SML},
	{80, PCMD1, C_PCM},
	{81, PCMD2, C_PCM}, {81, ADD_T23, C_PCM},
	{82, POW_W1P, C_PCM}, {82, ADD_T25_I, C_PI}, {82, ADD_T25_2, C_P2},
	{83, EXS_W1P, C_PCM}, {83, POW_W2P, C_PCM},
	{84, EXS_W2P, C_PCM}, {84, MUL_O1, C_PI},
	{85, MUL_O2, C_PI}, {85, ADD_PREW, C_P2},
	{86, ADD_PREI, C_PI},
	{87, RG_R, 0}, {87, RG_W, 0},
	{88, MUL_OT5, C_RING},
	{89, MUL_OT6, C_RING},
	{90, ADD_OOR, C_RING},
	{91, MUL_PAN, C_NORING}, {91, MUL_PAN_R, C_RING},
	{92, ACC_A, 0},
	{93, ADD_OT2, C_NORING}, {93, ADD_OT2_R, C_RING},
	{94, ACC_B, 0},
	{95, OUTL, C_LAST},
};
static const int NCLK = 96;
static const int NSTEP = sizeof TABLE / sizeof TABLE[0];

// the expanded lists: one per (type 0 synth / 1 PCM interpolating / 2 PCM two-level, ring, role 0 / SMU / SML, last)
inline int type_cond(int type, int ring) {
	int c = type == 0 ? C_SYN : (C_PCM | (type == 1 ? C_PI : C_P2));
	return c | (ring ? C_RING : C_NORING);
}
inline int role_cond(int role, int last) { return (role == 1 ? C_SMU : role == 2 ? C_SML : 0) | (last ? C_LAST : 0); }
inline std::vector<Step> expand(int type, int ring, int role, int last) {
	int have = type_cond(type, ring) | role_cond(role, last);
	std::vector<Step> v;
	for (int c = 0; c < NCLK; c++)
		for (int k = 0; k < NSTEP; k++)
			if (TABLE[k].clk == c && (TABLE[k].cond & ~have) == 0) v.push_back(TABLE[k]);
	return v;
}
// the combinations that occur: an interpolating PCM slot never runs the ring stage (la32.cpp); type known from CTRL
inline bool combo_exists(int type, int ring) { return !(type == 1 && ring); }

// table_check: returns the number of violations, prints each; per combination and in total
inline int table_check(FILE *out, bool verbose = false) {
	int bad = 0, combos = 0;
	auto err = [&](const std::string &s) { bad++; fprintf(out, "TABLE: %s\n", s.c_str()); };
	for (int k = 0; k < NSTEP; k++) {
		const Step &s = TABLE[k];
		if (s.clk < 0 || s.clk >= NCLK) err(std::string(opinfo(s.op).name) + ": clock out of range");
		// the type is decoded from CTRL, read in clock 1 (its register holds the word from the end of clock 1)
		if ((s.cond & C_TYPE) && s.clk < 2) err(std::string(opinfo(s.op).name) + ": depends on the slot type before CTRL is read");
	}
	for (int type = 0; type < 3; type++)
		for (int ring = 0; ring < 2; ring++)
			for (int role = 0; role < 3; role++)
				for (int last = 0; last < 2; last++) {
					if (!combo_exists(type, ring)) continue;
					combos++;
					std::vector<Step> v = expand(type, ring, role, last);
					char tag[64];
					snprintf(tag, sizeof tag, "type %d ring %d role %d last %d", type, ring, role, last);
					uint32_t used[NCLK] = {};
					int wclk[NREG], wpos[NREG];
					for (int r = 0; r < NREG; r++) wclk[r] = wpos[r] = -1;
					for (size_t j = 0; j < v.size(); j++) {
						const OpInfo &o = opinfo(v[j].op);
						int c = v[j].clk;
						if (used[c] & o.units)
							err(std::string(tag) + ": clock " + std::to_string(c) + ": " + o.name + " uses a resource already in use");
						used[c] |= o.units;
						for (int r : o.src) {
							// written earlier in this clock by another operation: combinational chaining, not allowed
							if (wclk[r] == c) err(std::string(tag) + ": clock " + std::to_string(c) + ": " + o.name + " reads " + REGS[r].name + " written in the same clock");
							if (!REGS[r].pers && wclk[r] < 0)
								err(std::string(tag) + ": clock " + std::to_string(c) + ": " + o.name + " reads " + REGS[r].name + " before it is written in this slot");
						}
						for (int r : o.dst) { wclk[r] = c; wpos[r] = (int)j; }
					}
					if (verbose) {
						int n = 0;
						for (int c = 0; c < NCLK; c++) n += __builtin_popcount(used[c]);
						fprintf(out, "%s: %zu operations, %d resource-clocks\n", tag, v.size(), n);
					}
				}
	fprintf(out, "table_check: %d table entries, %d slot types, %d violations\n", NSTEP, combos, bad);
	return bad;
}

// the table as text (docs): per clock the operations with their conditions
inline void table_print(FILE *out) {
	auto cs = [](int c) {
		std::string s;
		const char *n[] = {"syn", "pcm", "pcm-i", "pcm-2", "ring", "no-ring", "smooth-upd", "smooth-load", "slot31"};
		for (int b = 0; b < 9; b++) if (c & (1 << b)) s += std::string(s.empty() ? "" : ",") + n[b];
		return s;
	};
	for (int c = 0; c < NCLK; c++) {
		std::string line;
		for (int k = 0; k < NSTEP; k++) {
			if (TABLE[k].clk != c) continue;
			const OpInfo &o = opinfo(TABLE[k].op);
			std::string u;
			for (int b = 0; b < NUNIT; b++) if (o.units & (1u << b)) u += std::string(u.empty() ? "" : "+") + UNIT_NAMES[b];
			line += std::string(line.empty() ? "" : "  ") + o.name + "[" + (u.empty() ? "glue" : u) + "]" +
			        (TABLE[k].cond ? "(" + cs(TABLE[k].cond) + ")" : "");
		}
		if (!line.empty()) fprintf(out, "%2d  %s\n", c, line.c_str());
	}
}

} // namespace la32s

class la32sched_t {
public:
	uint8_t *pcm = nullptr;
	std::function<void(bool)> set_int;
	std::function<void(uint64_t)> sync;
	std::function<void(int16_t, int16_t)> sample;
	std::function<void(const int32_t *)> sample_acc;
	std::function<void(int, int32_t)> slot_out;
	std::function<void(int, int32_t, int32_t)> slot_pre;
	// mid-slot writes (hdl/la32/tools/tbrun.py collide): slot_begin(absolute slot) is called before each slot and may fill
	// `mid`; each byte write is applied at the start of its clock (the operations of that clock and later see it), in the
	// order given (clocks ascending); a clock 96 or above is not taken here (a write between two slots is `write`)
	struct MidW { int clk; uint16_t off; uint8_t v; };
	std::vector<MidW> mid;
	std::function<void(uint64_t)> slot_begin;

	// state elements (docs/la32_registers.md, "State elements")
	uint16_t rf[6][32];            // register files
	uint8_t reg_data_l = 0, cr2 = 0;
	uint32_t st[3][32];            // state RAM: ramp 0, ramp 1, phase (26 bits)
	int16_t ring[2][32];           // ring store, two banks, 14 bits used
	int bank = 0;                  // this frame's bank
	// the /INT pin (asserted = true; docs/la32_registers.md "/INT step"): INTF as it is at the end of every slot (the
	// core takes it at the next slot's start), dropped at once by every clear; so it falls at least 86 clocks behind
	// any clear (the last test of a slot is in its clock 10), never in the clock of a test
	bool pin = false;
	int32_t acc[8];                // output accumulators, 21 bits
	int16_t words[4];              // output words (saturated): out2-B, out0-A, out2-A, out0-B
	uint32_t r[la32s::NREG];       // the named registers
	uint64_t cycles = 0, frame = 0;
	int slot = 0;

	la32sched_t() {
		memset(rf, 0, sizeof rf); memset(st, 0, sizeof st); memset(ring, 0, sizeof ring);
		memset(acc, 0, sizeof acc); memset(words, 0, sizeof words); memset(r, 0, sizeof r);
		static bool once = false;
		if (!once) { once = true; init_static(); }
	}

	uint32_t &ram(int f, int i) { return st[f][i]; }
	// the core's synchronous rst (hdl/la32/README.md 1.3): the persistent registers, the latch, the accumulators, the
	// words, the bank to 0; the register file, the state RAM and the ring store keep their contents (la32sim's `rst`)
	void reset_regs() {
		using namespace la32s;
		for (int x = 0; x < NREG; x++) if (REGS[x].pers) r[x] = 0;
		reg_data_l = 0; cr2 = 0; bank = 0; pin = false;
		memset(acc, 0, sizeof acc); memset(words, 0, sizeof words);
		if (set_int) set_int(false);
	}
	uint16_t &reg(int f, int i) { return rf[f][i]; }

	void write(uint16_t address, uint8_t data) {
		using namespace la32s;
		if ((address & 0x1c0) == 0x1c0) {
			switch (address & 3) {
			case 0: r[CR0] = data; break;
			case 1: r[CR1] = data; break;
			case 2: cr2 = data; break;
			case 3: r[CR3] = data & 0xf3; break;
			}
		} else if ((address & 1) == 0) reg_data_l = data;
		else {
			// the commit point: the high-byte write goes into the register file at once (port A); the reference is called
			// between slots, i.e. before clock 0 of the next one. Any high-byte write below 1C0 clears a pending interrupt.
			uint32_t f = address >> 6, v = (address >> 1) & 31;
			if (f < 6) rf[f][v] = (uint16_t)(data << 8 | reg_data_l);
			if (r[INTF]) { r[INTF] = 0; if (set_int) set_int(false); }
			pin = false;
		}
	}
	uint8_t read(uint16_t address) { return (address & 0x1c0) != 0x1c0 ? (uint8_t)r[la32s::INTV] : 0xff; }

	void clock(uint32_t samples) {
		for (uint32_t n = 0; n < samples; n++) {
			for (int i = 0; i < 32; i++) {
				run_slot(i);
				cycles += 8;
				if (sync) sync(cycles);
			}
			if (sample_acc) sample_acc(acc_frame);
			if (sample) {
				int32_t l = (acc_frame[0] + acc_frame[1] + acc_frame[2] + acc_frame[3]) * 2;
				int32_t rr = (acc_frame[4] + acc_frame[5] + acc_frame[6] + acc_frame[7]) * 2;
				l = l < -32768 ? -32768 : l > 32767 ? 32767 : l;
				rr = rr < -32768 ? -32768 : rr > 32767 ? 32767 : rr;
				sample((int16_t)l, (int16_t)rr);
			}
			frame++;
		}
	}

	int32_t acc_frame[8] = {};     // the 8 sums of the last frame, unsaturated (for la32sim's 'out' / sample_acc)
	int32_t last_oo = 0;

	// ---- static data ----
	static uint32_t logsin_rom[512];
	static bool chk, fault_ring;
	// LA32SCHED_COVER=1: what the run reached (printed at exit): slot types, reports by kind, and a few cases by name
	struct Cover {
		bool on = false;
		uint64_t type[3][2] = {}, ints[4] = {}, tests[4] = {}, held = 0, ring0 = 0, ringeven = 0, ringpcm = 0, pi_ring = 0,
		         coarse = 0, fine = 0, smu = 0, sml = 0, sat = 0, frames = 0;
		~Cover() {
			if (!on) return;
			auto u = [](uint64_t x) { return (unsigned long long)x; };
			fprintf(stderr, "cover: frames=%llu synth=%llu synth_ring=%llu pcm_interp=%llu pcm_interp_ringbit=%llu pcm_2level=%llu "
			        "pcm_2level_ring=%llu decode_fine=%llu decode_coarse=%llu held=%llu report_ramp0=%llu report_ramp1=%llu report_end1=%llu "
			        "report_end2=%llu ring_slot0=%llu ring_even_slot=%llu ring_with_pcm=%llu smooth_update=%llu smooth_load=%llu "
			        "saturated_frames=%llu\n", u(frames), u(type[0][0]), u(type[0][1]), u(type[1][0]), u(pi_ring), u(type[2][0]),
			        u(type[2][1]), u(fine), u(coarse), u(held), u(ints[0]), u(ints[1]), u(ints[2]), u(ints[3]), u(ring0), u(ringeven),
			        u(ringpcm), u(smu), u(sml), u(sat));
		}
	};
	static Cover cover;
	static FILE *dump;
	static long dump_from, dump_count;
	static bool dump_regs;
	static std::vector<la32s::Step> lists[3][2][3][2];
	static void init_static() {
		using namespace la32s;
		memcpy(logsin_rom, logsin, sizeof logsin_rom);
		chk = getenv("LA32SCHED_CHECK") && atoi(getenv("LA32SCHED_CHECK"));
		cover.on = getenv("LA32SCHED_COVER") && atoi(getenv("LA32SCHED_COVER"));
		const char *f = getenv("LA32SCHED_FAULT");
		if (f && !strcmp(f, "rom")) logsin_rom[100] += 1;   // a log-sine entry one too large (entry 100 of 512)
		fault_ring = f && !strcmp(f, "ring");
		for (int t = 0; t < 3; t++) for (int g = 0; g < 2; g++) for (int ro = 0; ro < 3; ro++) for (int l = 0; l < 2; l++)
			lists[t][g][ro][l] = expand(t, g, ro, l);
		if (const char *d = getenv("LA32_DUMP")) {
			std::string s = d;
			std::vector<std::string> p;
			size_t a = 0, b;
			while ((b = s.find(':', a)) != std::string::npos) { p.push_back(s.substr(a, b - a)); a = b + 1; }
			p.push_back(s.substr(a));
			dump = fopen(p[0].c_str(), "w");
			if (!dump) { fprintf(stderr, "LA32_DUMP: cannot open %s\n", p[0].c_str()); exit(1); }
			dump_from = p.size() > 1 ? atol(p[1].c_str()) : 0;
			dump_count = p.size() > 2 ? atol(p[2].c_str()) : -1;
			dump_regs = p.size() > 3 && p[3] == "regs";
			fprintf(dump, "# LA32_DUMP: per slot 'S frame slot ramp0 ramp1 phase w46 sm0 sm1 sm2 intf intv pre oo rs pin' (hex: state words of "
			              "the slot after it; dec: pre, oo, rs), per frame 'F frame acc0..acc7 (dec, unsaturated) w0 w1 w2 w3 (dec, "
			              "saturated: out2-B out0-A out2-A out0-B)'%s\n", dump_regs ? ", with ':regs' 'R' lines of every temporary" : "");
		}
	}

private:
	// ---- register access (checked against the operation's declaration with LA32SCHED_CHECK=1) ----
	int cur_op = -1;
	uint32_t units_used = 0;
	std::vector<int> rd, wr;
	uint32_t R(int x) { if (chk) rd.push_back(x); return r[x]; }
	int32_t RS_(int x) { return (int32_t)R(x); }
	// the ring bit on an even slot: the slot adds nothing to the accumulators (ACC_A, ACC_B; Nuked-MT32 5dc6688, not
	// measured by us); everything else of the slot runs, its output before the ring stage feeds the odd slot after it
	bool ring_mute(uint32_t i) { return (R(la32s::CTRL) & 32) && !(i & 1); }
	void W(int x, uint32_t v) {
		using namespace la32s;
		if (chk) {
			wr.push_back(x);
			const RegInfo &ri = REGS[x];
			bool ok;
			if (ri.sgn) { int32_t s = (int32_t)v; ok = s >= -(1 << (ri.width - 1)) && s < (1 << (ri.width - 1)); }
			else ok = ri.width >= 32 || v < (1u << ri.width);
			if (!ok) { fprintf(stderr, "LA32SCHED_CHECK: %s writes %s = %08X beyond its %d bits\n", opinfo(cur_op).name, ri.name, v, ri.width); exit(3); }
		}
		r[x] = v;
	}
	void use(uint32_t u) { units_used |= u; }
	void verify() {
		using namespace la32s;
		const OpInfo &o = opinfo(cur_op);
		for (int x : rd) {
			bool d = false;
			for (int y : o.src) d |= x == y;
			if (!d) { fprintf(stderr, "LA32SCHED_CHECK: %s reads %s, not declared\n", o.name, REGS[x].name); exit(3); }
		}
		for (int x : wr) {
			bool d = false;
			for (int y : o.dst) d |= x == y;
			if (!d) { fprintf(stderr, "LA32SCHED_CHECK: %s writes %s, not declared\n", o.name, REGS[x].name); exit(3); }
		}
		if (units_used != o.units) { fprintf(stderr, "LA32SCHED_CHECK: %s uses resources %X, declared %X\n", o.name, units_used, o.units); exit(3); }
		rd.clear(); wr.clear(); units_used = 0;
	}

	// ---- the resources ----
	uint32_t rf_read(int f, int i) { use(la32s::U_RF); return rf[f][i]; }
	void rf_write(int f, int i, uint32_t v) { use(la32s::U_RF); rf[f][i] = (uint16_t)v; }
	uint32_t st_read(int f) { use(la32s::U_STR); return st[f][slot]; }
	void st_write(int f, uint32_t v) { use(la32s::U_STW); st[f][slot] = v; }
	void pow_rom(uint32_t v) {   // POW: the exp ROM at (v >> 3) & 511; the pipeline register keeps low 3 bits and the shift
		using namespace la32s;
		use(U_POW);
		uint32_t ix = (v >> 3) & 511;
		W(PWO, powrom[ix]); W(PWD, powdrom[ix]); W(PWLO, v & 7); W(PWHI, (v >> 12) & 15);
	}
	uint32_t exs() {             // EXS: interpolate, set bit 12, shift by hi, >> 9 (= calc_pow)
		using namespace la32s;
		use(U_EXS);
		uint32_t p = R(PWO) + ((R(PWD) * R(PWLO)) >> 3);
		p |= 0x1000;
		return (p << R(PWHI)) >> 9;
	}
	uint32_t ls_rom(uint32_t ix) { use(la32s::U_LS); return logsin_rom[ix & 511]; }
	static int32_t mul14x8(int32_t a, int32_t b) { a = (int16_t)(a << 2) >> 2; b = (int8_t)b; return a * b; }
	int32_t mul(int32_t a, int32_t b) { use(la32s::U_MUL); return mul14x8(a, b); }
	void add() { use(la32s::U_ADD); }   // the adder: the operation's arithmetic is written out in its case
	static uint32_t w271_of(uint32_t cfg) {
		bool w278 = cfg & 1, w283 = cfg & 2, w284 = cfg & 4;
		bool w285 = !(w284 || w283), w286 = !(w284 && w283);
		uint32_t m = 0;
		if (!w278 && w285) m |= 1;
		if (w285) m |= 2;
		if (!(w283 && w278) && !w284) m |= 4;
		if (!w284) m |= 8;
		if (!(w284 && w278) && w286) m |= 16;
		if (w286) m |= 32;
		if (!(w284 && w283 && w278)) m |= 64;
		return m;
	}
	// the operand / result functions of the 14-bit adds (glue at the adder)
	static uint32_t clamp_a(uint32_t t) {   // t4 / t9: 14-bit sum with carry -> saturating 14-bit value
		uint32_t c = (t >> 14) & 1; t &= 0x3fff;
		uint32_t o = t & 0x1fff;
		if (c && (t & 0x2000)) o |= 0x1fff;
		if (!c && !(t & 0x2000)) o = 0;
		if (c) o |= 0x2000;
		return o;
	}
	static uint32_t clamp_b(uint32_t t) {   // t22 / t27 / t30 / t32: no carry -> 0, else the sum with bit 13 kept
		uint32_t c = (t >> 14) & 1; t &= 0x3fff;
		uint32_t o = t & 0x1fff;
		if (!c) o = 0;
		if (c && (t & 0x2000)) o |= 0x2000;
		return o;
	}
	static uint32_t floor0(uint32_t t) { return ((t >> 14) & 1) ? (t & 0x3fff) : 0; }   // log-domain subtraction, floor at 0

	// ---- one operation ----
	void exec(int op) {
		using namespace la32s;
		cur_op = op;
		const int i = slot;
		switch (op) {
		case DEC: {
			uint32_t c0 = R(CR0), c1 = R(CR1);
			bool w49 = (c0 >> (2 * ((i >> 3) & 3) + 1)) & 1, w50 = (c0 >> (2 * ((i >> 3) & 3))) & 1;
			bool w51 = true, w52 = true, w53 = true;
			switch ((c1 >> 4) & 3) {
			case 0: w51 = !w50; w52 = !w49; w53 = true; break;
			case 1: w51 = !(c1 & 4); w52 = !(c1 & 8); w53 = (i & 24) == 0; break;
			case 2: w51 = !(c1 & 4); w52 = !(c1 & 8); w53 = (i & 8) == 0; break;
			case 3: w51 = (c1 & 4) != 0; w52 = !(((c1 & 4) != 0) ^ ((c1 & 8) != 0)); w53 = (i & 16) == 0; break;
			}
			int w47 = (c1 >> 2) & 3;
			if (w53) w47 = 3;
			int w48 = w49 ? 0 : (w47 ^ 3);
			bool w65 = (i & 2) || (i & 1), w66 = (i & 4) || (i & 2) || (i & 1);
			bool w64 = !((w65 && w47 == 2) || w47 == 3 || ((i & 1) && w47 == 1));
			bool w71 = w51 && !w52, w72 = !w51 && w52, w73 = !w51 && !w52;
			bool w70 = !((w72 && (i & 1)) || (w71 && w65) || (w73 && w66));
			bool w63 = !((w64 && !w53) || (w70 && w53));
			W(RCEN, !w63); W(RCSEL, w48);
			int s = (i + 2) & 31;
			int w60 = (s & 30) != 0, w61 = (s & 16) == 0 || (s & 14) == 0;
			int w59 = !((w60 && w61) || !(c1 & 32) || !(c1 & 16));
			int w62 = ((s & 4) != 0) ^ ((s & 2) != 0);
			W(SFLIP, !((w59 || w62) && (!w59 || (s & 2) != 0)));
			break;
		}
		case RD_PITCH: W(PITCH, rf_read(3, i)); break;
		case RD_CTRL: W(CTRL, rf_read(4, i)); break;
		case RD_WAVE: W(WAVE, rf_read(1, i)); break;
		case RD_RW0: W(RW0, rf_read(0, i)); break;
		case RD_RW1: W(RW1, rf_read(2, i)); break;
		case STR_PH: W(PH26, st_read(2)); break;
		case STR_V0: W(V0, st_read(0)); break;
		case STR_V1: W(V1, st_read(1)); break;
		case RST: {
			uint32_t w46 = R(W46);
			if (R(RCEN)) {
				uint32_t sel = R(RCSEL), bit = 0;
				if (sel == 0) bit = (R(PITCH) & 0xf000) == 0xf000;
				if (sel == 1) bit = (w46 >> 1) & 1;
				if (sel == 2) bit = (w46 >> 3) & 1;
				if (sel == 3) bit = (w46 >> 7) & 1;
				W(W46, ((w46 << 1) | bit) & 255);
			} else R(PITCH), W(W46, w46);
			break;
		}
		case POW_PH: pow_rom(R(PITCH)); break;
		case EXS_PH: W(PPH, exs()); break;
		case ADD_PHASE: { add(); uint32_t ph = R(PH26) + R(PPH); if (R(W46) & 1) ph = 0; W(PHASE, ph & 0x3ffffff); break; }
		case STW_PH: st_write(2, R(PHASE)); break;
		case POW_R0: pow_rom((R(RW0) << 9) & 0xffff); break;
		case POW_R1: pow_rom((R(RW1) << 9) & 0xffff); break;
		case EXS_R0: W(PR0, exs()); break;
		case EXS_R1: W(PR1, exs()); break;
		case ADD_R0: case ADD_R1: {
			add();
			bool one = op == ADD_R1;
			uint32_t rw = R(one ? RW1 : RW0), dest = (rw >> 8) & 255;
			int32_t p = (int32_t)R(one ? PR1 : PR0);
			bool s = rw & 128, zero = (rw & 127) == 0, held = R(W46) & 1;
			if (zero) p &= ~8;
			else if (s) p ^= 0x3ffffff;
			int32_t sum = (int32_t)R(one ? V1 : V0) + p;
			bool cmp = ((uint32_t)(sum >> 18) & 0xff) >= dest;
			bool neg = (p & 0x2000000) != 0;
			bool stop = neg ? ((sum & 0x4000000) == 0 || !cmp) : ((sum & 0x4000000) != 0 || cmp);
			bool status = !held && !zero && stop;
			uint32_t v = sum & 0xffff;
			if (!status && !held) v |= sum & 0x3ff0000;
			if (one && held) v |= (R(CR3) & 0xf0) << 18;
			if (status) { v |= dest << 18; v &= ~0xffffu; }
			W(one ? NV1 : NV0, v & 0x3ffffff);
			W(one ? ST1 : ST0, status);
			break;
		}
		case STW_R0: st_write(0, R(NV0)); break;
		case STW_R1: st_write(1, R(NV1)); break;
		case INT_R0: case INT_R1: case INT_E1: case INT_E2: {
			Reg f = op == INT_R0 ? ST0 : op == INT_R1 ? ST1 : op == INT_E1 ? END1 : END2;
			uint32_t v = op == INT_R0 ? (0xc0 | i) : op == INT_R1 ? (0xc0 | i | 32) : op == INT_E1 ? (0x40 | ((i + 1) & 31))
			                                                                                     : (0x40 | ((i + 1) & 31) | 32);
			uint32_t pend = R(INTF), old = R(INTV);
			int kind = op == INT_R0 ? 0 : op == INT_R1 ? 1 : op == INT_E1 ? 2 : 3;
			if (cover.on && r[f]) cover.tests[kind]++;
			if (R(f) && !pend) { W(INTF, 1); W(INTV, v); if (set_int) set_int(true); if (cover.on) cover.ints[kind]++; }
			else { W(INTF, pend); W(INTV, old); }
			break;
		}
		// ---- synth ----
		case ADD_T9: { add(); uint32_t t8 = ((R(WAVE) >> 8) << 6) + ((R(SM1) >> 1) & 0x3ffe); W(T9, clamp_a(t8)); break; }
		case ADD_T5: { add(); uint32_t t3 = ((R(WAVE) << 6) & 0x3fc0) + ((R(SM0) >> 1) & 0x3ffe); W(T5, (clamp_a(t3) >> 2) | 0x2000); break; }
		case ADD_T12: {
			add();
			uint32_t t11 = R(T9) + ((R(NV0) >> 12) & 0x3fff);
			uint32_t c = (t11 >> 14) & 1; t11 &= 0x3fff;
			uint32_t t31 = t11 & 0x1fff;
			if ((t11 & 0x2000) || c) t31 = 0x1fff;
			uint32_t t12 = t11 & 0x1fff;
			if (c || (t11 & 0x3c00) == 0x3c00) t12 = 0x1bff;
			if (!c && !(t11 & 0x2000)) t12 = 0;
			W(T12, t12 | 0x2000); W(T31, t31);
			break;
		}
		case POW_P1: pow_rom(((R(T12) & 0x1fff) << 2) | 0x8000); break;
		case EXS_P1: W(P1, exs()); break;
		case ADD_T14: { add(); uint32_t t14 = (R(T5) ^ 0x3fff) + R(T12) + 1; W(T14C, (t14 >> 14) & 1); break; }
		case POW_P2: {
			uint32_t e2 = R(T14C) ? (~R(T5) & 0xfff) : (~R(T12) & 0xfff);
			pow_rom((((e2 | 0x1000) << 2) | 0x8003) & 0xffff);
			break;
		}
		case EXS_P2: W(T21, (exs() >> 4) & 0x7fff); break;
		case ADD_T30: {
			add();
			uint32_t t18 = ((R(CTRL) & 32) && (i & 1)) ? 0x7ffe : R(SM2);
			if (!((R(CTRL) & 32) && (i & 1))) {} // SM2 read in both cases above when not a ring slot
			W(T30, clamp_b((R(NV1) >> 12 & 0x3fff) + ((t18 >> 1) & 0x3ffe) + 1));
			break;
		}
		case ADD_L2: { add(); uint32_t l1 = (~R(PHASE) >> 3) & 0xffff; W(L2, (l1 + R(T21) + 0x10001) & 0x1ffff); break; }
		case MUL_M2: case MUL_M3: {
			uint32_t ph = R(PHASE);
			int32_t m1 = (ph >> 6) & 0xfff;
			if (ph & 0x40000) m1 |= 0x3000;
			W(op == MUL_M2 ? M2 : M3, (uint32_t)mul(m1, op == MUL_M2 ? (R(P1) >> 4) & 127 : (R(P1) >> 11) & 127));
			break;
		}
		case MUL_M4: W(M4, (uint32_t)mul(R(L2) >> 3, (R(P1) >> 4) & 127)); break;
		case MUL_M5: W(M5, (uint32_t)mul(R(L2) >> 3, (R(P1) >> 11) & 127)); break;
		case ADD_T32: { add(); W(T32, clamp_b(R(T30) + (R(T31) << 1) + 1)); break; }
		case LS_1: {
			uint32_t l1 = (~R(PHASE) >> 3) & 0xffff;
			uint32_t ix1 = (l1 >> 5) & 0x7ff;
			if (ix1 & 0x200) ix1 ^= 0x400;
			ix1 ^= 0x200;
			if (!(R(CTRL) & 64)) ix1 &= ~0x400u;
			uint32_t q = ix1 & 0x1ff;
			if (ix1 & 0x200) q ^= 0x1ff;
			W(LS1, ls_rom(q));
			break;
		}
		case LS_2: {
			uint32_t l5 = ~R(T12) & 0x1fff, l6 = 0x1ff;
			if ((l5 & 0x1c00) == 0x1c00) l6 = (~l5 >> 1) & 0x1ff;
			W(LS2, ls_rom(l6));
			break;
		}
		case ADD_L3: case ADD_L4: {
			add();
			int32_t ma = RS_(op == ADD_L3 ? M2 : M4), mb = RS_(op == ADD_L3 ? M3 : M5);
			uint32_t a = (ma >> 8) & 0x3ffff, b = (mb >> 1) & 0x3ffff, s = a + b;   // 18-bit operands, carry in bit 18
			uint32_t c16 = (((a & 0xffff) + (b & 0xffff)) >> 16) & 1;               // the carry out of the low 16 bits
			W(op == ADD_L3 ? L3 : L4, s & 0x7ffff); W(op == ADD_L3 ? L3C : L4C, c16);
			break;
		}
		case LS_3: case LS_4: {
			uint32_t ix = ((R(op == LS_3 ? L3 : L4) & 0xffff) >> 1) & 0x7ff;
			if (ix & 0x200) ix ^= 0x1ff;
			W(op == LS_3 ? LS3 : LS4, ls_rom(ix & 0x1ff));
			break;
		}
		case GL_FL: {
			// glue: the w4xx signals of la32.cpp, the sign of w1 / w2, the resonance operands t45 / t44
			uint32_t l3s = R(L3), l4s = R(L4), l3 = l3s & 0xffff, l4 = l4s & 0xffff, l3c = R(L3C), l4c = R(L4C);
			uint32_t l3_ = l3s & 0x3ffff, l4_ = l4s & 0x3ffff, l3c_ = (l3s >> 18) & 1, l4c_ = (l4s >> 18) & 1;
			int32_t m2 = RS_(M2), m3 = RS_(M3), m4 = RS_(M4), m5 = RS_(M5);
			bool w403 = !(l3c || (l3 & 0xfc00) || ((m3 >> 8) & 0x1e00));
			bool w408 = !(!l3c && !((((m3 >> 8) & 0x1000) != 0) ^ (((m2 >> 8) & 0x8000) != 0))) && ((m3 >> 8) & 0x1e00) == 0x1e00 && (l3 & 0xfc00) == 0xfc00;
			bool w404 = !(l4c || (l4 & 0xfc00) || ((m5 >> 8) & 0x1e00));
			bool w409 = !(!l4c && !((((m5 >> 8) & 0x1000) != 0) ^ (((m4 >> 8) & 0x8000) != 0))) && ((m5 >> 8) & 0x1e00) == 0x1e00 && (l4 & 0xfc00) == 0xfc00;
			bool w326 = (R(L2) & 0x10000) != 0;
			bool w417 = !(w326 || w403), w402 = !(!w326 && w403), w419 = !(w408 || !w326), w407 = !(w326 && w408);
			bool w418 = !(w326 || w404), w429 = !(!w326 && w404), w413 = !(!w326 || w409), w430 = !(w326 && w409);
			uint32_t l1 = (~R(PHASE) >> 3) & 0xffff;
			uint32_t ix1 = (l1 >> 5) & 0x7ff;
			if (ix1 & 0x200) ix1 ^= 0x400;
			ix1 ^= 0x200;
			uint32_t ctrl = R(CTRL);
			if (!(ctrl & 64)) ix1 &= ~0x400u;
			bool w467 = ix1 & 0x400;
			uint32_t ix3 = (l3 >> 1) & 0x7ff, ix4 = (l4 >> 1) & 0x7ff;
			if (ix3 & 0x200) ix3 ^= 0x1ff;
			if (ix4 & 0x200) ix4 ^= 0x1ff;
			bool w464 = w326 ? (w467 ^ ((ix4 & 0x400) == 0)) : (w467 ^ ((ix3 & 0x400) == 0));
			bool sign1 = w467 ^ w326, sign2 = !w464;
			W(FL, w402 | w407 << 1 | w417 << 2 | w419 << 3 | w418 << 4 | w429 << 5 | w413 << 6 | w430 << 7 | sign1 << 8 | sign2 << 9);
			uint32_t t44 = la32_resrom[(ctrl >> 13) & 7];
			if (w326) t44 ^= 255;
			uint32_t t45 = 0;
			if (w326) {
				t45 |= (l4_ >> 5) & 0x1ff;
				int w348 = (m5 >> 8) & 0xffff;
				int w352 = !(((w348 & 0x1000) != 0) ^ (((m4 >> 8) & 0x8000) != 0));
				int w353 = !(w352 && !l4c_);
				int w354 = w353 && (w348 & 0x800) != 0;
				t45 |= (w354 ? (l4_ >> 14) & 15 : 0) << 9;
				t45 |= 0x2000;
			} else {
				t45 |= (l3_ >> 5) & 0x1ff;
				int w348 = (m3 >> 8) & 0xffff;
				int w355 = !(l3c_ != 0 || (w348 & 0x800) != 0);
				t45 |= (w355 ? (l3_ >> 14) & 15 : 15) << 9;
			}
			W(T45, t45); W(T44, t44);
			break;
		}
		case ADD_T50: {
			add();
			uint32_t t36 = (R(CTRL) >> 8) & 31, t37 = t36 << 8;
			if (t36) t37 |= 0x2000;
			W(T50, floor0(t37 + (R(LS2) ^ 0x3fff) + 1));
			break;
		}
		case ADD_T34: { add(); uint32_t l8 = (R(CTRL) & 64) ? (R(LS1) ^ 0x3fff) : 0x3fff; W(T34, floor0(l8 + R(T32) + 1)); break; }
		case ADD_T52: add(); W(T52, floor0(R(T50) + R(T34) + 1)); break;
		case MUL_T42: W(T42, (uint32_t)mul(R(T45), R(T44))); break;
		case ADD_T53: {
			add();
			uint32_t fl = R(FL), ls3 = R(LS3), t40 = 0;
			bool w402 = fl & 1, w407 = fl & 2, w417 = fl & 4, w419 = fl & 8;
			if (!w407 || !w402) t40 = (ls3 ^ 0x1fff) << 1;
			if (w417) t40 = ls3 ^ 0x3fff;
			if (w419) t40 = 0x3fff;
			W(T53, floor0(R(T52) + t40 + 1));
			break;
		}
		case ADD_T56: {
			add();
			uint32_t fl = R(FL), ls3 = R(LS3), ls4 = R(LS4), t55 = 0;
			bool w402 = fl & 1, w407 = fl & 2, w417 = fl & 4, w419 = fl & 8, w418 = fl & 16, w429 = fl & 32, w413 = fl & 64, w430 = fl & 128;
			if (!(w429 && w430)) t55 |= ls4 ^ 0x3fff;
			if (!(w402 && w407)) t55 |= ls3 ^ 0x3fff;
			if ((w417 && w418) || (w419 && w413)) t55 |= 0x3fff;
			W(T56, floor0(R(T34) + t55 + 1));
			break;
		}
		case ADD_T46: {
			add();
			uint32_t t42 = R(T42);   // the 22-bit product, sign-extended (la32.cpp: the int as uint32)
			uint32_t t43 = (~t42 >> 1) & 0x3ff;
			if (((uint32_t)(int32_t)t42 >> 15) == 0) t43 |= (~t42 >> 1) & 0x3c00;
			W(T46, floor0(R(T53) + t43 + 1));
			break;
		}
		case ADD_T49: {
			add();
			uint32_t fl = R(FL), ls4 = R(LS4), t48 = 0;
			bool w418 = fl & 16, w429 = fl & 32, w413 = fl & 64, w430 = fl & 128;
			if (!(w430 && w429)) t48 = (ls4 ^ 0x1fff) << 1;
			if (w418) t48 |= 0x3fff;
			if (w413) t48 = ls4 ^ 0x3fff;
			uint32_t t47 = R(T46) + t48 + 1, c = (t47 >> 14) & 1;
			W(T49, floor0(t47)); W(ZS, (t47 & 0x3800) == 0 || !c);
			break;
		}
		case POW_W1S: pow_rom(R(T56) << 2); break;
		case EXS_W1S: { uint32_t w = exs(); if (R(SFLIP) ^ ((R(FL) >> 8) & 1)) w = ~w; W(W1, w & 0xfffff); break; }
		case POW_W2S: pow_rom(R(T49) << 2); break;
		case EXS_W2S: { uint32_t w = exs(); if (!R(ZS) && (R(SFLIP) ^ ((R(FL) >> 9) & 1))) w = ~w; W(W2, w & 0xfffff); break; }
		case ADD_PREW: {
			add();
			int32_t ot4 = (int32_t)((R(W1) >> 5) << 17) >> 17, ot3 = (int32_t)((R(W2) >> 5) << 17) >> 17;
			W(PRE, (uint32_t)(ot3 + (ot4 >> 1) + (ot4 & 1)));
			break;
		}
		// ---- PCM ----
		case GL_PCMA: {
			uint32_t ph = (R(PHASE) >> 8) & 0x3ffff, ctrl = R(CTRL), bh = (R(WAVE) >> 8) & 255;
			uint32_t m = w271_of((ctrl >> 12) & 15);
			bool end = ((ph >> 11) & m) != 0 && !(ctrl & 0x8000);
			uint32_t wa = (ph & 0x7ff) << 1;
			wa |= (m & bh) << 12;
			wa |= ((m ^ 127) & (ph >> 11)) << 12;
			if (bh & 0x80) wa |= 0x80000;
			W(PH, ph); W(END1, end); W(WA1, wa & 0xfffff);
			break;
		}
		case PCMQ1: use(U_PCMQ); W(PA1, R(WA1)); break;
		case PCMQ2: use(U_PCMQ); W(PA2, R(WA2)); break;
		case ADD_PH2: add(); W(PH2, (R(PH) + 1) & 0x3ffff); break;
		case GL_PCMB_I: case GL_PCMB_2: {
			bool mode = op == GL_PCMB_I;
			uint32_t ph = R(mode ? PH2 : PH), ctrl = R(CTRL), wave = R(WAVE), bh = (wave >> 8) & 255, bl = wave & 255;
			uint32_t m = w271_of(((ctrl >> (mode ? 12 : 8)) & 15));
			bool w282 = mode ? (ctrl & 0x8000) : (ctrl & 0x800);
			bool end = ((ph >> 11) & m) != 0 && !w282;
			uint32_t wa = (ph & 0x7ff) << 1;
			wa |= ((m ^ 127) & (ph >> 11)) << 12;
			uint32_t b = mode ? bh : bl;
			wa |= (m & b) << 12;
			if (b & 0x80) wa |= 0x80000;
			W(END2, end); W(WA2, wa & 0xfffff);
			break;
		}
		case ADD_T27: add(); W(T27, clamp_b((R(NV0) >> 12) + 0x3ffe + 1)); break;
		case ADD_T22: add(); W(T22, clamp_b((R(NV1) >> 12) + 0x3ffe + 1)); break;
		case PCMD1: case PCMD2: {
			use(U_PCMD);
			uint32_t a = R(op == PCMD1 ? PA1 : PA2);
			W(op == PCMD1 ? PD1 : PD2, pcm ? (pcm[a & 0xfffff] | pcm[(a | 1) & 0xfffff] << 8) : 0);
			break;
		}
		case ADD_T23: case ADD_T25_I: case ADD_T25_2: {
			add();
			bool first = op == ADD_T23;
			uint32_t pd = R(first ? PD1 : PD2), sl = pd & 255, sh = pd >> 8, d = 0;
			if (!R(first ? END1 : END2)) {
				if (R(CR1) & 0x40) d = (sh & 0x3f) | ((sl & 0x7f) << 6) | ((sh & 0x40) << 7);
				else if (sl & 0x3f) d |= 0x2000;
			}
			uint32_t t = d + R(first ? T27 : op == ADD_T25_I ? T27 : T22) + 1, c = (t >> 14) & 1;
			t &= 0x3fff;
			bool zero = (t & 0x3800) == 0 || !c;
			if (first) zero = zero && (R(CTRL) & 64);
			W(first ? T24 : T26, c ? t : 0); W(first ? Z1 : Z2, zero);
			break;
		}
		case POW_W1P: pow_rom(R(T24) << 2); break;
		case POW_W2P: pow_rom(R(T26) << 2); break;
		case EXS_W1P: case EXS_W2P: {
			bool first = op == EXS_W1P;
			uint32_t w = exs();
			bool sign = (R(first ? PD1 : PD2) & 0x80) != 0;
			if (!R(first ? Z1 : Z2) && (R(SFLIP) ^ sign)) w = ~w;
			W(first ? W1 : W2, w & 0xfffff);
			break;
		}
		case MUL_O1: W(O1, (uint32_t)mul(R(W1) >> 6, ((R(PHASE) >> 1) & 127) ^ 127)); break;
		case MUL_O2: W(O2, (uint32_t)mul(R(W2) >> 6, (R(PHASE) >> 1) & 127)); break;
		case ADD_PREI: add(); W(PRE, (uint32_t)((RS_(O1) >> 7) + (RS_(O2) >> 7))); break;
		// ---- back part ----
		case RG_R: {
			use(U_RGR);
			int b = fault_ring ? bank : bank ^ 1;   // the previous frame's bank (fault: this frame's, written one slot ago)
			W(RS, (uint32_t)(int32_t)ring[b][(i - 1) & 31]);
			break;
		}
		case RG_W: use(U_RGW); ring[bank][i] = (int16_t)((int32_t)(R(PRE) << 18) >> 18); break;   // the low 14 bits
		case MUL_OT5: case MUL_OT6: {
			int32_t ot7 = RS_(PRE);
			int32_t ot8 = (ot7 >> 7) & 127;
			if (ot7 & 0x2000) ot8 |= 128;
			W(op == MUL_OT5 ? OT5 : OT6, (uint32_t)mul(RS_(RS), op == MUL_OT5 ? ot8 : (ot7 & 127)));
			break;
		}
		case ADD_OOR: add(); W(OOR, (uint32_t)((RS_(OT5) >> 6) + (RS_(OT6) >> 13))); break;
		case MUL_PAN: case MUL_PAN_R: {
			uint32_t c = R(CTRL), pan1 = 0;
			if (c & 4) pan1 |= 0x49;
			if (c & 2) pan1 |= 0x24;
			if (c & 1) pan1 |= 0x12;
			W(OT1, (uint32_t)mul(RS_(op == MUL_PAN ? PRE : OOR), pan1));
			break;
		}
		case ACC_A: {
			use(U_ACC); add();
			int32_t ot1 = RS_(OT1);
			int ch = (R(CTRL) >> 3) & 3;
			if (!ring_mute(i)) acc[ch] += (ot1 >> 7) + ((ot1 >> 6) & 1);
			break;
		}
		case ADD_OT2: case ADD_OT2_R: {
			add();
			int32_t ot1 = RS_(OT1);
			W(OT2, (uint32_t)(RS_(op == ADD_OT2 ? PRE : OOR) + (~ot1 >> 7) + ((~ot1 >> 6) & 1)));
			break;
		}
		case ACC_B: {
			use(U_ACC); add();
			uint32_t c = R(CTRL);
			if ((c & 7) != 7 && !ring_mute(i)) acc[((c >> 3) & 3) | 4] += RS_(OT2);
			break;
		}
		// ---- smoothing ----
		case RD_TG: { uint32_t p = (i - 1) & 31; W(TG, rf_read(5, (p & 0x18) | (p & 3))); break; }
		case ADD_SM3: case ADD_SM5: {
			add();
			int k = (i & 7) - 1;
			uint32_t c1 = R(k == 0 ? SM0 : k == 1 ? SM1 : SM2);
			if (op == ADD_SM3) {
				uint32_t t3 = (~(c1 >> 1) & 0x3fff) + ((R(TG) >> 2) & 0x3ffe) + 1;
				uint32_t t4 = (t3 >> 6) & 0xff;
				if (!(t3 & 0x4000)) t4 |= 0xff00;
				W(SMT4, t4); W(SMC, (t3 >> 14) & 1);
			} else W(SMT5, (c1 + R(SMT4) + R(SMC)) & 0x7fff);
			break;
		}
		case WR_SM: rf_write(5, 4 | (i & 0x18) | (i & 3), R(SMT5)); break;
		case RD_SM0: case RD_SM1: case RD_SM2: {
			uint32_t a = 4 | (((i >> 4) ^ (i >> 3)) & 1) << 4 | ((i & 8) == 0 ? 8 : 0);
			int k = op - RD_SM0;
			W(SM0 + k, rf_read(5, a + 1 + k) & 0x7fff);
			break;
		}
		case OUTL: {
			use(U_ACC);
			auto sat = [](int32_t x) { return (int16_t)(x < -32768 ? -32768 : x > 32767 ? 32767 : x); };
			for (int k = 0; k < 8; k++) acc_frame[k] = acc[k];
			words[0] = sat(acc[6]); words[1] = sat(acc[0]); words[2] = sat(acc[2]); words[3] = sat(acc[4]);
			memset(acc, 0, sizeof acc);
			bank ^= 1;
			break;
		}
		default: fprintf(stderr, "la32sched: no operation %d\n", op); exit(2);
		}
		if (chk) verify();
	}

	void run_slot(int i) {
		using namespace la32s;
		slot = i;
		mid.clear();
		if (slot_begin) slot_begin(frame * 32 + i);
		size_t mi = 0;
		auto mid_to = [&](int c) { for (; mi < mid.size() && mid[mi].clk <= c; mi++) write(mid[mi].off, mid[mi].v); };
		int role = ((i & 7) >= 1 && (i & 7) <= 3) ? 1 : (i & 7) == 7 ? 2 : 0, last = i == 31;
		// clocks 0-1: the same for every type (table_check); then the type from the CTRL register
		const std::vector<Step> &pre = lists[0][0][role][last];
		size_t j = 0;
		for (; j < pre.size() && pre[j].clk < 2; j++) { mid_to(pre[j].clk); exec(pre[j].op); }
		uint32_t ctrl = r[CTRL];
		int type = !(ctrl & 0x80) ? 0 : (ctrl & 0x40) ? 1 : 2;
		int ring_on = (ctrl & 0x20) && type != 1;
		const std::vector<Step> &v = lists[type][ring_on][role][last];
		for (size_t k = 0; k < v.size(); k++) if (v[k].clk >= 2) { mid_to(v[k].clk); exec(v[k].op); }
		mid_to(NCLK - 1);
		pin = r[INTF] != 0;
		int32_t pre_v = (int32_t)r[PRE], oo = ring_on ? (int32_t)r[OOR] : pre_v;
		if (cover.on) {
			cover.type[type][ring_on]++;
			if (type == 1 && (ctrl & 0x20)) cover.pi_ring++;
			if (type) ((r[CR1] & 0x40) ? cover.fine : cover.coarse)++;
			if (r[W46] & 1) cover.held++;
			if (ring_on && r[RS] && i == 0) cover.ring0++;
			if (ring_on && r[RS] && i && !(i & 1)) cover.ringeven++;
			if (ring_on && r[RS] && (type || (rf[4][(i - 1) & 31] & 0x80))) cover.ringpcm++;
			if (role == 1) cover.smu++;
			if (role == 2) cover.sml++;
			if (last) {
				cover.frames++;
				for (int k = 0; k < 4; k++) if (words[k] == 32767 || words[k] == -32768) { cover.sat++; break; }
			}
		}
		last_oo = oo;
		if (slot_out) slot_out(i, oo);
		if (slot_pre) slot_pre(i, pre_v, (int32_t)r[RS]);
		if (dump && (long)frame >= dump_from && (dump_count < 0 || (long)frame < dump_from + dump_count)) {
			fprintf(dump, "S %llu %d %07X %07X %07X %02X %04X %04X %04X %u %02X %d %d %d %d\n", (unsigned long long)frame, i,
			        st[0][i], st[1][i], st[2][i], r[W46], r[SM0], r[SM1], r[SM2], r[INTF], r[INTV], pre_v, oo, (int32_t)r[RS],
			        pin ? 1 : 0);
			if (dump_regs) {
				fprintf(dump, "R");
				for (int x = 0; x < NREG; x++) if (!REGS[x].pers) fprintf(dump, " %s=%X", REGS[x].name, r[x]);
				fprintf(dump, "\n");
			}
			if (last) {
				fprintf(dump, "F %llu", (unsigned long long)frame);
				for (int k = 0; k < 8; k++) fprintf(dump, " %d", acc_frame[k]);
				for (int k = 0; k < 4; k++) fprintf(dump, " %d", words[k]);
				fprintf(dump, "\n");
			}
		}
	}
};

inline uint32_t la32sched_t::logsin_rom[512];
inline bool la32sched_t::chk = false, la32sched_t::fault_ring = false;
inline la32sched_t::Cover la32sched_t::cover;
inline FILE *la32sched_t::dump = nullptr;
inline long la32sched_t::dump_from = 0, la32sched_t::dump_count = -1;
inline bool la32sched_t::dump_regs = false;
inline std::vector<la32s::Step> la32sched_t::lists[3][2][3][2];
