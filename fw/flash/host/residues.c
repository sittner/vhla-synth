/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The cut residues as data: per operation kind, the classes of what a power cut may leave in the operation that
   was running. Each class is a list of steps over the page (a program: its 256 bytes) or the sector (an erase: 64
   KiB). The classes below are model/nvsim's (the data sheets say nothing about a cut); the board's power-cut campaign adds the
   classes it measures on the real parts (a JTAG read back after real cuts, classified by fcpu-ref --slots) as further rows,
   and the runs are repeated. The judge cuts with every class of the kind (sim_nres). */
#include <string.h>
#include "hwsim.h"

enum { S_END, S_KEEP, S_ERASE, S_PROGRAM, S_TAKEN_RANDOM, S_ERASE_PAGES, S_PREPROG_PAGES, S_RANDOM, S_CLEAR_BITS };

struct rstep { int op; int n; };         /* n: the count of S_CLEAR_BITS */
struct rclass { int kind; const char *name; struct rstep step[4]; };

static const struct rclass classes[] = {
    /* a page program */
    { 1, "none",      { { S_KEEP, 0 } } },                              /* nothing of it */
    { 1, "part",      { { S_TAKEN_RANDOM, 0 } } },                      /* a random part of the bits it clears */
    { 1, "done",      { { S_PROGRAM, 0 } } },                           /* all of it */
    /* a sector erase */
    { 2, "unchanged", { { S_KEEP, 0 } } },
    { 2, "erased",    { { S_ERASE, 0 } } },
    { 2, "pages",     { { S_ERASE_PAGES, 0 } } },                       /* some pages erased, the others as they were */
    { 2, "preprog",   { { S_PREPROG_PAGES, 0 } } },                     /* pre-programmed to 00 page by page, some */
    { 2, "random",    { { S_RANDOM, 0 } } },                            /* every byte random */
    { 2, "fewbits",   { { S_ERASE, 0 }, { S_CLEAR_BITS, 8 } } },        /* erased but a few bits */
};
#define NCLASSES (int)(sizeof classes / sizeof classes[0])

static const struct rclass *nth(int kind, int res)
{
    int n = sim_nres(kind);
    res %= n;
    for (int i = 0; i < NCLASSES; i++)
        if (classes[i].kind == kind && res-- == 0)
            return &classes[i];
    return NULL;
}

int sim_nres(int kind)
{
    int n = 0;
    for (int i = 0; i < NCLASSES; i++)
        n += classes[i].kind == kind;
    return n;
}

const char *sim_res_name(int kind, int res)
{
    const struct rclass *c = nth(kind, res);
    return c ? c->name : "?";
}

/* apply class res of the operation's kind to the flash at base (len bytes); data: what a program writes */
void sim_residue_apply(int kind, int res, uint8_t *base, uint32_t len, const uint8_t *data, int bad)
{
    const struct rclass *c = nth(kind, res);
    for (const struct rstep *s = c->step; s->op != S_END; s++)
        switch (s->op) {
        case S_KEEP:
            break;
        case S_ERASE:
            memset(base, 0xFF, len);
            break;
        case S_PROGRAM:
            for (uint32_t i = 0; i < len && !bad; i++)
                base[i] &= data[i];
            break;
        case S_TAKEN_RANDOM:
            if (!bad)
                for (uint32_t i = 0; i < len; i++) {
                    uint8_t taken = base[i] & ~data[i];
                    base[i] &= ~(taken & (uint8_t)sim_rand());
                }
            break;
        case S_ERASE_PAGES:
            for (uint32_t p = 0; p < len / 256; p++)
                if (sim_rand() & 1)
                    memset(base + p * 256, 0xFF, 256);
            break;
        case S_PREPROG_PAGES:
            for (uint32_t p = 0; p < len / 256; p++)
                memset(base + p * 256, sim_rand() & 1 ? 0x00 : 0xFF, 256);
            break;
        case S_RANDOM:
            for (uint32_t i = 0; i < len; i++)
                base[i] = (uint8_t)sim_rand();
            break;
        case S_CLEAR_BITS:
            for (int k = 0; k < s->n; k++)
                base[sim_rand() % len] &= ~(1 << (sim_rand() & 7));
            break;
        }
}
