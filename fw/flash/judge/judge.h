/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * judge.h: the judge's engine (judge.c) and the scenarios (scen.c). The scenarios are data: events of the outside
 * (the main CPU's stores, its commands on the channel, the power-fail pin, the power) on the model's clock, and
 * triggers that fire a store when the outside sees the program reach a point (a write into the safe harbor, a
 * program of the flash); nothing calls into the program.
 */
#ifndef JUDGE_H
#define JUDGE_H

#include <stdint.h>

#define IMG     0x8000
#define NIDX    65                  /* 0-63 the cards, 64 the tone RAM */
#define TONE    64
#define NOCARD  0xFF
#define SEC(x)  ((uint64_t)((x) * 98304000.0))

/* ---- events (scen.c builds them, judge.c runs them) */
enum ev_kind {
    EV_STORE,                       /* a store of the firmware: window w (0 tone RAM, 1 card), offset, value */
    EV_SAME,                        /* the same value stored again (W1 at power-on) */
    EV_FLIP,                        /* the memory test's write of the inverse and the restore (W11) */
    EV_CMD,                         /* a command on the channel: code, args, the page buffer, the expected RESULT */
    EV_PF,                          /* the power-fail input: value 1 low, 0 high again */
    EV_POWER,                       /* a clean power cycle (when the flash is idle); value 1: CARD + COPY held */
    EV_OFF,                         /* the power goes at this time, whatever runs (a cut by time of the scenario) */
    EV_EXIT,                        /* the loader ends: "done" (the firmware starts) */
    EV_FAULT,                       /* a fault of the flash from here on: value = index into the scenario's faults */
    EV_MARK,                        /* the judge notes a point (value: what it checks there, MARK_*) */
};
enum { MARK_FAILSTATE = 1,          /* STATUS bit 4 must be set here (and no flash write from here on) */
       MARK_SAVED = 2,              /* the flash holds the newest moment of the tone RAM and the mounted card */
       MARK_PF_SAVED = 3 };         /* MARK_SAVED behind a power-fail edge, with the accepted case [D]: at the
                                       Micron maxima the second window (the card) may miss its last
                                       change when no operation of the power-fail save went into any slot but the
                                       tone RAM's (its entry not started: the deadline); the tone RAM always strict */

struct ev {
    uint64_t t;                     /* clocks after the firmware started (a loader phase: in order, no time) */
    int kind, w, value;
    uint32_t off, args;
    int code, expect;               /* EV_CMD: the code, the expected RESULT (-1 not checked) */
    const uint8_t *buf;             /* EV_CMD: 256 bytes into the page buffer before the command (or NULL) */
};

/* triggers: a store when the outside sees the program at a point */
enum { TR_HARBOR,                   /* the n-th write of the safe harbor at offset `at` */
       TR_SHADOW_RD,                /* the n-th read of the tone RAM's shadow at offset `at` (the compare) */
       TR_PP,                       /* the n-th page program into a record's data (slot +8000 ...) */
       TR_CNT,                      /* the n-th read of write counter `at`: counted in that read */
       TR_CNT_AFTER };              /* the same read, just behind its sample: counted in the next */
struct trig { int kind, n, w, count; uint32_t at, off; uint8_t v; };

struct scen {
    const char *name;
    void (*setup)(void);            /* events from a fresh unit (cached: run once) */
    void (*test)(void);             /* the events judged, cut at every step */
    int flags;
};
enum { SC_WRITES_NOTHING = 1,       /* the test may not program or erase (S5) */
       SC_RACE_COPY = 2, SC_RACE_C1 = 4, SC_RACE_COMPARE = 8, SC_RACE_RECORD = 16, SC_RACE_COUNT = 32,
                                    /* the race the scenario is for: the run must hit it (principle 4) */
       SC_FAILSTATE = 64,           /* the faults drive the program into the failure state */
       SC_MICRON = 128, SC_TMAX = 256,   /* the part and its times for this scenario */
       SC_NOCUTS = 512,             /* the scenario's own cuts are its subject (not cut again) */
       SC_SETUP_FORMAT = 1024,      /* the setup leaves the slot store as built (not formatted first) */
       /* a chain: a first cut, then every (merge set: each class's) operation of the recovery cut a second time;
          the first cuts: the boot's operations / the programs / the erases after the boot */
       SC_CHAIN_BOOT = 2048, SC_CHAIN_PP = 4096, SC_CHAIN_SE = 8192,
       SC_PF_RECORD = 16384 };      /* the power-fail save has a record to write: written when it fits (S8 PF-RECORD) */

/* 7.4.2 "The power-fail input" [D]: the deadline and a record's time, as the program's build
   has them (the long build sets both) */
#ifndef T_PF_DEADLINE_MS
#define T_PF_DEADLINE_MS 30u
#endif
#ifndef T_PF_RECORD_MS
#define T_PF_RECORD_MS  700u
#endif

/* building (scen.c) */
void ev_store(double t, int w, uint32_t off, int v);
void ev_same(double t, int w, uint32_t off);
void ev_flip(double t, int w, uint32_t off);
void ev_cmd(double t, int code, uint32_t args, const uint8_t *buf, int expect);
void ev_pf(double t, int low);
void ev_pf_boot(double t, int low);   /* the pin during the boot: t counts from the power-on */
void ev_pf_after(double t, int low);  /* the pin t after the event before (or the phase's start: a loader phase's
                                         commands take no time of their own) */
void ev_power(double t, int keys);
void ev_off(double t);
void ev_exit(void);
void ev_fault(int kind, uint32_t addr, long op_rel, double slow_s);   /* from here on (op_rel: ops from here) */
void ev_mark(int what);
void ev_mark_at(double t, int what);   /* a mark at a time (after a power-fail edge: when the save is due done) */
void ev_fault_boot(int kind, uint32_t addr, long op, double slow_s);   /* armed at the test's first power-on */
void ev_cmd_overrun(double t, int code, uint32_t args, int code2);     /* CMD written twice: the second while BUSY */
long judge_calib_c0(void);          /* the race-count scenario: the counter read that was c0 in the uncut run */
long judge_calib_c1(void);          /* the race-c1 scenario: the counter read that was c1 */
extern uint64_t random_seed;
void setup_formatted(void);
void ld_stage(const uint8_t *img, uint32_t len);
void ld_fixed(int n, const uint8_t *img);
void ld_record(int id, int flags, const char *label, const uint8_t *img);
void trig(int kind, int n, uint32_t at, int w, uint32_t off, int v);
void setup_flash(void (*fn)(uint8_t *flash));   /* the setup's flash changed directly (a foreign store, a cut) */
void setup_erase_open(int slot);   /* slot's last erase cut, its bytes reading FFH */
void setup_erase_open_sig(int slot);   /* the same, its residue reading the signature (weak cells) */
uint8_t *pool_image(uint32_t seed, int len);    /* a random image kept for the run */
extern uint8_t fixed_img[4][0x40000];           /* the fixed images of the fresh unit */
extern const uint32_t fixed_len[4];
uint32_t jrand(void);

extern const struct scen scenarios[];
extern const int nscenarios;
void t_random(void);

#endif
