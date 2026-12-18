/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * scen.c: the scenarios of the judge (fw/flash/README.md "The scenarios"). Each is data: the outside's events on the
 * model's clock (times in seconds after the firmware started; a loader phase runs in order), the triggers that put a
 * store where the outside sees the program (principle 4), the faults of the flash (principle 6). The stores come
 * from the table of writers (docs/firmware.md W1-W12) with their spacing. Nothing here calls into the program.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "judge.h"
#include "ref.h"
#include "../host/hwsim.h"

/* ---------------------------------------------------------------- the writers (docs/firmware.md W1-W12) */

#define PATCH_NUMBER 0x7F10                     /* T1:BF10 */
#define SETTINGS     0x7F00                     /* T1:BF00 */
#define EDITPROG     0x7F40                     /* T1:BF40 */
static void w1(double t, int n)  { ev_store(t, 0, PATCH_NUMBER, n); }
static void w2(double t, int k, int v) { ev_store(t, 0, SETTINGS + k, v); }
static double w6(double t, int patch, uint32_t seed)          /* a patch: 448 bytes 2.3 us apart */
{
    for (int i = 0; i < 448; i++)
        ev_store(t + i * 2.3e-6, 0, 0x0040 + (patch * 448 + i) % 31680, (seed + i) * 2654435761u >> 24);
    return t + 448 * 2.3e-6;
}
static double w7(double t, uint32_t seed)                     /* Int~Crd: W12's header, then the copy */
{
    static const char hdr[16] = "Roland D-50 ";
    for (int i = 0; i < 32; i++)
        ev_store(t + i * 2.3e-6, 1, i, i < 12 ? hdr[i] : i < 16 ? 0x44 : 0);
    t += 0.0001;
    for (int i = 0; i < 31680; i++)
        ev_store(t + i * 11.7e-6 + (i / 1000) * 1.5e-3, 1, 0x40 + i, (seed + i) * 2246822519u >> 24);
    return t + 31680 * 11.7e-6 + 0.05;
}
static double w8(double t, int type, uint32_t seed)           /* Reverb Write: 188 bytes 23.5 us apart */
{
    for (int i = 0; i < 188; i++)
        ev_store(t + i * 23.5e-6, 0, 0x7100 + type * 188 + i, (seed + i) * 3266489917u >> 24);
    return t + 188 * 23.5e-6;
}
static double w9(double t, int from, int to, uint32_t seed, double gap)   /* bulk load: sets of 256 */
{
    for (int s = from; s < to; s++) {
        for (int i = 0; i < 256; i++)
            ev_store(t + i * 0.32e-3, 0, 0x40 + s * 256 + i, (seed + s * 256 + i) * 2654435761u >> 24);
        t += 256 * 0.32e-3 + gap;
    }
    return t;
}

/* ---------------------------------------------------------------- the loader's helpers (boot mode) */

void ld_stage(const uint8_t *img, uint32_t len)
{
    for (uint32_t p = 0; p < len / 256; p++)
        ev_cmd(0, 0x01, p, img + p * 256, 0);
}

void ld_fixed(int n, const uint8_t *img)
{
    uint8_t *b = pool_image(n, 256);
    uint32_t len = fixed_len[n], crc = ref_crc32(img, len);
    memset(b, 0, 256);
    b[0] = len; b[1] = len >> 8; b[2] = len >> 16;
    b[4] = crc; b[5] = crc >> 8; b[6] = crc >> 16; b[7] = crc >> 24;
    ld_stage(img, len);
    ev_cmd(0, 0x03, n, b, 0);
}

void ld_record(int id, int flags, const char *label, const uint8_t *img)
{
    uint8_t *b = pool_image(id, 256);
    memset(b, 0, 256);
    memcpy(b, label, 16);
    ld_stage(img, IMG);
    ev_cmd(0, 0x05, (id & 0xFFFF) | (uint32_t)flags << 16, b, 0);
}

static const uint8_t *label16(const char *s)
{
    uint8_t *b = pool_image(0, 256);
    memset(b, ' ', 16);
    memcpy(b, s, strlen(s) < 16 ? strlen(s) : 16);
    return b;
}

/* ---------------------------------------------------------------- setups (cached: run once per part) */

void setup_formatted(void) { }              /* a power-on of a fresh unit: the format */
static void setup_cards(void)               /* the format, then cards: card 0 written by the firmware, cards 1-3 by
                                               the loader (card 3 a ROM card), labels */
{
    w7(0.5, 1);
    ev_power(1, 1);
    ld_record(1, 1, "LOADED CARD 1   ", pool_image(11, IMG));
    ld_record(2, 1, "LOADED CARD 2   ", pool_image(12, IMG));
    ld_record(3, 0, "ROM CARD 3      ", pool_image(13, IMG));
    ev_exit();
}
static void setup_tone_log(int entries)     /* the tone RAM's log filled by patch selections */
{
    for (int i = 0; i < entries; i++)
        w1(1 + i * 2.5, i & 0x3F);
}
static void setup_tone_1010(void) { setup_tone_log(1010); }
static void setup_tone_1014(void) { setup_cards(); ev_power(0, 0); setup_tone_log(1014); }
static void setup_card_labels(void)         /* card 1's log filled by labels (a patched firmware's commands) */
{
    setup_cards();
    ev_power(0, 0);
    for (int i = 0; i < 1012; i++) {
        char l[17];
        snprintf(l, sizeof l, "LABEL %04d      ", i);
        ev_cmd(0.5 + i * 0.01, 0x11, 1, label16(l), 0);
    }
}
static void setup_card_flags(void)
{
    setup_cards();
    ev_power(0, 0);
    for (int i = 0; i < 1012; i++)
        ev_cmd(0.5 + i * 0.01, 0x12, 1 | (uint32_t)(i & 1) << 8, NULL, 0);
}

/* a foreign store: random bytes in every slot (no valid header) */
static void foreign(uint8_t *f)
{
    uint32_t x = 12345;
    for (uint32_t i = 0x300000; i < 0x800000; i++) {
        x ^= x << 13; x ^= x >> 17; x ^= x << 5;
        f[i] = x;
    }
}
static void setup_foreign(void) { setup_flash(foreign); }

/* half formatted: the records of every other id erased (a format cut in the middle leaves a mix) */
static void half(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    for (int i = 0; i < NIDX; i += 2)
        if (v.id[i].slot >= 0)
            memset(f + REF_STORE + v.id[i].slot * REF_SLOT, 0xFF, REF_SLOT);
}
static void setup_half(void) { ev_mark(0); setup_flash(half); }

/* the newest record's next slot holds bits of a cut record under a blank header page */
static void cutbits(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    int newest = 0;
    uint32_t top = 0;
    for (int s = 0; s < REF_NSLOTS; s++)
        if (v.slot[s].cls == REF_VALID && v.slot[s].seq >= top)
            top = v.slot[s].seq, newest = s;
    for (int k = 1; k < REF_NSLOTS; k++) {
        int s = (newest + k) % REF_NSLOTS;
        if (v.slot[s].cls == REF_BLANK) {
            uint32_t x = 777;
            memset(f + REF_STORE + s * REF_SLOT + REF_SIG_OFF, 0, REF_SIG_LEN);   /* a record cancels the
                                                                                    signature first [D] */
            for (uint32_t i = 0x8000; i < 0x9000; i++) {
                x ^= x << 13; x ^= x >> 17; x ^= x << 5;
                f[REF_STORE + s * REF_SLOT + i] &= x;
            }
            return;
        }
    }
}
static void setup_cutbits(void) { ev_mark(0); setup_flash(cutbits); }

/* a counted record whose data CRC fails: with an older copy of the tone RAM (a copy with a lower number) */
static void put32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static void crc_older(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    int s = v.id[TONE].slot, d = -1;
    for (int k = 0; k < REF_NSLOTS && d < 0; k++)
        if (v.slot[k].cls == REF_BLANK)
            d = k;
    uint8_t *src = f + REF_STORE + s * REF_SLOT, *dst = f + REF_STORE + d * REF_SLOT;
    memcpy(dst, src, REF_SLOT);
    for (int i = 0x100; i < 0x8000; i++)
        dst[i] = 0xFF;                      /* the older copy without the log */
    put32(dst + 0x0C, v.slot[s].seq - 1);
    put32(dst + 0x2C, ref_crc32(dst, 0x2C));
    src[0x8000 + 0x100] ^= 0x01;            /* the newer one's data fail their CRC */
}
static void setup_crc_older(void) { w6(1, 2, 5); ev_mark(0); setup_flash(crc_older); }
static void crc_none(uint8_t *f)            /* card 2's and the tone RAM's counted records fail, no older copy */
{
    struct ref_view v;
    ref_read(f, &v, -1);
    f[REF_STORE + v.id[2].slot * REF_SLOT + 0x8000 + 7] ^= 0x10;
    uint8_t *t = f + REF_STORE + v.id[TONE].slot * REF_SLOT;
    t[0x8000 + 9] ^= 0x10;
    t[0x28] = 0x01;                         /* the failed tone RAM header selects card 1: no record counts, so the */
    put32(t + 0x2C, ref_crc32(t, 0x2C));    /* load must not take it (the default, card 0) */
}
static void setup_crc_none(void)
{
    setup_cards();
    ev_power(0, 0);
    ev_cmd(0.5, 0x10, 1, NULL, 0);          /* card 1 selected: the tone RAM's log holds the selection */
    ev_mark(0);
    setup_flash(crc_none);
}
/* an outdated record left by a cut: a copy of card 2 with a lower number in a blank slot (the clean-up erases it) */
static void outdated(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    int s = v.id[2].slot, d = -1;
    for (int k = REF_NSLOTS - 1; k >= 0 && d < 0; k--)
        if (v.slot[k].cls == REF_BLANK)
            d = k;
    uint8_t *dst = f + REF_STORE + d * REF_SLOT;
    memcpy(dst, f + REF_STORE + s * REF_SLOT, REF_SLOT);
    put32(dst + 0x0C, v.slot[s].seq - 100);
    put32(dst + 0x2C, ref_crc32(dst, 0x2C));
}
static void setup_outdated(void) { setup_cards(); ev_mark(0); setup_flash(outdated); }

/* every kind of garbage a cut or a foreign writer leaves, each in its own blank slot (the power-cut campaign reads real residues by
   a power-on with the power-fail input held low: the load must take every one, and write nothing) */
static uint32_t gx = 99;
static uint32_t grand(void) { gx ^= gx << 13; gx ^= gx >> 17; gx ^= gx << 5; return gx; }
static void garbage_all(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    int blank[8], nb = 0;
    for (int k = REF_NSLOTS - 1; k >= 0 && nb < 8; k--)
        if (v.slot[k].cls == REF_BLANK)
            blank[nb++] = k;
    uint8_t *t = f + REF_STORE + v.id[TONE].slot * REF_SLOT, *c2 = f + REF_STORE + v.id[2].slot * REF_SLOT;
    uint8_t *g;
    gx = 99;
    g = f + REF_STORE + blank[0] * REF_SLOT;            /* a header partly programmed (the first 20 bytes), its data */
    memcpy(g, c2, REF_SLOT);
    put32(g + 0x0C, v.slot[v.id[2].slot].seq + 1);
    memset(g + 20, 0xFF, 0x100 - 20);
    g = f + REF_STORE + blank[1] * REF_SLOT;            /* data without a header */
    memcpy(g + REF_IMG, c2 + REF_IMG, REF_IMG);
    g = f + REF_STORE + blank[2] * REF_SLOT;            /* a cut erase: random bits set all over the slot */
    memcpy(g, c2, REF_SLOT);
    for (uint32_t i = 0; i < REF_SLOT; i++)
        g[i] |= (uint8_t)grand();
    g = f + REF_STORE + blank[3] * REF_SLOT;            /* a cut erase: some pages erased in a newer copy */
    memcpy(g, c2, REF_SLOT);
    put32(g + 0x0C, v.slot[v.id[2].slot].seq + 2);
    put32(g + 0x2C, ref_crc32(g, 0x2C));
    for (int p = 0; p < 256; p += 3)
        memset(g + p * 256, 0xFF, 256);
    g = f + REF_STORE + blank[4] * REF_SLOT;            /* a cut erase: a few bits left in an erased slot */
    for (int k = 0; k < 40; k++)
        g[grand() % REF_SLOT] &= (uint8_t)~(1u << (grand() & 7));
    g = f + REF_STORE + blank[5] * REF_SLOT;            /* a cut program of a header page: part of its bits */
    memcpy(g, c2, REF_SLOT);
    put32(g + 0x0C, v.slot[v.id[2].slot].seq + 3);
    put32(g + 0x2C, ref_crc32(g, 0x2C));
    for (int i = 0; i < 256; i++)
        g[i] = (uint8_t)~(~g[i] & grand());             /* of the bits it clears, a random part */
    /* an entry failing its CRC behind the tone RAM's valid entries (a cut entry program) */
    for (int k = 0; k < REF_NENTRIES; k++) {
        uint8_t *e = t + REF_LOG + 32 * k;
        if (e[0] == 0xFF) {
            memset(e, 0, 32);
            e[0] = 1; e[1] = 1; e[2] = 0x10; e[3] = 0; e[4] = 0x77;
            put32(e + 0x1C, ref_crc32(e, 0x1C) ^ 1);
            break;
        }
    }
}
static void setup_garbage(void) { setup_cards(); ev_mark(0); setup_flash(garbage_all); }

/* a cut erase of an old slot that erased its header page (and its data) but left its log: every blank slot gets
   valid delta entries at places 0-9 behind an erased header (random run random-20261251420, the residue "pages") */
static void stale_logs(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    for (int s = 0; s < REF_NSLOTS; s++) {
        if (v.slot[s].cls != REF_BLANK)
            continue;
        memset(f + REF_STORE + s * REF_SLOT, 0xFF, 256);   /* the header page erased: no signature [D] */
        uint8_t *log = f + REF_STORE + s * REF_SLOT + REF_LOG;
        for (int k = 0; k < 10; k++) {
            uint8_t *e = log + 32 * k;
            memset(e, 0, 32);
            e[0] = 1;
            e[1] = 1;
            e[2] = 0x10 + k;            /* offset 0010H + k, value A5H */
            e[3] = 0;
            e[4] = 0xA5;
            put32(e + 0x1C, ref_crc32(e, 0x1C));
        }
    }
}
static void setup_stale_logs(void) { setup_cards(); ev_mark(0); setup_flash(stale_logs); }

/* the boot's worst case: every one of the 65 counted records with a full log (1 016 delta entries of 5 pairs) */
static void full_logs(uint8_t *f)
{
    struct ref_view v;
    ref_read(f, &v, -1);
    for (int i = 0; i < NIDX; i++) {
        uint8_t *log = f + REF_STORE + v.id[i].slot * REF_SLOT + REF_LOG;
        for (int k = 0; k < REF_NENTRIES; k++) {
            uint8_t *e = log + 32 * k;
            memset(e, 0, 32);
            e[0] = 1;
            e[1] = 5;
            for (int p = 0; p < 5; p++) {
                uint32_t off = (k * 5 + p) * 6 % 0x7FFF;
                e[2 + 3 * p] = off;
                e[3 + 3 * p] = off >> 8;
                e[4 + 3 * p] = k + p;
            }
            put32(e + 0x1C, ref_crc32(e, 0x1C));
        }
    }
}
static void setup_full_logs(void) { ev_mark(0); setup_flash(full_logs); }

/* ---------------------------------------------------------------- tests */

static void t_none(void) { }
static void t_select_after(void) { w1(1, 5); }
static void t_w1_same(void) { ev_same(0.01, 0, PATCH_NUMBER); }
static void t_w11(void)
{
    for (int i = 0; i < IMG; i++)
        ev_flip(0.5 + i * 40e-6, 0, i);
}
static void t_w1(void) { w1(1, 5); w1(2, 6); w1(4.5, 7); }
static void t_w2(void) { w2(1, 3, 9); w2(1.2, 4, 1); }
static void t_w3w4(void)
{
    for (int i = 0; i < 19; i++)
        w2(0.01 + i * 2.3e-6, i, i);
    for (int i = 0; i < 32; i++)
        ev_store(0.02 + i * 2.3e-6, 0, EDITPROG + i, 0x20 + i);
}
static void t_w5(void) { for (int i = 0; i < 3; i++) ev_store(1 + i * 4e-6, 0, EDITPROG + 8 + i, 0x31 + i); }
static void t_w6(void) { w6(1, 3, 1); w1(1.1, 3); }
static void t_w6_twice(void) { w6(1, 3, 1); w6(1.4, 4, 2); }
/* an old slot ahead in the ring whose erase was cut and reads FFH: slot 66,
   the second record's slot by the ring; it holds no signature, so the boot repairs it */
static void setup_old_erase_open(void) { setup_erase_open(66); }
/* [D] a slot whose erase was cut with a residue that reads the signature at the boot (weak cells) and not
   at the save: the save reads the signature again when it takes the slot (slot 65, the first record's by the ring;
   F_WEAK: bit 0 of its first signature byte moves after the boot and stays) */
static void setup_weak_sig(void) { setup_erase_open_sig(65); }
static void t_weak_sig(void) { ev_fault(F_WEAK, 0x710030, 0, 0); w6(1, 3, 1); w6(5, 4, 2); }
static void t_two_saves(void) { w6(1, 3, 1); w6(5, 4, 2); }
static void t_w7(void) { w7(1, 2); }
static void t_w8(void) { w8(1, 5, 3); }
static void t_w9(void) { double t = w9(1, 0, 68, 4, 0.002); w9(t + 2.5, 68, 123, 4, 0.002); }
static void t_w10(void) { w9(1, 0, 123, 5, 0.020); }
static void t_race_copy(void)
{
    w1(1, 9);
    trig(TR_HARBOR, 1, 0x4000, 0, 0x0100, 0x77);      /* into a part the copy has passed */
    trig(TR_HARBOR, 1, 0x4004, 0, 0x7000, 0x66);      /* and into a part still to come */
}
static void t_race_c1(void)
{
    w1(1, 9);
    trig(TR_HARBOR, 1, IMG - 4, 0, 0x0200, 0x55);    /* after the copy's last write, before c1 */
    long n = judge_calib_c1();
    if (n) {                                          /* at c1 itself: one store into a copied part, one into the last word */
        trig(TR_CNT_AFTER, (int)n, 0, 0, 0x0210, 0x57);
        trig(TR_CNT_AFTER, (int)n, 0, 0, IMG - 2, 0x58);
    }
}
static void t_race_compare(void) { w1(1, 9); trig(TR_SHADOW_RD, 1, 0x2000, 0, 0x0300, 0x44); trig(TR_SHADOW_RD, 1, 0x2004, 0, 0x7FF0, 0x45); }
static void t_race_record(void)
{
    w6(1, 5, 7);
    trig(TR_PP, 10, 0, 0, 0x0050, 0x33);              /* a store while the record's pages are programmed */
    w6(3.02, 6, 8);                                   /* and a patch write beside it */
}
static void t_race_count(void)
{
    w1(1, 9);
    long n = judge_calib_c0();
    if (n)
        trig(TR_CNT, (int)n, 0, 0, 0x0400, 0x22);    /* counted inside c0, its write lands behind */
}
static void t_log_full_delta(void) { for (int i = 0; i < 10; i++) w1(1 + i * 2.5, 40 + i); }
static void t_log_full_select(void)
{
    ev_store(0.9, 1, 0x30, 0x33);
    ev_cmd(1, 0x10, 1, NULL, 0);
    ev_cmd(2, 0x10, 0, NULL, 0);                      /* the log's last place */
    w1(2.95, 40);                                     /* pending during the next switch */
    ev_cmd(3, 0x10, 2, NULL, 0);                      /* the log full: a tone RAM record from its shadow */
    ev_store(3.02, 0, 0x1000, 0x99);
    ev_cmd(6, 0x10, 0, NULL, 0);
}
static void t_log_full_label(void)
{
    for (int i = 0; i < 8; i++) {
        char l[17];
        snprintf(l, sizeof l, "NEW LABEL %d", i);
        ev_cmd(0.5 + i * 0.3, 0x11, 1, label16(l), 0);
    }
}
static void t_log_full_flags(void) { for (int i = 0; i < 8; i++) ev_cmd(0.5 + i * 0.3, 0x12, 1 | (uint32_t)(i & 1) << 8, NULL, 0); }
static void t_switch_pending(void) { ev_store(1, 1, 0x100, 1); ev_store(1.1, 1, 0x200, 2); ev_cmd(1.2, 0x10, 2, NULL, 0); ev_store(1.5, 1, 0x300, 3); }
static void t_switch_same(void) { ev_cmd(1, 0x10, 0, NULL, 0); }
static void t_switch_none(void) { ev_cmd(1, 0x10, NOCARD, NULL, 0); ev_store(1.5, 1, 5, 5); ev_cmd(2, 0x10, 0, NULL, 0); ev_store(2.5, 1, 6, 6); }
static void t_flags_wro(void) { ev_store(1, 1, 0x100, 0x11); ev_cmd(1.1, 0x12, 0, NULL, 0); ev_store(1.2, 1, 0x101, 0x12); }
static void t_flags_row(void) { ev_cmd(1, 0x12, 0, NULL, 0); ev_store(1.1, 1, 0x101, 0x12); ev_cmd(1.2, 0x12, 0 | 1 << 8, NULL, 0); ev_store(1.3, 1, 0x102, 0x13); }
static void t_reset_mounted(void) { ev_store(1, 1, 0x100, 0x11); ev_cmd(1.1, 0x13, 0, NULL, 0); ev_store(1.5, 1, 0x101, 0x12); }
static void t_reset_other(void) { ev_cmd(1, 0x13, 3, NULL, 0); ev_cmd(2, 0x14, 3, NULL, 0); }
static void t_label(void)
{
    ev_cmd(1, 0x11, 5, label16("FIVE"), 0);
    ev_cmd(1.1, 0x11, 0, label16("MOUNTED"), 0);
    ev_cmd(1.2, 0x11, 3, label16("ROM"), 0);
    ev_cmd(1.3, 0x14, 5, NULL, 0);
}
static void t_cmd_modes(void)
{
    for (int c = 1; c <= 8; c++)
        ev_cmd(0.5 + c * 0.01, c, 0, NULL, 1);       /* the loader's commands: boot mode only */
    ev_cmd(0.6, 0x77, 0, NULL, 5);
    ev_cmd(0.61, 0x10, 64, NULL, 2);
    ev_cmd(0.62, 0x11, 70, label16("X"), 2);
    ev_cmd(0.63, 0x14, 3, NULL, 0);
    ev_cmd(0.64, 0x15, 0, NULL, 0);
    ev_power(1, 1);                                   /* the loader: the commands of any mode work there too */
    ev_cmd(0, 0x14, 1, NULL, 0);
    ev_cmd(0, 0x11, 2, label16("BOOT MODE"), 0);
    ev_cmd(0, 0x10, 1, NULL, 0);
    ev_cmd(0, 0x20, 0, NULL, 1);                      /* LOADER: run mode only */
    ev_cmd(0, 0x07, 9, NULL, 0);
    ev_cmd(0, 0x05, 64, label16("X"), 2);
    ev_exit();
}
static void t_overrun(void) { ev_cmd_overrun(1, 0x14, 3, 0x13); ev_cmd(1.5, 0x14, 3, NULL, 0); }
static void t_queue_two(void)
{
    w6(1, 3, 3);                                      /* the tone RAM: a record at 3 s */
    ev_store(1, 1, 0x500, 0x55);                      /* the card: due at the same time */
    ev_cmd(3.005, 0x14, 2, NULL, 0);                  /* a command during the tone RAM's record */
}
static void t_queue_record(void) { w6(1, 3, 3); ev_cmd(3.005, 0x11, 5, label16("QUEUED"), 0); }
static void t_flush(void) { w6(0.5, 2, 9); ev_store(0.6, 1, 0x10, 0x10); ev_cmd(0.7, 0x15, 0, NULL, 0); }
static void t_loader_request(void)
{
    w6(1, 5, 1);
    ev_store(2.9, 1, 0x500, 0x55);
    ev_cmd(3.03, 0x20, 0, NULL, 0);                   /* during the tone RAM's record */
    ld_record(6, 1, "VIA LOADER      ", pool_image(66, IMG));
    ev_exit();
    w1(0.5, 9);
    ev_cmd(1, 0x10, 6, NULL, 0);
}
#define PULSE_T 3.075                    /* the old slot's erase starts at 3.0746 (ISSI typical) */
/* (the case the random runs found) a 50 ms low pulse whose edge falls into the old slot's erase behind a
   record (its signing waits for it): the hold set inside the job, the input high again before the job returns; the
   main CPU let go behind the power-fail save (S8 PF-HELD) */
static void t_pf_pulse_erase(void) { w6(1, 3, 1); ev_pf(PULSE_T, 1); ev_pf(PULSE_T + 0.050, 0); w1(8, 6); }
static void t_pf_back(void) { w1(1, 5); ev_pf(1.5, 1); ev_pf(1.6, 0); w1(1, 6); }
static void t_pf_gone_entry(void) { w1(1, 5); ev_store(1.2, 1, 0x20, 0x21); ev_pf(1.5, 1); ev_mark_at(1.535, MARK_PF_SAVED); ev_off(1.6); }
static void t_pf_gone_record(void) { w6(1, 4, 2); ev_pf(1.5, 1); ev_off(2.0); }
/* a large change at power-fail (a record's worth): the normal build writes nothing (no record's time before the
   deadline), the long build (make judge-pflong) its record */
static void t_pf_large_change(void) { w6(1, 4, 2); ev_pf(1.5, 1); ev_off(2.6); }
/* a record into a slot whose header reads blank: its log must be blank too (stale-log-record) */
static void t_two_records(void) { w6(1, 4, 2); w6(5, 4, 3); }
static void t_pf_during_record(void) { w6(1, 4, 2); ev_pf(3.030, 1); ev_off(3.5); }
/* the edge while the record's old slot is erased behind it, a change pending: the program waits for the erase,
   past the deadline, and starts nothing */
static void t_pf_during_erase(void) { w6(1, 4, 2); ev_store(3.09, 1, 0x7000, 1); ev_pf(3.10, 1); ev_off(3.8); }
static void t_pf_deadline(void) { w6(1, 4, 2); ev_store(1.1, 1, 0x7000, 1); ev_pf(1.5, 1); ev_off(2.5); }
static void t_loader_record(void)
{
    ev_power(0.5, 1);
    ld_record(5, 1, "LOADED FIVE     ", pool_image(55, IMG));
    ld_record(0xFFFF, 1, "TONE RAM LOADED ", pool_image(56, IMG));
    ld_record(0, 0, "MOUNTED, ROM    ", pool_image(57, IMG));
    ev_cmd(0, 0x06, 5, NULL, 0);
    for (int p = 0; p < 128; p++)
        ev_cmd(0, 0x02, p, NULL, 0);
    for (int p = 0; p < 9; p++)
        ev_cmd(0, 0x07, p, NULL, 0);
    ev_exit();
    ev_store(0.5, 1, 0x10, 0x10);                     /* card 0 is read-only now: dropped */
    w1(0.6, 1);
}
static void t_loader_fixed(void)
{
    ev_power(0.5, 1);
    uint8_t *e = pool_image(77, 0x10000), *bad = pool_image(78, 256);
    ld_fixed(1, e);
    ev_cmd(0, 0x08, 0, NULL, 0);
    memset(bad, 0, 256);
    bad[1] = 0x20;                                    /* PCM A's length, a wrong CRC */
    ev_cmd(0, 0x03, 2, bad, 4);
    ev_cmd(0, 0x04, 2, NULL, 0);
    ev_exit();
}
static void t_loader_settings_after(void)
{
    ev_power(0.5, 1);
    ld_record(7, 1, "SEVEN           ", pool_image(70, IMG));
    ev_cmd(0, 0x04, 3, NULL, 0);                      /* while the old slot's erase runs */
    ev_exit();
}
static void t_loader_backup(void)
{
    ev_store(0.5, 1, 0x10, 0x5A);
    w1(0.6, 3);
    ev_power(4, 1);
    for (int id = 0; id < 6; id++) {
        ev_cmd(0, 0x06, id == 5 ? 0xFFFF : id, NULL, 0);
        for (int p = 0; p < 128; p++)
            ev_cmd(0, 0x02, p, NULL, 0);
    }
    ev_exit();
}
static struct ref_view sv;
static int next_blank(int k)                /* the k-th blank slot after the newest record (round-robin) */
{
    ref_read(sim_flash, &sv, -1);
    int newest = 0;
    uint32_t top = 0;
    for (int s = 0; s < REF_NSLOTS; s++)
        if (sv.slot[s].cls == REF_VALID && sv.slot[s].seq >= top)
            top = sv.slot[s].seq, newest = s;
    for (int j = 1; j < REF_NSLOTS; j++) {
        int s = (newest + j) % REF_NSLOTS;
        if (sv.slot[s].cls == REF_BLANK && !k--)
            return s;
    }
    return -1;
}
static void t_fault_entry(void)
{
    ref_read(sim_flash, &sv, -1);
    int s = sv.id[TONE].slot;
    uint32_t a = REF_STORE + s * REF_SLOT + 0x100 + sv.id[TONE].append * 32;
    ev_fault(F_BADPAGE, a & ~0xFFu, 0, 0);
    w1(1, 5);
    w1(4, 6);
}
static void t_three_slots(void)
{
    for (int k = 0; k < 3; k++)
        ev_fault(F_BADPAGE, REF_STORE + next_blank(k) * REF_SLOT + 0x8500, 0, 0);  /* the page the patch is in */
    w6(1, 3, 2);
    ev_cmd(6, 0x0, 0, NULL, -1);                     /* (a command that does nothing: the mark after the save) */
    ev_mark(MARK_FAILSTATE);
    ev_cmd(6.1, 0x11, 5, label16("FAILED"), 6);
    ev_store(6.2, 0, 0x1000, 0x10);
    ev_cmd(6.3, 0x15, 0, NULL, 6);
}
static void t_wip_program(void)
{
    ev_fault(F_STUCK, 0, 1, 0);                       /* the next operation never ends */
    w1(1, 5);
    ev_cmd(6, 0x0, 0, NULL, -1);
    ev_mark(MARK_FAILSTATE);
}
/* the old slot's erase past 3 s (131: the cancel, 128 pages, the header, then the erase after): its signing waits for
   it, the time-out fails it, the slot is left for the next boot's repair; the next store's save comes after the
   erase's real end (3.5 s from about 3.1 s, 3.7 s at the Micron maxima) */
static void t_slow_erase(void) { ev_fault(F_SLOW, 0, 131, 3.5); w6(1, 2, 2); w1(6.0, 8); }
static void t_cleanup_erase(void)
{
    ev_fault_boot(F_STUCK, 0, 1, 0);                  /* the clean-up's erase of the outdated record never ends */
    w1(1, 5);                                         /* its save waits for WIP = 0: 3 s, then the failure state */
    ev_mark_at(20, MARK_FAILSTATE);
}
static void t_fault_crc(void) { w1(1, 5); }
static void t_many(void)
{
    double t = 1;
    for (int i = 0; i < 20; i++, t += 2.5)
        w6(t, i, i);
    ev_cmd(t, 0x10, 2, NULL, 0);
    ev_store(t + 1, 1, 0x7FFF, 1);
    ev_cmd(t + 1.1, 0x10, 0, NULL, 0);
}
static void t_erase_time(void) { w6(1, 3, 3); for (int i = 0; i < 40; i++) w1(3.05 + i * 0.005, i); }

/* the power-fail input low at power-on [D]: the boot reads, its writes wait, the main CPU is held; the
   input goes high at 2 s (then the writes, then the firmware), or the power goes at 3 s before it ever does */
static void t_pf_low_high(void) { ev_pf(0, 1); ev_pf(2.0, 0); w1(1, 5); }
static void t_pf_low_gone(void) { ev_pf(0, 1); ev_off(3.0); }
/* a boot that writes nothing (a plain power-on) with the input low at power-on (the RTL's finding): high
   before "loaded" (0.5 s), high after it (2.0 s; "loaded" at about 1.1 s), never high (the power goes) */
static void t_pf_low_plain(void)      { ev_pf(0, 1); ev_pf_boot(0.5, 0); w1(3, 5); }
static void t_pf_low_plain_late(void) { ev_pf(0, 1); ev_pf(2.0, 0); w1(3, 5); }
static void t_pf_low_plain_never(void){ ev_pf(0, 1); }
/* the input low during a load that writes nothing (a real power-fail in the boot's reads), high again: the main CPU
   held while it is low (7.4.2 "The power-fail input", an edge before "loaded" [D]), let go after */
static void t_pf_low_during_load(void) { ev_pf_boot(0.3, 1); ev_pf_boot(0.6, 0); w1(3, 5); }

/* a restart of the main CPU without a power-on (the supply back after a dip: the power-fail save's step 4): the
   boot ROM decides by RESULT again, which must hold the boot's code (RELOAD's after a
   RELOAD), not the last command's. Each dip a 50 ms low pulse, t after the event before it */
static void pulse(double t) { ev_pf_after(t, 1); ev_pf_after(0.050, 0); }
/* a unit without a directory (the boot's RESULT 3: the loader): dips before, between and after the stage writes,
   after STORE_FIXED and after RELOAD (RESULT 6, images 1 - 3 missing): the loader each time again, never done; the
   upload sent again after each */
static void nodir(uint8_t *f) { memset(f + 0x200000, 0xFF, 0x10000); }
static void setup_nodir(void) { ev_mark(0); setup_flash(nodir); }
static void t_loader_dip(void)
{
    const uint8_t *img = pool_image(80, 0x2000);
    pulse(0.01);                                      /* before any stage write */
    ld_stage(img, 0x1000);
    pulse(0.01);                                      /* between: half the image staged */
    ld_stage(img, 0x2000);
    pulse(0.01);                                      /* after the stage writes, before the store */
    ld_fixed(0, img);
    pulse(0.01);                                      /* after the store: the flash holds the image, the HyperRAM not */
    ev_cmd(0, 0x08, 0, NULL, 6);                      /* RELOAD: images 1 - 3 missing */
    pulse(0.01);
    ev_exit();
}
/* the loader by the keys on a unit with its images (the boot's RESULT 0), RELOAD, a dip: done, the firmware runs */
static void t_loader_dip_done(void)
{
    ev_power(0.5, 1);
    ev_cmd(0, 0x08, 0, NULL, 0);
    pulse(0.01);
    ev_exit();                                        /* (taken only if the restart wrongly went to the loader) */
    w1(1, 5);
}
/* run mode: a dip after refused commands (the last RESULT 2), a dip after a good one that wrote an entry (RESULT 0);
   behind each the firmware runs again (the events behind the rising edge count from the restart's "done"): a
   command and a store */
static void t_pf_after_failed_cmd(void)
{
    ev_cmd(1, 0x77, 0, NULL, 5);
    ev_cmd(1.1, 0x11, 70, label16("X"), 2);
    pulse(0.5);
    ev_cmd(0.5, 0x14, 2, NULL, 0);                    /* CARD_INFO: the channel works behind the restart */
    w1(0.6, 12);
}
static void t_pf_after_good_cmd(void)
{
    ev_cmd(1, 0x11, 2, label16("AFTER DIP"), 0);
    pulse(0.5);
    ev_cmd(0.5, 0x11, 2, label16("AFTER RESTART"), 0);
}

/* behind a dip in run mode the firmware runs again and the program goes on saving (7.4.2 "On its falling edge" step
   4) [S10]. A dip: the input low for 50 ms at t (from the firmware's start); the events behind its
   rising edge count from the restart's "done" (fw/flash/README.md "The hold of a dip") */
static void dip(double t) { ev_pf(t, 1); ev_pf(t + 0.050, 0); }
/* nothing pending at the dip, a store inside its hold (it does not happen: the firmware is in reset); behind it a
   small change of each window: an entry each */
static void t_dip_then_entry(void)
{
    w1(1, 5);
    ev_pf(4, 1);
    w1(4.03, 33);                                     /* inside the hold: dropped */
    ev_pf(4.05, 0);
    w1(0, 6);                                         /* a store at "done" itself */
    ev_store(0.5, 1, 0x40, 0x5A);
    w1(3.5, 7);                                       /* the next save of the same byte */
}
/* behind the dip a patch write: a record (its old slot erased behind it), then an entry into the new record */
static void t_dip_then_record(void) { dip(1); w6(0.5, 3, 4); w1(4, 9); }
/* a card change pending at the dip (the power-fail save's entry), another behind it, then a switch (the old card
   saved at once, the selection entry) and a store into the new card */
static void t_dip_then_switch(void)
{
    ev_store(1, 1, 0x100, 1);
    dip(1.5);
    ev_store(0.2, 1, 0x200, 2);
    ev_cmd(0.5, 0x10, 2, NULL, 0);
    ev_store(1.0, 1, 0x300, 3);
}
/* two dips, each with a change pending (the power-fail save's entry each time), a store between and a record behind */
static void t_dip_twice(void)
{
    w1(1, 5);
    dip(1.5);
    w1(0.5, 6);
    dip(1.0);
    w1(0.5, 7);
    w6(1, 2, 9);
}
/* a second low edge while the power-fail save of the first runs (the input back after 3 ms, low again 4 ms later;
   both windows' compares and entries take about 15 ms): the save goes on, the restart waits for the input high */
static void t_dip_in_save(void)
{
    w1(1.4, 8);
    ev_store(1.4, 1, 0x20, 0x21);
    ev_pf(1.5, 1);
    ev_pf(1.503, 0);
    ev_pf_after(0.004, 1);
    ev_pf_after(0.050, 0);
    w1(0.5, 9);
}
/* a dip while the restart's boot ROM runs (5 ms behind the rising edge, before its "done" at 11.7 ms): held again,
   restarted again, then the firmware */
static void t_dip_in_bootrom(void)
{
    w1(1, 5);
    ev_pf(1.5, 1);
    ev_pf(1.55, 0);
    ev_pf_after(0.005, 1);
    ev_pf_after(0.050, 0);
    w1(0.5, 6);
    ev_store(0.6, 1, 0x10, 0x10);
}

/* ---------------------------------------------------------------- the random runs */

uint64_t random_seed;
static uint64_t rs;
static uint32_t rr(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return (uint32_t)(rs >> 16); }
void t_random(void)
{
    rs = random_seed * 2 + 1;
    double t = 0.5;
    int n = 20 + rr() % 40;
    for (int i = 0; i < n; i++) {
        int r = rr() % 100;
        if (r < 30)
            w1(t, rr() % 64);
        else if (r < 40)
            ev_store(t, 0, rr() % IMG, rr());
        else if (r < 48)
            t = w6(t, rr() % 64, rr());
        else if (r < 62)
            ev_store(t, 1, rr() % IMG, rr());
        else if (r < 70)
            ev_cmd(t, 0x10, rr() % 6 == 5 ? NOCARD : rr() % 4, NULL, -1);
        else if (r < 74)
            t = w9(t, rr() % 60, 60 + rr() % 60, rr(), 0.002);
        else if (r < 78)
            ev_cmd(t, 0x11, rr() % 64, label16("RANDOM"), -1);
        else if (r < 81)
            ev_cmd(t, 0x12, rr() % 4 | (rr() & 1) << 8, NULL, -1);
        else if (r < 83)
            ev_cmd(t, 0x15, 0, NULL, -1);
        else if (r < 86) {
            ev_pf(t, 1);                              /* a dip; the events behind it count from the restart's "done" */
            ev_pf_after(0.05, 0);                  /* 50 ms wide from the edge as taken: a falling edge held up by a
                                                         command keeps its width (and so its hold and restart) */
            t = 0;
        } else if (r < 90)
            ev_power(t, 0);
        t += (rr() % 3000) / 1000.0;
    }
}

/* ---------------------------------------------------------------- the list */

const struct scen scenarios[] = {
    { "format-blank",          NULL,               t_select_after,     0 },
    { "format-foreign",        setup_foreign,      t_select_after,     0 },
    { "format-half",           setup_half,         t_select_after,     0 },
    { "plain-poweron",         setup_formatted,    t_none,             SC_WRITES_NOTHING },
    { "w1-poweron-same",       setup_formatted,    t_w1_same,          SC_WRITES_NOTHING },
    { "w11-memtest",           setup_formatted,    t_w11,              SC_WRITES_NOTHING },
    { "w1-select",             setup_formatted,    t_w1,               0 },
    { "w2-setting",            setup_formatted,    t_w2,               0 },
    { "w3w4-defaults",         setup_formatted,    t_w3w4,             0 },
    { "w5-edit",               setup_formatted,    t_w5,               0 },
    { "w6-patch-write",        setup_formatted,    t_w6,               0 },
    { "w6-twice",              setup_formatted,    t_w6_twice,         0 },
    { "old-erase-open",        setup_old_erase_open, t_two_saves,      0 },
    { "weak-signature",        setup_weak_sig,     t_weak_sig,         0 },
    { "w7-card-copy",          setup_formatted,    t_w7,               0 },
    { "w8-reverb-copy",        setup_formatted,    t_w8,               0 },
    { "w9-bulk-pause",         setup_formatted,    t_w9,               0 },
    { "w10-bulk-oneway",       setup_formatted,    t_w10,              0 },
    { "race-copy",             setup_formatted,    t_race_copy,        SC_RACE_COPY },
    { "race-c1",               setup_formatted,    t_race_c1,          SC_RACE_C1 },
    { "race-compare",          setup_formatted,    t_race_compare,     SC_RACE_COMPARE },
    { "race-record",           setup_formatted,    t_race_record,      SC_RACE_RECORD },
    { "race-count",            setup_formatted,    t_race_count,       SC_RACE_COUNT },
    { "log-full-delta",        setup_tone_1010,    t_log_full_delta,   0 },
    { "log-full-select",       setup_tone_1014,    t_log_full_select,  0 },
    { "log-full-label",        setup_card_labels,  t_log_full_label,   0 },
    { "log-full-flags",        setup_card_flags,   t_log_full_flags,   0 },
    { "switch-pending",        setup_cards,        t_switch_pending,   0 },
    { "switch-same",           setup_cards,        t_switch_same,      SC_WRITES_NOTHING },
    { "switch-none",           setup_cards,        t_switch_none,      0 },
    { "flags-mounted-wro",     setup_cards,        t_flags_wro,        0 },
    { "flags-mounted-row",     setup_cards,        t_flags_row,        0 },
    { "reset-mounted",         setup_cards,        t_reset_mounted,    0 },
    { "reset-other",           setup_cards,        t_reset_other,      0 },
    { "label-any",             setup_cards,        t_label,            0 },
    { "cmd-modes",             setup_cards,        t_cmd_modes,        0 },
    { "cmd-overrun",           setup_cards,        t_overrun,          0 },
    { "queue-two-windows",     setup_cards,        t_queue_two,        0 },
    { "queue-cmd-during-record", setup_cards,      t_queue_record,     0 },
    { "flush",                 setup_cards,        t_flush,            0 },
    { "loader-request",        setup_cards,        t_loader_request,   0 },
    { "pf-back",               setup_cards,        t_pf_back,          0 },
    { "pf-pulse-erase",        setup_cards,        t_pf_pulse_erase,   0 },
    { "pf-gone-entry",         setup_cards,        t_pf_gone_entry,    0 },
    { "pf-gone-record",        setup_cards,        t_pf_gone_record,   0 },
    { "pf-during-record",      setup_cards,        t_pf_during_record, 0 },
    { "pf-large-change",       setup_cards,        t_pf_large_change,  SC_PF_RECORD },
    { "stale-log-record",      setup_stale_logs,   t_two_records, 0 },
    { "pf-during-erase",       setup_cards,        t_pf_during_erase,  0 },
    { "pf-deadline",           setup_cards,        t_pf_deadline,      SC_MICRON | SC_TMAX },
    { "loader-store-record",   setup_cards,        t_loader_record,    0 },
    { "loader-store-fixed",    setup_formatted,    t_loader_fixed,     0 },
    { "loader-settings-after-record", setup_formatted, t_loader_settings_after, 0 },
    { "loader-backup",         setup_cards,        t_loader_backup,    0 },
    { "fault-entry-readback",  setup_formatted,    t_fault_entry,      0 },
    { "fault-entry-readback-micron", setup_formatted, t_fault_entry,   SC_MICRON },
    { "fault-blank-header-cut", setup_cutbits,     t_w6,               0 },
    { "fault-three-slots",     setup_formatted,    t_three_slots,      SC_FAILSTATE },
    { "fault-wip-program",     setup_formatted,    t_wip_program,      SC_FAILSTATE },
    { "fault-wip-erase",       setup_formatted,    t_slow_erase,       0 },
    { "fault-cleanup-erase",   setup_outdated,     t_cleanup_erase,    SC_FAILSTATE },
    { "fault-crc-older",       setup_crc_older,    t_fault_crc,        0 },
    { "fault-crc-none",        setup_crc_none,     t_fault_crc,        0 },
    /* chains: a second cut during the recovery from the first (the repair's record, a clean-up erase, the format's
       restart, the first save into a slot a cut left with stray bits, the next record after the old slot's erase) */
    { "chain-repair",          setup_crc_none,     t_select_after,     SC_CHAIN_BOOT },
    { "chain-cleanup",         setup_outdated,     t_select_after,     SC_CHAIN_BOOT },
    { "chain-format",          NULL,               t_select_after,     SC_CHAIN_BOOT },
    { "chain-stray-slot",      setup_formatted,    t_w6,               SC_CHAIN_PP },
    { "chain-old-erase",       setup_formatted,    t_w6,               SC_CHAIN_SE },
    { "micron-max-select",     setup_formatted,    t_w1,               SC_MICRON | SC_TMAX },
    { "micron-patch-write",    setup_formatted,    t_w6,               SC_MICRON },
    { "many-records",          setup_cards,        t_many,             0 },
    { "erase-while-storing",   setup_formatted,    t_erase_time,       0 },
    { "boot-full-logs",        setup_full_logs,    t_none,             SC_NOCUTS },
    { "pf-low-format",         NULL,               t_pf_low_high,      0 },
    { "pf-low-format-gone",    NULL,               t_pf_low_gone,      0 },
    { "pf-low-repair",         setup_crc_none,     t_pf_low_high,      0 },
    { "pf-low-repair-gone",    setup_crc_none,     t_pf_low_gone,      0 },
    { "pf-low-cleanup",        setup_outdated,     t_pf_low_high,      0 },
    { "pf-low-cleanup-gone",   setup_outdated,     t_pf_low_gone,      0 },
    { "pf-low-garbage",        setup_garbage,      t_pf_low_high,      0 },
    { "pf-low-garbage-gone",   setup_garbage,      t_pf_low_gone,      0 },
    { "pf-low-plain",          setup_formatted,    t_pf_low_plain,     0 },
    { "pf-low-plain-late",     setup_formatted,    t_pf_low_plain_late, 0 },
    { "pf-low-plain-never",    setup_formatted,    t_pf_low_plain_never, SC_WRITES_NOTHING },
    { "pf-low-during-load",    setup_formatted,    t_pf_low_during_load, 0 },
    { "garbage-all",           setup_garbage,      t_select_after,     0 },
    { "loader-dip-nodir",      setup_nodir,        t_loader_dip,       0 },
    { "loader-dip-done",       setup_formatted,    t_loader_dip_done,  0 },
    { "pf-after-failed-cmd",   setup_cards,        t_pf_after_failed_cmd, 0 },
    { "pf-after-good-cmd",     setup_cards,        t_pf_after_good_cmd, 0 },
    { "dip-then-entry",        setup_cards,        t_dip_then_entry,   0 },
    { "dip-then-record",       setup_cards,        t_dip_then_record,  0 },
    { "dip-then-switch",       setup_cards,        t_dip_then_switch,  0 },
    { "dip-twice",             setup_cards,        t_dip_twice,        0 },
    { "dip-in-save",           setup_cards,        t_dip_in_save,      0 },
    { "dip-in-bootrom",        setup_cards,        t_dip_in_bootrom,   0 },
    { "boot-full-logs-micron", setup_full_logs,    t_none,             SC_NOCUTS | SC_MICRON | SC_TMAX },
};
const int nscenarios = sizeof scenarios / sizeof scenarios[0];
