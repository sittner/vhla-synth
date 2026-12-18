/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * ref.c: the reference reader of docs/system.md 7.4.1, written from its tables (not from store.c):
 *
 *   header, 48 bytes at the slot's +0000, little endian: 00 magic "D550SLOT", 08 format 01H, 09 flags (bit 0
 *   writable), 0A id (FFFFH tone RAM, 0000-003FH cards), 0C sequence number, 10 data length 00008000H, 14 data CRC32
 *   over +8000-FFFF, 18 label (16), 28 the tone RAM record's selection (00-3FH, FFH none), 2C header CRC32 over 00-2B.
 *   Valid: magic, format, length and header CRC match and the id is one of the 65 [D]; blank: the 48
 *   bytes all FFH; else garbage.
 *
 *   entry, 32 bytes from +0100 in order: 00 type (01 delta, 02 selection only in the tone RAM's log, 03 label and 04
 *   flags only in a card's), 01 n (a delta: 1-5), 02 the pairs (offset 16 bits with bit 15 = 0, value) / the card
 *   index (00-3FH or FFH; a value outside both: invalid [D]; the header's selection byte outside both reads FFH) / the 16 characters / the flags, 1C CRC32
 *   over 00-1B. Byte 1B is the taken mark [D]: 00H in every entry, programmed alone before the
 *   rest. Blank: the mark reads FFH; the scan stops at the first blank place (the append point); a marked place that
 *   is not valid (a cut entry) is skipped, and a marked place whose entry is valid counts (its body completed).
 *
 *   the clean-erase signature [D]: 16 bytes at +0030-003F, A7 3C 59 E2 1B C6 74 8D 36 D9 62 B5 0E F1 4A
 *   9B; a slot is clean when its header is blank and these bytes are the signature; a record cancels it (16 x 00H)
 *   before its pages.
 *
 *   which record counts: per id the valid header with the highest sequence number whose data CRC passes; on a
 *   mismatch the next older. The load applies the counted record's log in order: every valid delta, the last
 *   selection, label and flags entry each override the header's field.
 */
#include <string.h>
#include "ref.h"

static uint32_t table[256];

uint32_t ref_crc32(const uint8_t *p, uint32_t n)
{
    if (!table[1])
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t c = i;
            for (int k = 0; k < 8; k++)
                c = c & 1 ? 0xEDB88320u ^ c >> 1 : c >> 1;
            table[i] = c;
        }
    uint32_t c = 0xFFFFFFFFu;
    while (n--)
        c = table[(c ^ *p++) & 0xFF] ^ c >> 8;
    return ~c;
}

static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

static int blank(const uint8_t *p, int n)
{
    for (int i = 0; i < n; i++)
        if (p[i] != 0xFF)
            return 0;
    return 1;
}

const uint8_t ref_sig[REF_SIG_LEN] = { 0xA7, 0x3C, 0x59, 0xE2, 0x1B, 0xC6, 0x74, 0x8D,
                                       0x36, 0xD9, 0x62, 0xB5, 0x0E, 0xF1, 0x4A, 0x9B };

int ref_sig_class(const uint8_t *sl)
{
    if (!memcmp(sl + REF_SIG_OFF, ref_sig, REF_SIG_LEN))
        return REF_SIG_VALID;
    for (int i = 0; i < REF_SIG_LEN; i++)
        if (sl[REF_SIG_OFF + i])
            return REF_SIG_OTHER;
    return REF_SIG_CANCELLED;
}

static const uint8_t *slot_at(const uint8_t *flash, int s) { return flash + REF_STORE + (uint32_t)s * REF_SLOT; }

int ref_entry_class(const uint8_t *e, int idx)
{
    if (e[0x1B] == 0xFF)
        return 0;                   /* the taken mark blank: the place is blank, the log ends here */
    int t = e[0];
    int tone = idx == REF_TONE;
    if (!(t == 1 || (t == 2 && tone) || ((t == 3 || t == 4) && !tone)))
        return 2;
    if (ref_crc32(e, 0x1C) != le32(e + 0x1C))
        return 2;
    if (t == 1) {
        if (e[1] < 1 || e[1] > 5)
            return 2;
        for (int k = 0; k < e[1]; k++)
            if (e[3 + 3 * k] & 0x80)
                return 2;
    }
    if (t == 2 && e[2] > 0x3F && e[2] != 0xFF)
        return 2;
    return 1;
}

/* the counted record's log: label, flags, selection, the append point (deltas: ref_image) */
static void read_log(const uint8_t *slot, int idx, struct ref_id *r, int *selection)
{
    int i;
    for (i = 0; i < REF_NENTRIES; i++) {
        const uint8_t *e = slot + REF_LOG + 32 * i;
        int c = ref_entry_class(e, idx);
        if (c == 0)
            break;
        if (c == 2)
            continue;
        if (e[0] == 2)
            *selection = e[2];
        else if (e[0] == 3)
            memcpy(r->label, e + 2, 16);
        else if (e[0] == 4)
            r->flags = e[2] & 1;
    }
    r->append = i;
}

void ref_read(const uint8_t *flash, struct ref_view *v, int only)
{
    memset(v, 0, sizeof *v);
    v->selection = -1;
    for (int s = 0; s < REF_NSLOTS; s++) {
        const uint8_t *h = slot_at(flash, s);
        struct ref_slot *sl = &v->slot[s];
        uint32_t id = h[0x0A] | h[0x0B] << 8;
        sl->sig = ref_sig_class(h);
        if (blank(h, 48))
            sl->cls = REF_BLANK;
        else if (memcmp(h, "D550SLOT", 8) || h[8] != 1 || le32(h + 0x10) != REF_IMG
                 || ref_crc32(h, 0x2C) != le32(h + 0x2C) || !(id == 0xFFFF || id < 64))
            sl->cls = REF_GARBAGE;
        else {
            sl->cls = REF_VALID;
            sl->idx = id == 0xFFFF ? REF_TONE : (int)id;
            sl->seq = le32(h + 0x0C);
            v->any_valid = 1;
            v->nvalid[sl->idx]++;
        }
    }
    for (int idx = 0; idx < REF_NIDS; idx++) {
        struct ref_id *r = &v->id[idx];
        r->slot = -1;
        if (only == -2 || (only >= 0 && idx != only))
            continue;
        /* the valid headers of idx from the newest: the first whose data CRC passes counts */
        for (;;) {
            int best = -1;
            for (int s = 0; s < REF_NSLOTS; s++) {
                struct ref_slot *sl = &v->slot[s];
                if (sl->cls == REF_VALID && sl->idx == idx && sl->data_ok >= 0
                    && (best < 0 || sl->seq > v->slot[best].seq))
                    best = s;
            }
            if (best < 0)
                break;
            const uint8_t *h = slot_at(flash, best);
            if (ref_crc32(h + REF_IMG, REF_IMG) != le32(h + 0x14)) {
                v->slot[best].data_ok = -1;     /* the next older */
                continue;
            }
            v->slot[best].data_ok = 1;
            r->slot = best;
            r->seq = v->slot[best].seq;
            r->flags = h[9] & 1;
            memcpy(r->label, h + 0x18, 16);
            int sel = h[0x28] <= 0x3F ? h[0x28] : 0xFF;
            read_log(h, idx, r, &sel);
            if (idx == REF_TONE)
                v->selection = sel;
            break;
        }
    }
}

int ref_image(const uint8_t *flash, const struct ref_view *v, int idx, uint8_t *img)
{
    const struct ref_id *r = &v->id[idx];
    if (r->slot < 0)
        return 0;
    const uint8_t *s = slot_at(flash, r->slot);
    memcpy(img, s + REF_IMG, REF_IMG);
    for (int i = 0; i < r->append; i++) {
        const uint8_t *e = s + REF_LOG + 32 * i;
        if (ref_entry_class(e, idx) != 1 || e[0] != 1)
            continue;
        for (int k = 0; k < e[1]; k++)
            img[e[2 + 3 * k] | e[3 + 3 * k] << 8] = e[4 + 3 * k];
    }
    return 1;
}
