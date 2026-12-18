/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * util.c: what a freestanding build needs (the compilers may call memcpy / memset for structure copies) and the
 * CRC32 unit over a buffer.
 */
#include "fcpu.h"

#ifndef FCPU_HOST
void *memcpy(void *d, const void *s, unsigned long n)
{
    uint8_t *p = d;
    const uint8_t *q = s;
    while (n--)
        *p++ = *q++;
    return d;
}

void *memset(void *d, int c, unsigned long n)
{
    uint8_t *p = d;
    while (n--)
        *p++ = c;
    return d;
}

int memcmp(const void *a, const void *b, unsigned long n)
{
    const uint8_t *p = a, *q = b;
    for (; n--; p++, q++)
        if (*p != *q)
            return *p - *q;
    return 0;
}
#endif

uint32_t crc_buf(const uint8_t *p, uint32_t n)
{
    hw_wr32(R_CRC, 0);
    for (uint32_t i = 0; i < n; i += 4)
        hw_wr32(R_CRC_IN32, get32(p + i));
    return hw_rd32(R_CRC);
}

#ifndef FCPU_HOST
/* the multiply the compilers may call on RV32I (clang -Os turns d * 10 into a call); no libgcc / compiler-rt is
   linked, so the one helper is here (--gc-sections drops it where nothing calls it) */
unsigned int __mulsi3(unsigned int a, unsigned int b);
unsigned int __mulsi3(unsigned int a, unsigned int b)
{
    unsigned int r = 0;
    for (; b; b >>= 1, a <<= 1)
        if (b & 1)
            r += a;
    return r;
}
#endif
