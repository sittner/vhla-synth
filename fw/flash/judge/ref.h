/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * ref.h: the reference reader (fw/flash/README.md "The judge"): what the boot's load gives from the flash alone,
 * written from docs/system.md 7.4.1's tables a second time. It includes nothing of fw/flash: the layout, the header,
 * the entry and their validity are taken from the text, not from store.c.
 */
#ifndef REF_H
#define REF_H

#include <stdint.h>

#define REF_FLASH_SIZE  0x800000u
#define REF_STORE       0x300000u   /* slot n at 300000 + n x 10000H */
#define REF_NSLOTS      80
#define REF_SLOT        0x10000u
#define REF_IMG         0x8000u     /* the image at +8000 */
#define REF_LOG         0x100u      /* the log at +0100, 1 016 entries of 32 bytes */
#define REF_NENTRIES    1016
#define REF_NIDS        65          /* the index: 0-63 the cards, 64 the tone RAM (id FFFFH) */
#define REF_TONE        64

/* the clean-erase signature [D: docs/system.md 7.4.2 "A clean slot"]: 16 bytes at +0030 */
#define REF_SIG_OFF     0x30
#define REF_SIG_LEN     16
extern const uint8_t ref_sig[REF_SIG_LEN];

enum { REF_BLANK, REF_VALID, REF_GARBAGE };
enum { REF_SIG_OTHER, REF_SIG_VALID, REF_SIG_CANCELLED };   /* the signature's bytes: the signature, 16 x 00H, other */

struct ref_slot {
    int cls;                        /* REF_BLANK (48 header bytes FFH), REF_VALID, REF_GARBAGE */
    int sig;                        /* REF_SIG_*; a slot is clean when it is REF_BLANK with REF_SIG_VALID */
    int idx;                        /* a valid header's id as an index */
    uint32_t seq;
    int data_ok;                    /* a valid header's data CRC passes (computed only when asked) */
};

struct ref_id {
    int slot;                       /* the counted record's slot, -1 none */
    uint32_t seq;
    uint8_t flags;                  /* bit 0 writable: the header's, then the last flags entry */
    uint8_t label[16];              /* the header's, then the last label entry */
    int append;                     /* the first blank entry's place (REF_NENTRIES: the log is full) */
};

struct ref_view {
    struct ref_slot slot[REF_NSLOTS];
    struct ref_id id[REF_NIDS];
    int selection;                  /* the counted tone RAM record's (header, then the last selection entry):
                                       00-3FH or FFH; -1 when the tone RAM has no counted record */
    int any_valid;                  /* a valid header somewhere in the store */
    int nvalid[REF_NIDS];           /* valid headers per id */
};

/* the view of the whole store; only >= 0: the counted record of that index alone (the others' slot -1); only -2:
   the slots' classes alone (no record counted) */
void ref_read(const uint8_t *flash, struct ref_view *v, int only);
/* the image of index idx as the load gives it (the counted record, its log's deltas applied); 0: no record */
int  ref_image(const uint8_t *flash, const struct ref_view *v, int idx, uint8_t *img);
/* one log entry's class in the log of index idx: 0 blank, 1 valid, 2 garbage */
int  ref_entry_class(const uint8_t *e, int idx);
uint32_t ref_crc32(const uint8_t *p, uint32_t n);
/* the signature bytes of the slot at sl: REF_SIG_* */
int  ref_sig_class(const uint8_t *sl);

#endif
