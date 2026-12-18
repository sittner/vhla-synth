/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * bench.c: the cycle bench's program (hdl/flash_cpu/README.md 4): the two inner loops of the brief, the program's
 * own code (flash.c's fl_stream_hr / fl_stream_hr2, save.c's save_diff), between marks the bench's device counts.
 *   mark 1 -> 2   (a) 4 096 bytes from the SPI data register into the HyperRAM (a fixed image's load)
 *   mark 3 -> 4   (a') 4 096 bytes into two HyperRAM sinks (a record's load: working copy and shadow)
 *   mark 5 -> 6   (b) a 32 KiB compare, harbor against shadow (16 384 16-bit words)
 *   mark 7 -> 8   (c) 64 valid delta entries of 5 pairs checked and applied (log_entry: the load's per-entry work
 *                 beside reading its 32 bytes; their CRC comes from the SPI master's CRC unit as they stream in)
 *   mark 10 -> 11 (d) the load's log loop itself (store.c read_log): 64 valid delta entries of 5 pairs read from the
 *                 flash at 300100H (the bench's flash holds them, then FFH), each with its CRC from the CRC unit
 *                 (the bench's stand-in: (c) had no CRC unit behind it; (d) on the block flash_cpu has the real one)
 *   mark 9        the end (bits 15-8: save_diff's count, 0 expected)
 * Built like the program (same flags), with FCPU_BENCH so that main.c has no main.
 */
#include "../fcpu.h"

#define MARK(v) hw_wr32(R_MARK, (v))
#define N 4096

int main(void)
{
    MARK(0);
    fl_read_begin(0x300000);
    MARK(1);
    fl_stream_hr(HR_PCM_A, N);
    MARK(2);
    fl_read_end();
    fl_read_begin(0x308000);
    MARK(3);
    fl_stream_hr2(HR_TONE, HR_TONE_SHADOW, N);
    MARK(4);
    fl_read_end();
    MARK(5);
    int n = save_diff(HR_HARBOR, HR_HARBOR);
    MARK(6);
    static uint8_t e[ENTRY_SIZE];
    e[0] = 1;
    e[1] = 5;
    for (int k = 0; k < 5; k++) {
        e[2 + 3 * k] = 0x10 * k;
        e[3 + 3 * k] = 0x7F;
        e[4 + 3 * k] = k;
    }
    MARK(7);
    for (int k = 0; k < 64; k++)
        log_entry(e, IDX_TONE, 0);
    MARK(8);
    MARK(10);
    read_log(IDX_TONE, 0);
    MARK(11);
    MARK(9 | n << 8);
    for (;;)
        ;
}
