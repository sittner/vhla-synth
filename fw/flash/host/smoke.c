/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * smoke.c: the flash CPU's program on the host against hwsim's flash array (fw/flash/README.md). Every power-on is a
 * child process (the program's state is lost, the flash, mmap'ed, is kept). Not the power-cut judge (judge/): one
 * cut, a run of the commands, the saves, a full log and the power-fail save, each checked by what the outside sees.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#include "../fcpu.h"
#include "hwsim.h"

#define CHECK(c) do { if (!(c)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); exit(1); } } while (0)

static uint8_t img_mrom[0x2000], img_eprom[0x10000], img_pcma[0x40000], img_pcmb[0x19000];

static void fill(uint8_t *p, uint32_t n, uint32_t seed)
{
    for (uint32_t i = 0; i < n; i++) {
        seed = seed * 1103515245u + 12345u;
        p[i] = seed >> 16;
    }
}

static void put(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static uint32_t get(const uint8_t *p)   { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

/* the directory and the fixed images as mkflash.py writes them (hdl/boot/README.md 3) */
static void make_flash(void)
{
    uint8_t *d = sim_flash + 0x200000;
    static const uint32_t off[4] = { 0x210000, 0x220000, 0x240000, 0x280000 };
    const uint8_t *im[4] = { img_mrom, img_eprom, img_pcma, img_pcmb };
    const uint32_t len[4] = { sizeof img_mrom, sizeof img_eprom, sizeof img_pcma, sizeof img_pcmb };
    memset(sim_flash, 0xFF, SIM_FLASH_SIZE);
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
        e[0] = i;
        put(e + 4, off[i]);
        put(e + 8, len[i]);
        put(e + 12, sim_crc32(im[i], len[i]));
        memcpy(sim_flash + off[i], im[i], len[i]);
    }
    put(d + 0x90, sim_crc32(d, 0x90));
}

/* the slot store as the outside reads it: per id the newest valid header (no data CRC check) */
static int valid_headers(int *per_id)
{
    int n = 0;
    for (int s = 0; s < 80; s++) {
        const uint8_t *h = sim_flash + 0x300000 + s * 0x10000;
        if (memcmp(h, "D550SLOT", 8) || get(h + 0x2C) != sim_crc32(h, 0x2C))
            continue;
        n++;
        if (per_id) {
            int id = h[0x0A] | h[0x0B] << 8;
            per_id[id == 0xFFFF ? 64 : id]++;
        }
    }
    return n;
}

static long sim_programs, sim_erases, sim_main_reboots;
static uint8_t erase_progress[80];      /* PROGRESS at each erase's start, in order */

static void obs(int ev, uint32_t a, uint32_t b)
{
    (void)a;
    if (ev == OBS_OP && b == 2 && sim_erases < 80)
        erase_progress[sim_erases] = mc_read(MC_PROGRESS);
    if (ev == OBS_OP)
        b == 1 ? sim_programs++ : sim_erases++;
    if (ev == OBS_MAIN && (b & MAIN_REBOOT))
        sim_main_reboots++;
}

static void steps(int n)
{
    while (n--) {
        sim_wake = sim_clk + SIM_MS;
        fcpu_step();
    }
}

static void quiet(void)                  /* 2 s and a bit without stores, the loop running */
{
    uint64_t end = sim_clk + 2100ull * SIM_MS;
    sim_wake = end;
    while (sim_clk < end)
        fcpu_step();
    sim_wake = ~0ull;
}

static uint32_t sim_result;
static uint32_t cmd(uint32_t code, uint32_t a)
{
    for (int i = 0; i < 4; i++)
        mc_write(MC_ARG0 + i, a >> 8 * i);
    mc_write(MC_CMD, code);
    for (int i = 0; i < 100 && (mc_read(MC_STATUS) & ST_BUSY); i++)
        steps(1);
    CHECK(!(mc_read(MC_STATUS) & ST_BUSY));
    sim_result = mc_read(MC_RESULT);
    return sim_result;
}

/* a power-on: fn runs after the boot; returns 77 if the power was cut */
static long sim_cut_at;
static int power_on(void (*fn)(void), int boot_mode)
{
    static jmp_buf j;
    sim_cut_jmp = &j;
    if (setjmp(j))
        return 77;
    fw_state_reset();
    sim_power_on();
    sim_programs = sim_erases = sim_main_reboots = 0;
    sim_ops = 0;
    sim_cut_op = sim_cut_at;
    sim_cut_res = 1;                                   /* host/residues.c: a program's "part" */
    sim_boot = boot_mode;
    sim_wake = ~0ull;
    fcpu_boot();
    CHECK(mc_read(MC_STATUS) & ST_LOADED);
    sim_result = mc_read(MC_RESULT);
    if (fn)
        fn();
    return 0;
}

/* ---- the scenarios */

static void s_format(void)
{
    int per[65] = { 0 };
    CHECK(sim_result == 0);
    CHECK(!memcmp(sim_mrom, img_mrom, sizeof img_mrom));
    CHECK(!memcmp(sim_eprom + 0x2000, img_eprom + 0x2000, 0xE000));
    CHECK(!memcmp(sim_hr + HR_EPROM_LO, img_eprom, 0x2000));
    CHECK(!memcmp(sim_hr + HR_PCM_A, img_pcma, sizeof img_pcma));
    CHECK(!memcmp(sim_hr + HR_PCM_B, img_pcmb, sizeof img_pcmb));
    CHECK(valid_headers(per) == 65);
    for (int i = 0; i < 65; i++)
        CHECK(per[i] == 1);
    CHECK(sim_programs == 80 * 2 + 65 * 130 && sim_erases == 80);   /* [D] every slot of the new flash
                                                          cancelled, erased and signed; a record: the cancel, 128 pages,
                                                          the header */
    CHECK(sim_card_reg == 3 && sim_card_base == 0);   /* the default selection: card 0, writable */
    CHECK(!memcmp(sim_hr + HR_LABELS + 5 * 16, "CARD 05         ", 16));
    for (int i = 0; i < 80; i++)                       /* [D] the count: 20H + ⌈left / 3⌉ */
        CHECK(erase_progress[i] == 0x20 + (80 - i + 2) / 3);
    printf("format: 80 slots signed, 65 records, %ld programs, %ld erases, %.2f s\n", sim_programs, sim_erases,
           sim_clk / 98304000.0);
}

static void s_saves(void)
{
    CHECK(sim_programs == 0 && sim_erases == 0);       /* a plain power-on writes nothing */
    printf("plain power-on: %.3f s\n", sim_clk / 98304000.0);
    sim_store(0, 0x7F10, 0x42);
    sim_store(0, 0x0001, 0x43);
    sim_store(0, 0x0002, 0x44);
    steps(5);
    CHECK(sim_programs == 0);                          /* not quiet yet */
    quiet();
    CHECK(sim_programs == 2);                          /* one delta entry: its taken mark, then the rest */
    quiet();
    CHECK(sim_programs == 2);
    for (int i = 0; i < 100; i++)
        sim_store(1, 0x100 + i, i);                    /* card 0: more than 5 bytes, a record */
    quiet();
    CHECK(sim_programs == 2 + 130 + 1 && sim_erases == 1);   /* the cancel, 128 pages, the header; the old slot erased
                                                           and signed [D] */
    sim_store(0, 0x7F10, 0x42);                        /* the same value again: nothing written */
    quiet();
    CHECK(sim_programs == 133);
    quiet();                                           /* the old slot's erase ends before the power goes */
}

static void s_check_saves(void)
{
    CHECK(sim_hr[HR_TONE + 0x7F10] == 0x42 && sim_hr[HR_TONE + 1] == 0x43 && sim_hr[HR_TONE + 2] == 0x44);
    CHECK(sim_hr[HR_TONE_SHADOW + 0x7F10] == 0x42);
    for (int i = 0; i < 100; i++)
        CHECK(sim_hr[HR_CARDS + 0x100 + i] == i);
    CHECK(sim_erases == 0);
    CHECK(valid_headers(NULL) == 65);
    /* the commands in run mode */
    sim_boot = 0;
    CHECK(cmd(0x05, 7) == 1);                          /* STORE_RECORD: boot mode only */
    CHECK(cmd(0x10, 5) == 0);                          /* SELECT_CARD 5 */
    CHECK(sim_card_base == 5 && sim_card_reg == 3);
    CHECK(cmd(0x10, 5) == 0);
    memcpy(sim_buf, "HELLO           ", 16);
    CHECK(cmd(0x11, 5) == 0);                          /* SET_CARD_LABEL */
    CHECK(cmd(0x12, 5 | 0 << 8) == 0);                 /* SET_CARD_FLAGS read-only */
    CHECK(sim_card_reg == 2);
    CHECK(cmd(0x14, 5) == 0);                          /* CARD_INFO */
    CHECK(!memcmp(sim_buf, "HELLO", 5) && sim_buf[16] == 0 && sim_buf[17] == 5);
    CHECK(cmd(0x13, 0) == 0);                          /* RESET_CARD 0 */
    CHECK(sim_hr[HR_CARDS + 0x100] == 0xFF);
    sim_store(0, 0x0003, 0x45);
    CHECK(cmd(0x15, 0) == 0);                          /* FLUSH */
    CHECK(cmd(0x20, 0) == 0);                          /* LOADER */
    CHECK(sim_main_reboots == 1);
    CHECK(cmd(0x77, 0) == 5);
}

static void s_loader(void)
{
    CHECK(sim_card_base == 5 && sim_card_reg == 2);
    CHECK(!memcmp(sim_hr + HR_LABELS + 5 * 16, "HELLO", 5));
    CHECK(sim_hr[HR_CARDS + 0x100] == 0xFF && sim_hr[HR_TONE + 3] == 0x45);
    /* the loader's commands (boot mode) */
    uint8_t rec[0x8000];
    fill(rec, sizeof rec, 7);
    for (int p = 0; p < 128; p++) {
        memcpy(sim_buf, rec + p * 256, 256);
        CHECK(cmd(0x01, p) == 0);
    }
    memcpy(sim_buf, "LOADED CARD 7   ", 16);
    CHECK(cmd(0x05, 7 | 1 << 16) == 0);               /* STORE_RECORD 7, writable */
    CHECK(!memcmp(sim_hr + HR_CARDS + 7 * 0x8000, rec, sizeof rec));
    CHECK(cmd(0x06, 0xFFFF) == 0);                     /* READ_RECORD tone RAM */
    CHECK(cmd(0x02, 0x7F) == 0);
    CHECK(sim_buf[0x10] == 0x42);                      /* 7F10 */
    CHECK(cmd(0x07, 0) == 0);                          /* LIST 0 */
    CHECK(sim_buf[32 * 5] == 5 && !memcmp(sim_buf + 32 * 5 + 8, "HELLO", 5));
    CHECK(cmd(0x07, 8) == 0 && sim_buf[0] == 0xFF && sim_buf[1] == 0xFF && sim_buf[32] == 0xFE);
    /* a new PCM A and the settings */
    fill(img_pcma, sizeof img_pcma, 99);
    for (int p = 0; p < 1024; p++) {
        memcpy(sim_buf, img_pcma + p * 256, 256);
        CHECK(cmd(0x01, p) == 0);
    }
    put(sim_buf, sizeof img_pcma);
    put(sim_buf + 4, sim_crc32(img_pcma, sizeof img_pcma) ^ 1);
    CHECK(cmd(0x03, 2) == 4);                          /* a wrong CRC: refused before any erase */
    put(sim_buf + 4, sim_crc32(img_pcma, sizeof img_pcma));
    CHECK(cmd(0x03, 2) == 0);                          /* STORE_FIXED PCM A */
    CHECK(cmd(0x04, 0x02) == 0);                       /* SET_SETTINGS */
    CHECK(cmd(0x08, 0) == 0);                          /* RELOAD */
    CHECK(!memcmp(sim_hr + HR_PCM_A, img_pcma, sizeof img_pcma));
}

static void s_after_loader(void)
{
    CHECK(sim_result == 0 && sim_settings == 0x02);
    CHECK(!memcmp(sim_hr + HR_LABELS + 7 * 16, "LOADED CARD 7", 13));
    /* a full log: 1 016 entries, the last place makes a record at once */
    long p0 = sim_programs;
    int i;
    for (i = 0; i < 1100 && sim_programs - p0 < 2200; i++) {   /* two programs an entry */
        long before = sim_programs;
        sim_store(0, 0x1000 + i, i % 255);
        quiet();
        if (sim_programs - before > 2)
            break;
    }
    printf("full log: the record came with save %d\n", i + 1);
    CHECK(i < 1016 && sim_hr[HR_TONE_SHADOW + 0x1000 + i] == i % 255);
}

static void pf_back(void)
{
    sim_set_pfail(0);
    sim_wake = ~0ull;
}

static void s_pfail(void)
{
    sim_boot = 0;
    CHECK(!sim_wip());                                 /* [D] the boot's repair ends before "loaded" */
    sim_store(0, 0x0010, 0x99);
    sim_store(1, 0x0010, 0x98);                        /* card 5 is read-only: dropped */
    sim_set_pfail(1);
    sim_wake = sim_clk + 50 * SIM_MS;  /* the supply comes back after 50 ms */
    sim_outside = pf_back;
    sim_tick(SIM_MS + 100);            /* the input's 1 ms filter */
    fcpu_step();
    sim_outside = NULL;
}

static void s_after_pfail(void)
{
    CHECK(sim_hr[HR_TONE + 0x10] == 0x99);
}

static void s_cut_record(void)
{
    for (int i = 0; i < 50; i++)
        sim_store(0, 0x2000 + i, 0x11);
    quiet();                                           /* cut in the middle of this record */
}

static void s_after_cut(void)
{
    int per[65] = { 0 };
    CHECK(sim_hr[HR_TONE + 0x2000] != 0x11);           /* the old record counts */
    CHECK(sim_hr[HR_TONE + 0x10] == 0x99);
    CHECK(sim_erases == 1 && sim_programs == 2);       /* [D] the cut slot (its signature cancelled) is
                                                          not clean: the boot cancels, erases and signs it */
    CHECK(erase_progress[0] == 0x14);                  /* one slot: "working", no count */
    for (int i = 0; i < 50; i++)
        sim_store(0, 0x2000 + i, 0x22);
    quiet();                                           /* the record goes into the repaired slot */
    quiet();
    CHECK(sim_erases == 2 && sim_programs == 2 + 131); /* the old slot erased and signed after */
    valid_headers(per);
    CHECK(per[64] == 1);
    CHECK(sim_hr[HR_TONE_SHADOW + 0x2000] == 0x22);
}

int main(void)
{
    sim_obs = obs;
    fill(img_mrom, sizeof img_mrom, 1);
    fill(img_eprom, sizeof img_eprom, 2);
    fill(img_pcma, sizeof img_pcma, 3);
    fill(img_pcmb, sizeof img_pcmb, 4);
    make_flash();
    CHECK(power_on(s_format, 1) == 0);
    CHECK(power_on(s_saves, 1) == 0);
    CHECK(power_on(s_check_saves, 1) == 0);
    CHECK(power_on(s_loader, 1) == 0);
    CHECK(power_on(s_after_loader, 1) == 0);
    CHECK(power_on(s_pfail, 1) == 0);
    CHECK(power_on(s_after_pfail, 1) == 0);
    sim_cut_at = 60;                                   /* the 60th page program of the next power-on */
    CHECK(power_on(s_cut_record, 1) == 77);
    sim_cut_at = 0;
    CHECK(power_on(s_after_cut, 1) == 0);
    printf("smoke: PASS\n");
    return 0;
}
