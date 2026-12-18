/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// ldsim: the loader over MIDI in a co-simulation (hdl/boot/README.md 6; docs/system.md 7.4.1 "The loader over MIDI").
//
// The parts are the real programs, nothing re-modelled of their logic:
//   the main CPU     fw/boot's boot ROM (build/boot/boot.bin) on the emulator's 78K/3 core (model/emu/cpu78k3, fast
//                    mode: the manual's state estimate), in boot mode (/EA low: the boot ROM at 0000-1FFF); after
//                    "done" the core restarts with /EA high from the mask ROM image the flash CPU loaded
//   the flash CPU    fw/flash's program, its host build (build/flash/host/fw.o, -DFCPU_HOST) with fw/flash/host/hwsim
//                    (the flash, the SPI master and its gate, the HyperRAM, the command channel); hwsim's clock
//                    (98.304 MHz) is the master: the main CPU runs in hwsim's outside callback, every 10 us, up to
//                    hwsim's time (12 MHz crystal = 125 / 1024 of hwsim's clock)
//   around them      written here from the documents: the boot devices FC06-FC0A (hdl/boot/README.md 3), the LCD
//                    buffer F840-F87F (send from F840 to the last address written, report 04H at F9BF, read to
//                    clear; as model/emu/d550.cpp's lcd_buf_write / lcd_trigger), an HD44780 DDRAM, the key
//                    matrix F93F (CARD + COPY: R1 on S2,
//                    R3 on S3), the work RAM C000-DFFF, the serial port at byte level (31 250 baud = 3 840 crystal
//                    cycles a byte; receiver: RXB, SRF in SRIC, SEF in SEIC for a byte that arrives while RXB is not
//                    yet read, docs/upd78312/cpu.md 6.8; transmitter: TxB into the shift register when it is free,
//                    STF in STIC then, the byte on TxD 3 840 cycles later)
//
// The host speaks lines on stdin / stdout, the same protocol as hdl/stage1/tb/tb_stage1.vhd (so one fake serial
// port drives both, hdl/boot/tools/ldfake.py); the simulation stands still while it waits for a line:
//   in   "S hh hh ..."   send these bytes on RxD back to back (behind any still queued)      -> "S t"
//        "W k tmo"       run until k F7H bytes in all came from TxD, or tmo us               -> "D t n" / "T t n"
//        "R us"          run us microseconds                                                -> "R t"
//        "B tmo"         run until the boot ends: done, a failure state (FC06 >= 80H, 4 ms more), the loader (state 7
//                        held 20 ms), or tmo us                                -> "BD t" / "BF t s" / "BL t" / "BT t"
//        "L"             the LCD's two lines                                         -> "LCD1 hh.." "LCD2 hh.."
//        "Q"             the summary                                                       -> "SUM ..." "QEND"
//        "P keys"        a clean power cycle now; keys 0 none, 1 CARD + COPY                -> "P t"
//        "X n res"       a power cut at the n-th program or erase from now with residue res (fw/flash/host/residues.c);
//                        when it comes: "CUT t kind addr" and a power-on without keys at once; the running command
//                        goes on                                                                      -> "X"
//        "M path"        the loaded images to a file: mask ROM 8 KiB, EPROM 64 KiB (0000-1FFF from the HyperRAM at
//                        110000H, 2000-FFFF from mem_eprom), PCM A and PCM B 256 KiB each from 040000H / 080000H -> "M"
//        "F path"        the flash (8 MiB) to a file                                                    -> "F"
//        "E"             the end                                                                        -> "END"
//   out  "B t hh"        a byte from TxD (t in us since the power-on)
// Arguments: ldsim BOOT.bin FLASH.bin [keys]  (FLASH.bin: mkflash.py's data area from 200000H; the rest FFH).
#include "cpu78k3.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <csetjmp>
#include <string>
#include <vector>
#include <deque>

extern "C" {
#include "hwsim.h"
void fcpu_boot(void);
void fcpu_step(void);
}

static upd78k3::Cpu cpu;
static uint8_t bootrom[0x1000];
static uint8_t wram[0x2000];
static uint8_t lcdbuf[0x40];
static int lcd_last = -1;
static uint8_t ddram[0x80];
static int dd_addr;
static int report;                  // F9BF: 04H pending after a send
static int keys, scan = 0xFF;
static uint8_t fc06;
static int dones, boots;
static bool held_prev, boot_prev = true;
static uint64_t xt0;                // the crystal count at this power-on's start
// serial
static std::deque<std::pair<uint64_t, uint8_t>> rxq;
static uint64_t rx_last;            // when the last queued byte ends
static bool rxb_full;
static long overruns, rx_bytes;
static bool tx_busy, txb_full;
static uint8_t txb, tsr;
static uint64_t tx_end;
static long f7s, tx_bytes;
// the host's running command
enum { C_NONE, C_W, C_R, C_B };
static int ccmd;
static long cw_k;
static uint64_t c_until;            // crystal count
static int b_state_t;               // B: when the end condition was first seen (crystal), 0 none
static uint64_t b_seen;
static jmp_buf off_jmp;
static int next_keys;
static long cut_pending_ops = -1;

static double us() { return (cpu.xtal - xt0) / 12.0; }

static uint8_t keyread()
{
    uint8_t r = 0xFF;
    if (keys == 1) {
        if (!(scan & 0x04)) r &= 0xFD;   // CARD: R1 on S2
        if (!(scan & 0x08)) r &= 0xF7;   // COPY: R3 on S3
    }
    return r;
}

static void lcd_send()
{
    if (lcd_last < 0) return;
    uint8_t ins = lcdbuf[0];
    if (ins & 0x80) dd_addr = ins & 0x7F;
    for (int a = 1; a <= lcd_last; a++) { ddram[dd_addr & 0x7F] = lcdbuf[a]; dd_addr = (dd_addr + 1) & 0x7F; }
    lcd_last = -1;
    report = 0x04;
}

static uint8_t ext_read(uint16_t a)
{
    if (sim_boot) {
        if (a < 0x2000) return bootrom[a & 0xFFF];
    } else if (a >= 0x2000 && a < 0xC000) {
        return sim_eprom[a];
    }
    if (a >= 0xC000 && a < 0xE000) return wram[a - 0xC000];
    if (a == 0xF9BF) { uint8_t v = report; report = 0; return v; }
    if (a == 0xF93F) return keyread();
    if (sim_boot && a >= 0xFC00 && a <= 0xFC0F) {
        switch (a & 15) {
        case 6: return fc06;
        case 7: return 0;
        case 8: return 1;
        case 9: return sim_settings;
        case 10: return sim_card_reg & 3;
        }
        return 0xFF;
    }
    if (a >= 0xFC10 && a <= 0xFC1F) return mc_read(a & 0x1F);
    return 0xFF;
}

static void cpu_reset(bool boot)
{
    cpu.irom_enabled = !boot;
    if (!boot) memcpy(cpu.irom, sim_mrom, sizeof cpu.irom);
    uint64_t x = cpu.xtal;
    cpu.reset();
    cpu.xtal = x;
    rxb_full = tx_busy = txb_full = false;
    boots++;
}

static void ext_write(uint16_t a, uint8_t v)
{
    if (a >= 0xC000 && a < 0xE000) { wram[a - 0xC000] = v; return; }
    if (a >= 0xF840 && a < 0xF87F) { lcdbuf[a - 0xF840] = v; lcd_last = a - 0xF840; return; }
    if (a == 0xF87F) { lcd_send(); return; }
    if (a == 0xF93F) { scan = v; return; }
    if (sim_boot && a == 0xFC06) { fc06 = v; return; }
    if (sim_boot && a == 0xFC07) {
        if (v == 0xA5) { sim_boot = 0; boot_prev = false; dones++; fc06 = 0; cpu_reset(false); }
        return;
    }
    if (a >= 0xFC10 && a <= 0xFC1F) { mc_write(a & 0x1F, v); return; }
}

static void tx_move()
{
    tsr = txb; txb_full = false; tx_busy = true; tx_end = cpu.xtal + 3840;
    cpu.request_irq(0xffde);        // STF: TxB is empty again
}

static void serial()
{
    while (!rxq.empty() && rxq.front().first <= cpu.xtal) {
        uint8_t b = rxq.front().second;
        rxq.pop_front();
        if (!(cpu.sfr[0x50] & 0x40)) continue;          // RXE off: the byte is lost
        if (rxb_full) { overruns++; cpu.request_irq(0xffda); }
        cpu.sfr[0x56] = b;
        rxb_full = true;
        rx_bytes++;
        cpu.request_irq(0xffdc);
    }
    if (tx_busy && cpu.xtal >= tx_end) {
        tx_busy = false;
        tx_bytes++;
        printf("B %.0f %02X\n", us(), tsr);
        if (tsr == 0xF7) f7s++;
        if (txb_full) tx_move();
    }
}

static void reply(const char *s) { printf("%s\n", s); fflush(stdout); }

static void dump_images(const char *path)
{
    FILE *f = fopen(path, "wb");
    if (!f) { reply("M fail"); return; }
    fwrite(sim_mrom, 1, 0x2000, f);
    fwrite(sim_hr + 0x110000, 1, 0x2000, f);
    fwrite(sim_eprom + 0x2000, 1, 0xE000, f);
    fwrite(sim_hr + 0x040000, 1, 0x40000, f);
    fwrite(sim_hr + 0x080000, 1, 0x40000, f);
    fclose(f);
    reply("M");
}

static void summary()
{
    printf("SUM state %X leds %X boot %d dones %d boots %d pc %04X fault %s overruns %ld rx %ld tx %ld f7 %ld "
           "rxq %zu settings %02X card %X held %d ops %ld\n", fc06 >> 4, fc06 & 3, sim_boot, dones, boots, cpu.pc,
           cpu.fault.empty() ? "-" : "yes", overruns, rx_bytes, tx_bytes, f7s, rxq.size(), sim_settings,
           sim_card_reg, sim_main_held, sim_ops);
    reply("QEND");
}

// read and start host commands until one runs (W, R, B)
static void host()
{
    char ln[70000];
    for (;;) {
        fflush(stdout);
        if (!fgets(ln, sizeof ln, stdin)) exit(0);
        char *p = ln + 1;
        switch (ln[0]) {
        case 'S': {
            uint64_t t = rx_last > cpu.xtal ? rx_last : cpu.xtal;
            unsigned v; int n;
            while (sscanf(p, " %x%n", &v, &n) == 1) { t += 3840; rxq.push_back({t, (uint8_t)v}); p += n; }
            rx_last = t;
            printf("S %.0f\n", us());
            break;
        }
        case 'W': {
            double tmo; sscanf(p, "%ld %lf", &cw_k, &tmo);
            ccmd = C_W; c_until = cpu.xtal + (uint64_t)(tmo * 12);
            return;
        }
        case 'R': { double t; sscanf(p, "%lf", &t); ccmd = C_R; c_until = cpu.xtal + (uint64_t)(t * 12); return; }
        case 'B': {
            double t; sscanf(p, "%lf", &t); ccmd = C_B; c_until = cpu.xtal + (uint64_t)(t * 12); b_seen = 0;
            b_state_t = 0;
            return;
        }
        case 'L': {
            printf("LCD1 "); for (int i = 0; i < 40; i++) printf("%02X", ddram[i]);
            printf("\nLCD2 "); for (int i = 0; i < 40; i++) printf("%02X", ddram[0x40 + i]);
            reply("");
            break;
        }
        case 'Q': summary(); break;
        case 'P': next_keys = atoi(p); printf("P %.0f\n", us()); fflush(stdout); longjmp(off_jmp, 1);
        case 'X': { long n; int r; sscanf(p, "%ld %d", &n, &r); sim_cut_op = sim_ops + n; sim_cut_res = r; reply("X"); break; }
        case 'M': { char path[4096]; sscanf(p, " %4095s", path); dump_images(path); break; }
        case 'F': {
            char path[4096]; sscanf(p, " %4095s", path);
            FILE *f = fopen(path, "wb");
            if (f) { fwrite(sim_flash, 1, SIM_FLASH_SIZE, f); fclose(f); }
            reply("F");
            break;
        }
        case 'E': reply("END"); exit(0);
        default: break;
        }
    }
}

static bool running_done()
{
    switch (ccmd) {
    case C_W:
        if (f7s >= cw_k) { printf("D %.0f %ld\n", us(), f7s); return true; }
        if (cpu.xtal >= c_until) { printf("T %.0f %ld\n", us(), f7s); return true; }
        return false;
    case C_R:
        if (cpu.xtal >= c_until) { printf("R %.0f\n", us()); return true; }
        return false;
    case C_B: {
        int kind = 0;                               // 1 done, 2 failure, 3 loader
        if (dones > 0 && !sim_boot) kind = 1;
        else if (fc06 >= 0x80) kind = 2;
        else if ((fc06 >> 4) == 7) kind = 3;
        if (kind && !b_seen) { b_seen = cpu.xtal; b_state_t = kind; }
        if (b_seen) {
            uint64_t need = b_state_t == 1 ? 0 : b_state_t == 2 ? 48000 : 240000;
            if (cpu.xtal >= b_seen + need) {
                if (b_state_t == 1) printf("BD %.0f\n", us());
                else if (b_state_t == 2) printf("BF %.0f %X\n", us(), fc06 >> 4);
                else printf("BL %.0f\n", us());
                return true;
            }
        }
        if (cpu.xtal >= c_until) { printf("BT %.0f\n", us()); return true; }
        return false;
    }
    }
    return false;
}

static void outside()
{
    uint64_t tgt = xt0 + sim_clk * 125 / 1024;
    if (sim_boot && !boot_prev) { cpu_reset(true); fc06 = 0; }       // the flash CPU's reboot pulse
    boot_prev = sim_boot;
    if (sim_main_held) {
        held_prev = true;
        if (cpu.xtal < tgt) cpu.xtal = tgt;
    } else {
        if (held_prev) { held_prev = false; cpu_reset(sim_boot); }
        while (cpu.xtal < tgt) {
            if (!cpu.fault.empty()) { cpu.xtal = tgt; break; }
            cpu.step();
            serial();
        }
    }
    serial();
    for (;;) {
        if (ccmd != C_NONE) {
            if (!running_done()) break;
            ccmd = C_NONE;
        }
        host();
    }
    sim_wake = sim_clk + 983;
}

int main(int argc, char **argv)
{
    if (argc < 3) { fprintf(stderr, "ldsim BOOT.bin FLASH.bin [keys]\n"); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    size_t n = fread(bootrom, 1, sizeof bootrom, f);
    fclose(f);
    (void)n;
    memset(sim_flash, 0xFF, SIM_FLASH_SIZE);
    f = fopen(argv[2], "rb");
    if (!f) { perror(argv[2]); return 2; }
    n = fread(sim_flash + 0x200000, 1, SIM_FLASH_SIZE - 0x200000, f);
    fclose(f);
    sim_touch_from_flash();
    next_keys = argc > 3 ? atoi(argv[3]) : 0;
    cpu.ext_read = ext_read;
    cpu.ext_peek = ext_read;
    cpu.ext_write = ext_write;
    cpu.sfr_read = [](uint16_t a, uint8_t &v) { (void)v; if ((a & 0xff) == 0x56) rxb_full = false; return false; };
    cpu.sfr_write = [](uint16_t a, uint8_t v) {
        if ((a & 0xff) == 0x57) { txb = v; txb_full = true; if (!tx_busy) tx_move(); return true; }
        // TXRDY (SCM bit 7) set with TxB empty requests STF at once (docs/upd78312/cpu.md 6.8, [M p.158])
        if ((a & 0xff) == 0x50 && (v & 0x80) && !(cpu.sfr[0x50] & 0x80) && !txb_full) cpu.request_irq(0xffde);
        return false;
    };
    static jmp_buf cut_jmp;
    sim_cut_jmp = &cut_jmp;
    for (;;) {
        if (setjmp(cut_jmp)) {
            printf("CUT %.0f %d %06X\n", us(), sim_cut_kind, sim_cut_addr);
            fflush(stdout);
            next_keys = 0;
        }
        if (setjmp(off_jmp)) { /* a clean power cycle */ }
        fw_state_reset();
        sim_power_on();
        sim_boot = 1;
        boot_prev = true;
        held_prev = false;
        keys = next_keys;
        memset(ddram, 0x20, sizeof ddram);
        fc06 = 0;
        xt0 = cpu.xtal;
        rxq.clear();
        rx_last = 0;
        report = 0;
        lcd_last = -1;
        cpu_reset(true);
        sim_outside = outside;
        sim_wake = 983;
        fcpu_boot();
        for (;;) fcpu_step();
    }
}
