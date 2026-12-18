/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * cmd.c: the command channel of docs/system.md 7.4.2 ("The command channel"). The main CPU writes the arguments,
 * the page buffer and CMD (BUSY set in hardware); the flash CPU carries the command out, writes RESULT and STATUS,
 * then ends it (BUSY 0). Polled, one command at a time (R-queue: a command waits for the running operation and has
 * priority over the saves).
 *
 * The codes and the argument places (docs/system.md 7.4.2, "The command channel" [D]):
 *   01 STAGE_WR p        ARG0-1 = p (0-1023): the page buffer -> page p of the staging area
 *   02 STAGE_RD p        page p of the staging area -> the page buffer
 *   03 STORE_FIXED n     ARG0 = n (0 mask ROM, 1 EPROM, 2 PCM A, 3 PCM B); buffer 0-3 length, 4-7 CRC32
 *   04 SET_SETTINGS b    ARG0 = b
 *   05 STORE_RECORD id   ARG0-1 = id (FFFFH tone RAM, 0-63 cards), ARG2 = flags; buffer 0-15 the label
 *   06 READ_RECORD id    ARG0-1 = id: the image -> staging 0-7FFF; buffer 0-15 label, 16 flags
 *   07 LIST p            ARG0 = p: rows of 32 bytes (id 2, flags, counted, sequence 4, label 16, 00H 8), 8 a page
 *   08 RELOAD            the fixed images again; RESULT = the boot's failure code or 0 (from here the boot's code)
 *   10 SELECT_CARD n     ARG0 = n (00-3FH, FFH no card)
 *   11 SET_CARD_LABEL n  ARG0 = n; buffer 0-15 the label
 *   12 SET_CARD_FLAGS n  ARG0 = n, ARG1 = flags (bit 0 writable)
 *   13 RESET_CARD n      ARG0 = n
 *   14 CARD_INFO n       ARG0 = n: buffer 0-15 label, 16 flags, 17 the mounted index
 *   15 FLUSH
 *   20 LOADER            run mode: FLUSH, "loader requested", the main CPU restarted (no RESULT of its own)
 * RESULT: 00 done, 01 refused in this mode, 02 no such id / bad argument, 03 flash failure, 04 CRC, 05 unknown,
 * 06 the failure state. Every restart of the main CPU (LOADER, the power-fail save) writes the boot's code to RESULT
 * first (main_restart): the boot ROM decides by it.
 */
#include "fcpu.h"

enum { R_DONE, R_MODE, R_ARG, R_FLASH, R_CRCERR, R_UNKNOWN, R_FAILED,
       R_RESTARTED = 0x100 };           /* (LOADER: the main CPU restarted, RESULT holds the boot's code) */

static void buf_to(uint8_t *dst, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 4)
        put32(dst + i, hw_rd32(R_CH_BUF + i));
}

static void buf_from(const uint8_t *src, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 4)
        hw_wr32(R_CH_BUF + i, get32(src + i));
}

static int fl_result(int r)
{
    return r == FL_OK ? R_DONE : failure ? R_FAILED : R_FLASH;
}

static void label_rd(int idx, uint8_t *dst)
{
    for (int i = 0; i < 16; i += 4)
        put32(dst + i, hw_rd32(HR_BASE + hr_label(idx) + i));
}

static void label_wr(int idx, const uint8_t *src)
{
    for (int i = 0; i < 16; i += 4)
        hw_wr32(HR_BASE + hr_label(idx) + i, get32(src + i));
}

static int flush(void)
{
    int r = save_now(0);
    int r1 = save_now(1);
    return fl_result(r != FL_OK ? r : r1);
}

/* 7.4.2 "The cards": the switch */
static int select_card(uint32_t n)
{
    if (n >= 64 && n != NO_CARD)
        return R_ARG;
    if (n == selection)
        return R_DONE;                   /* the card already mounted: nothing written */
    hw_wr32(R_CARD_REG, 0);              /* "no card": every store to the window dropped from here */
    if (selection != NO_CARD)
        save_now(1);                     /* the old card at once (no quiet time: no store can come any more) */
    int r = select_entry(n);
    mount();
    win[1].seen = win[1].saved = hw_rd32(R_CNT_CARD);
    return fl_result(r);
}

/* a label (type 3) or flags (type 4) entry in card n's log; a full log: a record of the card from its shadow */
static int card_entry(int n, int type, const uint8_t *data)
{
    uint8_t old[16];
    uint8_t oldf = img[n].flags;
    label_rd(n, old);
    memset(pg, 0, ENTRY_SIZE);
    pg[0] = type;
    memcpy(pg + 2, data, type == 3 ? 16 : 1);
    int r = append_entry(n);
    if (type == 3)
        label_wr(n, data);
    else
        img[n].flags = data[0] & 1;
    if (r == FL_OK)
        return R_DONE;
    if (r == FL_ABORT) {
        label_wr(n, old);
        img[n].flags = oldf;
        return R_FLASH;
    }
    int written = r == 1;
    r = write_record(n, hr_shadow(n));
    if (r != FL_OK && !written) {
        label_wr(n, old);
        img[n].flags = oldf;
        return fl_result(r);
    }
    return R_DONE;
}

static int set_flags(int n, uint8_t f)
{
    f &= 1;
    int mounted = n == selection;
    if (mounted && !f && (img[n].flags & 1)) {   /* writable -> read-only: the bit first, the pending change saved */
        hw_wr32(R_CARD_REG, CARD_MOUNTED);
        save_now(1);
    }
    int r = card_entry(n, 4, &f);
    if (mounted)
        mount();                         /* read-only -> writable: the entry first, then the bit */
    return r;
}

static int reset_card(int n)
{
    int mounted = n == selection;
    uint8_t old[16], oldf = img[n].flags;
    label_rd(n, old);
    if (mounted)
        hw_wr32(R_CARD_REG, 0);
    set_default_label(n);
    img[n].flags = 1;
    int r = write_record(n, SRC_FF);
    if (r == FL_OK) {
        hr_fill_ff(hr_work(n), IMAGE_SIZE);
        hr_fill_ff(hr_shadow(n), IMAGE_SIZE);
    } else {
        label_wr(n, old);
        img[n].flags = oldf;
    }
    if (mounted) {
        mount();
        win[1].seen = win[1].saved = hw_rd32(R_CNT_CARD);
    }
    return fl_result(r);
}

static int store_record(int idx, uint8_t flags)
{
    uint8_t lab[16], old[16], oldf = img[idx].flags;
    int mounted = idx == selection;
    buf_to(lab, 16);
    label_rd(idx, old);
    if (mounted)
        hw_wr32(R_CARD_REG, 0);
    label_wr(idx, lab);
    img[idx].flags = flags & 1;
    int r = write_record(idx, HR_STAGE);
    if (r == FL_OK) {
        hr_copy(hr_work(idx), HR_STAGE, IMAGE_SIZE);
        hr_copy(hr_shadow(idx), HR_STAGE, IMAGE_SIZE);
    } else {
        label_wr(idx, old);
        img[idx].flags = oldf;
    }
    if (mounted)
        mount();
    return fl_result(r);
}

static int list(uint32_t p)
{
    uint8_t *row = pg;
    memset(pg, 0, 256);
    for (int k = 0; k < 8; k++, row += 32) {
        int idx = p * 8 + k;
        if (idx >= NIDS) {
            row[0] = row[1] = 0xFE;      /* past the end */
            continue;
        }
        row[0] = idx == IDX_TONE ? 0xFF : idx;
        row[1] = idx == IDX_TONE ? 0xFF : 0;
        row[2] = img[idx].flags;
        row[3] = img[idx].slot != 0xFF;
        if (row[3])
            put32(row + 4, slots[img[idx].slot].seq);
        label_rd(idx, row + 8);
    }
    buf_from(pg, 256);
    return R_DONE;
}

static int dispatch(uint32_t code, uint32_t arg, int boot)
{
    uint32_t a0 = arg & 0xFF, a01 = arg & 0xFFFF;
    int idx = a01 == ID_TONE ? IDX_TONE : a01 < 64 ? (int)a01 : -1;
    uint8_t b[32];

    if (code < 0x10 && !boot)
        return R_MODE;                   /* the loader's commands: boot mode only */
    if (code >= 0x10 && code <= 0x14 && a0 >= 64 && !(code == 0x10 && a0 == NO_CARD))
        return R_ARG;
    switch (code) {
    case 0x01:
    case 0x02:
        if (a01 >= 1024)
            return R_ARG;
        if (code == 1) {
            for (uint32_t i = 0; i < 256; i += 4)
                hw_wr32(HR_BASE + HR_STAGE + (a01 << 8) + i, hw_rd32(R_CH_BUF + i));
        } else {
            for (uint32_t i = 0; i < 256; i += 4)
                hw_wr32(R_CH_BUF + i, hw_rd32(HR_BASE + HR_STAGE + (a01 << 8) + i));
        }
        return R_DONE;
    case 0x03:
        buf_to(b, 8);
        return store_fixed(a0, get32(b), get32(b + 4));
    case 0x04:
        return fl_result(dir_write(-1, 0, 0, a0));
    case 0x05:
        if (idx < 0)
            return R_ARG;
        return store_record(idx, arg >> 16);
    case 0x06:
        if (idx < 0)
            return R_ARG;
        hr_copy(HR_STAGE, hr_shadow(idx), IMAGE_SIZE);   /* the shadow is the record with its log applied */
        memset(b, 0, 32);
        label_rd(idx, b);
        b[16] = img[idx].flags;
        buf_from(b, 32);
        return R_DONE;
    case 0x07:
        return list(a0);
    case 0x08:
        boot_code = load_fixed();        /* the images in the HyperRAM are now this load's: its code for a restart */
        return boot_code;
    case 0x10:
        return select_card(a0);
    case 0x11:
        buf_to(b, 16);
        return card_entry(a0, 3, b);
    case 0x12:
        return set_flags(a0, arg >> 8);
    case 0x13:
        return reset_card(a0);
    case 0x14:
        memset(b, 0, 32);
        label_rd(a0, b);
        b[16] = img[a0].flags;
        b[17] = selection;
        buf_from(b, 32);
        return R_DONE;
    case 0x15:
        return flush();
    case 0x20:
        if (boot)
            return R_MODE;
        flush();
        set_status(ST_LOADER, 0);
        main_restart();                  /* the main CPU into the boot ROM with "loader requested" */
        return R_RESTARTED;
    }
    return R_UNKNOWN;
}

void cmd_poll(void)
{
    if (!(hw_rd8(R_CH_STATUS) & ST_BUSY))
        return;
    int r = dispatch(hw_rd8(R_CH_CMD), hw_rd32(R_CH_ARG), hw_rd8(R_MAIN) & MAIN_BOOTMODE);
    if (r == R_RESTARTED)
        r = R_DONE;                      /* RESULT stays the boot's code: the boot ROM reads it */
    else
        hw_wr32(R_CH_RESULT, r);
    set_status(r ? ST_ERROR : 0, r ? 0 : ST_ERROR);
    hw_wr32(R_CH_DONE, 1);
}
