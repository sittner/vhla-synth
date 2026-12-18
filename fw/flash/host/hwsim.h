/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * hwsim.h: the flash CPU's hardware on the host (fw/flash/hw.h's registers and windows), written so that the RTL
 * (hdl/flash_cpu) can read it as the description of what each register must do. The program's own sources run against it unchanged
 * (built with -DFCPU_HOST); the judge (fw/flash/judge) drives the outside (the main CPU, the power, the power-fail
 * pin) and watches it through sim_obs.
 *
 * The clock: sim_clk counts clocks of 10.17 ns (98.304 MHz). Time passes only in the program's hardware accesses
 * (their costs below, as the core's cycle bench measured the loops), in the SPI master's bytes (33 clocks) and in
 * sim_idle / sim_wait (host only: the program has nothing to do until a time it names or an input changes).
 */
#ifndef HWSIM_H
#define HWSIM_H

#include <stdint.h>
#include <setjmp.h>

#define SIM_FLASH_SIZE  0x800000u
#define SIM_HR_SIZE     0x800000u
#define SIM_CLK_HZ      98304000u
#define SIM_MS          98304u

/* access costs in clocks: a register read 6, a register write 4; a HyperRAM read 60, the compare's cost per 32-bit
   read with the loop around it on the block with its HyperRAM port (hdl/flash_cpu/README.md 7.3: (b) 53.5 clocks per
   word of the compare, 60 with the PCM beside it; the port serves a two-word read as two single reads; the cycle bench's 21 was
   the idle bus with two-word reads, and the host's saves ran 2.3 times too fast against the whole-power-on RTL: an
   entry's snapshot and compare 6.44 ms here, 14.67 ms there); a HyperRAM write 6 (posted; the write port is busy 17
   clocks, 7.3's 16 / 17, a later HyperRAM access waits for it) */
#define C_REG_RD        6
#define C_REG_WR        4
#define C_HR_RD         60
#define C_HR_WR         6
#define C_HR_WPORT      17
#define C_SPI_BYTE      33
#define D_STORE         4       /* a main CPU store: its counter counts at the strobe, its HyperRAM write lands this
                                   many clocks later (the main CPU has priority at the arbiter) */

/* ---- the memories (static: one process runs every power-on of a case) */
extern uint8_t sim_flash[SIM_FLASH_SIZE];
/* the bytes that took a program since their sector's last completed erase [D: nothing is
   programmed over cells not erased since their last program]: a page program marks the bytes it clears bits in when
   it starts (a cut one may leave weak cells that read FFH), a completed erase clears its sector, a cut erase leaves
   marked what still reads programmed (its pulse acted on the rest; no reading tells more); sim_touch_from_flash at a
   case's start marks what reads programmed */
extern uint8_t sim_touched[SIM_FLASH_SIZE];
extern const uint8_t *sim_op_data;      /* at OBS_OP of a program: its 256 bytes (the page's, FFH where none) */
extern uint8_t sim_erase_open[SIM_FLASH_SIZE >> 16];   /* per sector: an erase started and not completed since (cut):
                                                          its cells may be only partly erased whatever they read */
void sim_touch_from_flash(void);
extern uint8_t sim_hr[SIM_HR_SIZE];
extern uint8_t sim_mrom[0x2000], sim_eprom[0x10000];
extern uint64_t sim_clk;

/* ---- the flash part and its times */
struct sim_part {
    int micron;                 /* RDID 20 BA 17, takes 70H / 50H; else ISSI 9D 60 17 */
    int tmax;                   /* the data sheet's maxima instead of the typical times */
};
extern struct sim_part sim_part;
uint64_t sim_t_pp(void);        /* a page program's time in clocks */
uint64_t sim_t_se(void);        /* a 64 KiB erase's time */

/* ---- the cut: by step (the n-th program or erase since sim_ops was cleared, with a residue) or by time */
/* the cut residues (host/residues.c, a table): class r of an operation kind (1 program, 2 erase) */
int sim_nres(int kind);
const char *sim_res_name(int kind, int res);
void sim_residue_apply(int kind, int res, uint8_t *base, uint32_t len, const uint8_t *data, int bad);
extern long sim_ops;            /* programs and erases started (S# rose behind a complete PP / SE) */
extern long sim_cut_op;         /* cut when this operation starts, with sim_cut_res (0: none) */
extern int sim_cut_res;
extern uint64_t sim_cut_clk;    /* cut at this clock (0: none); an operation running then gets sim_cut_res */
extern jmp_buf *sim_cut_jmp;    /* where a cut returns to (the program's state is gone) */
extern jmp_buf *sim_off_jmp;    /* the outside ended the power-on at an idle moment (a clean power cycle): the
                                   program's next idle returns there, wherever it idles (its state is gone) */
extern int sim_cut_kind;        /* what the last cut hit: 0 nothing running, 1 a program, 2 an erase */
extern uint32_t sim_cut_addr;
extern uint64_t sim_rng;
uint32_t sim_rand(void);
void sim_power_cut(void);       /* the power goes now: the running operation gets its residue, longjmp */

/* ---- faults of the flash (scenarios, principle 6) */
enum { F_NONE, F_BADPAGE, F_STUCK, F_SLOW, F_WEAK };
struct sim_fault {
    int kind;                   /* F_BADPAGE: a program of this page leaves bit 0 of its first byte at 1 (its read
                                   back fails); F_STUCK: the operation with number `op` never ends (WIP stays 1 until
                                   the power goes); F_SLOW: it ends only after `slow` clocks; F_WEAK: the byte at
                                   `addr` reads as it is in boot mode; its first read after it flips bit 0 for good
                                   (weak cells: the read moves and stays) */
    uint32_t addr;              /* F_BADPAGE: the page; F_WEAK: the byte */
    long op;                    /* F_STUCK / F_SLOW: the operation's number (sim_ops) */
    uint64_t slow;
};
#define SIM_NFAULT 4
extern struct sim_fault sim_fault[SIM_NFAULT];

/* ---- the outside, as the main CPU and the board see it */
extern int sim_boot;            /* the `boot` signal: the main CPU in boot mode */
extern int sim_pfail;           /* the power-fail pin low (the pin, before the filter; set it by sim_set_pfail) */
void sim_set_pfail(int low);    /* the pin changes now */
int  sim_pf_filtered(void);     /* what the program reads at PFAIL: the pin through the 1 ms filter, "low" for the
                                   first 1 ms after reset (hdl/flash_cpu/rtl/fcpu_io.vhd) */
uint64_t sim_pf_since(void);    /* when the filtered value took its present value */
#define SIM_PF_FILT 98304u      /* the filter: 1 ms of unchanged pin */
extern int sim_main_held;       /* the main CPU held in reset by the flash CPU */
extern uint32_t sim_card_base, sim_card_reg, sim_settings;
extern uint32_t sim_cnt[2];     /* the write counters */
extern uint64_t sim_wake;       /* the outside wants sim_outside() at this clock (~0: never) */
extern void (*sim_outside)(void);
extern int sim_wip(void);       /* the flash is busy (for the judge's "the clean-up ended") */

/* the channel, the main CPU's side (FC10-FC1A, docs/system.md 7.4.2 "The command channel") */
enum { MC_CMD = 0x10, MC_STATUS, MC_RESULT, MC_ARG0, MC_ARG1, MC_ARG2, MC_ARG3, MC_ARG4, MC_BUFPTR, MC_BUFDATA,
       MC_PROGRESS };
void mc_write(int reg, uint8_t v);
uint8_t mc_read(int reg);
extern uint8_t sim_buf[256];

void sim_power_on(void);        /* everything but the flash to its power-on state; the HyperRAM holds junk */
void sim_store(int w, uint32_t off, uint8_t v);   /* a main CPU store into window w (0 tone RAM, 1 card): 1 taken */
void sim_tick(uint64_t n);      /* time passes (the outside's events are delivered on the way) */

/* ---- what the judge watches (the outside: the SPI lines, the HyperRAM port, the registers) */
enum {
    OBS_OP,                     /* a program (b = 1) or erase (b = 2) starts at a: the flash as before it */
    OBS_OP_END,                 /* it ended and took effect (a, b as above) */
    OBS_READ,                   /* a READ ended: a = its first address, b = the bytes read */
    OBS_HR_WR,                  /* the flash CPU wrote the HyperRAM at offset a (b bytes) */
    OBS_HR_RD,                  /* the flash CPU read the HyperRAM at offset a */
    OBS_CNT_PRE,                /* the flash CPU's read of write counter b samples now (a store here counts in it) */
    OBS_CNT_RD,                 /* the flash CPU read write counter b (a = its value; a store from here on does not count in it) */
    OBS_DONE,                   /* the flash CPU ended a command (BUSY 0) */
    OBS_MAIN,                   /* the flash CPU wrote R_MAIN: b = the value */
    OBS_CARD,                   /* the card register or base was written */
    OBS_REFUSED,                /* the gate refused a command: a = its first byte, b = the second */
    OBS_STATUS,                 /* the flash CPU wrote STATUS: b = the bits */
    OBS_CMD_TAKEN,              /* the flash CPU read the command code (it takes the command now): a = the code */
    OBS_TIMER,                  /* the flash CPU read its timer */
    OBS_PF_RD,                  /* the flash CPU read the power-fail input: a = the value (1 low) */
    OBS_WCMD,                   /* a command byte that writes or changes status bits (06, 04, 50, 02, D8): a = the code */
    OBS_OP_CMD,                 /* a program (b = 1) or erase (b = 2) command's first byte was taken (it starts at S# high) */
    OBS_JUMP,                   /* sim_idle (a = 0) / sim_wait (a = 1) skipped the program's loop to now: the loop
                                   read both counters and the power-fail input just before (SIM_LOOP), so the time
                                   skipped counts as read (with the main CPU held: not looked at) */
};
extern void (*sim_obs)(int ev, uint32_t a, uint32_t b);

uint32_t sim_crc32(const uint8_t *p, uint32_t n);

/* host only, called by the program (main.c, flash.c; README "host-only lines"): nothing to do before the program's
   timer reaches `until` (0: no time named) or an input changes; the clock goes on to the earlier */
extern uint64_t sim_jumps;           /* how often sim_idle / sim_wait skipped the program's loop ahead (its
                                        counter reads in that time are not made: the judge's gap figure skips them) */
#define SIM_LOOP 1000u               /* a jump only within this many clocks (10 us) after the program read both counters and
                                      the input: one turn of the loop that the jump stands for (else it turns once more) */
void sim_idle(uint32_t until);
void sim_wait(uint32_t until);  /* polling the flash's WIP until it clears or the timer reaches `until` */

/* the program's state at a power-on (host/fwstate.c: its .data / .bss to their initial values) */
void fw_state_reset(void);

#endif
