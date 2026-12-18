/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * boot.c: the directory and the fixed images (docs/system.md 7.4, 7.4.1; the directory's layout as built,
 * hdl/boot/README.md 3), and the boot sequence of 7.4.2 "The boot".
 *
 * Failures (7.4's list, the boot's RESULT): 3 no directory, 4 its CRC32, 5 an entry out of range, 6 an image missing
 * (any of the four [D], a PCM image too; the boot ROM enters the loader), 7 an image's CRC32 in
 * the flash stream, 8 the read back. The slot store is loaded whatever the
 * directory says (docs/system.md 7.4.2): the loader needs it.
 */
#include "fcpu.h"

#define DIR_LEN   0x94
static const char dir_magic[8] = "D550BOOT";
/* the fixed images' places (7.4.1): mask ROM, EPROM, PCM A, PCM B */
static const uint32_t fix_off[4] = { 0x210000, 0x220000, 0x240000, 0x280000 };
static const uint32_t fix_max[4] = { 0x2000, 0x10000, 0x40000, 0x40000 };

static int dir_valid(void)
{
    return !memcmp(pg, dir_magic, 8) && crc_buf(pg, 0x90) == get32(pg + 0x90);
}

/* image i into its sinks from the flash, its stream's CRC32 checked; then read back from the sinks */
static int load_image(int i, uint32_t off, uint32_t len, uint32_t crc)
{
    uint32_t k;
    fl_read_begin(off);
    switch (i) {
    case 0:                              /* the mask ROM through the core's second port */
        for (k = 0; k < len; k++) {
            if (!(k & (LOOK_STEP - 1)))
                look();                  /* the look every 4 KiB */
            hw_wr8(MROM_BASE + k, fl_next());
        }
        break;
    case 1:                              /* the EPROM: 0000-1FFF to the HyperRAM, 2000-FFFF to its block RAM */
        for (k = 0; k < 0x2000; k += LOOK_STEP) {
            look();
            fl_stream_hr(HR_EPROM_LO + k, LOOK_STEP);
        }
        for (k = 0x2000; k < len; k++) {
            if (!(k & (LOOK_STEP - 1)))
                look();
            hw_wr8(EPROM_BASE + k, fl_next());
        }
        break;
    default:
        for (k = 0; k < len; k += LOOK_STEP) {   /* len: whole 256-byte pages; the last piece may be shorter */
            look();
            fl_stream_hr((i == 2 ? HR_PCM_A : HR_PCM_B) + k, len - k < LOOK_STEP ? len - k : LOOK_STEP);
        }
        break;
    }
    k = hw_rd32(R_CRC);
    fl_read_end();
    if (k != crc)
        return 7;
    hw_wr32(R_CRC, 0);                   /* the read back */
    switch (i) {
    case 0:
        for (k = 0; k < len; k++) {
            if (!(k & (LOOK_STEP - 1)))
                look();               /* the look every 4 KiB here too */
            hw_wr8(R_CRC_IN8, hw_rd8(MROM_BASE + k));
        }
        break;
    case 1:
        for (k = 0; k < 0x2000; k += 4) {
            if (!(k & (LOOK_STEP - 1)))
                look();
            hw_wr32(R_CRC_IN32, hw_rd32(HR_BASE + HR_EPROM_LO + k));
        }
        for (; k < len; k++) {
            if (!(k & (LOOK_STEP - 1)))
                look();
            hw_wr8(R_CRC_IN8, hw_rd8(EPROM_BASE + k));
        }
        break;
    default:
        for (k = 0; k < len; k += 4) {
            if (!(k & (LOOK_STEP - 1)))
                look();
            hw_wr32(R_CRC_IN32, hw_rd32(HR_BASE + (i == 2 ? HR_PCM_A : HR_PCM_B) + k));
        }
        break;
    }
    return hw_rd32(R_CRC) == crc ? 0 : 8;
}

int load_fixed(void)
{
    int i;
    fl_read(FL_DIR, pg, DIR_LEN);
    if (memcmp(pg, dir_magic, 8) || pg[8] != 1)
        return 3;
    if (!dir_valid())
        return 4;
    hw_wr32(R_SETTINGS, pg[0x0B] == (pg[0x0A] ^ 0xFF) ? pg[0x0A] : 0);
    for (i = 0; i < 4; i++) {            /* entries 4-7 (the tone RAM and card of the build before the slot store) are not read */
        const uint8_t *e = pg + 0x10 + 16 * i;
        uint32_t off = get32(e + 4), len = get32(e + 8);
        if (e[0] != i)
            return 6;
        if ((off | len) & 0xFF || off < 0x210000 || off + len > 0x2C0000 || len == 0 || len > fix_max[i]
            || (i < 2 && len != fix_max[i]))
            return 5;
    }
    for (i = 0; i < 4; i++) {
        const uint8_t *e = pg + 0x10 + 16 * i;
        progress(0x10 + i);
        int r = load_image(i, get32(e + 4), get32(e + 8), get32(e + 12));
        if (r)
            return r;
    }
    return 0;
}

/* the directory rewritten (a loader's job, boot mode: the gate lets 200000-2BFFFF through only then): entry n
   (n >= 0) with its length and CRC, or the settings record (settings >= 0); an invalid directory starts empty */
int dir_write(int n, uint32_t length, uint32_t crc, int settings)
{
    fl_read(FL_DIR, pg, DIR_LEN);
    if (!dir_valid()) {
        memset(pg, 0, DIR_LEN);
        memcpy(pg, dir_magic, 8);
        pg[0x08] = 1;
        pg[0x09] = 8;
        pg[0x0B] = 0xFF;
        for (int i = 0; i < 8; i++)
            pg[0x10 + 16 * i] = 0xFF;
    }
    if (n >= 0) {
        uint8_t *e = pg + 0x10 + 16 * n;
        e[0] = n;
        e[1] = 0;
        put32(e + 4, fix_off[n]);
        put32(e + 8, length);
        put32(e + 12, crc);
    }
    if (settings >= 0) {
        pg[0x0A] = settings;
        pg[0x0B] = settings ^ 0xFF;
    }
    put32(pg + 0x90, crc_buf(pg, 0x90));
    int r = fl_erase(FL_DIR);
    if (r == FL_OK)
        r = fl_program(FL_DIR, pg, DIR_LEN);
    return r;
}

/* STORE_FIXED's flash side: the staging area -> image n (its sectors erased, its pages programmed and read back),
   the directory entry last */
int store_fixed(int n, uint32_t length, uint32_t crc)
{
    uint32_t k;
    if (n < 0 || n > 3 || length == 0 || length > fix_max[n] || (length & 0xFF) || (n < 2 && length != fix_max[n]))
        return 2;
    hw_wr32(R_CRC, 0);
    for (k = 0; k < length; k += 4)
        hw_wr32(R_CRC_IN32, hw_rd32(HR_BASE + HR_STAGE + k));
    if (hw_rd32(R_CRC) != crc)
        return 4;
    for (k = 0; k < length; k += SLOT_SIZE)
        if (fl_erase(fix_off[n] + k) != FL_OK)
            return 3;
    for (k = 0; k < length; k += 256) {
        for (uint32_t j = 0; j < 256; j += 4)
            put32(pg + j, hw_rd32(HR_BASE + HR_STAGE + k + j));
        if (fl_program(fix_off[n] + k, pg, 256) != FL_OK)
            return 3;
        progress(k >> 8);
    }
    return dir_write(n, length, crc, -1) == FL_OK ? 0 : 3;
}

/* the boot's code (RESULT behind "loaded": 0 or the failure of 7.4's list), kept for every restart of the main CPU
   (main_restart); the boot and RELOAD set it */
uint8_t boot_code;

void fcpu_boot(void)
{
    set_status(0, 0xFF);
    pf_check();                          /* the input low at power-on: the main CPU held from the start */
    progress(0x01);
    while (!(hw_rd8(R_HR_STAT) & 1))
        ;
    fl_rdid();
    int r = load_fixed();
    boot_code = r;
    hw_wr32(R_CH_RESULT, r);
    store_load();
    save_init();
    progress(0xFF);
    set_status(ST_LOADED | (r ? ST_ERROR : 0), 0);
}
