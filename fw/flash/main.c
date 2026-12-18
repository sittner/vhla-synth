/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * main.c: the flash CPU's job loop (docs/system.md 7.4.2, R-queue): the power-fail save first, then a command, then
 * the saves. One job at a time; a flash operation once started runs to its end (flash.c).
 */
#include "fcpu.h"

uint32_t status_bits;

void set_status(uint32_t set, uint32_t clear)
{
    status_bits = (status_bits | set) & ~clear & ~ST_LOADER;
    hw_wr32(R_CH_STATUS, status_bits | (set & ST_LOADER));   /* "loader requested": set by a 1, cleared by its reader */
}

void progress(uint32_t v)
{
    hw_wr32(R_CH_PROGRESS, v);
    look();                              /* the boot follows the input at every step (7.4.2 "Low at power-on") */
}

/* the main CPU into the boot ROM without a power-on (the power-fail save's step 4, LOADER): the boot ROM decides by
   RESULT again (fw/boot/boot.asm, 0 done, 3-7 the loader, else fail), so RESULT holds the boot's code first, not the
   last command's (docs/system.md 7.4.2 "The power-fail input") */
void main_restart(void)
{
    hw_wr32(R_CH_RESULT, boot_code);
    hw_wr32(R_MAIN, MAIN_REBOOT);
}

void fcpu_step(void)
{
    if (pf_check()) {
        pf_save();
        return;
    }
    cmd_poll();
    save_poll();
#ifdef FCPU_HOST
    {
        uint32_t save_due(void);
        sim_idle(save_due());
    }
#endif
}

#ifndef FCPU_HOST
#ifndef FCPU_BENCH
int main(void)
{
    fcpu_boot();
    for (;;)
        fcpu_step();
}
#endif
#endif
