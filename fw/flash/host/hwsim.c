/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * hwsim.c: the flash CPU's hardware on the host (fw/flash/hw.h), the description of what each register must do
 * (hdl/flash_cpu builds it): hwsim.h has the costs and the outside's interface.
 *
 * The SPI master (hw.h R_SPI_DATA / R_SPI_CTRL): one byte per data write (33 clocks); a data write while a byte
 * runs is not taken (overrun, bit 6, cleared by a control write); S# follows the control register's select bit
 * between bytes; in auto mode a data read starts the next byte (MOSI FFH); every data read feeds the CRC unit.
 *
 * The address gate (docs/system.md 7.4.1), on the bytes after S# falls: the first byte passes only if it is 03 05 06
 * 04 9F 70 50 02 D8; for 02 / D8 the second byte (address bits 23-16) passes only for 30H-7FH, or 20H-2BH while the
 * main CPU is in boot mode; anything else: S# stays high for the flash (the command never reaches it) and the
 * refused bit (bit 5) is set until S# falls again.
 *
 * The flash (both parts of hdl/boot/README.md 2): an erase sets a 64 KiB sector to FFH, a page program ANDs into one
 * page (the address wraps inside it, the last 256 bytes sent count); READ 03H (the address counts on), RDSR 05H (WIP
 * bit 0, WEL bit 1), WREN 06H, WRDI 04H, RDID 9FH, PP 02H, SE D8H; the Micron part also 70H (flag status: bit 7
 * ready) and 50H. While an operation runs (WIP) the flash takes only 05H (and 70H on the Micron part); every other
 * command is ignored and reads FFH. A program or erase takes effect when its time is over; the power cut gives the
 * running one its residue (model/nvsim's classes, reviewed: history 1.2).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../hw.h"
#include "hwsim.h"

#define T_HR_INIT (SIM_MS * 15 / 100)     /* FC08 comes 150 us after the power-on (the device's tVCS) */

uint8_t sim_flash[SIM_FLASH_SIZE];
uint8_t sim_hr[SIM_HR_SIZE];
uint8_t sim_touched[SIM_FLASH_SIZE];
uint8_t sim_erase_open[SIM_FLASH_SIZE >> 16];

void sim_touch_from_flash(void)
{
    for (uint32_t i = 0; i < SIM_FLASH_SIZE; i++)
        sim_touched[i] = sim_flash[i] != 0xFF;
    memset(sim_erase_open, 0, sizeof sim_erase_open);
}
uint8_t sim_mrom[0x2000], sim_eprom[0x10000];
uint64_t sim_clk;
struct sim_part sim_part;
long sim_ops, sim_cut_op;
int sim_cut_res;
uint64_t sim_cut_clk;
jmp_buf *sim_cut_jmp, *sim_off_jmp;
int sim_cut_kind;
uint32_t sim_cut_addr;
uint64_t sim_rng = 1;
struct sim_fault sim_fault[SIM_NFAULT];
int sim_boot, sim_pfail, sim_main_held;

/* the power-fail input as fcpu_io.vhd builds it: two synchronising flip-flops (2 clocks, left out here), then the
   filter: the filtered value takes the pin's only after the pin has stood SIM_PF_FILT clocks unchanged; after reset
   the filtered value is "low" (1) */
static int pf_f = 1;                     /* the filtered value (1 = low) */
static uint64_t pf_pin_clk, pf_f_clk;    /* the pin's last change; the filtered value's */
static void pf_update(void)
{
    if (sim_pfail != pf_f && sim_clk - pf_pin_clk >= SIM_PF_FILT) {
        pf_f = sim_pfail;
        pf_f_clk = pf_pin_clk + SIM_PF_FILT;
    }
}
void sim_set_pfail(int low)
{
    pf_update();
    if (low != sim_pfail) {
        sim_pfail = low;
        pf_pin_clk = sim_clk;
    }
}
int sim_pf_filtered(void) { pf_update(); return pf_f; }
uint64_t sim_pf_since(void) { pf_update(); return pf_f_clk; }
uint32_t sim_card_base, sim_card_reg, sim_settings;
uint32_t sim_cnt[2];
uint64_t sim_wake = ~0ull;
void (*sim_outside)(void);
void (*sim_obs)(int ev, uint32_t a, uint32_t b);
uint8_t sim_buf[256];

#define OBS(e, a, b) do { if (sim_obs) sim_obs(e, a, b); } while (0)

uint32_t sim_rand(void)
{
    sim_rng ^= sim_rng << 13;
    sim_rng ^= sim_rng >> 7;
    sim_rng ^= sim_rng << 17;
    return (uint32_t)(sim_rng >> 16);
}

uint32_t sim_crc32(const uint8_t *p, uint32_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    while (n--) {
        c ^= *p++;
        for (int k = 0; k < 8; k++)
            c = c >> 1 ^ (0xEDB88320u & -(c & 1));
    }
    return ~c;
}

/* ---------------------------------------------------------------- times */

uint64_t sim_t_pp(void)        /* ISSI 0.2 / 0.8 ms, Micron 0.5 / 5 ms */
{
    return sim_part.micron ? (sim_part.tmax ? 5 * SIM_MS : SIM_MS / 2) : (sim_part.tmax ? SIM_MS * 8 / 10 : SIM_MS / 5);
}

uint64_t sim_t_se(void)        /* ISSI 0.15 / 1.0 s, Micron 0.7 / 3 s */
{
    return sim_part.micron ? (sim_part.tmax ? 3000ull * SIM_MS : 700ull * SIM_MS)
                           : (sim_part.tmax ? 1000ull * SIM_MS : 150ull * SIM_MS);
}

/* ---------------------------------------------------------------- the flash's operation in progress */

static struct {
    int kind;                   /* 0 none, 1 program, 2 erase */
    uint32_t addr;
    uint64_t end;
    uint8_t data[256];
    int bad;                    /* a bad page: nothing is programmed */
} op;
static int wel;

static void op_effect(void)
{
    if (op.kind == 1) {
        uint32_t page = op.addr & ~0xFFu;
        if (!op.bad)
            for (int i = 0; i < 256; i++)
                sim_flash[page + i] &= op.data[i];
    } else if (op.kind == 2) {
        memset(sim_flash + (op.addr & ~0xFFFFu), 0xFF, 0x10000);
        memset(sim_touched + (op.addr & ~0xFFFFu), 0, 0x10000);
        sim_erase_open[op.addr >> 16] = 0;
    }
}

static void op_settle(void)
{
    if (op.kind && sim_clk >= op.end) {
        int k = op.kind;
        op_effect();
        op.kind = 0;
        OBS(OBS_OP_END, op.addr, k);
    }
}

int sim_wip(void)
{
    op_settle();
    return op.kind != 0;
}

/* the residue a cut leaves in the running operation: the classes are data (host/residues.c) */
static void op_residue(int res)
{
    if (op.kind == 1)
        sim_residue_apply(1, res, sim_flash + (op.addr & ~0xFFu), 256, op.data, op.bad);
    else if (op.kind == 2) {
        uint32_t b = op.addr & ~0xFFFFu;
        sim_residue_apply(2, res, sim_flash + b, 0x10000, NULL, 0);
        for (uint32_t i = 0; i < 0x10000; i++)
            sim_touched[b + i] = sim_flash[b + i] != 0xFF;
    }
}

void sim_power_cut(void)
{
    sim_cut_kind = op.kind;
    sim_cut_addr = op.addr;
    if (op.kind)
        op_residue(sim_cut_res);
    op.kind = 0;
    sim_cut_op = 0;
    sim_cut_clk = 0;
    if (!sim_cut_jmp) {
        fprintf(stderr, "hwsim: a cut without a place to return to\n");
        abort();
    }
    longjmp(*sim_cut_jmp, 1);
}

const uint8_t *sim_op_data;

static void op_start(int kind, uint32_t addr, const uint8_t *data)
{
    sim_ops++;
    sim_op_data = data;
    OBS(OBS_OP, addr, kind);
    sim_op_data = NULL;
    op.kind = kind;
    op.addr = addr;
    op.end = sim_clk + (kind == 1 ? sim_t_pp() : sim_t_se());
    op.bad = 0;
    if (kind == 2)
        sim_erase_open[addr >> 16] = 1;  /* cleared only when this erase completes (op_effect) */
    if (data) {
        memcpy(op.data, data, 256);
        for (int i = 0; i < 256; i++)
            if (data[i] != 0xFF)
                sim_touched[(addr & ~0xFFu) + i] = 1;
    }
    for (int i = 0; i < SIM_NFAULT; i++) {
        struct sim_fault *f = &sim_fault[i];
        if (f->kind == F_BADPAGE && kind == 1 && (addr & ~0xFFu) == f->addr)
            op.bad = 1;
        if (f->kind == F_STUCK && f->op == sim_ops)
            op.end = ~0ull;
        if (f->kind == F_SLOW && f->op == sim_ops)
            op.end = sim_clk + f->slow;
    }
    wel = 0;
    if (sim_ops == sim_cut_op)
        sim_power_cut();
}

/* ---------------------------------------------------------------- the SPI master, the gate, the flash's decoder */

static int sel, aut, cs_low, spi_ovr, refused;
static uint64_t spi_busy_until;
static uint8_t rx;
static uint32_t crc_state;
/* the flash's command decoder (only while the gate passes the command: `ignore` 0) */
static int nb, ignore;
static uint8_t fcmd;
static uint32_t faddr, rd_start;
static uint8_t ppbuf[256];
static int ppn;

static void crc_byte(uint8_t b)           /* the CRC unit: CRC-32 (reflected, EDB88320H), by a table on the host */
{
    static uint32_t t[256];
    if (!t[1])
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t c = i;
            for (int k = 0; k < 8; k++)
                c = c >> 1 ^ (0xEDB88320u & -(c & 1));
            t[i] = c;
        }
    crc_state = crc_state >> 8 ^ t[(crc_state ^ b) & 0xFF];
}

static void s_rise(void)                 /* S# high: a program or erase starts, a READ ends */
{
    cs_low = 0;
    if (ignore)
        return;
    if (fcmd == 0x06 && nb == 1)
        wel = 1;
    else if (fcmd == 0x04 && nb == 1)
        wel = 0;
    else if (fcmd == 0x03 && nb > 4)
        OBS(OBS_READ, rd_start, nb - 4);
    else if (fcmd == 0x02 && nb > 4 && wel) {
        uint8_t d[256];
        memset(d, 0xFF, 256);
        int n = ppn < 256 ? ppn : 256;
        for (int i = 0; i < n; i++) {            /* the last 256 bytes sent count, from the address in the page */
            int k = ppn - n + i;
            d[(faddr + k) & 0xFF] = ppbuf[k & 0xFF];
        }
        op_start(1, faddr, d);
    } else if (fcmd == 0xD8 && nb == 4 && wel)
        op_start(2, faddr & ~0xFFFFu, NULL);
}

static uint8_t flash_byte(uint8_t mosi)
{
    uint8_t out = 0xFF;
    if (ignore)
        return out;
    if (nb == 0) {
        fcmd = mosi;
        faddr = 0;
        ppn = 0;
        if (memchr("\x06\x04\x50\x02\xD8", fcmd, 5))
            OBS(OBS_WCMD, fcmd, 0);
        if (!memchr("\x03\x05\x06\x04\x9F\x70\x50\x02\xD8", fcmd, 9)) {
            refused = ignore = 1;            /* the gate: S# stays high for the flash */
            OBS(OBS_REFUSED, fcmd, 0);
            return out;
        }
        if (sim_wip() && fcmd != 0x05 && !(sim_part.micron && fcmd == 0x70))
            ignore = 1;                      /* busy: the flash takes only the status reads */
        else if (!sim_part.micron && (fcmd == 0x70 || fcmd == 0x50))
            ignore = 1;                      /* not a command of the ISSI part (50H on Micron: nothing kept here) */
        else if (fcmd == 0x02 || fcmd == 0xD8)
            OBS(OBS_OP_CMD, 0, fcmd == 0x02 ? 1 : 2);
    } else if (fcmd == 0x05) {
        out = sim_wip() | wel << 1;
    } else if (fcmd == 0x70) {
        out = sim_wip() ? 0x00 : 0x80;
    } else if (fcmd == 0x9F) {
        static const uint8_t issi[3] = { 0x9D, 0x60, 0x17 }, mic[3] = { 0x20, 0xBA, 0x17 };
        out = nb <= 3 ? (sim_part.micron ? mic : issi)[nb - 1] : 0x00;
    } else if (nb <= 3) {
        faddr = faddr << 8 | mosi;
        if (nb == 1 && (fcmd == 0x02 || fcmd == 0xD8)) {
            int ok = (mosi >= 0x30 && mosi < 0x80) || (sim_boot && mosi >= 0x20 && mosi < 0x2C);
            if (!ok) {
                refused = ignore = 1;        /* S# rises before this byte reaches the flash */
                OBS(OBS_REFUSED, fcmd, mosi);
                return out;
            }
        }
        if (nb == 3)
            rd_start = faddr;
    } else if (fcmd == 0x03) {
        uint32_t a = faddr++ & (SIM_FLASH_SIZE - 1);
        for (int i = 0; i < SIM_NFAULT; i++)
            if (sim_fault[i].kind == F_WEAK && sim_fault[i].addr == a && !sim_boot) {
                sim_flash[a] ^= 1;               /* the weak cells' read moves and stays */
                sim_fault[i].kind = F_NONE;
            }
        out = sim_flash[a];
    } else if (fcmd == 0x02) {
        ppbuf[ppn++ & 0xFF] = mosi;
    }
    nb++;
    return out;
}

static void spi_settle(void)             /* the select bit takes effect between bytes */
{
    if (sim_clk >= spi_busy_until && cs_low && !sel)
        s_rise();
}

static void spi_start(uint8_t b)
{
    spi_settle();
    if (spi_busy_until > sim_clk) {
        spi_ovr = 1;                     /* not taken */
        return;
    }
    if (sel && !cs_low) {
        cs_low = 1;
        nb = 0;
        ignore = 0;
        refused = 0;
    }
    rx = cs_low ? flash_byte(b) : 0xFF;
    spi_busy_until = sim_clk + C_SPI_BYTE;
}

/* ---------------------------------------------------------------- time */

static uint8_t ch_cmd, ch_bits, ch_busy, ch_ovr, ch_loader, ch_result, ch_arg[5], ch_bufptr, ch_progress;
static int ch_busy_pending(void) { return ch_busy; }

struct pend { uint64_t due; uint32_t addr; uint8_t v; };
#define NPEND 4096                       /* a ring: stores in flight (their HyperRAM writes not landed yet) */
static struct pend pend[NPEND];
static unsigned pend_head, npend;
static uint64_t hr_port_free;

void sim_tick(uint64_t n)
{
    uint64_t target = sim_clk + n;
    /* nothing due up to the target (no store landing, no outside wake, no cut, no operation ending): the clock only */
    if ((!npend || pend[pend_head].due > target) && (!sim_outside || sim_wake > target)
        && (!sim_cut_clk || sim_cut_clk > target) && (!op.kind || op.end > target)) {
        sim_clk = target;
        return;
    }
    for (;;) {
        uint64_t next = target;
        if (npend && pend[pend_head].due < next)
            next = pend[pend_head].due;
        if (sim_outside && sim_wake < next)
            next = sim_wake;
        if (sim_cut_clk && sim_cut_clk < next)
            next = sim_cut_clk;
        if (next > sim_clk)
            sim_clk = next;
        while (npend && pend[pend_head].due <= sim_clk) {
            sim_hr[pend[pend_head].addr] = pend[pend_head].v;
            pend_head = (pend_head + 1) % NPEND;
            npend--;
        }
        op_settle();                     /* an operation whose time is over has taken effect */
        if (sim_cut_clk && sim_clk >= sim_cut_clk)
            sim_power_cut();
        if (sim_wake <= sim_clk && sim_outside) {
            sim_outside();
            continue;
        }
        if (sim_clk >= target)
            break;
    }
}

static uint64_t until64(uint32_t until)
{
    uint32_t d = until - (uint32_t)sim_clk;
    return d >= 0x80000000u ? sim_clk : sim_clk + d;
}

uint64_t sim_jumps;
static uint32_t cnt_seen[2];             /* the counters as the program last read them */
static uint64_t looked[3];               /* when the program last read counter 0, 1 and the power-fail input */

/* a jump stands for turns of a loop that reads the counters and the input: only right after such a read (with the
   main CPU held nothing can change: the boot's waits, the power-fail save's end) */
static int loop_read(void)
{
    if (sim_main_held)
        return 1;
    for (int k = 0; k < 3; k++)
        if (!looked[k] || sim_clk - looked[k] > SIM_LOOP)
            return 0;
    return 1;
}

void sim_idle(uint32_t until)
{
    /* an input the program has not acted on yet: a command, the power-fail input (low and the main CPU not held, or
       high and still held: the hold set and its save not done; the program's loop never idles there), a counter:
       no idling (the random run's 186 seeds: a hold set in a job's look, the input high again before the
       job returned, then a jump of 5 s over the pending power-fail save) */
    if (ch_busy_pending() || sim_pf_filtered() != sim_main_held || sim_cnt[0] != cnt_seen[0]
        || sim_cnt[1] != cnt_seen[1])
        return;
    uint64_t t = until ? until64(until) : ~0ull;
    if (sim_wake < t)
        t = sim_wake;
    if (sim_pfail != pf_f && pf_pin_clk + SIM_PF_FILT < t)
        t = pf_pin_clk + SIM_PF_FILT;     /* the filtered input changes then: the program looks */
    if (t == ~0ull && !sim_cut_clk && sim_off_jmp)
        longjmp(*sim_off_jmp, 1);        /* the clean power cycle came during a step that idles again (not a hang) */
    if (t == ~0ull && !sim_cut_clk) {
        fprintf(stderr, "hwsim: the program idles and the outside has nothing more to do\n");
        abort();
    }
    if (t > sim_clk && loop_read()) {
        sim_jumps++;
        sim_tick(t - sim_clk);
        OBS(OBS_JUMP, 0, 0);
    }
}

void sim_wait(uint32_t until)
{
    uint64_t t = until64(until);
    op_settle();
    if (op.kind && op.end < t)
        t = op.end;
    if (!op.kind)
        return;
    if (sim_wake < t)
        t = sim_wake;
    if (sim_pfail != pf_f && pf_pin_clk + SIM_PF_FILT < t)
        t = pf_pin_clk + SIM_PF_FILT;     /* the filtered input changes then: the loop's look sees it */
    if (t > sim_clk + 200 && loop_read()) {
        sim_jumps++;
        sim_tick(t - sim_clk - 100);      /* the poll goes on from shortly before */
        OBS(OBS_JUMP, 1, 0);
    }
}

void sim_power_on(void)
{
    for (uint32_t i = 0; i < SIM_HR_SIZE; i += 4)
        sim_hr[i] = 0x5A, sim_hr[i + 1] = 0xA5, sim_hr[i + 2] = 0x3C, sim_hr[i + 3] = 0xC3;
    memset(sim_mrom, 0x00, sizeof sim_mrom);
    memset(sim_eprom, 0x00, sizeof sim_eprom);
    sim_clk = 0;
    op.kind = 0;                         /* a power cut ended every operation (the flash is not busy at power-up) */
    wel = 0;
    sel = aut = cs_low = spi_ovr = refused = 0;
    ignore = 1;
    spi_busy_until = 33 * 8;             /* the preamble */
    crc_state = 0xFFFFFFFFu;
    npend = pend_head = 0;
    hr_port_free = 0;
    sim_main_held = 0;
    sim_pfail = 0;
    pf_f = 1;                            /* the filter starts "low" */
    pf_pin_clk = pf_f_clk = 0;
    sim_card_base = sim_card_reg = sim_settings = 0;
    sim_cnt[0] = sim_cnt[1] = 0;
    cnt_seen[0] = cnt_seen[1] = 0;
    looked[0] = looked[1] = looked[2] = 0;
    extern void sim_ch_reset(void);
    sim_ch_reset();
}

/* ---------------------------------------------------------------- the channel */


void sim_ch_reset(void)
{
    ch_cmd = ch_bits = ch_busy = ch_ovr = ch_loader = ch_result = ch_bufptr = ch_progress = 0;
    memset(ch_arg, 0, sizeof ch_arg);
}

static uint8_t ch_status(void)
{
    return ch_busy << 7 | (ch_bits & 0x59) | ch_ovr << 5 | ch_loader << 1;
}

void mc_write(int reg, uint8_t v)
{
    switch (reg) {
    case MC_CMD:                         /* the write sets BUSY; while BUSY it is not taken and sets OVERRUN */
        if (ch_busy)
            ch_ovr = 1;
        else {
            ch_busy = 1;
            ch_ovr = 0;
            ch_cmd = v;
        }
        break;
    case MC_ARG0: case MC_ARG1: case MC_ARG2: case MC_ARG3: case MC_ARG4:
        ch_arg[reg - MC_ARG0] = v;
        break;
    case MC_BUFPTR:
        ch_bufptr = v;
        break;
    case MC_BUFDATA:
        sim_buf[ch_bufptr++] = v;
        break;
    }
}

uint8_t mc_read(int reg)
{
    uint8_t v = 0xFF;
    switch (reg) {
    case MC_STATUS:
        v = ch_status();
        ch_loader = 0;                   /* "loader requested": cleared by its first read */
        break;
    case MC_RESULT:   v = ch_result; break;
    case MC_BUFPTR:   v = ch_bufptr; break;
    case MC_BUFDATA:  v = sim_buf[ch_bufptr++]; break;
    case MC_PROGRESS: v = ch_progress; break;
    case MC_CMD:      v = ch_cmd; break;
    }
    return v;
}

/* ---------------------------------------------------------------- the main CPU's stores */

void sim_store(int w, uint32_t off, uint8_t v)
{
    if (sim_main_held)
        return;
    if (w == 1 && (sim_card_reg & 3) != 3)
        return;                          /* the card register drops the store; the counter does not count it */
    sim_cnt[w]++;
    if (npend == NPEND) {
        fprintf(stderr, "hwsim: too many stores in flight\n");
        abort();
    }
    struct pend *p = &pend[(pend_head + npend) % NPEND];
    p->due = sim_clk + D_STORE;
    p->addr = (w ? 0x200000 + (sim_card_base << 15) : 0x100000) + (off & 0x7FFF);
    p->v = v;
    npend++;
}

/* ---------------------------------------------------------------- the program's accesses */

static void hr_wait_port(void)
{
    if (hr_port_free > sim_clk)
        sim_tick(hr_port_free - sim_clk);
}

uint32_t hw_rd32(uint32_t a)
{
    if (a >= HR_BASE && a < HR_BASE + SIM_HR_SIZE) {
        uint32_t o = a - HR_BASE;
        hr_wait_port();
        sim_tick(C_HR_RD);
        OBS(OBS_HR_RD, o, 4);
        return sim_hr[o] | sim_hr[o + 1] << 8 | sim_hr[o + 2] << 16 | (uint32_t)sim_hr[o + 3] << 24;
    }
    sim_tick(C_REG_RD);
    if (a >= MROM_BASE && a < MROM_BASE + 0x2000)
        return sim_mrom[a - MROM_BASE];
    if (a >= EPROM_BASE && a < EPROM_BASE + 0x10000)
        return sim_eprom[a - EPROM_BASE];
    if (a >= R_CH_BUF) {
        uint32_t o = (a - R_CH_BUF) & 0xFC;
        return sim_buf[o] | sim_buf[o + 1] << 8 | sim_buf[o + 2] << 16 | (uint32_t)sim_buf[o + 3] << 24;
    }
    switch (a) {
    case R_SPI_DATA: {
        spi_settle();
        uint8_t v = rx;
        crc_byte(v);
        if (aut)
            spi_start(0xFF);
        return v;
    }
    case R_SPI_CTRL:
        /* the program reads this register only in loops that poll bit 31 (spi_wait, fl_next): a busy read stands for
           the loop's further reads up to the last busy one, each C_REG_RD apart (the same clock as polling) */
        if (spi_busy_until > sim_clk + C_REG_RD)
            sim_tick((spi_busy_until - sim_clk - 1) / C_REG_RD * C_REG_RD);
        spi_settle();
        return (uint32_t)(spi_busy_until > sim_clk) << 31 | spi_ovr << 6 | refused << 5 | aut << 1 | sel;
    case R_CRC:       return ~crc_state;
    case R_TIMER:     OBS(OBS_TIMER, 0, 0); return (uint32_t)sim_clk;
    case R_HR_STAT:   return sim_clk >= T_HR_INIT;   /* the HyperRAM's start-up (tVCS 150 us) */
    case R_CNT_TONE:
    case R_CNT_CARD: {                   /* a store at the read's sample counts in it (PRE), one behind it does not */
        int w = a == R_CNT_CARD;
        OBS(OBS_CNT_PRE, 0, w);
        uint32_t v = cnt_seen[w] = sim_cnt[w];
        looked[w] = sim_clk;
        OBS(OBS_CNT_RD, v, w);
        return v;
    }
    case R_MAIN:      return sim_boot ? MAIN_BOOTMODE : 0;
    case R_PFAIL:     looked[2] = sim_clk; OBS(OBS_PF_RD, sim_pf_filtered(), 0); return sim_pf_filtered();
    case R_CH_CMD:    OBS(OBS_CMD_TAKEN, ch_cmd, 0); return ch_cmd;
    case R_CH_STATUS: return ch_status();
    case R_CH_ARG:    return ch_arg[0] | ch_arg[1] << 8 | ch_arg[2] << 16 | (uint32_t)ch_arg[3] << 24;
    case R_CH_ARG4:   return ch_arg[4];
    }
    fprintf(stderr, "hwsim: read of %08x\n", a);
    abort();
}

uint32_t hw_rd16(uint32_t a) { return hw_rd32(a) & 0xFFFF; }
uint32_t hw_rd8(uint32_t a)  { return hw_rd32(a) & 0xFF; }

static void wr(uint32_t a, uint32_t v, int n)
{
    if (a >= HR_BASE && a < HR_BASE + SIM_HR_SIZE) {
        uint32_t o = a - HR_BASE;
        hr_wait_port();
        sim_tick(C_HR_WR);
        hr_port_free = sim_clk + C_HR_WPORT - C_HR_WR;
        for (int i = 0; i < n; i++)
            sim_hr[o + i] = v >> 8 * i;
        OBS(OBS_HR_WR, o, n);
        return;
    }
    sim_tick(C_REG_WR);
    if (a >= MROM_BASE && a < MROM_BASE + 0x2000) { sim_mrom[a - MROM_BASE] = v; return; }
    if (a >= EPROM_BASE + 0x2000 && a < EPROM_BASE + 0x10000) { sim_eprom[a - EPROM_BASE] = v; return; }
    if (a >= R_CH_BUF) {
        uint32_t o = (a - R_CH_BUF) & 0xFC;
        for (int i = 0; i < n; i++)
            sim_buf[o + i] = v >> 8 * i;
        return;
    }
    switch (a) {
    case R_SPI_DATA:  spi_start(v); return;
    case R_SPI_CTRL:  sel = v & 1; aut = v >> 1 & 1; spi_ovr = 0; spi_settle(); return;
    case R_CRC:       crc_state = 0xFFFFFFFFu; return;
    case R_CRC_IN8:   crc_byte(v); return;
    case R_CRC_IN32:  for (int i = 0; i < 4; i++) crc_byte(v >> 8 * i); return;
    case R_CARD_BASE: sim_card_base = v & 63; OBS(OBS_CARD, sim_card_base, sim_card_reg); return;
    case R_CARD_REG:  sim_card_reg = v & 3; OBS(OBS_CARD, sim_card_base, sim_card_reg); return;
    case R_SETTINGS:  sim_settings = v & 0xFF; return;
    case R_MAIN:
        sim_main_held = v & MAIN_HOLD;
        if (v & MAIN_REBOOT) {
            sim_main_held = 0;
            sim_boot = 1;
        }
        OBS(OBS_MAIN, 0, v);
        return;
    case R_CH_STATUS:
        ch_bits = v & 0x59;
        if (v & ST_LOADER)
            ch_loader = 1;
        OBS(OBS_STATUS, 0, v);
        return;
    case R_CH_RESULT:   ch_result = v; return;
    case R_CH_PROGRESS: ch_progress = v; return;
    case R_CH_DONE:     ch_busy = 0; OBS(OBS_DONE, ch_cmd, ch_result); return;
    case R_MARK:        return;          /* the benches' marks: nothing on the host */
    }
    fprintf(stderr, "hwsim: write of %08x\n", a);
    abort();
}

void hw_wr32(uint32_t a, uint32_t v) { wr(a, v, 4); }
void hw_wr16(uint32_t a, uint32_t v) { wr(a, v, 2); }
void hw_wr8(uint32_t a, uint32_t v)  { wr(a, v, 1); }
