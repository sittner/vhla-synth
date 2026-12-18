/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * hw.h: the flash CPU's hardware as the program sees it (docs/system.md 7.4.2, "hardware").
 *
 * Drawn up from the core's measurement; hdl/flash_cpu (rtl/fcpu_io.vhd) builds this map. Every register is a 32-bit word; byte reads of bits 7-0 work as well.
 *
 * The map:
 *   0000 0000  program RAM (.text .rodata .data .bss, stack at the top)
 *   8000 0000  the HyperRAM window, 8 MiB: a byte / half-word / word load is a single / single / two-word read (the
 *              bus waits for the answer); a store is a byte / word / two-word write, posted (one entry)
 *   9000 0000  the mask ROM's block RAM, 8 KiB (byte stores through the core's second port; byte loads read back)
 *   9100 0000  the EPROM's block RAM (2000-FFFF used; byte stores and loads through mem_eprom's free port)
 *   FFFF F800  the registers below: a 12-bit offset from x0, so no lui per access
 *
 * The host build (FCPU_HOST) sends every access to the host's model (host/hwsim.c).
 */
#ifndef HW_H
#define HW_H

#include <stdint.h>

#define REG(o)          (0xFFFFF800u + (o))

/* the SPI master (hdl/boot/rtl/boot_spi.vhd, one byte per access, 33 clocks a byte) and the address gate (7.4.1) */
#define R_SPI_DATA      REG(0x000)  /* w: shift a byte out and one in; r: the byte in; in auto mode a read starts the next byte (MOSI FFH) */
#define R_SPI_CTRL      REG(0x004)  /* w: bit 0 select (S# low, applied between bytes), bit 1 auto; r: bit 31 busy, bit 6 overrun, bit 5 refused (the gate) */
#define SPI_SEL         0x01u
#define SPI_AUTO        0x02u
#define SPI_BUSY        0x80000000u  /* bit 31: lw + bltz, no shift (a byte's bit 7 costs two shifts with gcc 14, bit-serial on a small core) */
#define SPI_REFUSED     0x20u
/* the CRC32 unit (zlib: EDB88320H reflected, FFFFFFFFH in and out), fed by every SPI_DATA read and by CRC_IN writes */
#define R_CRC           REG(0x008)  /* w: restart; r: the CRC32 of the bytes since */
#define R_CRC_IN8       REG(0x00C)  /* w: one byte into the CRC */
#define R_CRC_IN32      REG(0x010)  /* w: four bytes into the CRC, bits 7-0 first */
/* time, the HyperRAM, the write counters */
#define R_TIMER         REG(0x014)  /* r: clocks of 10.17 ns since reset (wraps after 43.7 s) */
#define R_HR_STAT       REG(0x018)  /* r: bit 0 the HyperRAM is initialised (FC08's bit) */
#define R_CNT_TONE      REG(0x01C)  /* r: the CPU's stores into the tone RAM window (banks 0 / 1) */
#define R_CNT_CARD      REG(0x020)  /* r: the CPU's stores into the card window (banks 2 / 3) that the card register lets through */
/* the card, the settings, the main CPU */
#define R_CARD_BASE     REG(0x024)  /* w: the mounted card's index 0-63 (d550_card's base) */
#define R_CARD_REG      REG(0x028)  /* w: bit 1 mounted, bit 0 writable (FC0A) */
#define CARD_MOUNTED    0x02u
#define CARD_WRITABLE   0x01u
#define R_SETTINGS      REG(0x02C)  /* w: FC09 */
#define R_MAIN          REG(0x030)  /* w: bit 0 hold the main CPU in reset, bit 1 (a pulse) reset it into the boot ROM; r: bit 2 boot mode (the `boot` signal) */
#define MAIN_HOLD       0x01u
#define MAIN_REBOOT     0x02u
#define MAIN_BOOTMODE   0x04u
#define R_PFAIL         REG(0x034)  /* r: bit 0 the power-fail input low (synchronised, filtered) */
/* the command channel (FC10-FC1F on the main CPU's side, 7.4.2) */
#define R_CH_CMD        REG(0x040)  /* r: the command taken (valid while busy) */
#define R_CH_STATUS     REG(0x044)  /* r: the main CPU's STATUS (bit 7 busy); w: bits 6, 4, 3, 0 as written, bit 1 (loader requested) set by a 1, cleared by the main CPU's first read */
#define R_CH_RESULT     REG(0x048)  /* w: RESULT */
#define R_CH_ARG        REG(0x04C)  /* r: ARG0-ARG3 in bits 7-0 ... 31-24 */
#define R_CH_ARG4       REG(0x050)  /* r: ARG4 */
#define R_CH_PROGRESS   REG(0x054)  /* w: PROGRESS; the boot's codes: 01 started, 10-13 fixed image n, 20 the format's
                                       erase, 40-7F card nn's record loaded, C0 the tone RAM's, 80-BF card nn's record
                                       written (repair / format), C1 the tone RAM's, FF loaded; a command's: its own
                                       count (STORE_FIXED: the page) */
#define R_CH_DONE       REG(0x058)  /* w: the command ends (BUSY 0); RESULT and STATUS are written before it */
#define R_MARK          REG(0x0FC)  /* w: the benches' marks (hdl/flash_cpu: a pulse with the value; nothing in the instrument) */
#define R_CH_BUF        REG(0x700)  /* the 256-byte page buffer, word access (distributed RAM, both CPUs) */
#define ST_BUSY         0x80u
#define ST_ERROR        0x40u
#define ST_FAILURE      0x10u
#define ST_PFAIL        0x08u
#define ST_LOADER       0x02u
#define ST_LOADED       0x01u

/* the windows */
#define HR_BASE         0x80000000u
#define MROM_BASE       0x90000000u
#define EPROM_BASE      0x91000000u

#ifdef FCPU_HOST
uint32_t hw_rd32(uint32_t a);
uint32_t hw_rd16(uint32_t a);
uint32_t hw_rd8(uint32_t a);
void hw_wr32(uint32_t a, uint32_t v);
void hw_wr16(uint32_t a, uint32_t v);
void hw_wr8(uint32_t a, uint32_t v);
void sim_idle(uint32_t until);          /* host only (README "host-only lines"): time goes on to `until` or an input */
void sim_wait(uint32_t until);          /* host only: the flash's WIP polled until it clears or `until` */
#else
static inline uint32_t hw_rd32(uint32_t a) { return *(volatile uint32_t *)a; }
static inline uint32_t hw_rd16(uint32_t a) { return *(volatile uint16_t *)a; }
static inline uint32_t hw_rd8(uint32_t a)  { return *(volatile uint8_t *)a; }
static inline void hw_wr32(uint32_t a, uint32_t v) { *(volatile uint32_t *)a = v; }
static inline void hw_wr16(uint32_t a, uint32_t v) { *(volatile uint16_t *)a = (uint16_t)v; }
static inline void hw_wr8(uint32_t a, uint32_t v)  { *(volatile uint8_t *)a = (uint8_t)v; }
#endif

#endif
