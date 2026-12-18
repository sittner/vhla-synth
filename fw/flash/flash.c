/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * flash.c: the flash operations of docs/system.md 7.4.2 ("The flash operations and what a power cut leaves").
 *
 *   READ(addr, n)        03H, auto mode: every read of the data register starts the next byte
 *   PROGRAM(addr, n)     wait WIP = 0, WREN, PP, wait WIP = 0 (time-out 5 ms), read the n bytes back and compare
 *   ERASE(sector)        wait WIP = 0, WREN, SE D8H; its WIP = 0 waited for by the next operation (3 s): always
 *                        the slot's signing, so no erase runs on behind a job; READ's wait for a running erase
 *                        stays as a guard
 *   on a failure         WRDI, and on the Micron part 50H (clear the flag status)
 *
 * Both parts take these commands (hdl/boot/README.md 2); the times are the longer of each pair (Micron).
 * A program or erase refused by the address gate (7.4.1) is a failure.
 */
#include "fcpu.h"

uint8_t fl_micron;
static uint8_t erase_running;           /* an erase was started and its end not yet seen */

int  pf_block(void);                     /* save.c: no operation may start (a power-fail is pending or past its deadline) */

static inline void spi_ctrl(uint32_t v) { hw_wr32(R_SPI_CTRL, v); }
static inline void spi_wait(void)       { while ((int32_t)hw_rd32(R_SPI_CTRL) < 0) ; }

static uint32_t spi_xfer(uint32_t b)
{
    hw_wr8(R_SPI_DATA, b);
    spi_wait();
    return hw_rd8(R_SPI_DATA);
}

static void spi_end(void)               /* S# high behind the running byte */
{
    spi_wait();
    spi_ctrl(0);
    spi_wait();
}

static void cmd_addr(uint32_t cmd, uint32_t addr)
{
    spi_ctrl(SPI_SEL);
    spi_xfer(cmd);
    spi_xfer(addr >> 16);
    spi_xfer(addr >> 8);
    spi_xfer(addr);
}

static void cmd1(uint32_t cmd)
{
    spi_ctrl(SPI_SEL);
    spi_xfer(cmd);
    spi_end();
}

void fl_rdid(void)
{
    spi_ctrl(SPI_SEL);
    spi_xfer(0x9F);
    fl_micron = spi_xfer(0xFF) == 0x20;  /* JEDEC manufacturer: 20H Micron, 9DH ISSI */
    spi_end();
}

/* READ waits for WIP = 0 first: an erase left running ignores 03H (both parts take only 05H / 70H while busy) */
void fl_read_begin(uint32_t addr)
{
    if (erase_running)
        (void)fl_ready();
    cmd_addr(0x03, addr);
    spi_ctrl(SPI_SEL | SPI_AUTO);
    (void)hw_rd8(R_SPI_DATA);           /* starts the first data byte */
    hw_wr32(R_CRC, 0);                  /* the stream's CRC from here */
}

void fl_read_end(void)
{
    spi_wait();                          /* the byte the last read started */
    spi_ctrl(0);
    spi_wait();
}

void fl_read(uint32_t addr, uint8_t *dst, uint32_t n)
{
    fl_read_begin(addr);
    while (n--)
        *dst++ = fl_next();
    fl_read_end();
}

/* (a) of the brief: the boot's load, one byte from the SPI data register into a HyperRAM write */
void fl_stream_hr(uint32_t hr, uint32_t n)
{
    uint32_t p = HR_BASE + hr, end = p + n;
    while (p != end) {
        uint32_t w = fl_next();
        w |= fl_next() << 8;
        w |= fl_next() << 16;
        w |= fl_next() << 24;
        hw_wr32(p, w);
        p += 4;
    }
}

/* a record's data: the same words into the working copy and the shadow */
void fl_stream_hr2(uint32_t hr_a, uint32_t hr_b, uint32_t n)
{
    uint32_t p = HR_BASE + hr_a, q = HR_BASE + hr_b, end = p + n;
    while (p != end) {
        uint32_t w = fl_next();
        w |= fl_next() << 8;
        w |= fl_next() << 16;
        w |= fl_next() << 24;
        hw_wr32(p, w);
        hw_wr32(q, w);
        p += 4;
        q += 4;
    }
}

static void fail_clear(void)
{
    cmd1(0x04);                          /* WRDI */
    if (fl_micron)
        cmd1(0x50);                      /* clear the flag status register */
}

/* WIP = 0 within the time-out of the operation before (an erase 3 s, else a program 5 ms); the last status read
   starts after the time-out, so a part at its maximum time passes */
int fl_ready(void)
{
    uint32_t t0 = timer(), lim = erase_running ? T_ERASE : T_PROGRAM;
    uint32_t s, dt;
    spi_ctrl(SPI_SEL);
    spi_xfer(0x05);                      /* RDSR: the status repeats while S# is low */
    do {
        dt = timer() - t0;
        s = spi_xfer(0xFF);
        if (!(s & 1))
            break;
        save_sample();
#ifdef FCPU_HOST
        sim_wait(t0 + lim);
#endif
    } while (dt < lim);
    spi_end();
    erase_running = 0;
    if (s & 1) {
        fail_clear();
        return FL_FAIL;
    }
    return FL_OK;
}

static int refused(void)
{
    return hw_rd8(R_SPI_CTRL) & SPI_REFUSED;
}

/* n bytes of src (FFH: the byte left as it is), read back against want (what the bytes must read) */
int fl_program_want(uint32_t addr, const uint8_t *src, const uint8_t *want, uint32_t n)
{
    uint32_t i;
    if (fl_ready())
        return FL_FAIL;
    if (pf_block())                      /* after the ready wait: the deadline is judged where the operation starts */
        return FL_ABORT;
    cmd1(0x06);                          /* WREN */
    cmd_addr(0x02, addr);                /* PP */
    for (i = 0; i < n; i++)
        spi_xfer(src[i]);
    spi_end();
    if (refused() || fl_ready()) {
        fail_clear();
        return FL_FAIL;
    }
    fl_read_begin(addr);                 /* the read back */
    for (i = 0; i < n; i++)
        if (fl_next() != want[i])
            break;
    fl_read_end();
    if (i != n) {
        fail_clear();
        return FL_FAIL;
    }
    return FL_OK;
}

int fl_program(uint32_t addr, const uint8_t *src, uint32_t n)
{
    return fl_program_want(addr, src, src, n);
}

int fl_erase(uint32_t sector)
{
    if (fl_ready())
        return FL_FAIL;
    if (pf_block())                      /* after the ready wait (above) */
        return FL_ABORT;
    cmd1(0x06);                          /* WREN */
    cmd_addr(0xD8, sector);              /* SE, 64 KiB */
    spi_end();
    if (refused()) {
        fail_clear();
        return FL_FAIL;
    }
    erase_running = 1;
    return FL_OK;
}
