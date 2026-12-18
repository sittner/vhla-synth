/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * store.c: the slot store of docs/system.md 7.4.1 and the rules of 7.4.2 (R-commit, R-counted, R-erase-after,
 * R-sequence, "Tries").
 *
 * One record per slot: the header page at +0000 (the header, the clean-erase signature at +0030), the log at +0100-7FFF (1 016 entries of 32 bytes), the image at
 * +8000-FFFF. The working copies and the shadows are in the HyperRAM (6.2); this file keeps the 80 slots' state and
 * each id's counted slot, flags and append point. The labels are in the HyperRAM (HR_LABELS).
 */
#include "fcpu.h"

struct slot slots[NSLOTS];
struct img img[NIDS];
uint32_t next_seq;
uint8_t selection = NO_CARD;
uint8_t failure;
uint8_t pg[256];
static uint8_t newest;                  /* the slot of the newest record: a save goes round-robin from the next */

static const char magic[8] = "D550SLOT";
/* [D] the clean-erase signature at +0030-003F (inside the header page, outside the header and
   its CRC): 16 bytes, 66 bits set, every bit place of the byte set in 8 or 9 of them, no byte 00H or FFH, no byte
   twice, so no erase residue (pages erased, pages of 00H, a few bits) and no single bit-line fault reads as it */
static const uint8_t sig[SIG_LEN] = { 0xA7, 0x3C, 0x59, 0xE2, 0x1B, 0xC6, 0x74, 0x8D,
                                      0x36, 0xD9, 0x62, 0xB5, 0x0E, 0xF1, 0x4A, 0x9B };

/* ---------------------------------------------------------------- the HyperRAM helpers */

void hr_fill_ff(uint32_t hr, uint32_t n)
{
    uint32_t p = HR_BASE + hr, end = p + n;
    for (; p != end; p += 4)
        hw_wr32(p, 0xFFFFFFFFu);
}

void hr_copy(uint32_t dst, uint32_t src, uint32_t n)
{
    uint32_t p = HR_BASE + src, q = HR_BASE + dst, end = p + n;
    for (; p != end; p += 4, q += 4) {
        if (!((p - HR_BASE - src) & (LOOK_STEP - 1)))
            look();                      /* the look every 4 KiB (a 32 KiB copy is about 6 ms) */
        hw_wr32(q, hw_rd32(p));
    }
}

static void hr_rd(uint32_t hr, uint8_t *dst, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 4)
        put32(dst + i, hw_rd32(HR_BASE + hr + i));
}

static void hr_wr(uint32_t hr, const uint8_t *src, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 4)
        hw_wr32(HR_BASE + hr + i, get32(src + i));
}

void set_default_label(int idx)        /* "CARD nn" or "TONE RAM" [O], padded with spaces */
{
    uint8_t l[16];
    memset(l, ' ', 16);
    if (idx == IDX_TONE) {
        memcpy(l, "TONE RAM", 8);
    } else {
        /* no divide (RV32I has none and no libgcc is linked; clang turns a subtracting loop into one) */
        uint32_t d = (idx >= 10) + (idx >= 20) + (idx >= 30) + (idx >= 40) + (idx >= 50) + (idx >= 60);
        uint32_t t = idx - (d << 3) - (d << 1);
        memcpy(l, "CARD ", 5);
        l[5] = '0' + d;
        l[6] = '0' + t;
    }
    hr_wr(hr_label(idx), l, 16);
}

/* ---------------------------------------------------------------- headers and entries */

static int all_ff(const uint8_t *p, int n)
{
    while (n--)
        if (*p++ != 0xFF)
            return 0;
    return 1;
}

static int id_to_idx(uint32_t id)
{
    if (id == ID_TONE)
        return IDX_TONE;
    return id < 64 ? (int)id : -1;
}

/* pg[0..63] (the header and the signature): SL_CLEAN (the header blank, the signature), SL_VALID (magic, format,
   length, header CRC) or SL_GARBAGE (everything else: repaired at the boot) */
static int header_class(const uint8_t *h)
{
    if (all_ff(h, HDR_SIZE))
        return memcmp(h + SIG_OFF, sig, SIG_LEN) ? SL_GARBAGE : SL_CLEAN;
    if (memcmp(h, magic, 8) || h[8] != 1 || get32(h + 0x10) != IMAGE_SIZE || crc_buf(h, 0x2C) != get32(h + 0x2C)
        || id_to_idx(h[0x0A] | h[0x0B] << 8) < 0)
        return SL_GARBAGE;
    return SL_VALID;
}

void make_entry_crc(uint8_t *e)
{
    put32(e + 0x1C, crc_buf(e, 0x1C));
}

/* an entry of idx's log, crc the CRC32 of its bytes 00-1B: 1 valid, 0 not (garbage or not allowed in this log) */
static int entry_valid(const uint8_t *e, int idx, uint32_t crc)
{
    uint32_t t = e[0];
    if (t < 1 || t > 4)
        return 0;
    if (t != 1 && (t == 2) != (idx == IDX_TONE))      /* 02H only in the tone RAM's log, 03H / 04H only in a card's */
        return 0;
    if (crc != get32(e + 0x1C))
        return 0;
    if (t == 1) {
        uint32_t n = e[1];
        if (n < 1 || n > 5)
            return 0;
        for (uint32_t k = 0; k < n; k++)
            if (e[3 + 3 * k] & 0x80)
                return 0;
    }
    if (t == 2 && e[2] >= 64 && e[2] != NO_CARD)
        return 0;
    return 1;
}

static void apply_entry(const uint8_t *e, int idx)
{
    switch (e[0]) {
    case 1: {
        uint32_t w = HR_BASE + hr_work(idx), s = HR_BASE + hr_shadow(idx);
        for (uint32_t k = 0; k < e[1]; k++) {
            uint32_t off = e[2 + 3 * k] | e[3 + 3 * k] << 8;
            hw_wr8(w + off, e[4 + 3 * k]);
            hw_wr8(s + off, e[4 + 3 * k]);
        }
        break;
    }
    case 2: selection = e[2]; break;
    case 3: hr_wr(hr_label(idx), e + 2, 16); break;
    case 4: img[idx].flags = e[2] & 1; break;
    }
}

/* one entry of idx's log at the load: applied if valid (the per-entry work of the load's log loop); crc from the
   SPI master's CRC unit, which saw the entry's bytes 00-1B on their way in */
void log_entry(const uint8_t *e, int idx, uint32_t crc)
{
    if (entry_valid(e, idx, crc))
        apply_entry(e, idx);
}

/* ---------------------------------------------------------------- the load */

static void scan_headers(void)
{
    uint32_t top = 0;
    next_seq = 1;
    newest = NSLOTS - 1;
    for (int s = 0; s < NSLOTS; s++) {
        if (!(s & 15))
            look();                      /* every 16 headers */
        fl_read(slot_addr(s), pg, SIG_OFF + SIG_LEN);
        int c = header_class(pg);
        slots[s].state = c;
        if (c == SL_VALID) {
            uint32_t seq = get32(pg + 0x0C);
            slots[s].seq = seq;
            slots[s].idx = id_to_idx(pg[0x0A] | pg[0x0B] << 8);
            if (seq >= top) {
                top = seq;
                newest = s;
                next_seq = seq + 1;
            }
        }
    }
}

/* the log of idx's record in slot s, in order; the append point at the first place whose taken mark reads FFH (the
   scan stops there: docs/system.md 7.4.1 [D]; a marked place is skipped for good by the reader and the writer, valid or not) */
void read_log(int idx, int s)
{
    uint8_t e[ENTRY_SIZE];
    uint32_t i;
    fl_read_begin(slot_addr(s) + 0x100);
    for (i = 0; i < LOG_ENTRIES; i++) {
        int k;
        if (!(i & (LOOK_STEP / ENTRY_SIZE - 1)))
            look();                      /* every 4 KiB of the log */
        hw_wr32(R_CRC, 0);
        for (k = 0; k < 0x1C; k++)
            e[k] = fl_next();
        uint32_t crc = hw_rd32(R_CRC);
        for (; k < ENTRY_SIZE; k++)
            e[k] = fl_next();
        if (e[ENTRY_MARK] == 0xFF)
            break;                       /* the first place whose mark is blank ends the log [D]; a
                                            marked place that is not valid (a cut entry) is passed over */
        log_entry(e, idx, crc);
    }
    fl_read_end();
    img[idx].append = i;
}

/* R-counted: the newest valid record of idx whose data CRC passes, with its log; 0 if there is none */
static int load_id(int idx)
{
    for (;;) {
        int best = -1;
        for (int s = 0; s < NSLOTS; s++)
            if (slots[s].state == SL_VALID && slots[s].idx == idx && (best < 0 || slots[s].seq > slots[best].seq))
                best = s;
        if (best < 0)
            return 0;
        fl_read(slot_addr(best), pg, HDR_SIZE);
        uint32_t dcrc = get32(pg + 0x14);
        img[idx].flags = pg[9] & 1;
        hr_wr(hr_label(idx), pg + 0x18, 16);
        fl_read_begin(slot_addr(best) + 0x8000);
        for (uint32_t k = 0; k < IMAGE_SIZE; k += LOOK_STEP) {
            look();                      /* the look every 4 KiB */
            fl_stream_hr2(hr_work(idx) + k, hr_shadow(idx) + k, LOOK_STEP);
        }
        uint32_t crc = hw_rd32(R_CRC);
        fl_read_end();
        if (crc == dcrc) {
            if (idx == IDX_TONE)         /* the header's selection only from a record that counts */
                selection = pg[0x28] < 64 ? pg[0x28] : NO_CARD;
            slots[best].state = SL_COUNTED;
            img[idx].slot = best;
            read_log(idx, best);
            return 1;
        }
        slots[best].state = SL_OLD;       /* its data fail: erased after the ids' repair */
    }
}

/* [D] slot s erased and signed: a slot is clean exactly when it holds the signature and nothing
   was programmed into it since. The signature cancelled first (16 x 00H, read back; `cancelled`: it is, by a record
   of this slot), so no erase starts over a signature and a cut erase never leaves one standing [O: the judge's rule
   S6 ERASE-CANCEL]; the erase waited for (the signature's program waits for it, 3 s at most); the signature after
   it, read back. A failure leaves the slot garbage: the next boot repairs it */
static int erase_sign(int s, int cancelled)
{
    uint32_t a = slot_addr(s);
    int r;
    slots[s].state = SL_GARBAGE;
    if (!cancelled) {
        memset(pg, 0, SIG_LEN);
        if ((r = fl_program(a + SIG_OFF, pg, SIG_LEN)) != FL_OK)
            return r;
    }
    if ((r = fl_erase(a)) != FL_OK)
        return r;
    memcpy(pg, sig, SIG_LEN);
    if ((r = fl_program(a + SIG_OFF, pg, SIG_LEN)) != FL_OK)   /* its ready wait is the erase's end */
        return r;
    slots[s].state = SL_CLEAN;
    return FL_OK;
}

/* the boot's repair of the slots: every slot that is neither counted nor clean (a cut record, a cut erase, garbage,
   a blank slot without the signature: all 80 on a new flash; `old`: the valid headers that do not count, outdated
   or with data that fail) erased and signed, before "loaded" (no repair behind it); a failure is left for the next
   power-on. The valid headers come after the ids' repair: a cut erase of one may leave its data passing again (a
   page erased back to FFH), and then a record of its id with a higher number must exist already */
static int to_repair(int s, int old)
{
    uint8_t st = slots[s].state;
    return old ? st == SL_VALID || st == SL_OLD : st == SL_GARBAGE;
}

/* PROGRESS during it [D: 7.4.2 "What the user sees"]: more than 2 slots: 20H + the slots
   still to do (this one included) in steps of 3, rounded up (80: 3BH ... 1-3: 21H); 1 or 2: 14H, "working" */
static void repair_slots(int old)
{
    uint32_t left = 0, q = 0, m = 0;     /* q = ⌈left / 3⌉, m = left mod 3: counted, no divide (RV32IC has none) */
    for (int s = 0; s < NSLOTS; s++)
        if (to_repair(s, old)) {
            left++;
            q += m == 0;
            m = m == 2 ? 0 : m + 1;
        }
    int count = left > 2;
    if (left && !count)
        progress(0x14);
    for (int s = 0; s < NSLOTS; s++)
        if (to_repair(s, old)) {
            if (count)
                progress(0x20 + q);
            erase_sign(s, 0);
            q -= m == 1;
            m = m == 0 ? 2 : m - 1;
        }
}

void mount(void)
{
    if (selection == NO_CARD) {
        hw_wr32(R_CARD_REG, 0);
        return;
    }
    hw_wr32(R_CARD_BASE, selection);
    hw_wr32(R_CARD_REG, CARD_MOUNTED | (img[selection].flags & 1));
}

/* 7.4.2 "The boot" step 3 */
void store_load(void)
{
    int dirty = 0;
    scan_headers();
    for (int idx = 0; idx < NIDS; idx++) {
        img[idx].slot = 0xFF;
        progress(idx == IDX_TONE ? 0xC0 : 0x40 + idx);
        load_id(idx);
    }
    if (img[IDX_TONE].slot == 0xFF && selection == NO_CARD)
        selection = 0;                   /* the default selection: card 0 (7.4.1) */
    for (int s = 0; s < NSLOTS; s++)
        dirty |= slots[s].state != SL_COUNTED && slots[s].state != SL_CLEAN;
    if (dirty)                           /* the format (no valid header: 7.4.1) or the repair */
        repair_slots(0);
    for (int idx = 0; idx < NIDS; idx++) {
        if (img[idx].slot != 0xFF)
            continue;
        progress(idx == IDX_TONE ? 0xC1 : 0x80 + idx);   /* the repair (and the format): the default image as a
                                                            record */
        hr_fill_ff(hr_work(idx), IMAGE_SIZE);
        hr_fill_ff(hr_shadow(idx), IMAGE_SIZE);
        set_default_label(idx);
        img[idx].flags = 1;
        img[idx].append = 0;
        write_record(idx, SRC_FF);
    }
    if (dirty)                           /* the valid headers that do not count: after the ids' records */
        repair_slots(1);
    mount();
}

/* ---------------------------------------------------------------- writing */

/* the first clean slot round-robin from the one after the newest record, its signature read again [D]
   (a slot that read clean at the boot and not now is left for the next boot's repair); with none clean, a slot
   that is not counted is erased and signed first (it holds nothing that counts). -1: none; *r FL_ABORT: the
   power-fail input stopped it */
static int next_clean(int *r)
{
    for (int pass = 0; pass < 2; pass++) {
        int s = newest;
        for (int k = 0; k < NSLOTS; k++) {
            if (++s == NSLOTS)
                s = 0;
            if (slots[s].state == SL_CLEAN) {
                fl_read(slot_addr(s), pg, SIG_OFF + SIG_LEN);
                if (header_class(pg) == SL_CLEAN)
                    return s;
                slots[s].state = SL_GARBAGE;
            } else if (pass && slots[s].state != SL_COUNTED) {
                *r = erase_sign(s, 0);
                if (*r == FL_OK)
                    return s;
                if (*r == FL_ABORT)
                    return -1;
            }
        }
    }
    *r = FL_FAIL;
    return -1;
}

static void fill_page(uint32_t src, uint32_t off)
{
    if (src == SRC_FF)
        memset(pg, 0xFF, 256);
    else
        hr_rd(src + off, pg, 256);
}

/* one record into clean slot s [D]: the signature cancelled (16 x 00H: the slot is no longer clean), the
   data pages, then the header (R-commit). A page or the header failing its read back fails the slot (Tries) */
static int program_record(int s, int idx, uint32_t seq, uint32_t src)
{
    uint32_t a = slot_addr(s), dcrc, i;
    int r;
    slots[s].state = SL_GARBAGE;
    memset(pg, 0, SIG_LEN);
    if ((r = fl_program(a + SIG_OFF, pg, SIG_LEN)) != FL_OK)
        return r;
    hw_wr32(R_CRC, 0);                   /* the data CRC first: the read backs feed the CRC unit too */
    for (i = 0; i < IMAGE_SIZE; i += 4) {
        if (!(i & (LOOK_STEP - 1)))
            look();                      /* the look every 4 KiB */
        hw_wr32(R_CRC_IN32, src == SRC_FF ? 0xFFFFFFFFu : hw_rd32(HR_BASE + src + i));
    }
    dcrc = hw_rd32(R_CRC);
    for (i = 0; i < IMAGE_SIZE; i += 256) {
        fill_page(src, i);
        if ((r = fl_program(a + 0x8000 + i, pg, 256)) != FL_OK)
            return r;
    }
    memset(pg, 0, HDR_SIZE);
    memcpy(pg, magic, 8);
    pg[0x08] = 1;
    pg[0x09] = img[idx].flags & 1;
    pg[0x0A] = idx == IDX_TONE ? 0xFF : idx;
    pg[0x0B] = idx == IDX_TONE ? 0xFF : 0;
    put32(pg + 0x0C, seq);
    put32(pg + 0x10, IMAGE_SIZE);
    put32(pg + 0x14, dcrc);
    hr_rd(hr_label(idx), pg + 0x18, 16);
    pg[0x28] = idx == IDX_TONE ? selection : 0xFF;
    put32(pg + 0x2C, crc_buf(pg, 0x2C));
    return fl_program(a, pg, HDR_SIZE);
}

/* a record of idx from src (a HyperRAM image or SRC_FF), three slots at most (Tries); erase after */
int write_record(int idx, uint32_t src)
{
    if (failure)
        return FL_FAIL;
    for (int tries = 0; tries < 3; tries++) {
        int r = FL_OK;
        int s = next_clean(&r);
        if (s < 0) {
            if (r == FL_ABORT)
                return r;
            break;
        }
        r = program_record(s, idx, next_seq++, src);   /* R-sequence: a failed record's number is used up */
        if (r == FL_OK) {
            int old = img[idx].slot;
            slots[s].state = SL_COUNTED;
            slots[s].idx = idx;
            slots[s].seq = next_seq - 1;
            img[idx].slot = s;
            img[idx].append = 0;
            newest = s;
            if (old != 0xFF)             /* R-erase-after, then signed (its signature was cancelled by its record) */
                erase_sign(old, 1);
            return FL_OK;
        }
        slots[s].state = SL_GARBAGE;     /* left for the next boot's repair */
        if (r == FL_ABORT)
            return r;
    }
    failure = 1;
    set_status(ST_FAILURE, 0);
    return FL_FAIL;
}

/* pg[0..27] into idx's log: FL_OK, 1 (written, and it took the last place: the log is full), FL_FAIL (not written:
   the log is full), FL_ABORT */
int append_entry(int idx)
{
    uint32_t a = img[idx].append;
    if (failure || a >= LOG_ENTRIES)
        return FL_FAIL;
    uint32_t at = slot_addr(img[idx].slot) + 0x100 + a * ENTRY_SIZE;
    uint8_t body[ENTRY_SIZE];
    pg[ENTRY_MARK] = 0;
    make_entry_crc(pg);
    /* [D] the taken mark first, alone, read back: from here the place is taken whatever the
       rest of the entry does (a cut body fails its CRC and is skipped; a cut mark reads 00H-ish: taken, or FFH: the
       next entry programs 00H over it again, the one value a byte may take twice); then the rest, the mark's byte
       sent as FFH (left as it is: no byte of the entry is programmed twice) */
    int r = fl_program(at + ENTRY_MARK, pg + ENTRY_MARK, 1);
    if (r == FL_OK) {
        img[idx].append = a + 1;         /* the place is taken: a failure behind it does not give it back */
        memcpy(body, pg, ENTRY_SIZE);
        body[ENTRY_MARK] = 0xFF;
        r = fl_program_want(at, body, pg, ENTRY_SIZE);
    }
    if (r == FL_ABORT)
        return r;
    if (r != FL_OK) {
        img[idx].append = LOG_ENTRIES;
        return FL_FAIL;
    }
    img[idx].append = ++a;
    return a == LOG_ENTRIES ? 1 : FL_OK;
}

/* a selection entry in the tone RAM's log; a full log: a tone RAM record from its shadow with the selection in its
   header (the tone RAM's own pending change stays pending) */
int select_entry(uint8_t card)
{
    uint8_t old = selection;
    memset(pg, 0, ENTRY_SIZE);
    pg[0] = 2;
    pg[2] = card;
    int r = append_entry(IDX_TONE);
    if (r == FL_ABORT) {
        selection = old;
        return r;
    }
    selection = card;
    if (r == FL_OK)
        return r;
    int written = r == 1;
    r = write_record(IDX_TONE, hr_shadow(IDX_TONE));
    if (r != FL_OK && !written)
        selection = old;
    return written ? FL_OK : r;
}
