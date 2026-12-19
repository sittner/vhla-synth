/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * judge.c: the power-cut judge of the flash CPU's program (fw/flash/README.md "The judge"; the brief's nine
 * statements). The program's own sources run against the host hardware (host/hwsim.c); this file is the outside:
 * the main CPU's stand-in (the firmware's stores, the boot ROM, the loader's commands), the power and the judge.
 *
 * The judge sees only the outside (principle 2): the main CPU's stores and loads (the windows in the HyperRAM), the
 * channel's registers and page buffer, the card register and base, the power-fail pin, the main CPU's reset, the
 * flash's bytes and the SPI commands on its lines, the HyperRAM port, the clock. What the flash says comes from the
 * reference reader (ref.c), written apart from store.c.
 *
 *   S1 ONE MOMENT     every loaded image is the image at one moment of the stores (MIX), no older than the last save
 *                     whose read back returned (LOST); labels, flags and the selection old or new (LABEL, FLAGS, SEL)
 *   S2 R-COMMIT       at a cut: no valid header over data failing their CRC, no valid entry in a slot without a
 *                     valid header (but in the slot whose erase was cut)
 *   S3 LOADED         after a power-on the working copies, the shadows, the labels, the card register and base are
 *                     what the reference reader gets from the flash
 *   S4 CLEANUP        after the boot: every id one valid record (its data CRC passing), every other slot clean
 *                     (a blank header and the signature); a store with a valid header is never formatted (FORMAT)
 *   S5 WRITES         a power-on that finds every slot a valid counted record or clean writes nothing [D];
 *                     nor do W1's power-on store and W11's memory test
 *   S6 ERASE-COUNTED  no erase of a slot the reference reader counts at that moment; REFUSED: the gate never refuses;
 *                     REUSE / CANCEL: a record's first page goes only into a slot completely erased and untouched since
 *                     but for its signature, which reads cancelled (00H); TWICE: a byte is programmed again (since the
 *                     last completed erase of its sector) only to 00H, and nothing but 00H into a sector whose erase is
 *                     open, over the whole sector (the log's entries too: the taken mark); ERASE-CANCEL: an
 *                     erase starts only over a cancelled signature
 *   S7 TRIES          at most three slots per record, one restart per slot, then no flash write; FAILSTATE: STATUS
 *                     bit 4 and RESULT 06H; the images stay loaded
 *   S8 CHANNEL        RESULT and effect of every command; OVERRUN; QUEUE (a command goes before a new save); PF (the
 *                     power-fail save: the hold first, nothing started after the deadline, the reboot)
 *   S9 FIXED          the boot runs the old or the new fixed image or reports the directory's failure (BOOT-FAIL)
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <setjmp.h>
#include <time.h>
#include <sys/stat.h>
#include "../host/hwsim.h"
#include "../hw.h"
#include "ref.h"
#include "judge.h"

/* the program's entry points: the only calls into it (the power-on and its loop, as the core runs them) */
void fcpu_boot(void);
void fcpu_step(void);

/* HyperRAM map (docs/system.md 6.2) and flash layout (7.4.1), as the outside sees them */
#define H_TONE      0x100000u
#define H_TSHADOW   0x120000u
#define H_HARBOR    0x128000u
#define H_LABELS    0x138000u
#define H_CARDS     0x200000u
#define H_CSHADOWS  0x400000u
#define H_EPROM_LO  0x110000u
#define H_PCM_A     0x040000u
#define H_PCM_B     0x080000u
static uint32_t h_work(int i)   { return i == TONE ? H_TONE : H_CARDS + ((uint32_t)i << 15); }
static uint32_t h_shadow(int i) { return i == TONE ? H_TSHADOW : H_CSHADOWS + ((uint32_t)i << 15); }
static const uint32_t fix_off[4] = { 0x210000, 0x220000, 0x240000, 0x280000 };
const uint32_t fixed_len[4] = { 0x2000, 0x10000, 0x40000, 0x19000 };
uint8_t fixed_img[4][0x40000];

/* ================================================================ options, the run's identity, failures */

static int opt_trace, opt_full, opt_plant_report, opt_count;
static const struct scen *cur;
static char case_id[200];
static int case_fail;
static char first_fail[400];
static long total_cases, failed_cases;
static uint64_t sample_seed;

static void fail(const char *stmt, const char *fmt, ...)
{
    char m[300];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(m, sizeof m, fmt, ap);
    va_end(ap);
    if (!case_fail++)
        snprintf(first_fail, sizeof first_fail, "%s: %s", stmt, m);
    if (opt_trace)
        printf("%12.6f s  FAIL %s: %s\n", sim_clk / 98304000.0, stmt, m);
}

static void say(const char *fmt, ...)
{
    if (!opt_trace)
        return;
    va_list ap;
    va_start(ap, fmt);
    printf("%12.6f s  ", sim_clk / 98304000.0);
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
}

static uint64_t jrng = 1;
uint32_t jrand(void)
{
    jrng ^= jrng << 13;
    jrng ^= jrng >> 7;
    jrng ^= jrng << 17;
    return (uint32_t)(jrng >> 16);
}

/* ================================================================ events */

struct evlist { struct ev *e; int n, cap; };
static struct evlist setup_ev, test_ev, more_ev, *building;
static struct trig trigs[16];
static int ntrigs;
static struct sim_fault faults_def[8];
static int nfaults_def;

static struct ev *add(double t, int kind)
{
    struct evlist *l = building;
    if (l->n == l->cap) {
        l->cap = l->cap ? 2 * l->cap : 1024;
        l->e = realloc(l->e, l->cap * sizeof *l->e);
    }
    struct ev *e = &l->e[l->n++];
    memset(e, 0, sizeof *e);
    e->t = SEC(t);
    e->kind = kind;
    e->expect = -1;
    return e;
}
void ev_store(double t, int w, uint32_t off, int v) { struct ev *e = add(t, EV_STORE); e->w = w; e->off = off; e->value = v & 0xFF; }
void ev_same(double t, int w, uint32_t off)          { struct ev *e = add(t, EV_SAME); e->w = w; e->off = off; }
void ev_flip(double t, int w, uint32_t off)          { struct ev *e = add(t, EV_FLIP); e->w = w; e->off = off; }
void ev_cmd(double t, int code, uint32_t args, const uint8_t *buf, int expect)
{
    struct ev *e = add(t, EV_CMD);
    e->code = code;
    e->args = args;
    e->buf = buf;
    e->expect = expect;
}
void ev_pf(double t, int low)       { add(t, EV_PF)->value = low; }
void ev_pf_boot(double t, int low)  { struct ev *e = add(t, EV_PF); e->value = low; e->w = 1; }   /* t from the power-on */
void ev_pf_after(double t, int low) { struct ev *e = add(t, EV_PF); e->value = low; e->w = 2; }   /* t from the event before */
void ev_power(double t, int keys)   { add(t, EV_POWER)->value = keys; }
void ev_off(double t)               { add(t, EV_OFF); }
void ev_exit(void)                  { add(0, EV_EXIT); }
void ev_mark(int what)              { add(0, EV_MARK)->value = what; }
void ev_mark_at(double t, int what) { add(t, EV_MARK)->value = what; }
void ev_fault(int kind, uint32_t addr, long op_rel, double slow_s)
{
    struct sim_fault *f = &faults_def[nfaults_def];
    f->kind = kind;
    f->addr = addr;
    f->op = op_rel;
    f->slow = SEC(slow_s);
    add(0, EV_FAULT)->value = nfaults_def++;
}
static struct sim_fault boot_faults[SIM_NFAULT];
static int nboot_faults, boot_faults_armed;
void ev_fault_boot(int kind, uint32_t addr, long op, double slow_s)
{
    struct sim_fault *f = &boot_faults[nboot_faults++];
    f->kind = kind;
    f->addr = addr;
    f->op = op;
    f->slow = SEC(slow_s);
}
void ev_cmd_overrun(double t, int code, uint32_t args, int code2)
{
    ev_cmd(t, code, args, NULL, -1);
    building->e[building->n - 1].value = code2;
}
long judge_calib_c0(void);

void trig(int kind, int n, uint32_t at, int w, uint32_t off, int v)
{
    struct trig *t = &trigs[ntrigs++];
    t->kind = kind;
    t->n = n;
    t->at = at;
    t->w = w;
    t->off = off;
    t->v = v & 0xFF;
    t->count = 0;
}

static uint8_t *pool[256];
static int npool;
uint8_t *pool_image(uint32_t seed, int len)
{
    uint8_t *p = malloc(len);
    uint32_t x = seed * 2654435761u + 1;
    for (int i = 0; i < len; i++) {
        x ^= x << 13; x ^= x >> 17; x ^= x << 5;
        p[i] = x >> 8;
    }
    if (npool < 256)
        pool[npool++] = p;
    return p;
}

static void (*setup_flash_fn)(uint8_t *);
void setup_flash(void (*fn)(uint8_t *flash)) { setup_flash_fn = fn; }
static int setup_eopen = -1;
static int setup_eopen_sig;
void setup_erase_open(int slot) { setup_eopen = slot; setup_eopen_sig = 0; }   /* a slot whose erase was cut, reading FFH */
void setup_erase_open_sig(int slot) { setup_eopen = slot; setup_eopen_sig = 1; }   /* the same, its residue reading the
                                                                                     signature (weak cells) */

/* ================================================================ the oracle */

struct st { uint16_t off; uint8_t v; };
struct hist {
    uint8_t base[IMG];              /* moment 0: the image at the last judged load */
    struct st *st;                  /* every store since: moment k = base + st[0..k-1] */
    long n, cap;
    long floor;                     /* the flash holds at least this moment (a read back returned) */
    uint8_t *repl;                  /* a command replacing the image is under way (STORE_RECORD, RESET_CARD) */
};
static struct hist hist[NIDX];
struct val { int cur, pend; };      /* a value: the one the flash holds, one a command under way may write (-1) */
static struct val v_flags[NIDX], v_sel;
static int sw_old = NOCARD, sw_old_n;   /* SELECT_CARD under way: the card it leaves and its store count then */
static uint8_t lab_cur[NIDX][16], lab_pend[NIDX][16];
static int lab_haspend[NIDX];
static const uint8_t *fix_cur[4], *fix_next[4];
static int settings_cur, settings_next;
static int fixed_lost;              /* a cut loader store lost the directory or an image: the boot may fail until all is sent again */
static uint8_t stage[0x40000];      /* the judge's mirror of the staging area */

static void hist_rebase(int i, const uint8_t *img)
{
    struct hist *h = &hist[i];
    memcpy(h->base, img, IMG);
    h->n = h->floor = 0;
    h->repl = NULL;
}

static void hist_store(int i, uint16_t off, uint8_t v)
{
    struct hist *h = &hist[i];
    if (h->n == h->cap) {
        h->cap = h->cap ? 2 * h->cap : 4096;
        h->st = realloc(h->st, h->cap * sizeof *h->st);
    }
    h->st[h->n++] = (struct st){ off, v };
}

/* the first moment k >= from whose image is img; -1 none */
static long hist_match(const struct hist *h, const uint8_t *img, long from)
{
    static uint8_t at[IMG];
    memcpy(at, h->base, IMG);
    for (long k = 0; k < from; k++)
        at[h->st[k].off] = h->st[k].v;
    long differ = 0;
    for (int i = 0; i < IMG; i++)
        differ += at[i] != img[i];
    for (long k = from;; k++) {
        if (!differ)
            return k;
        if (k == h->n)
            return -1;
        int o = h->st[k].off;
        differ -= at[o] != img[o];
        at[o] = h->st[k].v;
        differ += at[o] != img[o];
    }
}

static void default_label(int i, uint8_t *l)
{
    memset(l, ' ', 16);
    if (i == TONE)
        memcpy(l, "TONE RAM", 8);
    else {
        memcpy(l, "CARD ", 5);
        l[5] = '0' + i / 10;
        l[6] = '0' + i % 10;
    }
}

static struct ref_view rv;
static uint8_t rimg[IMG];

/* the oracle from the flash (the test's start: what the reference reader says, defaults for a missing id) */
static void oracle_from_flash(void)
{
    static uint8_t ff[IMG];
    memset(ff, 0xFF, IMG);
    ref_read(sim_flash, &rv, -1);
    for (int i = 0; i < NIDX; i++) {
        if (ref_image(sim_flash, &rv, i, rimg)) {
            hist_rebase(i, rimg);
            memcpy(lab_cur[i], rv.id[i].label, 16);
            v_flags[i].cur = rv.id[i].flags;
        } else {
            hist_rebase(i, ff);
            default_label(i, lab_cur[i]);
            v_flags[i].cur = 1;
        }
        v_flags[i].pend = -1;
        lab_haspend[i] = 0;
    }
    v_sel.cur = rv.selection >= 0 ? rv.selection : 0;
    v_sel.pend = -1;
}

/* ================================================================ the stand-in main CPU and the power */

enum { MC_BOOTROM, MC_LOADER, MC_FW, MC_HELD, MC_OFF };
static struct {
    int state;
    struct evlist *l;               /* the events being run */
    int cur;                        /* the next event */
    uint64_t t0;                    /* the firmware's start */
    int keys;                       /* CARD + COPY held at this power-on */
    int in_cmd;                     /* 0 none, 1 waiting for BUSY 0 before, 2 written, polling */
    const struct ev *cmd;
    uint64_t cmd_t;                 /* when CMD was written */
    int power_req;                  /* 1 a clean power cycle wanted, 2 the end of the run */
    int next_keys;
    uint64_t last_act;              /* the last store or command */
    int end_of_power;               /* the loop stops: the power goes */
    int boot_result;                /* the boot's code: RESULT at this power-on's "loaded", or RELOAD's (the images
                                       in the HyperRAM are that load's); a restart must find it in RESULT again */
    int held_from;                  /* the state the hold came in (MC_LOADER: the upload's commands wait for the
                                       restart, they are not the firmware's, lost while it is held) */
    uint64_t prev_clk;              /* the last event taken, or the phase's start (ev_pf_after counts from it) */
    int ldrq;                       /* the boot ROM's LDRQ: STATUS bit 1 seen by any of its reads since its start */
    int loader_phase_start;         /* the event index where the current loader phase started */
    int rebooted;                   /* the boot ROM runs again without a power-on (LOADER, the supply back) */
    uint64_t br_start;              /* the boot ROM's start (a power-on, the release of the boot's hold, a restart) */
    uint64_t done_at;               /* the failure state shown: "done" at this clock (0 none) */
    int dips;                       /* restarts after a dip in this power-on */
    int off_req;                    /* EV_OFF: the scenario's own power-off */
    int give_up;                    /* a failure that ends the run (S0 STALL, S8 PF-HELD): no more power-ons */
    uint64_t progress_clk;          /* the last change of the outside's state (an event taken, a state, a command) */
    int last_cur, last_state, last_in_cmd;
} mc;

/* the judge's own limit: no change of the outside and no flash operation for this long (beyond a future event's
   time) is a run that makes no progress (S0 STALL), not a hang of the judge; longer than the longest quiet stretch
   of a good run (the clean power cycle's settling, 12 s at the maxima; an erase, 3 s) */
#define STALL_S 60.0

static uint64_t phase_end;          /* a clean power cycle: not before this */

static void judge_boot(int result, int strict);

/* the boot ROM's decision behind "loaded" (fw/boot/boot.asm wl3 - dc5; the codes: hdl/boot/README.md 4): CARD + COPY
   held, then RESULT 3 - 7, then "loader requested" go to the loader; RESULT 0 is "done"; anything else stops in
   `fail` (never done, until the next power-on) */
enum { BR_LOADER, BR_DONE, BR_FAIL };
static int boot_rom_decides(int keys, int result, int ldrq)
{
    if (keys)
        return BR_LOADER;           /* cardcopy */
    if (result >= 3 && result <= 7)
        return BR_LOADER;           /* dc1 */
    if (ldrq)
        return BR_LOADER;           /* dc2 */
    return result == 0 ? BR_DONE : BR_FAIL;   /* dc3 / dc4, dc5 */
}
/* the boot ROM's time from its start (a power-on's release, a restart) to its first look at STATUS: `hr2` (the LCD's
   init, 38 38 38 38 08 01, its 3 ms, 06 0C, then line 1's 41 bytes through the gate array) before `wl1`; "loaded"
   standing (a restart) it is the time to "done" (the keys' read, about 0.1 ms, inside it). The RTL's figures:
   hdl/boot/README.md 6, the joined case `reboot` (the second done at 25.3 ms, the pulse 2 ms behind the first done;
   that one not recorded, the same quick boot's `keys3` done at 11.6 ms: so about 11.7 ms behind the pulse), and
   the full design's `j2busy` (done at clock 1 148 340 = 11.68 ms: the HyperRAM's power-up, the LCD's init and line 1;
   hdl/vhla_synth/README.md 7.6) */
#define T_BOOTROM_LCD_MS 11.7
/* dc4 - dc6: RESULT 0 with the failure state (STATUS bit 4) set: line 2 shown, 10 x wait200 (about 200 ms each),
   then "done" */
#define T_BOOTROM_FAIL_MS 2000u

/* an event of the firmware (a store, a command, the loader's exit, a fault armed with it): not the board's (the pin,
   the power) and not the judge's mark */
static int is_fw_event(const struct ev *e)
{
    return e->kind != EV_PF && e->kind != EV_OFF && e->kind != EV_POWER && e->kind != EV_MARK;
}
static long hold_dropped;           /* the firmware's events inside a dip's hold in this case (the trace's count) */
static long dip_taken;              /* the firmware's events taken behind a dip's restart in this case (the same) */

/* FC07 "done": the firmware starts; its events count from here (a restart's too) */
static void boot_rom_done(void)
{
    sim_boot = 0;
    mc.state = MC_FW;
    mc.t0 = sim_clk;
    mc.prev_clk = sim_clk;
    say("boot: done (result %d), the firmware runs", mc_read(MC_RESULT));
}

static void judge_cmd_done(const struct ev *e, int result);
static void judge_cmd_start(const struct ev *e);
static void judge_pf_edge(int low);
static void mark(int what);

static int trace_ops;               /* FCPU_TRACE_OPS set: every program / erase in the trace */

static void race_note(void);
static int store_now(int w, uint32_t off, uint8_t v)
{
    if (sim_main_held || mc.state != MC_FW)
        return 0;
    if (w == 1 && (sim_card_reg & 3) != 3)
        return 0;
    int idx = w ? (int)sim_card_base : TONE;
    sim_store(w, off, v);
    hist_store(idx, off & 0x7FFF, v);
    mc.last_act = sim_clk;
    race_note();
    return 1;
}

static uint8_t load_now(int w, uint32_t off)
{
    if (w == 1)
        return (sim_card_reg & 2) ? sim_hr[H_CARDS + (sim_card_base << 15) + off] : 0xFF;
    return sim_hr[H_TONE + off];
}

/* an event's time: from the firmware's (the phase's) start; ev_pf_after's from the event before it */
static uint64_t ev_at(const struct ev *e)
{
    return (e->kind == EV_PF && e->w == 2 ? mc.prev_clk : mc.t0) + e->t;
}

static void set_wake(uint64_t t)
{
    sim_wake = t > sim_clk ? t : sim_clk + 1;
}

static jmp_buf clean_off_jmp;      /* power_on: where the clean power cycle ends a step that idles again */
static int J_st_loaded(void);
static int J_loaded(void);
static int pf_boot_unheld_failed;
/* S8 PF-HELD / PF-BOOT in the boot: the hold follows the filtered input within this (the boot's longest stretch
   between two looks, 4 KiB of a read, with margin) */
#define PF_FOLLOW_MS 5.0
static uint64_t held_limit(void);  /* S8 PF-HELD's time (0: none now), below the judge's state */
static uint64_t held_since(void);

/* end the power-on here: the power goes (the run cannot go on: a stall, a main CPU held for ever) */
static void power_goes(void)
{
    mc.cur = mc.l->n;
    mc.off_req = 1;
    sim_cut_clk = sim_clk + 1;
    sim_cut_res = jrand();
    set_wake(sim_clk + 100);
}

/* the main CPU: called by the hardware whenever sim_clk reaches sim_wake */
static void outside(void)
{
    if (mc.cur != mc.last_cur || (int)mc.state != mc.last_state || mc.in_cmd != mc.last_in_cmd) {
        mc.last_cur = mc.cur;
        mc.last_state = mc.state;
        mc.last_in_cmd = mc.in_cmd;
        if (sim_clk > mc.progress_clk)
            mc.progress_clk = sim_clk;
    }
    /* S8 PF-BOOT: in the boot the main CPU follows the filtered input within PF_FOLLOW_MS: held while it is low
       (the release side: S8 PF-HELD) */
    if (mc.state != MC_OFF && !mc.off_req && !J_st_loaded() && sim_pf_filtered() && !sim_main_held
        && sim_clk > sim_pf_since() + SEC(PF_FOLLOW_MS / 1000.0) && !pf_boot_unheld_failed) {
        pf_boot_unheld_failed = 1;
        fail("S8 PF-BOOT", "the main CPU not held %.2f ms after the filtered input went low in the boot",
             (sim_clk - sim_pf_since()) / 98304.0);
    }
    if (mc.state != MC_OFF && !mc.off_req && sim_clk > mc.progress_clk + SEC(STALL_S)) {
        fail("S0 STALL", "no progress for %.0f s (state %d, event %d of %d)", STALL_S, mc.state, mc.cur, mc.l->n);
        mc.give_up = 1;
        power_goes();
        return;
    }
    for (;;) {
        switch (mc.state) {
        case MC_OFF:
            set_wake(sim_clk + SEC(0.001));
            return;
        case MC_HELD: {             /* the firmware is stopped; the board's events (the pin, the power) go on */
            /* S8 PF-HELD: with the input high and "loaded" set, the main CPU is let go within 10 ms (the boot's
               hold), or within 10 ms of the power-fail save's end (the deadline and an erase's 3 s after the edge) */
            uint64_t held_to = held_limit();
            if (held_to && sim_clk >= held_to) {
                fail("S8 PF-HELD", "the main CPU still held %.2f ms after the filtered input went high%s",
                     (sim_clk - held_since()) / 98304.0, J_st_loaded() ? " (\"loaded\" set)" : " (the boot)");
                mc.give_up = 1;
                power_goes();
                return;
            }
            /* a dip in run mode (7.4.2 "On its falling edge"; fw/flash/README.md "The hold of a dip"): while the
               input is low the firmware is in reset, so its stores and commands whose time falls there do not happen
               (dropped at their time); the events behind the dip's rising edge are the firmware's after the restart:
               they wait for the boot ROM's "done" and count from it (mc.t0), all of them but a further edge given by
               ev_pf_after (a second dip inside the hold) */
            while (J_loaded() && mc.held_from != MC_LOADER && sim_pfail && mc.cur < mc.l->n
                   && is_fw_event(&mc.l->e[mc.cur]) && sim_clk >= ev_at(&mc.l->e[mc.cur])) {
                say("event %d (kind %d) inside the hold: does not happen", mc.cur, mc.l->e[mc.cur].kind);
                mc.cur++;
                hold_dropped++;
            }
            if (mc.cur >= mc.l->n) {
                if (sim_pfail) {    /* held with the input low and nothing more to come: the power simply goes */
                    say("the power goes (held, the input low, no events left)");
                    power_goes();
                    return;
                }
                set_wake(held_to && held_to < sim_clk + SEC(0.001) ? held_to : sim_clk + SEC(0.001));
                return;
            }
            const struct ev *e = &mc.l->e[mc.cur];
            if (J_loaded() && ((mc.held_from == MC_LOADER && is_fw_event(e))
                               || (mc.held_from != MC_LOADER && !sim_pfail && !(e->kind == EV_PF && e->w == 2)))) {
                /* a dip in a loader phase: the upload's next command waits for the restart (the loader again); in
                   run mode every event behind the rising edge waits for the restart's "done" */
                set_wake(held_to && held_to < sim_clk + SEC(0.001) ? held_to : sim_clk + SEC(0.001));
                return;
            }
            if (!J_loaded() && ((e->kind != EV_PF && e->kind != EV_OFF && e->kind != EV_POWER && e->kind != EV_MARK)
                                || (!sim_pfail && !e->w))) {
                /* (the pin high: the boot's hold is the filter's first millisecond; the scenario's board events
                   belong to a later phase, except those given in boot time: ev_pf_boot) */
                /* the boot's hold: the firmware's events wait for the firmware (their times count from its start) */
                set_wake(held_to && held_to < sim_clk + SEC(0.001) ? held_to : sim_clk + SEC(0.001));
                return;
            }
            if (sim_clk < ev_at(e)) {
                if (ev_at(e) > mc.progress_clk)
                    mc.progress_clk = ev_at(e);
                set_wake(held_to && held_to < ev_at(e) ? held_to : ev_at(e));
                return;
            }
            if (e->kind == EV_POWER) {      /* a clean power cycle needs the firmware: the power simply goes */
                mc.cur++;
                mc.off_req = 1;
                sim_cut_clk = sim_clk + 1;
                sim_cut_res = jrand();
                set_wake(sim_clk + 100);
                return;
            }
            break;
        }
        case MC_BOOTROM: {          /* the boot ROM polls STATUS for "loaded" every 10 us */
            /* the board's events (the pin, the power) go on during the boot: their times count from the power-on
               (ev_pf_boot); in a restart's way to "done" a pin edge given from the event before (ev_pf_after: a dip
               while the boot ROM runs again) */
            const struct ev *be = mc.cur < mc.l->n ? &mc.l->e[mc.cur] : NULL;
            int board = be && be->kind == EV_PF && (be->w == 1 || (be->w == 2 && mc.rebooted && J_loaded()));
            if (board && sim_clk >= ev_at(be))
                break;              /* taken below */
            if (mc.done_at) {       /* dc4 - dc6: the failure state shown 2 s, then "done" */
                if (sim_clk < mc.done_at) {
                    set_wake(board && ev_at(be) < mc.done_at ? ev_at(be) : mc.done_at);
                    return;
                }
                mc.done_at = 0;
                boot_rom_done();
                continue;
            }
            if (sim_clk < mc.br_start + SEC(T_BOOTROM_LCD_MS / 1000.0)) {
                /* hr2: the LCD's init and line 1 before the first look at STATUS */
                uint64_t t = mc.br_start + SEC(T_BOOTROM_LCD_MS / 1000.0);
                set_wake(board && ev_at(be) < t ? ev_at(be) : t);
                return;
            }
            uint8_t st = mc_read(MC_STATUS);
            mc.ldrq |= (st & ST_LOADER) != 0;   /* rdst: LDRQ as seen by any read (the bit clears on its read) */
            if (!(st & ST_LOADED)) {
                if (board && ev_at(be) < sim_clk + SEC(0.001)) {
                    set_wake(ev_at(be));
                    return;
                }
                /* the boot ROM's 10 us poll, taken up again 10 us after the program writes "loaded" (OBS_STATUS);
                   in between one look a millisecond (the same answer, a hundredth of the judge's work) */
                set_wake(sim_clk + SEC(0.001));
                return;
            }
            /* wl3: the boot ROM reads RESULT behind "loaded" at every start, a restart without a power-on too */
            int result = mc_read(MC_RESULT);
            if (mc.rebooted) {      /* no power-on: the images stay, "loaded" stands */
                mc.rebooted = 0;
                if (result != mc.boot_result)
                    fail("S9 RESTART", "the main CPU restarted without a power-on finds RESULT %d, the boot's code is %d",
                         result, mc.boot_result);
            } else {
                mc.boot_result = result;
                judge_boot(result, mc.power_req == 3);
                mc.power_req = 0;
            }
            int d = boot_rom_decides(mc.keys, result, mc.ldrq);
            mc.keys = 0;
            mc.ldrq = 0;
            if (d == BR_FAIL) {     /* the boot ROM stops in `fail`: nothing runs until the power goes */
                fail("S9 BOOT-FAIL", "the boot ROM stops in fail (RESULT %d)", result);
                mc.give_up = 1;
                power_goes();
                return;
            }
            mc.prev_clk = sim_clk;
            if (d == BR_LOADER) {
                mc.state = MC_LOADER;
                mc.t0 = sim_clk;    /* the phase's board events (the pin) count from its start */
                mc.loader_phase_start = mc.cur;
                say("boot: the loader (result %d)", result);
            } else if (st & ST_FAILURE) {
                mc.done_at = sim_clk + SEC(T_BOOTROM_FAIL_MS / 1000.0);
                say("boot: the failure state shown, done in %u ms", T_BOOTROM_FAIL_MS);
            } else
                boot_rom_done();
            continue;
        }
        default:
            break;
        }
        /* a command in flight: the main CPU polls BUSY */
        if (mc.in_cmd == 1) {
            if (mc_read(MC_STATUS) & ST_BUSY) {
                set_wake(sim_clk + 983);
                return;
            }
            const struct ev *e = mc.cmd;
            for (int i = 0; i < 4; i++)
                mc_write(MC_ARG0 + i, e->args >> 8 * i);
            if (e->buf) {
                mc_write(MC_BUFPTR, 0);
                for (int i = 0; i < 256; i++)
                    mc_write(MC_BUFDATA, e->buf[i]);
            }
            judge_cmd_start(e);
            mc_write(MC_CMD, e->code);
            mc.cmd_t = sim_clk;
            if (e->value) {         /* a second CMD while BUSY: not taken, OVERRUN */
                mc_write(MC_CMD, e->value);
                if (!(mc_read(MC_STATUS) & 0x20))
                    fail("S8 OVERRUN", "a command written while BUSY did not set OVERRUN");
            }
            mc.in_cmd = 2;
            set_wake(sim_clk + 983);
            return;
        }
        if (mc.in_cmd == 2) {
            if (mc_read(MC_STATUS) & ST_BUSY) {
                set_wake(sim_clk + 983);
                return;
            }
            mc.in_cmd = 0;
            mc.last_act = sim_clk;
            judge_cmd_done(mc.cmd, mc_read(MC_RESULT));
            if (mc.state == MC_BOOTROM || mc.state == MC_HELD)
                continue;
        }
        /* a clean power cycle: when the flash is idle and every store had its quiet time and save */
        if (mc.power_req) {
            uint64_t settle = SEC(sim_part.tmax ? 12 : 5);
            /* a flash busy past every maximum (a stuck part) does not hold the power */
            if (sim_clk < mc.last_act + settle || sim_clk < phase_end || (sim_wip() && sim_clk < mc.last_act + 2 * settle)) {
                uint64_t t = mc.last_act + settle;
                set_wake(t > sim_clk ? t : sim_clk + SEC(0.01));
                return;
            }
            if (trace_ops)
                say("the clean power cycle (request %d)", mc.power_req);
            mc.end_of_power = 1;
            mc.state = MC_OFF;
            sim_wake = ~0ull;
            sim_off_jmp = &clean_off_jmp;   /* the program's next idle ends the power-on (power_on) */
            return;
        }
        if (mc.cur >= mc.l->n) {    /* the events are run: the end of the run, a clean power cycle */
            mc.power_req = 2;
            continue;
        }
        const struct ev *e = &mc.l->e[mc.cur];
        if ((mc.state == MC_FW || mc.state == MC_HELD || e->kind == EV_PF || e->kind == EV_OFF) && sim_clk < ev_at(e)) {
            if (ev_at(e) > mc.progress_clk)
                mc.progress_clk = ev_at(e);
            set_wake(ev_at(e));
            return;
        }
        mc.cur++;
        mc.prev_clk = sim_clk;
        if (mc.dips && mc.state == MC_FW && is_fw_event(e))
            dip_taken++;
        if (trace_ops && e->kind != EV_STORE && e->kind != EV_CMD)
            say("event %d (value %d)", e->kind, e->value);
        switch (e->kind) {
        case EV_STORE:
            store_now(e->w, e->off, e->value);
            break;
        case EV_SAME:
            store_now(e->w, e->off, load_now(e->w, e->off));
            break;
        case EV_FLIP: {
            uint8_t v = load_now(e->w, e->off);
            store_now(e->w, e->off, ~v);
            store_now(e->w, e->off, v);
            break;
        }
        case EV_CMD:
            if (sim_main_held)
                break;
            mc.cmd = e;
            mc.in_cmd = 1;
            break;
        case EV_PF:
            sim_set_pfail(e->value);
            judge_pf_edge(e->value);
            mc.last_act = sim_clk;
            break;
        case EV_POWER:
            mc.power_req = 1;
            mc.next_keys = e->value;
            break;
        case EV_OFF:
            mc.off_req = 1;
            sim_cut_clk = sim_clk + 1;
            sim_cut_res = jrand();
            set_wake(sim_clk + 100);
            return;
        case EV_EXIT:
            if (mc.state == MC_LOADER) {
                sim_boot = 0;
                mc.state = MC_FW;
                mc.t0 = sim_clk;
                say("loader: exit, the firmware runs");
            }
            break;
        case EV_FAULT: {
            for (int i = 0; i < SIM_NFAULT; i++)
                if (!sim_fault[i].kind) {
                    sim_fault[i] = faults_def[e->value];
                    sim_fault[i].op += sim_ops;
                    say("fault %d armed: %06X op %ld", sim_fault[i].kind, sim_fault[i].addr, sim_fault[i].op);
                    break;
                }
            break;
        }
        case EV_MARK:
            mark(e->value);
            break;
        }
    }
}

/* ================================================================ what the judge watches */

static struct {
    long ops_boot, ops_total;       /* programs and erases in this power-on's boot, in the case */
    int loaded;                     /* "loaded" seen in this power-on */
    int s4_pending;
    uint32_t last_pp, last_pp_n;    /* the last program (its read back commits) */
    int clean_before;               /* the flash was clean at this power-on (S5) */
    int valid_before;               /* a valid header was in the store at this power-on (S4: no format) */
    int missing_before;             /* ids without a counted record at this power-on */
    long headers_boot;              /* header pages programmed in this boot */
    /* S7 */
    int rec_slot, rec_erases, rec_failed;   /* the slot of the record under way, its restarts, slots failed */
    int twice_failed;                       /* S6 TWICE said once in this case */
    int failstate_seen;             /* three slots failed: no flash write any more */
    /* S8 */
    int cmd_open;                   /* a command accepted and not ended */
    int cmd_saves;                  /* it may take snapshots of its own */
    uint64_t pf_edge;               /* the power-fail edge (0 none) */
    uint64_t pf_held_clk;           /* the program's hold of the main CPU after it */
    int pf_last_val, pf_read_since_w;
    int pf_records;                 /* records committed in a power-fail save */
    uint64_t pf_high_clk;           /* the input's last rise */
    uint64_t pf_rd_clk, max_pf_look;   /* the boot's looks at the input */
    int st_loaded;                  /* the program set "loaded" in STATUS (this power-on) */
    uint64_t st_loaded_clk;   /* the program's last look at the input; a look since its last WREN */
    uint64_t cmd_clk;               /* the last program / erase command's start (the timer read before it) */
    uint64_t timer_rd;              /* the program's last timer read */
    uint64_t cmd_taken;             /* the program's last read of the command code */
    int cmd_wait_code;
    int pf_held;
    int pf_nslots;                  /* the slots the power-fail save's operations went into (MARK_PF_SAVED) */
    int pf_slot[8];
    /* races (principle 4) */
    int in_copy;                    /* 1 the harbor is being written, 2 its last word written (c1 comes), 3 the
                                       compare (up to the next flash operation) */
    int in_cnt_rd;                  /* inside a counter read (a trigger there falls between the count and the write) */
    long race_copy, race_c1, race_compare, race_record, race_count;
    long snapshots;
    long cnt_reads0, c0_index, c1_index, c1_pending;   /* window 0's counter reads; the one in front of the first snapshot (c0),
                                       the first after its copy started (c1) */
    uint64_t last_cnt_clk;
    /* figures */
    uint64_t last_cnt_rd[2], max_cnt_gap, max_cmd_wait;
    uint64_t last_pf_run, max_pf_gap;   /* after "loaded", the main CPU running: the looks at the input */
    int poll_failed;                /* S8 POLL once per case */
    int poll_run;                   /* the main CPU ran at the last event (a start of running restarts the clocks) */
    uint64_t op_start_clk, rec_start_clk, max_entry, max_record, max_pf;
    uint64_t snap_clk, max_save_ent, max_save_rec;   /* a save from its snapshot to its read back (entry, record) */
    long boot_bytes, boot_entries;
} J;

/* the figures over every case (the maxima) */
static struct { int cmd_code; uint64_t pf_gap; uint64_t cnt_gap, cmd_wait, entry, record, pf, save_ent, save_rec, pf_look; long boot_bytes, boot_entries; } G;
static struct { const char *pf_gap, *cnt_gap, *cmd_wait, *entry, *record, *pf, *save_ent, *save_rec, *pf_look; } W;   /* where each came from */
static long calib_c0, calib_c1;     /* the race scenarios: which counter reads were c0 and c1 (from the uncut run) */

static void race_note(void)
{
    if (J.in_copy == 1)
        J.race_copy++;
    else if (J.in_copy == 2)
        J.race_c1++;
    else if (J.in_copy == 3)
        J.race_compare++;
    if (J.rec_slot >= 0)
        J.race_record++;
    if (J.in_cnt_rd)
        J.race_count++;
}

struct opl { int kind; uint32_t addr; uint64_t clk; long idx; int boot; };   /* idx: sim_ops */
static struct opl *oplog;
static long noplog, capoplog;
static int recording_ops;

static int slot_of(uint32_t a)      { return a >= 0x300000 && a < 0x800000 ? (int)((a - 0x300000) >> 16) : -1; }

static void check_r_commit(const char *when, int cut_erase_slot);
static uint8_t cut_erased[REF_NSLOTS];  /* a slot whose erase was cut (until its next erase): entries behind a blank
                                           header are its residue, judged where it matters (a header programmed over
                                           them: S2 R-COMMIT at the header's program) */
static uint8_t written_slot[REF_NSLOTS];   /* slots the program wrote in this case (S2 judges only those: a fault
                                               scenario's own damaged record is not the program's commit) */

static void commit_check(uint32_t addr)
{
    int s = slot_of(addr);
    if (s < 0)
        return;
    uint32_t o = addr & 0xFFFF;
    if (o >= 0x8000)
        return;                     /* a data page: nothing commits */
    ref_read(sim_flash, &rv, -2);
    if (rv.slot[s].cls != REF_VALID)
        return;
    int i = rv.slot[s].idx;
    ref_read(sim_flash, &rv, i);
    if (rv.id[i].slot != s)
        return;                     /* not counted (e.g. a header whose data fail) */
    ref_image(sim_flash, &rv, i, rimg);
    struct hist *h = &hist[i];
    if (h->repl && !memcmp(rimg, h->repl, IMG))
        ;                           /* the replacement is in (the command's result rebases) */
    else {
        long k = hist_match(h, rimg, h->floor);
        if (k < 0) {
            if (hist_match(h, rimg, 0) >= 0)
                fail("S1 LOST", "the flash's %s %d went back behind the last read-back save", i == TONE ? "tone RAM" : "card", i);
            else
                fail("S1 MIX", "the flash's %s %d after a read back at %06X is no moment of its stores",
                     i == TONE ? "tone RAM" : "card", i, addr);
        } else
            h->floor = k;
    }
    /* labels, flags, the selection: a value a command wrote counts from its read back */
    if (lab_haspend[i] && !memcmp(rv.id[i].label, lab_pend[i], 16)) {
        memcpy(lab_cur[i], lab_pend[i], 16);
        lab_haspend[i] = 0;
    }
    if (v_flags[i].pend >= 0 && rv.id[i].flags == v_flags[i].pend) {
        v_flags[i].cur = v_flags[i].pend;
        v_flags[i].pend = -1;
    }
    if (i == TONE && v_sel.pend >= 0 && rv.selection == v_sel.pend) {
        v_sel.cur = v_sel.pend;
        v_sel.pend = -1;
    }
}

static void s6_erase(uint32_t addr)
{
    int s = slot_of(addr);
    if (s < 0)
        return;
    ref_read(sim_flash, &rv, -1);
    for (int i = 0; i < NIDX; i++)
        if (rv.id[i].slot == s)
            fail("S6 ERASE-COUNTED", "an erase of slot %d, the counted record of %s %d", s, i == TONE ? "the tone RAM" : "card", i);
}

static void fire(int kind, uint32_t at)
{
    for (int k = 0; k < ntrigs; k++) {
        struct trig *t = &trigs[k];
        if (t->kind != kind || t->at != at || t->count > t->n)
            continue;
        if (++t->count == t->n) {
            say("trigger %d: a store %d:%04X = %02X", kind, t->w, t->off, t->v);
            store_now(t->w, t->off, t->v);
        }
    }
}


/* S8 POLL [system.md 7.4.2: the counters polled at least every 10 ms; S8 PF's hold within 10 ms of the pin's edge
   with the filter's 1 ms in it, so the input at least every 9 ms]: after "loaded", while the main CPU runs (not held,
   not in boot mode), the time since the program last read counter k (0, 1) or the input (2); a jump counts as a
   read (OBS_JUMP: hwsim jumps only right after one), a stretch with the main CPU held or in boot mode as one too */
#define POLL_CNT_MS 10.0
#define POLL_PF_MS  9.0
static int poll_running(void) { return J.loaded && !sim_boot && !sim_main_held; }
static void poll_state(void)
{
    int run = poll_running();
    if (run && !J.poll_run)
        J.last_cnt_rd[0] = J.last_cnt_rd[1] = J.last_pf_run = sim_clk;
    J.poll_run = run;
}
static void poll_seen(int k)
{
    uint64_t *last = k < 2 ? &J.last_cnt_rd[k] : &J.last_pf_run;
    if (poll_running() && *last) {
        uint64_t g = sim_clk - *last;
        if (k < 2 && g > J.max_cnt_gap)
            J.max_cnt_gap = g;
        if (k == 2 && g > J.max_pf_gap)
            J.max_pf_gap = g;
        if (!J.poll_failed && g > SEC((k < 2 ? POLL_CNT_MS : POLL_PF_MS) / 1000.0)) {
            J.poll_failed = 1;
            fail("S8 POLL", "%s unread for %.2f ms (bound %.0f ms)", k == 0 ? "the tone RAM counter"
                 : k == 1 ? "the card counter" : "the power-fail input", g / 98304.0, k < 2 ? POLL_CNT_MS : POLL_PF_MS);
        }
    }
    *last = sim_clk;
}

static void obs(int ev, uint32_t a, uint32_t b)
{
    poll_state();
    if (J.c1_pending && !(ev == OBS_CNT_RD && b == 0)) {   /* the read after a window-0 read inside the copy: the
                                                             card counter's at once is a look, anything else c1 */
        if (!(ev == OBS_CNT_PRE && b == 1))
            J.c1_index = J.c1_pending;
        J.c1_pending = 0;
    }
    switch (ev) {
    case OBS_OP:
        if (trace_ops)
            say("%s %06X (operation %ld)", b == 1 ? "program" : "erase", a, sim_ops);
        J.ops_total++;
        if (sim_clk > mc.progress_clk)
            mc.progress_clk = sim_clk;  /* a flash operation is progress (S0 STALL) */
        J.in_copy = 0;
        if (!J.loaded)
            J.ops_boot++;
        if (recording_ops) {
            if (noplog == capoplog) {
                capoplog = capoplog ? 2 * capoplog : 4096;
                oplog = realloc(oplog, capoplog * sizeof *oplog);
            }
            oplog[noplog++] = (struct opl){ (int)b, a, sim_clk, sim_ops, !J.loaded };
        }
        J.op_start_clk = sim_clk;
        if (J.failstate_seen)
            fail("S7 TRIES", "a %s at %06X in the failure state", b == 1 ? "program" : "erase", a);
        /* the deadline counts from the program's sight of the edge (its hold of the main CPU; the input is polled
           at least every 10 ms, judged at the hold) to the operation's start: the program's last timer read before
           its command (the deadline check; between it and the command only WREN) */
        if (J.loaded && J.pf_edge && J.pf_held && J.cmd_clk >= J.pf_held_clk + SEC(T_PF_DEADLINE_MS / 1000.0))
            fail("S8 PF-DEADLINE", "a %s at %06X started %.2f ms after the hold (the edge %.2f ms before it)",
                 b == 1 ? "program" : "erase", a, (J.cmd_clk - J.pf_held_clk) / 98304.0,
                 (J.pf_held_clk - J.pf_edge) / 98304.0);
        if (J.loaded && J.pf_edge && J.pf_held && slot_of(a) >= 0 && J.pf_nslots < 8)
            J.pf_slot[J.pf_nslots++] = slot_of(a);
        if (b == 2) {
            s6_erase(a);
            int s = slot_of(a);
            /* S6 ERASE-CANCEL [O]: an erase starts only over a cancelled signature, so a cut erase
               cannot leave one standing (weak cells read either way: the board's power-cut campaign) */
            if (s >= 0 && ref_sig_class(sim_flash + a) != REF_SIG_CANCELLED)
                fail("S6 ERASE-CANCEL", "an erase of slot %d over a signature that is not cancelled (%s)", s,
                     ref_sig_class(sim_flash + a) == REF_SIG_VALID ? "it reads valid" : "it reads neither valid nor 00H");
            /* in the power-fail save an erase with no record of it committed yet starts a record (a suspect slot's
               erase, 7.4.2 "A half-written slot"; the erase after a record comes behind its header): the same rule */
            if (s >= 0 && J.loaded && J.pf_edge && J.pf_held && !J.pf_records
                && sim_clk + SEC(T_PF_RECORD_MS / 1000.0) > J.pf_held_clk + SEC(T_PF_DEADLINE_MS / 1000.0) + SEC(0.001))
                fail("S8 PF-RECORD", "a record's erase started %.2f ms after the hold, without a record's time (%u ms) "
                     "before the deadline (%u ms)", (sim_clk - J.pf_held_clk) / 98304.0, T_PF_RECORD_MS,
                     T_PF_DEADLINE_MS);
            if (s >= 0)
                cut_erased[s] = 0;          /* set again at the cut if this erase is cut */
            if (s >= 0 && s == J.rec_slot && ++J.rec_erases > 0)
                fail("S7 TRIES", "slot %d erased inside its record (no erase in front of a record's pages)", s);
        } else {
            int s = slot_of(a);
            uint32_t o = a & 0xFFFF;
            J.last_pp = a;
            if (s >= 0 && (o < REF_SIG_OFF || o >= REF_SIG_OFF + REF_SIG_LEN))
                written_slot[s] = 1;    /* (the signature's place commits nothing: a repair's cancel over a damaged
                                           record of the setup does not make it the program's) */
            /* S6 TWICE [D]: a byte goes from erased to programmed once; again only to 00H (the signature's
               cancel); in a sector whose erase did not complete only 00H (hwsim's sim_touched / sim_erase_open: a cut
               program's or erase's cells may read either way); the whole sector, the log area included (the taken
               mark) */
            if (s >= 0 && sim_op_data && !J.twice_failed) {
                uint32_t pgb = a & ~0xFFu;
                int eo = sim_erase_open[pgb >> 16];
                for (int k = 0; k < 256; k++) {
                    uint8_t d = sim_op_data[k];
                    uint32_t ok = (pgb + k) & 0xFFFF;
                    if (d == 0xFF || d == 0x00)
                        continue;
                    if (eo || sim_touched[pgb + k]) {
                        J.twice_failed = 1;
                        fail("S6 TWICE", "a program of %02X at slot %d +%04X, %s", d, s, ok,
                             eo ? "a sector whose erase did not complete" : sim_flash[pgb + k] == 0xFF
                             ? "a byte programmed since its last erase (it reads FFH)" : "a byte programmed since its last erase");
                        break;
                    }
                }
            }
            if (s >= 0 && o == 0x8000) {    /* S6 REUSE [D]: a record's first page goes only
                                               into a slot no byte of which took a program since its last completed
                                               erase but its signature, and the signature reads cancelled (CANCEL) */
                const uint8_t *t = sim_touched + 0x300000 + (uint32_t)s * 0x10000;
                if (sim_erase_open[(0x300000 >> 16) + s])
                    fail("S6 REUSE", "a record started in slot %d, whose last erase did not complete", s);
                else
                for (uint32_t k = 0; k < 0x10000; k++)
                    if (t[k] && (k < REF_SIG_OFF || k >= REF_SIG_OFF + REF_SIG_LEN)) {
                        fail("S6 REUSE", "a record started in slot %d, which took a program at +%04X since its last "
                             "completed erase (%s)", s, k, sim_flash[a - 0x8000 + k] == 0xFF ? "it reads FFH" : "it reads programmed");
                        break;
                    }
                if (ref_sig_class(sim_flash + a - 0x8000) != REF_SIG_CANCELLED)
                    fail("S6 CANCEL", "a record started in slot %d without its signature cancelled", s);
            }
            if (s >= 0 && o == 0) {         /* a header: the slot's log must be blank (a cut erase may have erased the
                                               header page and left entries of the old record behind it) */
                const uint8_t *lg = sim_flash + 0x300000 + (uint32_t)s * 0x10000;
                for (uint32_t k = 0x100; k < 0x8000; k++)
                    if (lg[k] != 0xFF) {
                        fail("S2 R-COMMIT", "a header programmed in slot %d over a log that is not blank (+%04X = %02X)",
                             s, k, lg[k]);
                        break;
                    }
            }
            if (s >= 0 && o >= 0x8000) {
                if (s != J.rec_slot) {     /* a record starts in a new slot */
                    if (J.rec_slot >= 0 && ++J.rec_failed >= 3)
                        fail("S7 TRIES", "a record went into a fourth slot (%d)", s);
                    J.rec_slot = s;
                    J.rec_erases = 0;
                    J.rec_start_clk = sim_clk;
                    /* a record at power-fail only if a record's time is left before the deadline */
                    if (J.loaded && J.pf_edge && J.pf_held
                        && sim_clk + SEC(T_PF_RECORD_MS / 1000.0) > J.pf_held_clk + SEC(T_PF_DEADLINE_MS / 1000.0) + SEC(0.001))
                        fail("S8 PF-RECORD", "a record started %.2f ms after the hold, without a record's time (%u ms) "
                             "before the deadline (%u ms)", (sim_clk - J.pf_held_clk) / 98304.0, T_PF_RECORD_MS,
                             T_PF_DEADLINE_MS);
                }
                fire(TR_PP, 0);
            }
        }
        break;
    case OBS_CMD_TAKEN:
        J.cmd_taken = sim_clk;
        J.snap_clk = 0;             /* a command's own entries are no save's (its saves take their own snapshot) */
        break;
    case OBS_PF_RD:
        J.pf_last_val = a;
        J.pf_read_since_w = 1;
        if (!J.st_loaded) {         /* the figure: the boot's longest stretch between two looks at the input while
                                       it works (an idle wait for the input wakes at its change: not counted) */
            if (J.pf_rd_clk && sim_clk - J.pf_rd_clk > J.max_pf_look)
                J.max_pf_look = sim_clk - J.pf_rd_clk;
            J.pf_rd_clk = sim_clk;
        }
        poll_seen(2);
        break;
    case OBS_JUMP:                  /* the loop the jump stood for read the counters and the input in every turn */
        if (!J.st_loaded)
            J.pf_rd_clk = sim_clk;
        if (!sim_main_held) {
            J.last_cnt_rd[0] = J.last_cnt_rd[1] = J.last_pf_run = sim_clk;
        }
        break;
    case OBS_WCMD:
        /* a write starts with WREN. With the input low it may start only if the program looked at the input since its
           last write command and saw it high (the edge then fell between its look and its WREN: a race no program
           closes); in the boot never (the power-cut campaign reads raw residues by powering on with the input held low), after
           "loaded" not before the main CPU is held (the power-fail save then writes) */
        if (a == 0x06 && sim_pf_filtered() && (J.pf_last_val || !J.pf_read_since_w)) {
            if (!J.loaded)
                fail("S8 PF-BOOT", "WREN in the boot while the power-fail input is low (%s)",
                     J.pf_read_since_w ? "the program saw it low" : "the program did not look");
            else if (!J.pf_held)
                fail("S8 PF", "WREN after the power-fail edge before the main CPU was held (%s)",
                     J.pf_read_since_w ? "the program saw the input low" : "the program did not look");
        }
        if (a == 0x06)
            J.pf_read_since_w = 0;
        break;
    case OBS_TIMER:
        J.timer_rd = sim_clk;
        break;
    case OBS_OP_CMD:                /* the operation was decided at the program's last timer read (its deadline check) */
        J.cmd_clk = J.timer_rd;
        break;
    case OBS_OP_END:
        if (trace_ops)
            say("  end (%s)", b == 1 ? "program" : "erase");
        if (J.pf_edge && J.loaded && J.op_start_clk > J.pf_edge && sim_clk - J.pf_edge > J.max_pf)
            J.max_pf = sim_clk - J.pf_edge;     /* the power-fail save: the edge to the end of its last write (one
                                                   started after the edge; an erase running at the edge is not its) */
        if (J.s4_pending && !sim_wip()) {
            extern void check_s4(void);
            check_s4();
        }
        break;
    case OBS_READ:
        if (!J.loaded)
            J.boot_bytes += b;
        if (a == J.last_pp && b >= 1) {
            int s = slot_of(a);
            uint32_t o = a & 0xFFFF;
            if (s >= 0 && o == 0) {     /* a header read back: the record commits */
                if (s == J.rec_slot) {
                    if (J.pf_edge && J.pf_held && J.loaded)
                        J.pf_records++;
                    J.rec_slot = -1;
                    J.rec_failed = 0;
                    uint64_t d = sim_clk - J.rec_start_clk;
                    if (J.loaded && !J.rec_erases && d > J.max_record)   /* a record without a restart */
                        J.max_record = d;
                    if (J.loaded && !J.rec_erases && J.snap_clk && sim_clk - J.snap_clk > J.max_save_rec)
                        J.max_save_rec = sim_clk - J.snap_clk;
                    J.snap_clk = 0;
                }
            } else if (s >= 0 && o >= 0x100 && o < 0x8000) {   /* an entry (not the signature at +0030) */
                uint64_t d = sim_clk - J.op_start_clk;
                if (J.loaded && d > J.max_entry)
                    J.max_entry = d;
                if (J.loaded && J.snap_clk && sim_clk - J.snap_clk > J.max_save_ent)
                    J.max_save_ent = sim_clk - J.snap_clk;
                J.snap_clk = 0;
            }
            commit_check(a);
            J.last_pp = 0xFFFFFFFFu;
        }
        break;
    case OBS_HR_WR:
        if (a == H_HARBOR) {        /* a snapshot starts: c0 was the counter read just before */
            J.snapshots++;
            J.snap_clk = sim_clk;
            J.in_copy = 1;
            if (!J.c0_index)
                J.c0_index = J.cnt_reads0;
            if (J.cmd_open && !J.cmd_saves && J.last_cnt_clk > mc.cmd_t)
                fail("S8 QUEUE", "a new save's snapshot after a command was written (the command goes first)");
        }
        if (a >= H_HARBOR && a < H_HARBOR + IMG) {
            if (a == H_HARBOR + IMG - 4)
                J.in_copy = 2;      /* the copy's last write: a store from here on falls between it and c1 */
            fire(TR_HARBOR, a - H_HARBOR);
        }
        break;
    case OBS_HR_RD:
        if (a >= H_TSHADOW && a < H_TSHADOW + IMG && J.in_copy == 3)
            fire(TR_SHADOW_RD, a - H_TSHADOW);
        break;
    case OBS_CNT_RD:
        poll_seen((int)b);
        J.last_cnt_clk = sim_clk;
        if (b == 0)
            J.cnt_reads0++;
        if (b == 0 && J.in_copy && !J.c1_index)
            J.c1_pending = J.cnt_reads0;   /* c1, unless the window's other counter follows at once (a look) */
        if (b == 0)
            fire(TR_CNT_AFTER, 0);
        if (J.in_copy == 2)         /* c1 after the copy */
            J.in_copy = 3;
        break;
    case OBS_CNT_PRE:               /* a store here counts in the read, its HyperRAM write lands behind it */
        J.in_cnt_rd = 1;
        if (b == 0)
            fire(TR_CNT, 0);
        J.in_cnt_rd = 0;
        break;
    case OBS_DONE:
        J.cmd_open = 0;
        break;
    case OBS_STATUS:
        if ((b & ST_LOADED) && !J.st_loaded) {
            J.st_loaded = 1;
            J.st_loaded_clk = sim_clk;
        }
        if ((b & ST_LOADED) && mc.state == MC_BOOTROM && sim_wake > sim_clk + 983)
            set_wake(sim_clk + 983);  /* the boot ROM's next 10 us look sees it */
        break;
    case OBS_MAIN:
        if (b & MAIN_HOLD) {
            J.pf_held = 1;
            J.pf_nslots = 0;
            J.snap_clk = 0;         /* the power-fail save compares the working copy: no snapshot of its own */
            J.pf_held_clk = sim_clk;
            if (J.loaded && J.pf_edge && sim_clk - J.pf_edge > SEC(0.010))
                fail("S8 PF", "the main CPU held %.2f ms after the power-fail edge (more than 10 ms)",
                     (sim_clk - J.pf_edge) / 98304.0);
            if (mc.state != MC_OFF && mc.state != MC_HELD)
                mc.held_from = mc.state;
            if (mc.state != MC_OFF)
                mc.state = MC_HELD;
            if (!J.loaded && !sim_pf_filtered())
                fail("S8 PF-BOOT", "the main CPU held in the boot with the input high");
        }
        if (!b && mc.state == MC_HELD && !J.loaded) {   /* the boot's hold released: the input is high again */
            if (sim_pf_filtered())
                fail("S8 PF-BOOT", "the main CPU released in the boot with the input low");
            J.pf_held = 0;
            J.pf_edge = 0;
            mc.state = MC_BOOTROM;
            mc.br_start = sim_clk;  /* the boot ROM starts again from its reset */
            mc.done_at = 0;
            set_wake(sim_clk + 983);
        }
        if (b & MAIN_REBOOT) {
            say("the main CPU reset into the boot ROM");
            if (mc.in_cmd == 2 && (mc.cmd->code != 0x20 || mc.cmd->expect > 0))
                fail("S8 CHANNEL", "command %02X (expected RESULT %02X) reset the main CPU", mc.cmd->code, mc.cmd->expect);
            if (mc.in_cmd == 2 && mc.cmd->code == 0x20) {   /* LOADER: everything saved before the reset */
                extern void loader_saved(void);
                loader_saved();
            }
            if (mc.state == MC_HELD)    /* the supply back after a dip (not LOADER's restart) */
                mc.dips++;
            J.pf_edge = 0;
            mc.state = MC_BOOTROM;
            mc.in_cmd = 0;
            mc.rebooted = 1;
            mc.br_start = sim_clk;
            mc.done_at = 0;
            mc.ldrq = 0;            /* the boot ROM's start (LDRQ = 0); hwsim sets the boot mode again */
            J.cmd_open = 0;
            set_wake(sim_clk + 983);
        }
        break;
    case OBS_REFUSED:
        fail("S6 REFUSED", "the gate refused a command %02X %02X", a, b);
        break;
    }
}

/* ================================================================ the judge's checks */

static int header_blank(int s)
{
    const uint8_t *h = sim_flash + 0x300000 + (uint32_t)s * 0x10000;
    for (int i = 0; i < 48; i++)
        if (h[i] != 0xFF)
            return 0;
    return 1;
}

/* S2 at a cut (and at every boot): no valid header over data failing their CRC; no valid entry without a valid
   header; the slot whose erase was cut is exempt */
static void check_r_commit(const char *when, int cut_erase_slot)
{
    if (cut_erase_slot >= 0)
        cut_erased[cut_erase_slot] = 1;
    ref_read(sim_flash, &rv, -1);
    for (int s = 0; s < REF_NSLOTS; s++) {
        if (cut_erased[s] || !written_slot[s])
            continue;
        const uint8_t *sl = sim_flash + 0x300000 + (uint32_t)s * 0x10000;
        if (rv.slot[s].cls == REF_VALID) {
            if (ref_crc32(sl + 0x8000, IMG) != (sl[0x14] | sl[0x15] << 8 | sl[0x16] << 16 | (uint32_t)sl[0x17] << 24))
                fail("S2 R-COMMIT", "%s: slot %d has a valid header over data that fail their CRC", when, s);
        } else {
            int idx = -1;
            for (int t = 0; t < 2 && idx < 0; t++)      /* any log type valid for either kind of record */
                for (int e = 0; e < REF_NENTRIES; e++)
                    if (ref_entry_class(sl + 0x100 + 32 * e, t ? TONE : 0) == 1) {
                        idx = e;
                        break;
                    }
            if (idx >= 0)
                fail("S2 R-COMMIT", "%s: slot %d holds a valid entry (place %d) and no valid header", when, s, idx);
        }
    }
}

/* S4: after the clean-up */
void check_s4(void)
{
    J.s4_pending = 0;
    if (J.failstate_seen || (mc_read(MC_STATUS) & ST_FAILURE))
        return;                     /* the failure state: the erase is left for the next power-on (S7) */
    ref_read(sim_flash, &rv, -1);
    for (int i = 0; i < NIDX; i++) {
        if (rv.id[i].slot < 0)
            fail("S4 CLEANUP", "%s %d has no counted record after the boot", i == TONE ? "the tone RAM" : "card", i);
        else if (rv.nvalid[i] != 1)
            fail("S4 CLEANUP", "%s %d has %d valid headers after the clean-up", i == TONE ? "the tone RAM" : "card", i, rv.nvalid[i]);
    }
    for (int s = 0; s < REF_NSLOTS; s++) {
        int counted = 0;
        for (int i = 0; i < NIDX; i++)
            counted |= rv.id[i].slot == s;
        if (!counted && !(header_blank(s) && rv.slot[s].sig == REF_SIG_VALID))
            fail("S4 CLEANUP", "slot %d is neither counted nor clean after the boot", s);
    }
}

static const char *iname(int i) { static char b[16]; snprintf(b, sizeof b, i == TONE ? "tone RAM" : "card %d", i); return b; }

/* one image at a boot: S1 against the history, then the history starts again from it */
static void judge_image(int i, const uint8_t *img, int strict)
{
    struct hist *h = &hist[i];
    if (h->repl && !memcmp(img, h->repl, IMG)) {
        hist_rebase(i, img);
        return;
    }
    long from = strict ? h->n : h->floor;
    if (hist_match(h, img, from) < 0) {
        if (hist_match(h, img, 0) >= 0)
            fail("S1 LOST", "%s is older than %s", iname(i), strict ? "its last store (all was to be saved)" : "its last read-back save");
        else
            fail("S1 MIX", "%s is no moment of its stores", iname(i));
    }
    hist_rebase(i, img);
}

/* S9: the fixed images in their sinks */
static void judge_fixed(int result)
{
    int under_way = 0;
    for (int k = 0; k < 4; k++)
        under_way |= fix_next[k] != NULL;
    under_way |= settings_next >= 0 || fixed_lost;
    if (result && !under_way)
        fail("S9 BOOT-FAIL", "the boot failed (%d) without a loader store under way", result);
    if (result) {                   /* a loader store was cut: what the boot could not load must be sent again */
        for (int k = 0; k < 4; k++)
            if (result <= 6 || fix_next[k])         /* the directory, or the image under way (7 / 8) */
                fix_cur[k] = fix_next[k] = NULL, fixed_lost = 1;
        if (result <= 4)
            settings_cur = -1, settings_next = -1;   /* the directory is gone: its settings too */
        return;
    }
    for (int k = 0; k < 4; k++) {
        const uint8_t *got[4] = { sim_mrom, NULL, sim_hr + H_PCM_A, sim_hr + H_PCM_B };
        int ok_now, ok_next;
        if (k == 1) {
            ok_now = fix_cur[1] && !memcmp(sim_hr + H_EPROM_LO, fix_cur[1], 0x2000) && !memcmp(sim_eprom + 0x2000, fix_cur[1] + 0x2000, 0xE000);
            ok_next = fix_next[1] && !memcmp(sim_hr + H_EPROM_LO, fix_next[1], 0x2000) && !memcmp(sim_eprom + 0x2000, fix_next[1] + 0x2000, 0xE000);
        } else {
            ok_now = fix_cur[k] && !memcmp(got[k], fix_cur[k], fixed_len[k]);
            ok_next = fix_next[k] && !memcmp(got[k], fix_next[k], fixed_len[k]);
        }
        if (!ok_now && !ok_next)
            fail("S9 FIXED", "fixed image %d is loaded as neither the old nor the new one", k);
        if (ok_next && !ok_now) {
            fix_cur[k] = fix_next[k];
            fix_next[k] = NULL;
        }
    }
    if (settings_next >= 0 && (int)sim_settings == settings_next) {
        settings_cur = settings_next;
        settings_next = -1;
    }
    if (settings_cur >= 0 && (int)sim_settings != settings_cur)
        fail("S9 FIXED", "FC09 = %02X, the directory's settings %02X", sim_settings, settings_cur);
}

/* a boot: "loaded" seen by the boot ROM */
static void judge_boot(int result, int strict)
{
    static uint8_t ff[IMG];
    J.loaded = 1;
    say("loaded: result %d, %ld programs / erases in the boot, %ld bytes read", result, J.ops_boot, J.boot_bytes);
    if (J.boot_bytes > G.boot_bytes)
        G.boot_bytes = J.boot_bytes;
    judge_fixed(result);
    ref_read(sim_flash, &rv, -1);
    /* the switch (7.4.2 "The cards"): a flash that names the new card holds the old card's every store */
    if (v_sel.pend >= 0 && rv.selection == v_sel.pend && sw_old != NOCARD && ref_image(sim_flash, &rv, sw_old, rimg)
        && hist_match(&hist[sw_old], rimg, sw_old_n) < 0)
        fail("S1 LOST", "the switch: the flash selects card %d, card %d misses stores made before it", v_sel.pend, sw_old);
    /* S3: what the flash says is what is loaded */
    for (int i = 0; i < NIDX; i++) {
        if (!ref_image(sim_flash, &rv, i, rimg)) {
            if (!(mc_read(MC_STATUS) & ST_FAILURE))
                fail("S3 LOADED", "%s has no counted record after the boot", iname(i));
            memset(ff, 0xFF, IMG);
            memcpy(rimg, ff, IMG);  /* the repair failed (the failure state): the default is loaded */
        }
        if (memcmp(sim_hr + h_work(i), rimg, IMG))
            fail("S3 LOADED", "%s's working copy is not what the flash says", iname(i));
        if (memcmp(sim_hr + h_shadow(i), rimg, IMG))
            fail("S3 LOADED", "%s's shadow is not what the flash says", iname(i));
        if (rv.id[i].slot >= 0 && memcmp(sim_hr + H_LABELS + 16 * i, rv.id[i].label, 16))
            fail("S3 LOADED", "%s's label is not what the flash says", iname(i));
        /* S1 */
        judge_image(i, sim_hr + h_work(i), strict);
        if (rv.id[i].slot >= 0) {
            if (memcmp(rv.id[i].label, lab_cur[i], 16) && !(lab_haspend[i] && !memcmp(rv.id[i].label, lab_pend[i], 16)))
                fail("S1 LABEL", "%s's label is neither the old nor the new one", iname(i));
            if (rv.id[i].flags != v_flags[i].cur && rv.id[i].flags != v_flags[i].pend)
                fail("S1 FLAGS", "%s's flags are neither the old nor the new ones", iname(i));
            memcpy(lab_cur[i], rv.id[i].label, 16);
            v_flags[i].cur = rv.id[i].flags;
        }
        lab_haspend[i] = 0;
        v_flags[i].pend = -1;
    }
    int sel = rv.selection;
    if (sel < 0)
        sel = 0;
    if (sel != v_sel.cur && sel != v_sel.pend)
        fail("S1 SEL", "the selection %02X is neither the old (%02X) nor the new one", sel, v_sel.cur);
    v_sel.cur = sel;
    v_sel.pend = -1;
    if (sel == NOCARD) {
        if (sim_card_reg & 2)
            fail("S3 LOADED", "a card is mounted, the flash selects none");
    } else if (sim_card_base != (uint32_t)sel || sim_card_reg != (2u | rv.id[sel].flags))
        fail("S3 LOADED", "card base %u register %u, the flash selects card %d with flags %d", sim_card_base, sim_card_reg, sel,
             rv.id[sel].flags);
    /* S4, S5 */
    if (J.valid_before && J.ops_boot) {
        /* a store with a valid header is repaired, never formatted: the boot wrote records only for the ids
           without a counted record */
        if (J.headers_boot > J.missing_before)
            fail("S4 FORMAT", "%ld records written in the boot, %d ids were missing", J.headers_boot, J.missing_before);
    }
    if (J.clean_before && J.ops_boot)
        fail("S5 WRITES", "a plain power-on wrote %ld times", J.ops_boot);
    if (sim_wip())
        J.s4_pending = 1;
    else
        check_s4();
}

/* S8 PF-HELD: with the input high and "loaded" set, the main CPU is let go within 10 ms (the boot's hold), or
   within 10 ms of the power-fail save's end (the deadline and an erase's 3 s after the edge) */
static int J_st_loaded(void) { return J.st_loaded; }
static int J_loaded(void) { return J.loaded; }
static uint64_t held_since(void)
{
    uint64_t hi = sim_pf_since();   /* the filtered input high since */
    return !J.st_loaded || hi > J.st_loaded_clk ? hi : J.st_loaded_clk;
}
static uint64_t held_limit(void)
{
    if (sim_pf_filtered())
        return 0;
    uint64_t t = held_since();
    if (!J.st_loaded)               /* the boot: the hold follows the input within PF_FOLLOW_MS */
        return t + SEC(PF_FOLLOW_MS / 1000.0);
    if (J.pf_edge && J.pf_edge + SEC(T_PF_DEADLINE_MS / 1000.0 + 3.0) > t)
        t = J.pf_edge + SEC(T_PF_DEADLINE_MS / 1000.0 + 3.0);
    return t + SEC(0.010);
}

static void judge_pf_edge(int low)
{
    if (low) {
        if (J.pf_held && sim_main_held && J.pf_edge) {
            /* a further edge inside the hold of the one before (dip-in-save): the main CPU is held already, the
               power-fail save under way goes on with its deadline from the first hold (S8 PF-DEADLINE) */
            say("power-fail edge inside the hold");
            return;
        }
        J.pf_edge = sim_clk;
        J.pf_held = 0;
        say("power-fail edge");
    } else {
        J.pf_high_clk = sim_clk;
        if (!J.pf_held)
            J.pf_edge = 0;          /* a low the program never saw: no power-fail save follows (the figure, S8) */
    }
}

static void strict_saved(int i, const char *why);
static int mounted(void);
static void mark(int what)
{
    if (what == MARK_SAVED || what == MARK_PF_SAVED) {
        strict_saved(TONE, "the mark");
        int card_late = 0;
        if (what == MARK_PF_SAVED && sim_part.micron && sim_part.tmax && J.pf_held) {
            /* the accepted case [D]: every operation of the power-fail save in the tone RAM's
               counted slot, none in the card's (its entry not started: the deadline, S8 PF-DEADLINE judged apart) */
            struct ref_view v;
            ref_read(sim_flash, &v, TONE);
            card_late = 1;
            for (int k = 0; k < J.pf_nslots; k++)
                if (J.pf_slot[k] != v.id[TONE].slot)
                    card_late = 0;
            if (card_late)
                say("the mark: the card's last change not saved at the Micron maxima (accepted)");
        }
        if (mounted() != NOCARD && !card_late)
            strict_saved(mounted(), "the mark");
    }
    if (what == MARK_FAILSTATE && !(mc_read(MC_STATUS) & ST_FAILURE))
        fail("S7 FAILSTATE", "STATUS bit 4 not set after three failed slots");
    if (what == MARK_FAILSTATE)
        J.failstate_seen = 1;
}

static int mounted(void) { return (sim_card_reg & 2) ? (int)sim_card_base : NOCARD; }

static uint8_t backup_img[IMG];
static int backup_id = -1;

static void judge_cmd_start(const struct ev *e)
{
    int c = e->code;
    int a0 = e->args & 0xFF, a01 = e->args & 0xFFFF;
    int idx = a01 == 0xFFFF ? TONE : a01 < 64 ? a01 : -1;
    J.cmd_open = 1;
    J.cmd_saves = c == 0x10 || c == 0x12 || c == 0x15 || c == 0x20;
    say("command %02X %08X", c, e->args);
    if (!sim_boot && c < 0x10)
        return;
    switch (c) {
    case 0x03:                      /* STORE_FIXED n: the staging area becomes image n */
        if (a0 < 4 && e->buf) {
            uint32_t len = e->buf[0] | e->buf[1] << 8 | e->buf[2] << 16 | (uint32_t)e->buf[3] << 24;
            if (len == fixed_len[a0] && ref_crc32(stage, len) == (e->buf[4] | e->buf[5] << 8 | e->buf[6] << 16 | (uint32_t)e->buf[7] << 24)) {
                uint8_t *p = malloc(len);
                memcpy(p, stage, len);
                fix_next[a0] = p;
            }
        }
        break;
    case 0x04:
        settings_next = a0;
        break;
    case 0x05:
        if (idx >= 0) {
            static uint8_t repl[NIDX][IMG];
            memcpy(repl[idx], stage, IMG);
            hist[idx].repl = repl[idx];
            memcpy(lab_pend[idx], e->buf ? e->buf : (const uint8_t *)"                ", 16);
            lab_haspend[idx] = 1;
            v_flags[idx].pend = e->args >> 16 & 1;
        }
        break;
    case 0x10:
        if (a0 < 64 || a0 == NOCARD) {
            v_sel.pend = a0;
            sw_old = mounted() != (int)a0 ? mounted() : NOCARD;   /* the old card: saved before the selection */
            sw_old_n = sw_old != NOCARD ? hist[sw_old].n : 0;
        }
        break;
    case 0x11:
        if (a0 < 64 && e->buf) {
            memcpy(lab_pend[a0], e->buf, 16);
            lab_haspend[a0] = 1;
        }
        break;
    case 0x12:
        if (a0 < 64)
            v_flags[a0].pend = e->args >> 8 & 1;
        break;
    case 0x13:
        if (a0 < 64) {
            static uint8_t ff[IMG];
            memset(ff, 0xFF, IMG);
            hist[a0].repl = ff;
            default_label(a0, lab_pend[a0]);
            lab_haspend[a0] = 1;
            v_flags[a0].pend = 1;
        }
        break;
    }
}

static void strict_saved(int i, const char *why);
void loader_saved(void)
{
    strict_saved(TONE, "LOADER");
    if (mounted() != NOCARD)
        strict_saved(mounted(), "LOADER");
}

static void strict_saved(int i, const char *why)
{
    ref_read(sim_flash, &rv, i);
    if (!ref_image(sim_flash, &rv, i, rimg)) {
        fail("S8 CHANNEL", "%s: %s has no record", why, iname(i));
        return;
    }
    if (hist_match(&hist[i], rimg, hist[i].n) < 0)
        fail("S1 LOST", "%s: %s's newest stores are not in the flash", why, iname(i));
    else
        hist[i].floor = hist[i].n;
}

/* S9: the directory in the flash (read here apart from boot.c) names every image the oracle holds, with its CRC,
   and the settings; checked when a loader's directory command has finished */
static void check_dir(const char *why)
{
    const uint8_t *d = sim_flash + 0x200000;
    uint32_t c = d[0x90] | d[0x91] << 8 | d[0x92] << 16 | (uint32_t)d[0x93] << 24;
    if (memcmp(d, "D550BOOT", 8) || ref_crc32(d, 0x90) != c) {
        fail("S9 FIXED", "%s: the directory is not valid after the command", why);
        return;
    }
    for (int k = 0; k < 4; k++) {
        const uint8_t *e = d + 0x10 + 16 * k;
        /* an image whose store was cut (still under way: fix_next) may be named as the old or the new one */
        uint32_t len = e[8] | e[9] << 8 | e[10] << 16, crc = e[12] | e[13] << 8 | e[14] << 16 | (uint32_t)e[15] << 24;
        int ok_cur = fix_cur[k] && crc == ref_crc32(fix_cur[k], fixed_len[k]);
        int ok_next = fix_next[k] && crc == ref_crc32(fix_next[k], fixed_len[k]);
        if (!fix_cur[k] && !fix_next[k])
            continue;
        if (e[0] != k || len != fixed_len[k] || (!ok_cur && !ok_next))
            fail("S9 FIXED", "%s: the directory's entry %d names neither the old nor the new image", why, k);
    }
    /* the settings: the old or the new while a SET_SETTINGS is under way (after it: the new, promoted already) */
    int ok = (d[0x0B] == (d[0x0A] ^ 0xFF)) && ((settings_cur >= 0 && d[0x0A] == settings_cur)
                                               || (settings_next >= 0 && d[0x0A] == settings_next));
    if (!ok && (settings_cur >= 0 || settings_next >= 0))
        fail("S9 FIXED", "%s: the directory's settings are %02X, neither %02X nor %02X", why, d[0x0A], settings_cur,
             settings_next);
    int all = settings_cur >= 0;
    for (int k = 0; k < 4; k++)
        all &= fix_cur[k] != NULL;
    if (all)
        fixed_lost = 0;             /* everything sent again */
}

static void judge_cmd_done(const struct ev *e, int r)
{
    int c = e->code, a0 = e->args & 0xFF, a01 = e->args & 0xFFFF;
    int idx = a01 == 0xFFFF ? TONE : a01 < 64 ? a01 : -1;
    uint64_t w = sim_clk - mc.cmd_t;
    /* the figure: the wait until the program takes the command (the running job before it), not its own work */
    if (J.cmd_taken >= mc.cmd_t && J.cmd_taken - mc.cmd_t > J.max_cmd_wait)
        J.max_cmd_wait = J.cmd_taken - mc.cmd_t, J.cmd_wait_code = c;
    say("command %02X: RESULT %02X after %.2f ms", c, r, w / 98304.0);
    if (c == 0x08 && mc.state == MC_LOADER)
        mc.boot_result = r;         /* RELOAD: the images in the HyperRAM are this load's */
    J.cmd_open = 0;
    if (e->value && !(mc_read(MC_STATUS) & 0x20))
        fail("S8 OVERRUN", "OVERRUN cleared before the next command was taken");
    if (e->expect >= 0 && r != e->expect) {
        fail("S8 CHANNEL", "command %02X (args %08X) gave RESULT %02X, expected %02X", c, e->args, r, e->expect);
        return;
    }
    if (J.failstate_seen && r == 0 && (c == 0x10 || c == 0x11 || c == 0x12 || c == 0x13 || c == 0x05) && !(c == 0x10 && a0 == mounted()))
        fail("S7 FAILSTATE", "command %02X wrote in the failure state (RESULT 00)", c);
    if (r != 0)
        return;
    ref_read(sim_flash, &rv, -1);
    switch (c) {
    case 0x01:
        memcpy(stage + ((e->args & 0xFFFF) << 8), e->buf, 256);
        break;
    case 0x02:
        if (memcmp(sim_buf, stage + ((e->args & 0xFFFF) << 8), 256))
            fail("S8 CHANNEL", "STAGE_RD %u: the page is not what the staging area holds", e->args & 0xFFFF);
        break;
    case 0x03:
        if (a0 < 4 && fix_next[a0] && memcmp(sim_flash + fix_off[a0], fix_next[a0], fixed_len[a0]))
            fail("S9 FIXED", "STORE_FIXED %d: the flash does not hold the image", a0);
        if (a0 < 4 && fix_next[a0]) {
            fix_cur[a0] = fix_next[a0];
            fix_next[a0] = NULL;
        }
        check_dir("STORE_FIXED");
        break;
    case 0x04:
        if (settings_next >= 0) {
            settings_cur = settings_next;
            settings_next = -1;
        }
        check_dir("SET_SETTINGS");
        break;
    case 0x05:
    case 0x13:
        if (c == 0x13)
            idx = a0;
        if (idx >= 0) {
            ref_image(sim_flash, &rv, idx, rimg);
            if (memcmp(rimg, hist[idx].repl, IMG))
                fail("S8 CHANNEL", "command %02X: %s's record is not the new image", c, iname(idx));
            if (memcmp(sim_hr + h_work(idx), hist[idx].repl, IMG) || memcmp(sim_hr + h_shadow(idx), hist[idx].repl, IMG))
                fail("S8 CHANNEL", "command %02X: %s's working copy or shadow is not the new image", c, iname(idx));
            /* (the header's read back may already have committed the new flags: pend -1, cur the new value) */
            int nf = v_flags[idx].pend >= 0 ? v_flags[idx].pend : v_flags[idx].cur;
            if (memcmp(rv.id[idx].label, lab_haspend[idx] ? lab_pend[idx] : lab_cur[idx], 16) || rv.id[idx].flags != nf)
                fail("S8 CHANNEL", "command %02X: %s's label / flags are '%.16s' / %d, not '%.16s' / %d", c, iname(idx),
                     rv.id[idx].label, rv.id[idx].flags, lab_haspend[idx] ? lab_pend[idx] : lab_cur[idx], nf);
            hist_rebase(idx, rimg);
            if (lab_haspend[idx])
                memcpy(lab_cur[idx], lab_pend[idx], 16);
            lab_haspend[idx] = 0;
            v_flags[idx].cur = nf;
            v_flags[idx].pend = -1;
        }
        break;
    case 0x06:
        if (idx >= 0) {
            ref_image(sim_flash, &rv, idx, rimg);
            memcpy(stage, rimg, IMG);
            memcpy(backup_img, rimg, IMG);
            backup_id = idx;
            if (memcmp(sim_buf, rv.id[idx].label, 16) || sim_buf[16] != rv.id[idx].flags)
                fail("S8 CHANNEL", "READ_RECORD %s: the label or flags are not the flash's", iname(idx));
            if (hist_match(&hist[idx], rimg, hist[idx].n) < 0 && sim_boot)
                fail("S1 LOST", "READ_RECORD %s: the backup misses stores", iname(idx));
        }
        break;
    case 0x07:
        for (int k = 0; k < 8; k++) {
            int i = a0 * 8 + k;
            const uint8_t *row = sim_buf + 32 * k;
            if (i >= NIDX) {
                if (row[0] != 0xFE)
                    fail("S8 CHANNEL", "LIST %d row %d: not marked past the end", a0, k);
                continue;
            }
            int id = i == TONE ? 0xFFFF : i;
            if ((row[0] | row[1] << 8) != id || row[2] != rv.id[i].flags || row[3] != (rv.id[i].slot >= 0)
                || memcmp(row + 8, rv.id[i].label, 16)
                || (rv.id[i].slot >= 0 && (uint32_t)(row[4] | row[5] << 8 | row[6] << 16 | (uint32_t)row[7] << 24) != rv.id[i].seq))
                fail("S8 CHANNEL", "LIST %d row %d (%s) is not what the flash says", a0, k, iname(i));
        }
        break;
    case 0x08:
        judge_fixed(0);
        break;
    case 0x10:
        if (rv.selection != a0)
            fail("S8 CHANNEL", "SELECT_CARD %02X: the flash selects %02X", a0, rv.selection);
        if (a0 == NOCARD ? (sim_card_reg & 2) != 0 : (sim_card_base != (uint32_t)a0 || sim_card_reg != (2u | rv.id[a0].flags)))
            fail("S8 CHANNEL", "SELECT_CARD %02X: base %u register %u", a0, sim_card_base, sim_card_reg);
        v_sel.cur = a0;
        v_sel.pend = -1;
        break;
    case 0x11:
        if (memcmp(rv.id[a0].label, e->buf, 16))
            fail("S8 CHANNEL", "SET_CARD_LABEL %d: the flash's label is not the new one", a0);
        memcpy(lab_cur[a0], e->buf, 16);
        lab_haspend[a0] = 0;
        break;
    case 0x12:
        if (rv.id[a0].flags != (int)(e->args >> 8 & 1))
            fail("S8 CHANNEL", "SET_CARD_FLAGS %d: the flash's flags are %d", a0, rv.id[a0].flags);
        if (mounted() == a0 && (sim_card_reg & 1) != (e->args >> 8 & 1))
            fail("S8 CHANNEL", "SET_CARD_FLAGS %d: the card register's writable bit is %d", a0, sim_card_reg & 1);
        v_flags[a0].cur = e->args >> 8 & 1;
        v_flags[a0].pend = -1;
        break;
    case 0x14:
        if (memcmp(sim_buf, lab_cur[a0], 16) || sim_buf[16] != v_flags[a0].cur || sim_buf[17] != mounted())
            fail("S8 CHANNEL", "CARD_INFO %d: label, flags or the mounted index are not the flash's", a0);
        break;
    case 0x15:
        strict_saved(TONE, "FLUSH");
        if (mounted() != NOCARD)
            strict_saved(mounted(), "FLUSH");
        break;
    }
    /* the switch saved the old card at once; w -> ro of the mounted card saved its pending change */
    (void)backup_id;
}

/* ================================================================ power-ons and cases */

static jmp_buf cut_jmp;

static void power_on_begin(int keys)
{
    fw_state_reset();
    sim_power_on();
    sim_boot = 1;
    for (int i = 0; i < SIM_NFAULT; i++)  /* a weak byte (F_WEAK) is the cells' property: armed across power-ons until
                                             it has moved (weak-signature --cut-clk 121757463 --res 2) */
        if (sim_fault[i].kind != F_WEAK)
            memset(&sim_fault[i], 0, sizeof sim_fault[i]);
    mc.state = MC_BOOTROM;
    mc.br_start = 0;
    mc.done_at = 0;
    mc.dips = 0;
    mc.keys = keys;
    mc.ldrq = 0;
    mc.held_from = MC_BOOTROM;
    mc.in_cmd = 0;
    mc.end_of_power = 0;
    mc.progress_clk = 0;
    mc.last_cur = -1;
    mc.t0 = 0;                      /* events before the firmware runs count from the power-on */
    sim_set_pfail(0);
    while (mc.l && mc.cur < mc.l->n && mc.l->e[mc.cur].kind == EV_PF && mc.l->e[mc.cur].t == 0) {
        sim_set_pfail(mc.l->e[mc.cur++].value);    /* the input low at power-on [D] */
        say("the power-fail input %s at the power-on", sim_pfail ? "low" : "high");
    }
    mc.last_act = 0;
    J.loaded = 0;
    J.ops_boot = 0;
    J.s4_pending = 0;
    J.rec_slot = -1;
    J.rec_failed = J.rec_erases = 0;
    J.twice_failed = 0;
    J.failstate_seen = 0;
    J.cmd_open = 0;
    J.pf_edge = 0;
    J.pf_high_clk = 0;
    J.pf_rd_clk = 0;
    J.st_loaded = 0;
    J.snap_clk = 0;                 /* the clock starts again at every power-on */
    J.in_copy = 0;
    J.boot_bytes = 0;
    J.last_cnt_rd[0] = J.last_cnt_rd[1] = J.last_pf_run = 0;
    J.poll_run = 0;
    J.last_pp = 0xFFFFFFFFu;
    if (nboot_faults && !boot_faults_armed) {   /* the scenario's faults of the first boot */
        memcpy(sim_fault, boot_faults, sizeof sim_fault);
        boot_faults_armed = 1;
    }
    /* the flash before the boot (S4, S5) */
    ref_read(sim_flash, &rv, -1);
    J.valid_before = rv.any_valid;
    J.missing_before = 0;
    int clean = 1;
    for (int i = 0; i < NIDX; i++) {
        if (rv.id[i].slot < 0)
            J.missing_before++, clean = 0;
        if (rv.nvalid[i] != 1)
            clean = 0;
    }
    for (int s = 0; s < REF_NSLOTS && clean; s++) {
        int counted = 0;
        for (int i = 0; i < NIDX; i++)
            counted |= rv.id[i].slot == s;
        if (!counted && !(header_blank(s) && rv.slot[s].sig == REF_SIG_VALID))
            clean = 0;              /* [D] a slot that is neither counted nor clean: the boot repairs */
    }
    J.clean_before = clean;
    J.headers_boot = 0;
    sim_outside = outside;
    sim_obs = obs;
    set_wake(983);
}

/* count the header pages programmed in the boot (S4 FORMAT) */
static void (*obs_inner)(int, uint32_t, uint32_t);
static void obs_boot(int ev, uint32_t a, uint32_t b)
{
    if (ev == OBS_OP && b == 1 && !J.loaded && slot_of(a) >= 0 && (a & 0xFFFF) == 0)
        J.headers_boot++;
    obs_inner(ev, a, b);
}


/* one power-on: the boot, then the loop until the power goes (a clean cycle, or a cut: longjmp) */
static void power_on(int keys)
{
    power_on_begin(keys);
    obs_inner = obs;
    sim_obs = obs_boot;
    sim_off_jmp = NULL;
    if (setjmp(clean_off_jmp)) {    /* the clean power cycle while the program idled inside a step */
        sim_off_jmp = NULL;
        return;
    }
    fcpu_boot();
    while (!mc.end_of_power)
        fcpu_step();
    sim_off_jmp = NULL;
}

/* run the event list l through as many power-ons as it asks for, then a last clean power cycle judged strictly; a
   cut of the case longjmps to the case (*sim_cut_jmp), the scenario's own power-off (EV_OFF) comes back here */
static jmp_buf *case_jmp;
static void run_list(struct evlist *l, int keys_in)
{
    volatile int keys = keys_in;    /* kept across the longjmp of a power-off */
    static jmp_buf off_jmp;
    int strict = 0, fs = cur && (cur->flags & SC_FAILSTATE);
    if (mc.give_up)
        return;
    mc.l = l;
    mc.cur = 0;
    for (;;) {
        mc.power_req = strict ? 3 : 0;
        sim_cut_jmp = &off_jmp;
        if (setjmp(off_jmp)) {
            if (!mc.off_req)
                longjmp(*case_jmp, 1);      /* the case's cut */
            mc.off_req = 0;
            if (mc.give_up) {       /* S0 STALL / S8 PF-HELD ended the run: no further power-on */
                sim_cut_jmp = case_jmp;
                return;
            }
            say("the power goes (the scenario)");
            check_r_commit("the scenario's power-off", sim_cut_kind == 2 ? slot_of(sim_cut_addr) : -1);
            keys = 0;
            strict = 0;
            continue;
        }
        power_on(keys);
        if (mc.power_req == 2)
            break;
        keys = mc.next_keys;
        strict = !fs;
    }
    mc.cur = l->n;
    mc.power_req = fs ? 0 : 3;
    sim_cut_jmp = &off_jmp;
    if (setjmp(off_jmp)) {
        if (mc.give_up) {
            sim_cut_jmp = case_jmp;
            return;
        }
        longjmp(*case_jmp, 1);
    }
    power_on(0);
    sim_cut_jmp = case_jmp;
}

static uint8_t fresh[SIM_FLASH_SIZE];

static void make_fresh(uint8_t *f)
{
    uint8_t *d = f + 0x200000;
    memset(f, 0xFF, SIM_FLASH_SIZE);
    memset(d, 0, 0x94);
    memcpy(d, "D550BOOT", 8);
    d[8] = 1;
    d[9] = 8;
    d[0x0A] = 0x00;
    d[0x0B] = 0xFF;
    for (int i = 0; i < 8; i++)
        d[0x10 + 16 * i] = 0xFF;
    for (int i = 0; i < 4; i++) {
        uint8_t *e = d + 0x10 + 16 * i;
        uint32_t crc = ref_crc32(fixed_img[i], fixed_len[i]);
        e[0] = i;
        e[4] = fix_off[i]; e[5] = fix_off[i] >> 8; e[6] = fix_off[i] >> 16; e[7] = 0;
        e[8] = fixed_len[i]; e[9] = fixed_len[i] >> 8; e[10] = fixed_len[i] >> 16; e[11] = 0;
        e[12] = crc; e[13] = crc >> 8; e[14] = crc >> 16; e[15] = crc >> 24;
        memcpy(f + fix_off[i], fixed_img[i], fixed_len[i]);
    }
    uint32_t c = ref_crc32(d, 0x90);
    d[0x90] = c; d[0x91] = c >> 8; d[0x92] = c >> 16; d[0x93] = c >> 24;
}

/* the setup's flash has no valid directory (a new unit, a store broken off): the boot loads no image, every one is
   to be sent (the loader) */
static void oracle_fixed_dir(void)
{
    const uint8_t *d = sim_flash + 0x200000;
    uint32_t c = d[0x90] | d[0x91] << 8 | d[0x92] << 16 | (uint32_t)d[0x93] << 24;
    if (!memcmp(d, "D550BOOT", 8) && d[8] == 1 && ref_crc32(d, 0x90) == c)
        return;
    for (int k = 0; k < 4; k++)
        fix_cur[k] = fix_next[k] = NULL;
    settings_cur = settings_next = -1;
}

static void oracle_fixed_fresh(void)
{
    for (int k = 0; k < 4; k++) {
        fix_cur[k] = fixed_img[k];
        fix_next[k] = NULL;
    }
    settings_cur = 0;
    settings_next = -1;
}

/* the setup's cache: per setup function the flash it leaves */
struct cache { void (*setup)(void); int part; uint8_t *flash; const uint8_t *fix[4]; int settings; char *failed;
               uint8_t eopen[SIM_FLASH_SIZE >> 16]; };
static struct cache caches[32];
static int ncaches;

static void build(struct evlist *l, void (*fn)(void))
{
    building = l;
    l->n = 0;
    if (fn)
        fn();
}

static int part_override = -1;      /* --part issi-typ / micron-max: every scenario on that part (the figures) */
static int part_flags(void)
{
    if (part_override >= 0)
        return part_override;
    return (cur->flags & SC_MICRON ? 1 : 0) | (cur->flags & SC_TMAX ? 2 : 0);
}

static void apply_part(void)
{
    sim_part.micron = part_flags() & 1;
    sim_part.tmax = part_flags() >> 1 & 1;
}

static struct cache *get_setup(void)
{
    for (int k = 0; k < ncaches; k++)
        if (caches[k].setup == cur->setup && caches[k].part == part_flags())
            return &caches[k];
    static struct cache *c;
    c = &caches[ncaches++];
    c->setup = cur->setup;
    c->part = part_flags();
    c->flash = malloc(SIM_FLASH_SIZE);
    apply_part();
    memcpy(sim_flash, fresh, SIM_FLASH_SIZE);
    sim_touch_from_flash();
    oracle_fixed_fresh();
    oracle_from_flash();
    ntrigs = 0;
    nfaults_def = 0;
    setup_flash_fn = NULL;
    setup_eopen = -1;
    jrng = 20261210;
    build(&setup_ev, cur->setup);
    sim_cut_op = 0;
    sim_cut_clk = 0;
    case_jmp = &cut_jmp;
    if (!setjmp(cut_jmp) && cur->setup && (setup_ev.n || !setup_flash_fn))
        run_list(&setup_ev, 0);
    if (setup_flash_fn) {
        setup_flash_fn(sim_flash);
        oracle_fixed_dir();         /* a setup that broke the directory: no fixed image is known */
        sim_touch_from_flash();     /* (the setup's own residues: what reads programmed) */
    }
    if (setup_eopen >= 0) {
        memset(sim_flash + 0x300000 + (uint32_t)setup_eopen * 0x10000, 0xFF, 0x10000);
        if (setup_eopen_sig)
            memcpy(sim_flash + 0x300000 + (uint32_t)setup_eopen * 0x10000 + REF_SIG_OFF, ref_sig, REF_SIG_LEN);
        sim_erase_open[(0x300000 >> 16) + setup_eopen] = 1;
    }
    memcpy(c->eopen, sim_erase_open, sizeof c->eopen);
    memcpy(c->flash, sim_flash, SIM_FLASH_SIZE);
    for (int k = 0; k < 4; k++)
        c->fix[k] = fix_cur[k];
    c->settings = settings_cur;
    if (case_fail) {
        printf("  %s: its setup failed: %s\n", cur->name, first_fail);
        c->failed = strdup(first_fail);     /* every case of a scenario whose setup failed fails (SETUP) */
    }
    return c;
}

/* the further cuts of a case (a chain, a random run's repeated cuts): operations after the cut before, residues */
static long chain_op[3];
static int chain_res[3], chain_n, chain_i, record_after, chain_armed;

/* one case: cut_op > 0 cuts there with residue res; cut_clk > 0 cuts at that clock; then the chain's further cuts
   (chain_op, after the first, in the recovery). record: log the test's operations (record_after: the recovery's
   after the first cut instead). Returns the test's flash steps. */
static long run_case(long cut_op, int res, uint64_t cut_clk, int record)
{
    mc.give_up = 0;
    struct cache *c = get_setup();
    mc.give_up = 0;
    pf_boot_unheld_failed = 0;
    apply_part();
    memcpy(sim_flash, c->flash, SIM_FLASH_SIZE);
    sim_touch_from_flash();
    memcpy(sim_erase_open, c->eopen, sizeof c->eopen);
    for (int k = 0; k < 4; k++) {
        fix_cur[k] = c->fix[k];
        fix_next[k] = NULL;
    }
    settings_cur = c->settings;
    settings_next = -1;
    fixed_lost = !c->fix[0] || !c->fix[1] || !c->fix[2] || !c->fix[3];   /* a unit without them: the loader's */
    oracle_from_flash();
    case_fail = 0;
    if (c->failed)
        fail("SETUP", "the scenario's setup failed: %s", c->failed);
    ntrigs = 0;
    nfaults_def = 0;
    nboot_faults = boot_faults_armed = 0;
    memset(boot_faults, 0, sizeof boot_faults);
    jrng = 20261210;                /* the same events for every case of the scenario */
    build(&test_ev, cur->test);
    jrng = 20261210 + cut_op * 7 + res;
    sim_rng = 1 + cut_op * 1000003u + res + cut_clk;
    memset(&J, 0, sizeof J);
    hold_dropped = dip_taken = 0;
    memset(written_slot, 0, sizeof written_slot);
    memset(cut_erased, 0, sizeof cut_erased);
    sim_ops = 0;
    sim_cut_op = cut_op;
    sim_cut_res = res;
    sim_cut_clk = cut_clk;
    sim_cut_kind = 0;
    noplog = 0;
    recording_ops = record;
    case_jmp = &cut_jmp;
    long steps = 0;
    if (!setjmp(cut_jmp)) {
        run_list(&test_ev, 0);
        say("the firmware's events: %ld inside a dip's hold (not happening), %ld taken behind a dip's restart",
            hold_dropped, dip_taken);
        steps = J.ops_total;
        if (record && (cur->flags & (SC_RACE_COUNT | SC_RACE_C1))) {
            calib_c0 = J.c0_index;
            calib_c1 = J.c1_index;
        }
        if ((cur->flags & SC_PF_RECORD) && (T_PF_RECORD_MS < T_PF_DEADLINE_MS) != (J.pf_records > 0))
            fail("S8 PF-RECORD", "%d records in the power-fail save; a record's time %u ms, the deadline %u ms",
                 J.pf_records, T_PF_RECORD_MS, T_PF_DEADLINE_MS);
        if ((cur->flags & SC_WRITES_NOTHING) && J.ops_total)
            fail("S5 WRITES", "%ld programs / erases where nothing is to be written", J.ops_total);
        if (record) {
            if ((cur->flags & SC_RACE_COPY) && !J.race_copy)
                fail("RACE", "no store fell inside a snapshot's copy: the scenario proves nothing about R-snapshot");
            if ((cur->flags & SC_RACE_C1) && !J.race_c1)
                fail("RACE", "no store fell between the copy and c1");
            if ((cur->flags & SC_RACE_COMPARE) && !J.race_compare)
                fail("RACE", "no store fell inside a compare");
            if ((cur->flags & SC_RACE_RECORD) && !J.race_record)
                fail("RACE", "no store fell inside a record's pages");
            if ((cur->flags & SC_RACE_COUNT) && !J.race_count)
                fail("RACE", "no store's count fell into c0 ahead of its HyperRAM write");
        }
        return steps;
    }
    /* the power was cut */
    chain_i = 0;
    for (;;) {
    recording_ops = 0;
    say("POWER CUT (%s at %06X)", sim_cut_kind == 1 ? "a program" : sim_cut_kind == 2 ? "an erase" : "between operations", sim_cut_addr);
    check_r_commit("the cut", sim_cut_kind == 2 ? slot_of(sim_cut_addr) : -1);
    sim_cut_op = 0;
    sim_cut_clk = 0;
    if (chain_i < chain_n) {        /* the next cut of the chain, in the recovery */
        sim_cut_op = sim_ops + chain_op[chain_i];   /* counted from the cut before */
        sim_cut_res = chain_res[chain_i];
        chain_i++;
    }
    if (record_after && chain_i == 0) {
        noplog = 0;
        recording_ops = 1;
    }
    /* after the cut: the next power-on judged; a loader phase that was cut is run again (as the upload tool
       does: power with the keys, the phase's commands again; a fixed image or the settings under way: every fixed
       image and the settings again, the directory may be gone); then a patch write, a selection, a card store, and
       a clean power cycle that must bring back everything */
    int in_loader = mc.state == MC_LOADER || (mc.in_cmd && mc.cmd && mc.cmd->code < 0x10);
    int ls = mc.loader_phase_start, fixed = 0;
    building = &more_ev;
    more_ev.n = 0;
    if (in_loader) {
        ev_power(0, 1);
        for (int k = ls; k < test_ev.n && test_ev.e[k].kind != EV_EXIT; k++)
            fixed |= test_ev.e[k].kind == EV_CMD && (test_ev.e[k].code == 0x03 || test_ev.e[k].code == 0x04);
        if (fixed) {
            extern void ld_fixed(int n, const uint8_t *img);
            for (int k = 0; k < 4; k++)
                if (fix_next[k] || fix_cur[k])   /* (a unit without its images: those it was sent) */
                    ld_fixed(k, fix_next[k] ? fix_next[k] : fix_cur[k]);
            ev_cmd(0, 0x04, settings_next >= 0 ? settings_next : settings_cur, NULL, 0);
        }
        for (int k = ls; k < test_ev.n && test_ev.e[k].kind != EV_EXIT; k++)
            if (test_ev.e[k].kind == EV_CMD && test_ev.e[k].code != 0x03 && test_ev.e[k].code != 0x04) {
                struct ev *e = add(0, EV_CMD);
                *e = test_ev.e[k];
                e->expect = -1;
            }
        ev_exit();
    }
    ev_store(0.1, 0, 0x0040, 0x11);                  /* W6-like: a patch's bytes */
    for (int i = 1; i < 64; i++)
        ev_store(0.1 + i * 2.3e-6, 0, 0x0040 + i, i);
    ev_store(3.0, 0, 0x7F10, 0x2A);                  /* W1 */
    ev_store(3.1, 1, 0x1234, 0x42);
    case_jmp = &cut_jmp;
    chain_armed = sim_cut_op != 0;
    if (!setjmp(cut_jmp)) {
        run_list(&more_ev, 0);
        break;
    }
    if (!chain_armed) {
        fail("JUDGE", "a cut after the cut");
        break;
    }
    }
    recording_ops = 0;
    return 0;
}

/* ================================================================ enumeration */

static const char *fig_src(void)    /* a figure's source: the case's repeat command (a random run's seed and cuts) */
{
    return strdup(case_id[0] ? case_id : cur->name);
}

static void report(const char *what)
{
    if (nfaults_def || nboot_faults)    /* a case with a flash fault: its times are the fault's, not the figures' */
        goto counted;
    if (J.max_cnt_gap > G.cnt_gap) G.cnt_gap = J.max_cnt_gap, W.cnt_gap = fig_src();
    if (J.max_pf_gap > G.pf_gap) G.pf_gap = J.max_pf_gap, W.pf_gap = fig_src();
    if (J.max_pf_look > G.pf_look) G.pf_look = J.max_pf_look, W.pf_look = fig_src();
    if (J.max_cmd_wait > G.cmd_wait) G.cmd_wait = J.max_cmd_wait, W.cmd_wait = fig_src(), G.cmd_code = J.cmd_wait_code;
    if (J.max_entry > G.entry) G.entry = J.max_entry, W.entry = fig_src();
    if (J.max_record > G.record) G.record = J.max_record, W.record = fig_src();
    if (J.max_pf > G.pf) G.pf = J.max_pf, W.pf = fig_src();
    if (J.max_save_ent > G.save_ent) G.save_ent = J.max_save_ent, W.save_ent = fig_src();
    if (J.max_save_rec > G.save_rec) G.save_rec = J.max_save_rec, W.save_rec = fig_src();
counted:
    total_cases++;
    if (!case_fail)
        return;
    failed_cases++;
    if (failed_cases <= 30)
        printf("  FAIL %s %s: %s\n       %s\n", cur->name, what, first_fail, case_id);
}

/* the merge set's cut points: each operation has a class (its kind and its place: a record's first, last or a middle
   data page, its header, a log entry, an erase, a fixed image's first, last or a middle page, the directory); of
   each class the first and the last occurrence are cut, and sample_n others drawn at random (a seed per scenario).
   --full cuts every operation. */
static int op_class(const struct opl *o)
{
    uint32_t a = o->addr;
    if (o->kind == 2)
        return a >= 0x300000 ? 1 : a == 0x200000 ? 2 : 3;
    if (a >= 0x300000) {
        uint32_t off = a & 0xFFFF;
        if (off == 0)
            return 10;                                   /* a header */
        if (off < 0x8000)
            return 11;                                   /* a log entry */
        int page = (off - 0x8000) >> 8;
        return page == 0 ? 20 : page == 127 ? 22 : 21;  /* the first, a middle one, the last */
    }
    if (a == 0x200000)
        return 30;                                       /* the directory */
    for (int k = 3; k >= 0; k--)
        if (a >= fix_off[k]) {
            int page = (a - fix_off[k]) >> 8, last = (int)(fixed_len[k] >> 8) - 1;
            return 40 + k * 4 + (page == 0 ? 0 : page == last ? 2 : 1);
        }
    return 60;
}

static int sample_n = 2;
#define LONG_OPS 600
static int thin_all;
static long count_full, count_merge;
static uint8_t *keep_mark(const struct opl *ops, long n)
{
    uint8_t *keep = calloc(n, 1);
    long first[64], last[64];
    for (int c = 0; c < 64; c++)
        first[c] = last[c] = -1;
    for (long k = 0; k < n; k++) {
        int c = op_class(&ops[k]);
        if (first[c] < 0)
            first[c] = k;
        last[c] = k;
    }
    for (int c = 0; c < 64; c++) {
        if (first[c] >= 0) keep[first[c]] = 1;
        if (last[c] >= 0) keep[last[c]] = 1;
    }
    long rest = 0;
    for (long k = 0; k < n; k++)
        rest += !keep[k];
    /* the loader's scenarios (each case sends every fixed image again): the first and the last of each class only */
    int ns = strncmp(cur->name, "loader-", 7) ? sample_n : 0;
    for (int i = 0; i < ns && rest > 0; i++) {
        sample_seed ^= sample_seed << 13; sample_seed ^= sample_seed >> 7; sample_seed ^= sample_seed << 17;
        long pick = (long)(sample_seed % (uint64_t)rest);
        for (long k = 0; k < n; k++)
            if (!keep[k] && !pick--) {
                keep[k] = 1;
                rest--;
                break;
            }
    }
    if (opt_full)
        memset(keep, 1, n);
    return keep;
}

static const char *claim_dir;
static int mine(int n);

static int res_of(int kind, const char *name)
{
    for (int r = 0; r < sim_nres(kind); r++)
        if (!strcmp(sim_res_name(kind, r), name))
            return r;
    return 0;
}

/* a chain scenario: first cuts at the first, a middle and the last of its chosen operations (a program: part of its
   bits; an erase: some pages, a few bits), then each one's recovery cut a second time at each class's operations
   (every one with --full) with every residue; the statements are judged after every power-on */
static long run_chains(const struct opl *ops, long n, int only_cut)
{
    long cand[4096], nc = 0, cases = 0;
    for (long k = 0; k < n && nc < 4096; k++) {
        int b = ops[k].boot;
        if (((cur->flags & SC_CHAIN_BOOT) && b) || ((cur->flags & SC_CHAIN_PP) && !b && ops[k].kind == 1
                                                     && slot_of(ops[k].addr) >= 0)
            || ((cur->flags & SC_CHAIN_SE) && !b && ops[k].kind == 2))
            cand[nc++] = k;
    }
    if (!nc) {
        fail("JUDGE", "a chain scenario without its first operations");
        report("chain");
        return 0;
    }
    long pick[3] = { cand[0], cand[nc / 2], cand[nc - 1] };
    int npick = nc >= 3 ? 3 : (int)nc;
    for (int p = 0; p < npick; p++) {
        if (p && pick[p] == pick[p - 1])
            continue;
        const struct opl *o = &ops[pick[p]];
        int r1s[2] = { o->kind == 1 ? res_of(1, "part") : res_of(2, "pages"), res_of(2, "fewbits") };
        for (int q = 0; q < (o->kind == 1 ? 1 : 2); q++) {
            if (only_cut && only_cut != o->idx)
                continue;
            chain_n = 0;
            record_after = 1;
            snprintf(case_id, sizeof case_id, "fcpu-judge --scenario %s --cut %ld --res %d", cur->name, o->idx, r1s[q]);
            run_case(o->idx, r1s[q], 0, 0);
            record_after = 0;
            report("first cut");
            cases++;
            long na = noplog;
            struct opl *after = malloc((na ? na : 1) * sizeof *after);
            memcpy(after, oplog, na * sizeof *after);
            uint8_t *keep = keep_mark(after, na);
            for (long m = 0; m < na; m++) {
                if (!keep[m])
                    continue;
                for (int r2 = 0; r2 < sim_nres(after[m].kind); r2++) {
                    if (!opt_full && after[m].kind == 2 && (!strcmp(sim_res_name(2, r2), "preprog")
                                                           || !strcmp(sim_res_name(2, r2), "random")))
                        continue;
                    chain_op[0] = after[m].idx - o->idx;
                    chain_res[0] = r2;
                    chain_n = 1;
                    snprintf(case_id, sizeof case_id, "fcpu-judge --scenario %s --cut %ld --res %d --then %ld --res2 %d",
                             cur->name, o->idx, r1s[q], after[m].idx - o->idx, r2);
                    run_case(o->idx, r1s[q], 0, 0);
                    chain_n = 0;
                    report("second cut");
                    cases++;
                }
            }
            free(keep);
            free(after);
        }
    }
    return cases;
}

static void run_scenario(int only_cut, int only_res, int no_cuts)
{
    snprintf(case_id, sizeof case_id, "fcpu-judge --scenario %s --cut 0", cur->name);
    long before = failed_cases, n0 = total_cases;
    clock_t h0 = clock();
    calib_c0 = calib_c1 = 0;
    if (cur->flags & (SC_RACE_COUNT | SC_RACE_C1)) {   /* the uncut run finds which counter read is c0; the next aims at it */
        int f = case_fail;
        run_case(0, 0, 0, 1);
        case_fail = f;
    }
    long steps = run_case(0, 0, 0, 1);
    report("uncut");
    if (opt_trace || no_cuts || (cur->flags & SC_NOCUTS)) {
        printf("%-26s %5ld steps %6ld cases  %s  (races: copy %ld, c1 %ld, compare %ld, record %ld, count %ld)\n", cur->name, steps,
               total_cases - n0, failed_cases > before ? "FAILED" : "ok", J.race_copy, J.race_c1, J.race_compare, J.race_record, J.race_count);
        return;
    }
    long n = noplog;
    if (cur->flags & (SC_CHAIN_BOOT | SC_CHAIN_PP | SC_CHAIN_SE)) {
        if (opt_count) {
            printf("%-26s chain (counted by running it)\n", cur->name);
            return;
        }
        struct opl *first = malloc((n ? n : 1) * sizeof *first);
        memcpy(first, oplog, n * sizeof *first);
        long c = run_chains(first, n, only_cut);
        free(first);
        printf("%-26s %5ld steps %6ld cases  %s  %.0f s\n", cur->name, n, c, failed_cases > before ? "FAILED" : "ok",
               (double)(clock() - h0) / CLOCKS_PER_SEC);
        return;
    }
    if (opt_count) {                    /* --count: the cases of --full and of the merge set, no cut run */
        long np = 0, ne = 0;
        for (long k = 0; k < n; k++)
            np += oplog[k].kind == 1, ne += oplog[k].kind == 2;
        uint8_t *kp = keep_mark(oplog, n);
        long kp_p = 0, kp_e = 0;
        for (long k = 0; k < n; k++)
            if (kp[k])
                kp_p += oplog[k].kind == 1, kp_e += oplog[k].kind == 2;
        free(kp);
        long full = np * sim_nres(1) + ne * (sim_nres(2) + 1);
        long merge = n <= LONG_OPS ? full : kp_p * sim_nres(1) + kp_e * (sim_nres(2) - 2) + (ne > 0);
        printf("%-26s programs %6ld erases %4ld   full %7ld cases   merge %5ld   uncut %.1f s\n", cur->name, np, ne,
               full, merge, (double)(clock() - h0) / CLOCKS_PER_SEC);
        count_full += full, count_merge += merge;
        return;
    }
    struct opl *ops = malloc(n * sizeof *ops);
    memcpy(ops, oplog, n * sizeof *ops);
    long skipped = 0;
    uint64_t seed0 = sample_seed;
    for (const char *p = cur->name; *p; p++)
        sample_seed = sample_seed * 31 + (uint8_t)*p;  /* a sample per scenario, the same in every run */
    sample_seed |= 1;
    uint8_t *keep = keep_mark(ops, n);
    sample_seed = seed0;
    /* the merge set [D]: every operation of a scenario cut with every residue, and a cut by
       time in every erase; only the long scenarios (more than LONG_OPS operations: the format, full logs, a
       foreign store's erases) thinned by the classes (keep_mark) */
    int every = opt_full || (n <= LONG_OPS && !thin_all);   /* --thin-all: the quick set, every scenario thinned */
    if (every)
        memset(keep, 1, n);
    int block_mine = 0;                 /* with --claim: this process took the block of 100 cuts k is in */
    int timed_done = 0;                 /* a long scenario: a cut by time in its first kept erase only */
    for (long k = 1; k <= n; k++) {
        if (only_cut && k != only_cut)
            continue;
        if (!only_cut && !keep[k - 1]) {
            skipped++;
            continue;
        }
        if (claim_dir && !thin_all && !only_cut && (k - 1) % 100 == 0)
            block_mine = mine(100000 + (int)(cur - scenarios) * 1000 + (int)((k - 1) / 100));
        if (claim_dir && !thin_all && !only_cut && !block_mine)
            continue;
        int nres = sim_nres(ops[k - 1].kind);
        for (int r = 0; r < nres; r++) {
            if (only_res >= 0 && r != only_res)
                continue;
            /* the merge set: an erase's residues unchanged, erased, some pages, a few bits (pre-programmed and
               random in --full) */
            if (!every && only_res < 0 && ops[k - 1].kind == 2 && (!strcmp(sim_res_name(2, r), "preprog")
                                                                     || !strcmp(sim_res_name(2, r), "random")))
                continue;
            snprintf(case_id, sizeof case_id, "fcpu-judge --scenario %s --cut %ld --res %d", cur->name, k, r);
            run_case(k, r, 0, 0);
            report("");
        }
        /* an erase: also a cut by time in its middle, while the program does something else */
        if (ops[k - 1].kind == 2 && !only_cut && (every || !timed_done++)) {
            uint64_t t = ops[k - 1].clk + sim_t_se() / 2;
            int r = (int)(k % sim_nres(2));
            snprintf(case_id, sizeof case_id, "fcpu-judge --scenario %s --cut-clk %llu --res %d", cur->name, (unsigned long long)t, r);
            run_case(0, r, t, 0);
            report("");
        }
    }
    printf("%-26s %5ld steps %6ld cases  %s  %.0f s\n", cur->name, n, total_cases - n0,
           failed_cases > before ? "FAILED" : "ok", (double)(clock() - h0) / CLOCKS_PER_SEC);
    if (skipped)
        printf("%-26s       (%ld operations not cut: of each class the first, the last and %d at random are)\n", "",
               skipped, sample_n);
    free(keep);
    free(ops);
}

static int random_uncut_only, random_only;   /* --random-one with an explicit cut: the run's own cuts not drawn;
                                                random_only: --random N without the scenarios */
static void run_random(uint64_t seed, int verbose)
{
    static struct scen rnd = { "random", setup_formatted, t_random, 0 };
    static char name[64];
    cur = &rnd;
    snprintf(name, sizeof name, "random-%llu", (unsigned long long)seed);
    jrng = seed;
    /* the run's events are built from the seed: run_case builds them again with the same seed */
    extern uint64_t random_seed;
    random_seed = seed;
    snprintf(case_id, sizeof case_id, "fcpu-judge --random-one %llu --cut 0", (unsigned long long)seed);
    long steps = run_case(0, 0, 0, 1);
    report(name);
    uint64_t end = sim_clk;
    if (!steps || random_uncut_only)
        return;
    uint64_t x = seed * 6364136223846793005ull + 1442695040888963407ull;
    long cut = 1 + (long)((x >> 33) % steps);
    int res = (int)((x >> 20) % 6);
    /* up to three cuts: the further ones in the recovery, 1-300 operations after the cut before */
    uint64_t y = x * 2862933555777941757ull + 3037000493ull;
    chain_n = (int)(y >> 60) % 3;
    char more[96] = "";
    for (int i = 0; i < chain_n; i++) {
        y = y * 2862933555777941757ull + 3037000493ull;
        chain_op[i] = 1 + (long)((y >> 33) % 300);
        chain_res[i] = (int)((y >> 20) % 6);
        snprintf(more + strlen(more), sizeof more - strlen(more), " --then %ld --res2 %d", chain_op[i], chain_res[i]);
    }
    if (x & 1) {
        snprintf(case_id, sizeof case_id, "fcpu-judge --random-one %llu --cut %ld --res %d%s", (unsigned long long)seed,
                 cut, res, more);
        run_case(cut, res, 0, 0);
    } else {
        uint64_t t = SEC(0.5) + (x >> 7) % (end > SEC(1) ? end - SEC(0.5) : 1);
        snprintf(case_id, sizeof case_id, "fcpu-judge --random-one %llu --cut-clk %llu --res %d%s",
                 (unsigned long long)seed, (unsigned long long)t, res, more);
        run_case(0, res, t, 0);
    }
    chain_n = 0;
    report(name);
    if (verbose)
        printf("random %llu: %ld steps\n", (unsigned long long)seed, steps);
}

/* ================================================================ main */

extern uint64_t random_seed;
long judge_calib_c0(void) { return calib_c0; }
long judge_calib_c1(void) { return calib_c1; }

static int shard_k, shard_n = 1;      /* --shard K/N: the scenarios and random runs whose number is K modulo N */
/* --claim DIR (claim_dir): the processes take the next unclaimed scenario, with --full the next block of 100 cuts
   (mkdir DIR/n) */
static int mine(int n)
{
    if (claim_dir) {
        char p[512];
        snprintf(p, sizeof p, "%s/%d", claim_dir, n);
        return mkdir(p, 0777) == 0;
    }
    return n % shard_n == shard_k;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IOLBF, 0);   /* a shard's log readable while it runs */
    const char *only = NULL;
    long only_cut = 0;
    int only_res = -1, list = 0, no_cuts = 0;
    long nrandom = 0;
    uint64_t seed = 20261210, random_one = 0, cut_clk = 0;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : "0";
        if (!strcmp(a, "--scenario"))        { only = v; i++; }
        else if (!strcmp(a, "--cut"))        { only_cut = atol(v); i++; }
        else if (!strcmp(a, "--res"))        { only_res = atoi(v); i++; }
        else if (!strcmp(a, "--cut-clk"))    { cut_clk = strtoull(v, NULL, 10); i++; }
        else if (!strcmp(a, "--random"))     { nrandom = atol(v); i++; }
        else if (!strcmp(a, "--random-one")) { random_one = strtoull(v, NULL, 10); i++; }
        else if (!strcmp(a, "--seed"))       { seed = strtoull(v, NULL, 10); i++; }
        else if (!strcmp(a, "--sample"))     { sample_n = atoi(v); i++; }
        else if (!strcmp(a, "--full"))       opt_full = 1;
        else if (!strcmp(a, "--count"))      opt_count = 1;
        else if (!strcmp(a, "--random-only")) random_only = 1;
        else if (!strcmp(a, "--thin-all"))   thin_all = 1;
        else if (!strcmp(a, "--then") && chain_n < 3) { chain_op[chain_n] = strtol(v, NULL, 10); chain_res[chain_n] = 0; chain_n++; i++; }
        else if (!strcmp(a, "--res2"))       { if (chain_n) chain_res[chain_n - 1] = atoi(v); i++; }
        else if (!strcmp(a, "--part"))       { part_override = !strcmp(v, "micron-max") ? 3 : !strcmp(v, "issi-typ") ? 0 : -1; i++; }
        else if (!strcmp(a, "--claim"))      { claim_dir = v; i++; }
        else if (!strcmp(a, "--shard"))      { if (sscanf(v, "%d/%d", &shard_k, &shard_n) != 2 || shard_n < 1) shard_n = 1; i++; }
        else if (!strcmp(a, "--no-cuts"))    no_cuts = 1;
        else if (!strcmp(a, "--trace"))      opt_trace = 1;
        else if (!strcmp(a, "--list"))       list = 1;
        else {
            fprintf(stderr, "usage: fcpu-judge [--scenario NAME [--cut N --res R | --cut-clk C --res R]] [--random N]\n"
                            "                  [--random-one SEED] [--seed S] [--full] [--sample N] [--shard K/N] [--no-cuts]\n"
                            "                  [--trace] [--list]\n");
            return 2;
        }
    }
    (void)opt_plant_report;
    if (list) {
        for (int s = 0; s < nscenarios; s++)
            printf("%s\n", scenarios[s].name);
        return 0;
    }
    if (only) {                         /* a run over nothing is no pass (docs/checks.md): the name must exist */
        int found = 0;
        for (int s = 0; s < nscenarios; s++)
            found |= !strcmp(only, scenarios[s].name);
        if (!found) {
            fprintf(stderr, "fcpu-judge: no scenario named %s (--list names them)\n", only);
            return 2;
        }
    }
    for (int k = 0; k < 4; k++) {
        uint8_t *p = pool_image(1000 + k, fixed_len[k]);
        memcpy(fixed_img[k], p, fixed_len[k]);
    }
    npool = 0;
    make_fresh(fresh);
    sample_seed = 1;                    /* the merge set is the same every run; FCPU_SAMPLE_SEED draws other samples */
    trace_ops = getenv("FCPU_TRACE_OPS") != NULL;
    if (getenv("FCPU_SAMPLE_SEED"))
        sample_seed = strtoull(getenv("FCPU_SAMPLE_SEED"), NULL, 10) | 1;
    if (!only && !random_one)
        printf("sample seed %llu (FCPU_SAMPLE_SEED repeats it)\n", (unsigned long long)sample_seed);
    if (random_one) {
        int keep_n = chain_n;
        random_uncut_only = only_cut || cut_clk;
        chain_n = 0;
        run_random(random_one, 1);
        chain_n = keep_n;
        if (only_cut || cut_clk) {
            run_case(only_cut, only_res < 0 ? 0 : only_res, cut_clk, 0);
            report("random");
        }
    } else if (only && (only_cut || cut_clk)) {
        for (int s = 0; s < nscenarios; s++)
            if (!strcmp(only, scenarios[s].name)) {
                cur = &scenarios[s];
                snprintf(case_id, sizeof case_id, "this run");
                run_case(only_cut, only_res < 0 ? 0 : only_res, cut_clk, 0);
                report("");
            }
    } else {
        /* the loader's and the chains' scenarios first (the longest), so with --claim the processes end together */
        for (int pass = 0; pass < 2 && !random_only; pass++)
            for (int s = 0; s < nscenarios; s++) {
                int first = !strncmp(scenarios[s].name, "loader-", 7) || !strncmp(scenarios[s].name, "chain-", 6);
                if (first == pass)
                    continue;
                /* --full with --claim: every process runs every scenario's uncut run and takes blocks of its cuts */
                /* with --claim the processes take blocks of 100 cuts (every one runs each scenario's uncut run);
                   with --thin-all whole scenarios */
                if ((!only || !strcmp(only, scenarios[s].name)) && (only || (claim_dir && !thin_all) || mine(s))) {
                    cur = &scenarios[s];
                    run_scenario(only_cut, only_res, no_cuts);
                }
            }
        if (!only)
            for (long r = 0; r < nrandom; r++)
                if (mine(10000 + (int)r))
                    run_random(seed * 1000 + r, 0);
        if (!only && nrandom)
            printf("%-26s %5ld runs\n", "random", nrandom);
    }
    if (opt_count)
        printf("count: full %ld cases (every program x 3 residues, every erase x 6 and one by time), merge %ld\n",
               count_full, count_merge);
    printf("%ld cases, %ld failed\n", total_cases, failed_cases);
    printf("figures: longest gap between counter reads %.2f ms, longest command wait %.2f ms, entry %.3f ms, record %.1f ms\n",
           G.cnt_gap / 98304.0, G.cmd_wait / 98304.0, G.entry / 98304.0, G.record / 98304.0);
    printf("         the power-fail save (the edge to its last write's end) %.2f ms; the boot read %ld bytes at most\n",
           G.pf / 98304.0, G.boot_bytes);
    printf("         the running program's longest stretch between two looks at the power-fail input %.2f ms (%s)\n",
           G.pf_gap / 98304.0, W.pf_gap ? W.pf_gap : "-");
    printf("         the boot's longest stretch between two looks at the power-fail input %.2f ms (%s)\n",
           G.pf_look / 98304.0, W.pf_look);
    printf("         a save from its snapshot to the read back: entry %.2f ms, record %.1f ms\n", G.save_ent / 98304.0,
           G.save_rec / 98304.0);
    printf("         from: gap %s\n               command %s (%02X)\n               entry %s\n               record %s\n"
           "               power-fail %s\n               save entry %s\n               save record %s\n",
           W.cnt_gap, W.cmd_wait, G.cmd_code, W.entry, W.record, W.pf, W.save_ent, W.save_rec);
    if (getenv("FCPU_DUMP_SETUP") && cur && ncaches) {   /* the flash the last scenario's setup left (its garbage) */
        FILE *f = fopen(getenv("FCPU_DUMP_SETUP"), "wb");
        if (!f || fwrite(caches[ncaches - 1].flash, 1, SIM_FLASH_SIZE, f) != SIM_FLASH_SIZE)
            perror(getenv("FCPU_DUMP_SETUP"));
        if (f)
            fclose(f);
    }
    if (getenv("FCPU_DUMP")) {          /* the flash as the last case left it (for fcpu-ref and the host tools) */
        FILE *f = fopen(getenv("FCPU_DUMP"), "wb");
        if (!f || fwrite(sim_flash, 1, SIM_FLASH_SIZE, f) != SIM_FLASH_SIZE)
            perror(getenv("FCPU_DUMP"));
        if (f)
            fclose(f);
    }
    return failed_cases ? 1 : 0;
}
