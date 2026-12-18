/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/* crt0.S: the flash CPU's start (reset at 0): the stack at the top of the program RAM, .bss cleared, main.
   No .data copy: the program RAM is initialised by the bitstream, and the flash CPU is reset only by the
   configuration. No trap handler: no interrupt is enabled, and the program raises no exception. */
    .section .text.start
    .globl _start
_start:
    la   sp, __stack_top
    la   a0, __bss_start
    la   a1, __bss_end
1:  bgeu a0, a1, 2f
    sw   zero, 0(a0)
    addi a0, a0, 4
    j    1b
2:  call main
3:  j    3b
