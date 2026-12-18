/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * refcli.c: the reference reader as a command (fcpu-ref), so a host tool (mkflash.py's check, the loader's host
 * script) reads a flash image without a second definition of the store.
 *
 *   fcpu-ref FLASH.bin                  the load view as text: one line per id (slot, number, flags, label, log fill)
 *   fcpu-ref FLASH.bin --image ID FILE  the image of ID (0-63, or ffff for the tone RAM) as the load gives it
 *   fcpu-ref FLASH.bin --slots          one line per slot: by the header and the clean-erase signature at
 *                                       +0030 [D]: clean (blank header, the signature, nothing else
 *                                       programmed) / clean-bits (the signature over bits: never written so) /
 *                                       opened (the signature cancelled to 00H, nothing else: a record cut before
 *                                       its first page) / opened-bits (cancelled, bits behind: a record cut in its
 *                                       pages or header) / blank (every byte FFH: no signature, the boot repairs
 *                                       it) / blank-header-bits (no signature, bits remain behind the blank
 *                                       header) / valid / garbage, counted or not, the log's entries, and for the
 *                                       states with bits their kind (the power-cut campaign classifies real cut residues read back
 *                                       over JTAG with it: a raw 8 MiB image of the flash)
 *
 * The exit status is 0 when the store has a valid header, 1 when the load would format it, 2 on a usage error or
 * a file that is not a whole 8 MiB image (with a message).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ref.h"

static uint8_t flash[REF_FLASH_SIZE], img[REF_IMG];
static struct ref_view v;

static int all(const uint8_t *p, uint32_t n, uint8_t b)
{
    for (uint32_t i = 0; i < n; i++)
        if (p[i] != b)
            return 0;
    return 1;
}

/* the slot's first n bytes FFH but for the signature's place */
static int ff_but_sig(const uint8_t *sl, uint32_t n)
{
    return all(sl, REF_SIG_OFF, 0xFF) && all(sl + REF_SIG_OFF + REF_SIG_LEN, n - REF_SIG_OFF - REF_SIG_LEN, 0xFF);
}

/* the kind of a garbage slot (or of a blank header over bits), from its pages: the names of host/residues.c and
   of 7.4.1's cut cases */
static const char *kind(const uint8_t *sl)
{
    int ff = 0, z = 0, other = 0;
    for (int p = 0; p < 256; p++) {
        if (all(sl + p * 256, 256, 0xFF))
            ff++;
        else if (all(sl + p * 256, 256, 0x00))
            z++;
        else
            other++;
    }
    int magic = !memcmp(sl, "D550SLOT", 8);
    int img_ff = 0;
    for (int p = 128; p < 256; p++)
        img_ff += all(sl + p * 256, 256, 0xFF);
    if (all(sl, 48, 0xFF)) {                 /* a blank header */
        if (img_ff < 128 && all(sl + 0x100, REF_IMG - 0x100, 0xFF) && ff_but_sig(sl, 256))
            return img_ff ? "data pages without a header (a record cut before its header)"
                          : "data without a header (a record cut at its header)";
        return "bits under a blank header (an erase residue: some pages / a few bits)";
    }
    if (z > 0)
        return "pages of 00 (an erase cut while pre-programming)";
    if (magic && !all(sl + 0x20, 16, 0xFF) && ff < 200)
        return ff > 2 ? "a header over pages erased (an erase cut: some pages erased)"
                      : "a header failing its CRC (a header program cut: part of its bits)";
    if (magic)
        return "a header partly programmed (a header program cut)";
    if (other > 128)
        return "bits all over (an erase cut: random, or a header program cut over its data)";
    return "a foreign header";
}

int main(int argc, char **argv)
{
    int slots = argc == 3 && !strcmp(argv[2], "--slots");
    if (argc != 2 && !slots && !(argc == 5 && !strcmp(argv[2], "--image"))) {
        fprintf(stderr, "usage: fcpu-ref FLASH.bin [--image ID FILE | --slots]\n");
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 2;
    }
    memset(flash, 0xFF, sizeof flash);
    size_t n = fread(flash, 1, sizeof flash, f);
    fclose(f);
    if (n < REF_STORE + REF_NSLOTS * REF_SLOT) {
        fprintf(stderr, "%s: %zu bytes, the store ends at %X\n", argv[1], n, REF_STORE + REF_NSLOTS * REF_SLOT);
        return 2;
    }
    ref_read(flash, &v, -1);
    if (slots) {
        for (int s = 0; s < REF_NSLOTS; s++) {
            const uint8_t *sl = flash + REF_STORE + s * REF_SLOT;
            const struct ref_slot *r = &v.slot[s];
            printf("slot %2d  %06X  ", s, REF_STORE + s * REF_SLOT);
            if (r->cls == REF_BLANK) {
                /* by the signature; bits behind a blank header are their own state, so a reader that splits at
                   the first word does not count the slot as clean or blank */
                const char *w = r->sig == REF_SIG_VALID ? "clean" : r->sig == REF_SIG_CANCELLED ? "opened" : "blank";
                if (ff_but_sig(sl, REF_SLOT))
                    printf("%s\n", w);
                else
                    printf("%s-%s: %s\n", w, r->sig == REF_SIG_OTHER ? "header-bits" : "bits", kind(sl));
                continue;
            }
            if (r->cls == REF_GARBAGE) {
                printf("garbage: %s\n", kind(sl));
                continue;
            }
            int counted = v.id[r->idx].slot == s, ok = 0, bad = 0, blankn = 0;
            for (int k = 0; k < REF_NENTRIES; k++) {
                int c = ref_entry_class(sl + REF_LOG + 32 * k, r->idx);
                ok += c == 1, bad += c == 2, blankn += c == 0;
            }
            if (r->idx == REF_TONE)
                printf("valid    tone  number %08X  %s", r->seq, counted ? "counted" : "not counted");
            else
                printf("valid    id %2d number %08X  %s", r->idx, r->seq, counted ? "counted" : "not counted");
            if (!counted && r->data_ok < 0)
                printf(" (its data fail their CRC)");
            printf("  log: %d valid, %d failing (a cut entry program), %d blank\n", ok, bad, blankn);
        }
        return v.any_valid ? 0 : 1;
    }
    if (argc == 5) {
        long id = strtol(argv[3], NULL, 16);
        int idx = id == 0xFFFF ? REF_TONE : (id >= 0 && id < 64) ? (int)id : -1;
        if (idx < 0) {
            fprintf(stderr, "ID: 0-3f or ffff\n");
            return 2;
        }
        if (!ref_image(flash, &v, idx, img)) {
            fprintf(stderr, "id %lx: no counted record\n", id);
            return 1;
        }
        FILE *o = fopen(argv[4], "wb");
        if (!o || fwrite(img, 1, REF_IMG, o) != REF_IMG) {
            perror(argv[4]);
            return 2;
        }
        fclose(o);
        return 0;
    }
    if (!v.any_valid) {
        printf("no valid header: the load formats the store\n");
        return 1;
    }
    printf("selection %s", v.selection < 0 ? "none (no tone RAM record)" : "");
    if (v.selection >= 0)
        printf(v.selection == 0xFF ? "FF (no card)" : "%02X", v.selection);
    printf("\n");
    for (int i = 0; i < REF_NIDS; i++) {
        const struct ref_id *d = &v.id[i];
        if (i == REF_TONE)
            printf("tone ");
        else
            printf("%4d ", i);
        if (d->slot < 0) {
            printf("no record\n");
            continue;
        }
        printf("slot %2d  number %08X  %s  '%.16s'  log %4d / %d\n", d->slot, d->seq, d->flags & 1 ? "w " : "ro",
               d->label, d->append, REF_NENTRIES);
    }
    return 0;
}
