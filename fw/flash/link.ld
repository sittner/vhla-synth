/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/* link.ld: the program RAM at 0 (code, read-only data, data, bss, the stack at the top). RAM_SIZE from the command
   line (--defsym=RAM_SIZE=...); the stack's room is STACK_SIZE: 768 bytes, the deepest call path measured is 448
   (gcc RV32I / RV32IC, hdl/flash_cpu/reports/sizes.txt), so a third to spare. */
OUTPUT_ARCH(riscv)
ENTRY(_start)
STACK_SIZE = DEFINED(STACK_SIZE) ? STACK_SIZE : 0x300;
RAM_SIZE = DEFINED(RAM_SIZE) ? RAM_SIZE : 0x4000;
MEMORY { ram (rwx) : ORIGIN = 0, LENGTH = RAM_SIZE }
SECTIONS
{
    .text : { KEEP(*(.text.start)) *(.text .text.*) } > ram
    .rodata : ALIGN(4) { *(.rodata .rodata.* .srodata .srodata.*) } > ram
    .data : ALIGN(4) { *(.data .data.* .sdata .sdata.*) } > ram
    .bss (NOLOAD) : ALIGN(4) { __bss_start = .; *(.bss .bss.* .sbss .sbss.* COMMON) . = ALIGN(4); __bss_end = .; } > ram
    .stack (NOLOAD) : ALIGN(16) { . += STACK_SIZE; __stack_top = .; } > ram
    /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.note*) *(.eh_frame*) }
}
