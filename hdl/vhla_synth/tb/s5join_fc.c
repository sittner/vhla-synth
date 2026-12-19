/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/* s5join_fc.c: the flash CPU's test program for the joined bench's second run (hdl/vhla_synth/tb/tb_s5join.vhd, run
 * "j2"; hdl/vhla_synth/README.md 7.6). SIMULATION ONLY, never in a bitstream (the instrument's program is
 * fw/flash). Built by hdl/vhla_synth/tools/s5join.py with fw/flash's crt0.S, link.ld and hw.h (not changed).
 * What it does: PROGRESS 01; the main CPU's program (tb/s5join_main.asm, its bytes in s5join_main.h, generated) into
 * the mask ROM through the core's second port while the boot ROM runs; the HyperRAM's ready; PROGRESS FF, RESULT 0,
 * "loaded"; then it waits for the end of boot mode (done), sets the failure state (the MIDI LED's blink) and, with
 * LOAD = 1, keeps the HyperRAM's third port busy without end: a two-word write (one 15-clock transaction) and a
 * two-word read (two single reads) by turns, at 300000H on (no image there), the worst load part B measured for the
 * CPU's read (hdl/hyperram/README.md 3.6: 63 clocks, 3 wait states). LOAD = 0: idle after done. */
#include "hw.h"
#include "s5join_main.h"

#ifndef LOAD
#define LOAD 1
#endif

int main(void)
{
    uint32_t k, i = 0;
    hw_wr32(R_CH_PROGRESS, 0x01);
    for (k = 0; k < MAIN_LEN; k++)
        hw_wr8(MROM_BASE + k, MAIN[k]);
    while (!(hw_rd32(R_HR_STAT) & 1))
        ;
    hw_wr32(R_CH_PROGRESS, 0xFF);
    hw_wr32(R_CH_RESULT, 0);
    hw_wr32(R_CH_STATUS, ST_LOADED);
    while (hw_rd32(R_MAIN) & MAIN_BOOTMODE)
        ;
    hw_wr32(R_CH_STATUS, ST_LOADED | ST_FAILURE);
    for (;;) {
        if (LOAD) {
            hw_wr32(HR_BASE + 0x300000 + (i & 0xFFC), i);
            i += (hw_rd32(HR_BASE + 0x300800 + (i & 0x7FC)) & 0xF0) | 4;
        }
    }
}
