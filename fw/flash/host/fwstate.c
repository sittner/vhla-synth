/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * fwstate.c: the program's state at a power-on, on the host. The program's objects are linked into one relocatable
 * object whose .data and .bss are renamed fwdata and fwbss (Makefile, checked by host/fwstate-check.sh: no other
 * writable section), so the linker's __start_ / __stop_ symbols bound every static of the program. A power-on
 * copies the initial .data back and clears .bss: the program starts as from its block RAM, whatever a cut left.
 */
#include <string.h>
#include "hwsim.h"

extern char __start_fwdata[], __stop_fwdata[], __start_fwbss[], __stop_fwbss[];
static char init[4096];
static int saved;

void fw_state_reset(void)
{
    size_t n = (size_t)(__stop_fwdata - __start_fwdata);
    if (!saved) {
        if (n > sizeof init)
            __builtin_trap();
        memcpy(init, __start_fwdata, n);
        saved = 1;
    } else
        memcpy(__start_fwdata, init, n);
    memset(__start_fwbss, 0, (size_t)(__stop_fwbss - __start_fwbss));
}
