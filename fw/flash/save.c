/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * save.c: the save of docs/system.md 7.4.2 ("The save: snapshot, compare, entry or record") and the power-fail
 * input ("The power-fail input").
 *
 * Two windows: 0 the tone RAM (banks 0 / 1), 1 the mounted card (banks 2 / 3; its counter counts only the stores the
 * card register lets through). A window whose counter changed since its last save and then not for 2 s is saved:
 * R-snapshot (counter c0, working copy -> safe harbor, counter c1; c0 != c1 drops it), the compare against the
 * shadow, 1-5 bytes with room in the log one delta entry, more (or the log full) a record from the harbor.
 */
#include "fcpu.h"

struct win win[2];
static uint8_t loaded;
static uint8_t pf_state;                 /* 0 none, 1 seen (operations refused until its save starts), 2 its save, 3 done */
static uint32_t pf_t0;

static uint32_t cnt(int w)  { return hw_rd32(w ? R_CNT_CARD : R_CNT_TONE); }
static int win_idx(int w)   { return w ? selection : IDX_TONE; }

void save_init(void)
{
    for (int w = 0; w < 2; w++)
        win[w].seen = win[w].saved = cnt(w);
    /* the boot's hold [D: 7.4.2 "Low at power-on"]: the main CPU stays in reset until the input is high.
       A boot without writes never waited in pf_block, so the input may have gone high unseen (released here), or
       still be low at "loaded" (waited for here: with the main CPU held nothing can change and no command come) */
    while (pf_check(), pf_state) {
#ifdef FCPU_HOST
        sim_idle(0);
#endif
    }
    loaded = 1;
}

/* the counters, also during long flash waits (polled at least every 10 ms) */
void save_sample(void)
{
    uint32_t t = timer();
    for (int w = 0; w < 2; w++) {
        uint32_t c = cnt(w);
        if (c != win[w].seen) {
            win[w].seen = c;
            win[w].t_change = t;
        }
    }
    pf_check();
}

/* (b) of the brief: the image at a against the image at b, 32 KiB; the differing bytes as a delta entry's pairs in
   pg[2..16]; returns their number, 6 for "more than 5" */
int save_diff(uint32_t a, uint32_t b)
{
    uint32_t p = HR_BASE + a, q = HR_BASE + b, end = p + IMAGE_SIZE;
    int n = 0;
    for (; p != end; p += 4, q += 4) {
        if (!((p - HR_BASE - a) & (LOOK_STEP - 1)))
            look();                      /* the look every 4 KiB (the whole compare is about 10 ms) */
        uint32_t x = hw_rd32(p), y = hw_rd32(q);
        if (x == y)
            continue;
        for (int k = 0; k < 4; k++, x >>= 8, y >>= 8) {
            if ((uint8_t)x == (uint8_t)y)
                continue;
            if (n == 5)
                return 6;
            uint32_t off = p - (HR_BASE + a) + k;
            pg[2 + 3 * n] = off;
            pg[3 + 3 * n] = off >> 8;
            pg[4 + 3 * n] = x;
            n++;
        }
    }
    return n;
}

/* the power-fail save starts a record only if a record's time is left before the deadline [D]: a record
   exists only by its header, so one started without the time programs pages while the rail falls
   for nothing and leaves a slot for the next boot's repair. With the deadline of 30 ms: never (an entry or nothing). */
static int pf_record_fits(void)
{
    if (pf_state != 2)
        return 1;
    uint32_t used = timer() - pf_t0;
    return used < T_PF_DEADLINE && T_PF_DEADLINE - used >= T_PF_RECORD;
}

/* the image at src (the harbor, or the working copy in the power-fail save) against window w's shadow */
static int save_image(int w, uint32_t src)
{
    int idx = win_idx(w), r;
    uint32_t sh = hr_shadow(idx);
    memset(pg, 0, ENTRY_SIZE);
    int n = save_diff(src, sh);
    if (n == 0)
        return FL_OK;                    /* nothing written (W11's memory test, W1's unchanged store) */
    if (n <= 5 && img[idx].append < LOG_ENTRIES) {
        pg[0] = 1;
        pg[1] = n;
        r = append_entry(idx);
        if (r == FL_ABORT)
            return r;
        if (r != FL_FAIL) {              /* written: the shadow takes the entry's bytes */
            for (int k = 0; k < n; k++)
                hw_wr8(HR_BASE + sh + (pg[2 + 3 * k] | pg[3 + 3 * k] << 8), pg[4 + 3 * k]);
            if (r == FL_OK || !pf_record_fits())
                return FL_OK;            /* (at power-fail the full log's record waits for the next save) */
            return write_record(idx, sh);   /* it took the last place: the same save writes a record */
        }
    }
    if (!pf_record_fits())
        return FL_ABORT;                 /* at power-fail: no record; the change stays pending (lost if the power goes) */
    r = write_record(idx, src);
    if (r == FL_OK)
        hr_copy(sh, src, IMAGE_SIZE);
    return r;
}

/* R-snapshot, then the save; tries > 1 repeats a snapshot that a store cut (FLUSH, LOADER: the main CPU waits) */
static int save_window(int w, int tries)
{
    if (w && selection == NO_CARD)
        return FL_OK;
    int idx = win_idx(w);
    uint32_t c0, c1;
    do {
        c0 = cnt(w);
        if (c0 == win[w].saved)
            return FL_OK;
        hr_copy(HR_HARBOR, hr_work(idx), IMAGE_SIZE);
        c1 = cnt(w);
    } while (c0 != c1 && --tries);
    if (c0 != c1)
        return FL_FAIL;                  /* dropped: the window waits for its next quiet time */
    int r = save_image(w, HR_HARBOR);
    if (r == FL_OK)
        win[w].saved = c0;
    return r;
}

int save_now(int w)
{
    return save_window(w, 100);
}

#ifdef FCPU_HOST
/* host only: the timer value at which the next window falls due (0: none), for sim_idle */
uint32_t save_due(void)
{
    uint32_t due = 0, best = 0xFFFFFFFFu, now = timer();
    int any = 0;
    for (int w = 0; w < 2 && !failure; w++)
        if (win[w].seen != win[w].saved) {
            uint32_t left = win[w].t_change + T_QUIET - now;
            if (left >= 0x80000000u)
                left = 0;
            any = 1;
            if (left < best) {
                best = left;
                due = now + left;
            }
        }
    if (!any)
        return 0;
    due = best == 0 ? now : due;
    return due ? due : 1;
}
#endif

void save_poll(void)
{
    save_sample();
    if (failure)
        return;
    for (int w = 0; w < 2; w++)
        if (win[w].seen != win[w].saved && timer() - win[w].t_change >= T_QUIET) {
            if (save_window(w, 1) == FL_FAIL)
                win[w].t_change = timer();
            return;                      /* one window's save is one job (R-queue): a command goes before the next */
        }
}

/* ---------------------------------------------------------------- the power-fail input */

int pf_check(void)
{
    if (!loaded) {                       /* the boot [D]: the input low holds the main CPU in reset; the
                                            boot's READs go on, its writes wait (pf_block) */
        uint8_t low = hw_rd8(R_PFAIL) & 1;
        if (low != pf_state) {
            hw_wr32(R_MAIN, low ? MAIN_HOLD : 0);
            set_status(low ? ST_PFAIL : 0, low ? 0 : ST_PFAIL);
            pf_state = low;
        }
        return 0;
    }
    if (!pf_state && (hw_rd8(R_PFAIL) & 1)) {
        hw_wr32(R_MAIN, MAIN_HOLD);      /* 1: the main CPU held in reset: no store can come any more */
        pf_t0 = timer();
        pf_state = 1;
        set_status(ST_PFAIL, 0);
    }
    return pf_state == 1;
}

int pf_block(void)
{
    if (!loaded) {                       /* no write of the boot (the format, the repairs) starts while it is low */
        while (pf_check(), pf_state) {
#ifdef FCPU_HOST
            sim_idle(0);
#endif
        }
        return 0;
    }
    if (pf_check())
        return 1;                        /* the running job stops at this operation boundary */
    return pf_state == 2 && timer() - pf_t0 >= T_PF_DEADLINE;   /* 3: nothing started after the deadline */
}

void pf_save(void)
{
    pf_state = 2;
    for (int w = 0; w < 2; w++)          /* 2: the working copy against the shadow, an entry or a record */
        if (cnt(w) != win[w].saved && (!w || selection != NO_CARD))
            if (save_image(w, hr_work(win_idx(w))) == FL_OK)
                win[w].saved = cnt(w);
    pf_state = 3;
    while (hw_rd8(R_PFAIL) & 1)          /* the rails fall, or the supply comes back */
        ;
    main_restart();                      /* 4: the main CPU into the boot ROM, RESULT the boot's code; "loaded"
                                            stands; what was not saved stays pending (the counters run on) */
    pf_state = 0;
}
