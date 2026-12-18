/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// d550sys: the whole instrument as the clone runs it, for the patched firmware's tests (fw/patches/README.md; docs/system.md
// 7.4.2 "The patched firmware's design"). The emulator (model/emu/d550.cpp, the main CPU, LA32, gate array, keys, MIDI)
// joined with the flash CPU's real program (fw/flash, its host build on fw/flash/host/hwsim) the way hdl/boot/tools/ldsim.cpp
// joins the boot ROM to it:
//   the flash CPU    its program and hwsim's clock (98.304 MHz) are the master; the emulator runs in hwsim's outside
//                    callback up to hwsim's time (12 MHz crystal = 125 / 1024 of it), one LA32 sample (31 us) at a time
//   power-on         the main CPU in boot mode: the boot ROM (fw/boot, build/boot/boot.bin) at 0000-1FFF, the boot devices
//                    FC06-FC0A (hdl/boot/README.md 3); the flash CPU loads the images from the flash file (mkflash.py's data
//                    area); at "done" (FC07 = A5H) the main CPU restarts with /EA high, the mask ROM, the EPROM and the PCM
//                    as the flash CPU loaded them; the flash CPU's reboot pulse (LOADER) puts it back into the boot ROM
//   the windows      the tone RAM (banks 0 / 1) and the card (banks 2 / 3) are hwsim's HyperRAM working copies; a store goes
//                    through sim_store (the write counters, the card register); the status byte C3:BFFF as
//                    hdl/d550/rtl/d550_card.vhd: F8H with no card, FEH / FFH by the writable bit; no card: reads FFH
//   the channel      FC10-FC1F are hwsim's mc_read / mc_write (docs/system.md 7.4.2 "The command channel")
//
// model/emu is not changed: this file includes d550.cpp as it is (its main renamed), takes the control of the run through
// its LA32 member (the type la32_t is replaced by a derived class whose clock() runs the joined simulation) and puts its
// memory map in front of the emulator's through the CPU's callbacks. build/d550emu is built from model/emu alone and does
// not contain any of it (so the coverage runs' input stamp, build/fw-cov/inputs.sha256, is unchanged).
//
//   d550sys --sys-boot BOOT.bin --sys-flash FLASH.bin [--sys-log FILE] [--sys-flash-out FILE] <d550emu's options>
//     --sys-log       the channel and the card (t: seconds since the power-on, the flash CPU's clock): "t WR code arg0
//                     arg1" (the main CPU writes CMD), "t CMD code" (the flash CPU takes it), "t DONE result",
//                     "t ST status" (each main CPU read of STATUS), "t CARD base reg", "t MAIN v", "t DONEBOOT",
//                     "t REBOOT"
//     --sys-flash-out the flash (8 MiB) at the end of the run
//     --sys-hr-out    the HyperRAM's working copies at the end: the tone RAM (32 KiB), then cards 0-63 (32 KiB each)
//   The emulator's --irom / --eprom are still required by its option check; in this mode the images come from the flash.
#include "../emu/la32/la32.h"
#include <csetjmp>
#include <cstddef>
extern "C" {
#include "hwsim.h"
void fcpu_boot(void);
void fcpu_step(void);
}

class la32_sys_t : public la32_t {
public:
	void clock(uint32_t samples);
};
#define la32_t la32_sys_t
#define main d550emu_main
#include "../emu/d550.cpp"
#undef main
#undef la32_t

static bool sys_on, sys_ran, sys_hold, sys_pend_reset, sys_pend_boot, held_prev, boot_prev;
static Machine *M;
static uint8_t bootrom[0x1000];
static uint8_t fc06;
static uint8_t ch_args[5];      // the main CPU's last ARG0-4 writes, for the log
static jmp_buf sys_end;
static FILE *chlog;
static const char *flash_out, *hr_out;

static double tsec() { return (double)sim_clk / SIM_CLK_HZ; }

static void sys_reset(bool boot)
{
	Machine &m = *M;
	m.cpu.irom_enabled = !boot;
	if (!boot) {
		memcpy(m.cpu.irom, sim_mrom, 0x2000);
		memcpy(m.eprom.data(), sim_hr + 0x110000, 0x2000);
		memcpy(m.eprom.data() + 0x2000, sim_eprom + 0x2000, 0xE000);
		memcpy(&m.pcm[0x40000], sim_hr + 0x040000, 0x40000);
		memcpy(&m.pcm[0x80000], sim_hr + 0x080000, 0x40000);
	}
	int64_t t = m.cpu.bq.t;
	m.cpu.reset();
	m.cpu.irom_enabled = !boot;
	m.cpu.sfr[0x20] = 0xff;
	if (m.cpu.cycle_mode) {
		m.cpu.cycle_init();
		m.cpu.bq.t = t;
	}
	m.rxb_full = false;
	m.stf_due.clear();
	m.tx.reset((int64_t)m.cpu.now_state());
}

static uint8_t card_status() { return sim_card_reg & 2 ? 0xFE | (sim_card_reg & 1) : 0xF8; }

// -1: not this map's; else the byte
static int sys_read(uint16_t a, bool peek)
{
	Machine &m = *M;
	if (sim_boot && a < 0x2000) return bootrom[a & 0xFFF];
	if (a >= 0x8000 && a < 0xC000) {
		int b = m.bank();
		if (b < 2) return sim_hr[0x100000 + m.bank_off(a)];
		if (b < 4) {
			if (b == 3 && a == 0xBFFF) return card_status();
			return sim_card_reg & 2 ? sim_hr[0x200000 + (sim_card_base << 15) + m.bank_off(a)] : 0xFF;
		}
		return -1;
	}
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
	if (a >= 0xFC10 && a <= 0xFC1F) {
		if (peek) return 0xFF;
		uint8_t v = mc_read(a & 0x1F);
		if (chlog && a == 0xFC11) fprintf(chlog, "%.6f ST %02X\n", tsec(), v);
		return v;
	}
	return -1;
}

static bool sys_write(uint16_t a, uint8_t v)
{
	Machine &m = *M;
	if (a >= 0x8000 && a < 0xC000) {
		int b = m.bank();
		if (b >= 4) return false;
		int w = b >= 2;
		if (b == 3 && a == 0xBFFF) return true;          // the status byte: not memory
		uint32_t off = m.bank_off(a);
		if (!sim_main_held && (!w || (sim_card_reg & 3) == 3))
			sim_hr[(w ? 0x200000 + (sim_card_base << 15) : 0x100000) + off] = v;   // read back at once in this burst
		sim_store(w, off, v);
		return true;
	}
	if (sim_boot && a == 0xFC06) { fc06 = v; return true; }
	if (sim_boot && a == 0xFC07) {
		if (v == 0xA5) {
			sim_boot = 0;
			boot_prev = false;
			fc06 = 0;
			sys_pend_reset = true;
			sys_pend_boot = false;
			if (chlog) fprintf(chlog, "%.6f DONEBOOT\n", tsec());
		}
		return true;
	}
	if (sim_boot && a >= 0xFC00 && a <= 0xFC0F) return true;
	if (a >= 0xFC10 && a <= 0xFC1F) {
		if (a >= 0xFC13 && a <= 0xFC17) ch_args[a - 0xFC13] = v;
		if (chlog && a == 0xFC10)
			fprintf(chlog, "%.6f WR %02X %02X %02X\n", tsec(), v, ch_args[0], ch_args[1]);
		mc_write(a & 0x1F, v);
		return true;
	}
	return false;
}

static void obs(int ev, uint32_t a, uint32_t b)
{
	if (!chlog) return;
	switch (ev) {
	case OBS_CMD_TAKEN: fprintf(chlog, "%.6f CMD %02X\n", tsec(), a); break;
	case OBS_DONE: fprintf(chlog, "%.6f DONE %02X\n", tsec(), mc_read(MC_RESULT)); break;
	case OBS_CARD: fprintf(chlog, "%.6f CARD %u %X\n", tsec(), sim_card_base, sim_card_reg); break;
	case OBS_MAIN: fprintf(chlog, "%.6f MAIN %X\n", tsec(), b); break;
	}
}

static void outside()
{
	Machine &m = *M;
	uint64_t tgt = sim_clk * 125 / 1024;
	if (sim_boot && !boot_prev) {                     // the flash CPU's reboot pulse
		if (chlog) fprintf(chlog, "%.6f REBOOT\n", tsec());
		fc06 = 0;
		sys_pend_reset = true;
		sys_pend_boot = true;
	}
	boot_prev = sim_boot;
	if (sim_main_held) {
		held_prev = true;
		sys_hold = true;
	} else {
		if (held_prev) {
			held_prev = false;
			sys_pend_reset = true;
			sys_pend_boot = sim_boot;
		}
		sys_hold = false;
	}
	while (m.cpu.xtal < tgt) {
		m.la32.la32_t::clock(1);
		if (!sys_hold && m.cpu.xtal + 2000 < m.la32_now * 375 / 256) longjmp(sys_end, 1);   // the run stopped
	}
	sim_wake = sim_clk + 983;
}

static std::vector<uint8_t> flash_img;

void la32_sys_t::clock(uint32_t samples)
{
	if (!sys_on || sys_ran) { la32_t::clock(samples); return; }
	sys_ran = true;
	M = reinterpret_cast<Machine *>(reinterpret_cast<char *>(this) - offsetof(Machine, la32));
	Machine &m = *M;
	auto r0 = m.cpu.ext_read;
	auto p0 = m.cpu.ext_peek;
	auto w0 = m.cpu.ext_write;
	auto s0 = m.cpu.sfr_write;
	auto y0 = m.la32.sync;
	m.cpu.ext_read = [r0](uint16_t a) { int v = sys_read(a, false); return v >= 0 ? (uint8_t)v : r0(a); };
	m.cpu.ext_peek = [p0](uint16_t a) { int v = sys_read(a, true); return v >= 0 ? (uint8_t)v : p0(a); };
	m.cpu.ext_write = [w0](uint16_t a, uint8_t v) { if (!sys_write(a, v)) w0(a, v); };
	m.cpu.sfr_write = [s0](uint16_t a, uint8_t v) { bool r = s0(a, v); if (sim_boot) M->cpu.irom_enabled = false; return r; };
	m.la32.sync = [y0](uint64_t c) {
		if (sys_pend_reset) { sys_pend_reset = false; sys_reset(sys_pend_boot); }
		if (sys_hold) {
			M->la32_now = c;
			uint64_t t = c * 375 / 256;
			if (M->cpu.xtal < t) M->cpu.xtal = t;
			return;
		}
		y0(c);
	};
	memset(sim_flash, 0xFF, SIM_FLASH_SIZE);
	memcpy(sim_flash + 0x200000, flash_img.data(), std::min(flash_img.size(), (size_t)(SIM_FLASH_SIZE - 0x200000)));
	sim_touch_from_flash();
	fw_state_reset();
	sim_power_on();
	sim_boot = 1;
	boot_prev = true;
	held_prev = false;
	fc06 = 0;
	sys_reset(true);
	sim_obs = obs;
	sim_outside = outside;
	sim_wake = 983;
	static jmp_buf cut;
	sim_cut_jmp = &cut;
	if (setjmp(cut)) { fprintf(stderr, "d550sys: a power cut (none is planned here)\n"); exit(3); }
	if (!setjmp(sys_end)) {
		fcpu_boot();
		for (;;) fcpu_step();
	}
	// the run has stopped: main's loop sees it and writes its outputs
}

int main(int argc, char **argv)
{
	std::vector<char *> args{argv[0]};
	const char *boot = nullptr, *flash = nullptr;
	for (int i = 1; i < argc; i++) {
		std::string a = argv[i];
		auto next = [&]() { if (++i >= argc) { fprintf(stderr, "missing value for %s\n", a.c_str()); exit(1); } return argv[i]; };
		if (a == "--sys-boot") boot = next();
		else if (a == "--sys-flash") flash = next();
		else if (a == "--sys-log") { chlog = fopen(next(), "w"); if (!chlog) { perror("--sys-log"); return 1; } }
		else if (a == "--sys-flash-out") flash_out = next();
		else if (a == "--sys-hr-out") hr_out = next();
		else args.push_back(argv[i]);
	}
	if (!boot || !flash) { fprintf(stderr, "d550sys: --sys-boot BOOT.bin --sys-flash FLASH.bin are required\n"); return 1; }
	auto b = load(boot);
	if (b.size() < sizeof bootrom) { fprintf(stderr, "d550sys: %s: the boot ROM (its first 4 KiB, the block RAM)\n", boot); return 1; }
	memcpy(bootrom, b.data(), sizeof bootrom);       // 0000-1FFF mirrors the 4 KiB block RAM (as ldsim)
	flash_img = load(flash);
	if (flash_img.empty()) { fprintf(stderr, "d550sys: %s: empty\n", flash); return 1; }
	sys_on = true;
	args.push_back(nullptr);
	int r = d550emu_main((int)args.size() - 1, args.data());
	if (chlog) fclose(chlog);
	if (flash_out) {
		FILE *f = fopen(flash_out, "wb");
		if (!f) { perror(flash_out); return 1; }
		fwrite(sim_flash, 1, SIM_FLASH_SIZE, f);
		fclose(f);
	}
	if (hr_out) {
		FILE *f = fopen(hr_out, "wb");
		if (!f) { perror(hr_out); return 1; }
		fwrite(sim_hr + 0x100000, 1, 0x8000, f);          // the tone RAM's working copy
		fwrite(sim_hr + 0x200000, 1, 64 << 15, f);        // the 64 cards'
		fclose(f);
	}
	return r;
}
