/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// Roland D-550 main board emulator (CPU side): uPD78312 + EPROM + RAMs + LA32/chorus/gate-array stubs.
// Purpose: run the real firmware (or the irom dumper) and log what it does to the LA32 etc.
//
// d550emu --irom IROM.bin --eprom EPROM.bin   (dumps of the D-550's mask ROM and its v1.02 EPROM; not in this repository)
//         [--steps N] [--trace file] [--la32-log file] [--midi-out file.syx] [--io-log file]
#include "cpu78k3.h"
#include "la32/la32.h"
#include "eq.h"
#include "chorus.h"
#include "mb87137_rom.h"
#include "sertx.h"
#include "reverb.h"
#include "mb87126_core.h"
#include "mb87126_step.h"
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <algorithm>
#include <cmath>
#include <map>
#include <string>
#include <vector>

using namespace upd78k3;

struct Machine {
	Cpu cpu;
	std::vector<uint8_t> eprom = std::vector<uint8_t>(0x10000, 0xff);
	uint8_t wram[0x2000] = {};   // IC23 C000-DFFF
	uint8_t tram[0x8000] = {};   // IC24 tone RAM (battery), banked at 8000
	uint64_t tram_writes = 0;
	// The memory card behind IC27 (docs/firmware.md, "The memory: tone RAM, card, bank
	// switching"). A model of the firmware's side, not of a card or of the gate array: the options say which byte, bit
	// or store they set, and what a slot really reads is not known (docs/system.md 4.2).
	//   --card FILE        a card: 32768 bytes behind banks 2 / 3 (offset = address - 8000H, + 4000H with P0.6 = 1), read
	//                      at start, never written back. C3:BFFF is not memory: it reads the status byte, a write is dropped
	//   --card-out FILE    the card's image at exit
	//   --card-protect     C3:BFFF bit 0 reads 0, and every write to the card is dropped
	//   --card-status V    the byte a read of C3:BFFF returns (with or without a card)
	//   --card-drop A[-B]  the card's writes number A ... B (counted from 1 over the stores to the image) are not stored
	//   --nv-drop A[-B]    the same for the tone RAM (counted over all its writes, the lines T0 / T1 of --nv-log)
	// Without any of them: no card, every read of the card's banks FFH, every write logged and dropped (the default
	// of all coverage runs: the firmware then takes C3:BFFF = FFH for "a card, not protected" and fails on the header).
	std::vector<uint8_t> card;
	bool card_protect = false;
	int card_status = -1;
	uint64_t card_writes = 0, card_dropped = 0, nv_dropped = 0;
	FILE *la32_log = nullptr, *midi_out = nullptr, *io_log = nullptr, *trace = nullptr;
	std::map<uint16_t, uint64_t> unknown_io;   // address -> access count
	uint64_t midi_bytes = 0;
	// the serial transmitter and its baud rate generator (sertx.h: the chip's account, docs/upd78312/cpu.md 6.8). The writes
	// of SCM, SCC, BRG, TxB and PMC2 (/CTS: the pin at ground in control mode, high in port mode) are taken behind the step at
	// their state: cycle mode the write cycle's state 1 (its ALE + 1), fast mode the end of the instruction (no cycles).
	// STF is raised in its state (cycle mode) or in the first step that reaches it (fast mode).
	SerTx tx;
	struct SerWr { uint16_t addr; uint8_t v; };
	std::vector<SerWr> ser_wr;           // this step's writes, in order
	struct SerCyc { int64_t t; uint16_t addr; int dbytes; };
	std::vector<SerCyc> ser_cyc;         // cycle mode: this step's SFR write cycles to them
	std::vector<int64_t> stf_due;        // STF sets not yet reached
	uint64_t ser_unmatched = 0;          // cycle mode: a write without its cycle (none expected)
	FILE *txd_log = nullptr;             // --txd-log: "STATE TXD SCK" at every change of the pins, "STATE STF" at STF's sets
	int txd_last = 1, sck_last = 1;
	void ser_step() {
		if (ser_wr.empty() && stf_due.empty() && !tx.pending((int64_t)cpu.now_state())) { ser_cyc.clear(); return; }
		const int64_t now = (int64_t)cpu.now_state();
		for (auto &pw : ser_wr) {
			int64_t w = now;
			if (cpu.cycle_mode) {
				size_t i = 0;
				for (; i < ser_cyc.size(); i++)
					if (ser_cyc[i].addr == pw.addr || (ser_cyc[i].dbytes == 2 && ser_cyc[i].addr + 1 == pw.addr)) break;
				if (i < ser_cyc.size()) {
					w = ser_cyc[i].t + 1;
					if (ser_cyc[i].dbytes != 2 || ser_cyc[i].addr + 1 == pw.addr) ser_cyc.erase(ser_cyc.begin() + i);
				} else ser_unmatched++;
			}
			if (pw.addr == 0x32) tx.set_cts(w, !(pw.v & 0x80));     // P2.7 at ground: /CTS low in control mode
			else tx.write(w, pw.addr, pw.v);
		}
		ser_wr.clear(); ser_cyc.clear();
		tx.run(now);
		size_t k = 0;
		for (size_t i = 0; i < stf_due.size(); i++) {
			if (stf_due[i] <= now) cpu.request_irq(0xffde, cpu.cycle_mode ? stf_due[i] : -1);
			else stf_due[k++] = stf_due[i];
		}
		stf_due.resize(k);
	}

	// MIDI in: scheduled bytes (time in crystal cycles, 12 MHz). Receiver: SCM.6 (RXE) on -> byte to RXB, SRF.
	// Reception errors (NEC user manual 4.4.4 (1) (b), PDF 160 / printed 4-81: "... the stop bit is low (framing error),
	// or new data is transferred to the receive buffer when the receive buffer is full (overrun error), the reception
	// error flag is set to 1 and a reception error interrupt request occurs"):
	//   overrun   a byte that arrives while the byte before it has not been read from RXB: RXB = the new byte, SRF, SEF
	//   framing   a script byte written XX! (its stop bit is low): RXB = the byte, SRF, SEF
	// Not in the manual, chosen here [O]: the buffer is "full" from the transfer until the CPU reads RXB (or RXE is
	// cleared); the erroneous byte raises SRF as every received byte does; after an overrun RXB holds the new byte.
	// The firmware relies on SRF with SEF (rx_error_int L:4B8E sets a flag, rx_int then stores the mark FEH).
	// A scheduled byte is its value, + 100H for a framing error.
	std::vector<std::pair<uint64_t, uint16_t>> midi_in;
	bool rxb_full = false;
	uint64_t rx_overruns = 0, rx_framing = 0;
	size_t midi_in_pos = 0;
	// script line "<seconds> +tm1:<us> <hex bytes>": the bytes are sent <us> after the first reload of timer 1 (TMF1, the
	// 10.24 ms tick) at or after <seconds>, so that a message meets a chosen phase of the tick (docs/firmware.md, Emulator)
	struct MidiSync { uint64_t arm, ofs; std::vector<uint16_t> bytes; bool done; };
	std::vector<MidiSync> midi_sync;
	bool tm1_reloaded = false;
	void midi_sync_fire() {
		for (auto &s : midi_sync) {
			if (s.done || s.arm > cpu.xtal) continue;
			s.done = true;
			uint64_t t = cpu.xtal + s.ofs;
			for (uint16_t b : s.bytes) { midi_in.push_back({t, b}); t += 3840; }   // 320 us per byte
			std::stable_sort(midi_in.begin() + midi_in_pos, midi_in.end(), [](auto &a, auto &b) { return a.first < b.first; });
		}
	}
	uint64_t midi_in_bytes = 0;
	void rx_poll() {
		while (midi_in_pos < midi_in.size() && midi_in[midi_in_pos].first <= cpu.xtal) {
			uint16_t w = midi_in[midi_in_pos++].second;
			if (!(cpu.sfr[0x50] & 0x40)) continue;   // receiver disabled: byte lost
			bool err = w & 0x100;                     // stop bit low
			if (err) rx_framing++;
			if (rxb_full) { err = true; rx_overruns++; }
			cpu.sfr[0x56] = w & 0xff;                 // RXB
			rxb_full = true;
			cpu.request_irq(0xffdc);                  // SRF
			if (err) cpu.request_irq(0xffda);         // SEF (default priority above SRF: served first)
			midi_in_bytes++;
		}
	}
	// script: lines "<seconds> <hex bytes...>" or "<seconds> @file.syx [gap_ms]"; bytes are spaced at 31250 baud
	// --keys: panel key matrix behind F93F (docs/system.md 4.1). The firmware writes a walking 0 to the scan lines (3F4D) and
	// reads the return lines (3F53); a pressed key pulls its return line low while its scan line is 0 (active low is [O]:
	// idle reads FF here, and the firmware only looks for changes). Script lines: <seconds> <scan 0-7> <return 0-7> [hold s].
	// The board has five scan lines, S0-S4: IC28's pins S5-S7 end at their pull-ups (service notes PDF 13 / 14,
	// docs/firmware.md "The key matrix"), so a script line on scan line 5-7 is a finger where the panel has no key: it is
	// counted, reported once on stderr and places no key (the return lines read 1 there, as on the instrument; the
	// firmware scans the lines 7-5 too and drops their codes 28H-3FH anyway: hdl/d550/README.md 1.4 item 3).
	struct Key { uint64_t on, off; int scan, ret; };
	std::vector<Key> keys;
	int keys_off_board = 0;
	bool keys_script = false;          // a --keys script was given: F93F is the matrix (FFH with no key down)
	uint8_t key_scan = 0xff;
	bool load_key_script(const char *fn) {
		FILE *f = fopen(fn, "r");
		if (!f) { perror(fn); return false; }
		char line[256];
		while (fgets(line, sizeof line, f)) {
			double t, hold = 0.2; int sc, rt;
			if (line[0] == '#' || sscanf(line, "%lf %d %d %lf", &t, &sc, &rt, &hold) < 3) continue;
			if (sc < 0 || sc > 7 || rt < 0 || rt > 7) { fprintf(stderr, "%s: scan %d return %d: no such place\n", fn, sc, rt); fclose(f); return false; }
			if (sc > 4) { keys_off_board++; continue; }
			keys.push_back({(uint64_t)(t * 12e6), (uint64_t)((t + hold) * 12e6), sc, rt});
		}
		fclose(f);
		keys_script = true;
		if (keys_off_board)
			fprintf(stderr, "%s: %d key(s) on scan lines 5-7, which the board does not have: no key placed\n", fn, keys_off_board);
		return true;
	}
	uint8_t key_read() {
		uint8_t v = 0xff;
		for (auto &k : keys) if (k.on <= cpu.xtal && cpu.xtal < k.off && !(key_scan >> k.scan & 1)) v &= ~(1 << k.ret);
		return v;
	}
	bool load_midi_script(const char *fn) {
		FILE *f = fopen(fn, "r");
		if (!f) { perror(fn); return false; }
		char *line = nullptr;   // a line of any length (a buffer of 4096 cut longer lines in two without a word)
		size_t line_cap = 0;
		uint64_t t_free = 0;   // earliest time the line is free
		auto put = [&](uint64_t t, uint16_t b) { t = std::max(t, t_free); midi_in.push_back({t, b}); t_free = t + 3840; };   // 320 us
		// hex bytes up to the end of the line; XX! = the byte with a framing error. Anything else is an error.
		auto bytes = [&](char *p, auto &&out) {
			for (;;) {
				char *e;
				long v = strtol(p, &e, 16);
				if (e == p) break;
				if (*e == '!') { v = (v & 0xff) | 0x100; e++; } else v &= 0xff;
				out((uint16_t)v);
				p = e;
			}
			while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
			if (*p && *p != '#') { fprintf(stderr, "%s: not a hex byte: %.20s\n", fn, p); return false; }
			return true;
		};
		while (getline(&line, &line_cap, f) >= 0) {
			char *p = line;
			while (*p == ' ' || *p == '\t') p++;
			if (*p == '#' || *p == '\n' || !*p) continue;
			double sec = strtod(p, &p);
			uint64_t t = (uint64_t)(sec * 12e6);
			while (*p == ' ' || *p == '\t') p++;
			if (!strncmp(p, "+tm1:", 5)) {
				MidiSync s{t, (uint64_t)(strtod(p + 5, &p) * 12), {}, false};
				if (!bytes(p, [&](uint16_t b) { s.bytes.push_back(b); })) return false;
				midi_sync.push_back(s);
			} else if (*p == '@') {
				char name[1024]; double gap = 30;
				int n = sscanf(p + 1, "%1023s %lf", name, &gap);
				(void)n;
				FILE *g = fopen(name, "rb");
				if (!g) { perror(name); return false; }
				int c; uint64_t tt = t;
				while ((c = fgetc(g)) != EOF) {
					put(tt, c);
					if (c == 0xf7) tt = t_free + (uint64_t)(gap * 12000);
				}
				fclose(g);
			} else {
				if (!bytes(p, [&](uint16_t b) { put(t, b); })) return false;
			}
		}
		free(line);
		fclose(f);
		std::stable_sort(midi_in.begin(), midi_in.end(), [](auto &a, auto &b) { return a.first < b.first; });
		return true;
	}

	// timers, all clocked from fCLK:
	// TM0/TM1 count down from MD0/MD1 at fCLK/6 or /128 (TMCn.6), underflow -> reload, TMF0 / TMF1+TMF2.
	// UDC1 (UDCC1.7 = count) counts up at fCLK/3; == CR10 -> CRF10; == CR11 -> clear, CRF11.
	// Cycle mode (chip bus captures): TMn counts on the free-running 6-state clock of the timer unit, the one its
	// accesses end on. Setting TS loads MDn at the end of the write cycle; a read returns the count before the edge
	// its cycle ends on.
	struct Tmr { uint32_t pre = 0; uint16_t cnt = 0; int64_t at = 0; bool start = false; uint8_t ctl = 0; } tm0, tm1;   // ctl: TMCn at the last step
	// edges of the count clock in the states (a, b]: fCLK/6 = the timer-unit clock; fCLK/128 = a free-running divider
	// (bench: it is not reset by TS; its phase against reset is not known, clk128_phase)
	int clk128_phase = 12;        // fCLK/128 divider: cleared by /RESET (measured 2026-11-17: 5 ... 20 fit with clock phase 2)
	int64_t tu_edges(int64_t a, int64_t b, int div = 6) {
		int ph = div == 6 ? cpu.bq.tclk_phase : clk128_phase;
		auto fl = [&](int64_t x) { x += ph; return x >= 0 ? x / div : -((-x + div - 1) / div); };
		return b > a ? fl(b) - fl(a) : 0;
	}
	// UDC1 in cycle mode (bench: q9 16-20): it counts once per 3 states on the counter-unit clock, on the phase
	// udc_phase of that clock (reads of the counter unit end on phase 0); counting starts when the UDCC1 write cycle
	// ends; a read returns the count at the end of its cycle.
	int udc_phase = 0;            // [H] (the captures give the count between two reads, not the edge)
	int64_t udc_at = 0;
	int64_t udc_edges(int64_t a, int64_t b) {       // count edges in the states (a, b]
		auto fl = [&](int64_t x) { x += cpu.bq.pclk_phase - udc_phase; return x >= 0 ? x / 3 : -((-x + 2) / 3); };
		return b > a ? fl(b) - fl(a) : 0;
	}
	uint16_t udc_step(uint16_t u, int64_t n, bool irq) {
		for (; n > 0; n--) {
			if (u == sfr16(0x0e)) { u = 0; if (irq) cpu.request_irq(0xffc6); } else u++;
			if (u == sfr16(0x0c) && irq) cpu.request_irq(0xffc4);
		}
		return u;
	}
	bool late_read(uint16_t a, int64_t t_end, uint8_t &v) {
		if ((a == 0xff1e || a == 0xff1f) && (cpu.sfr[0x7a] & 0x80)) {
			uint16_t u = udc_step(sfr16(0x1e), udc_edges(udc_at, t_end), false);
			v = a & 1 ? u >> 8 : u & 0xff;
			return true;
		}
		Tmr *t = a == 0xff88 || a == 0xff89 ? &tm0 : a == 0xff8c || a == 0xff8d ? &tm1 : nullptr;
		if (!t) return false;
		int tmc = t == &tm0 ? 0x80 : 0x82, md = t == &tm0 ? 0x8a : 0x8e;
		if (!(cpu.sfr[tmc] & 0x80)) return false;
		uint16_t c = t->cnt;
		for (int64_t n = tu_edges(t->at, t_end - 1, cpu.sfr[tmc] & 0x40 ? 128 : 6); n > 0; n--) c = c == 0 ? sfr16(md) : c - 1;
		v = a & 1 ? c >> 8 : c & 0xff;
		return true;
	}
	uint32_t udc_pre = 0;
	uint16_t sfr16(int o) { return cpu.sfr[o] | cpu.sfr[o + 1] << 8; }
	void set_sfr16(int o, uint16_t v) { cpu.sfr[o] = v & 0xff; cpu.sfr[o + 1] = v >> 8; }
	void timers(int n) {
		auto run = [&](Tmr &t, int tmc, int md, int tmo, int ic1, int ic2) {
			uint8_t c = cpu.sfr[tmc];
			uint32_t div = c & 0x40 ? 128 : 6;
			auto count = [&](int64_t when = -1) {       // when: the state of the count edge (cycle mode)
				if (t.cnt == 0) { t.cnt = sfr16(md); cpu.request_irq(ic1, when); if (ic2) cpu.request_irq(ic2, when); if (&t == &tm1) tm1_reloaded = true; }
				else t.cnt--;
			};
			auto edges = [&](int64_t to) {              // cycle mode: the count edges in the states (t.at, to]
				int64_t e = t.at + 1;
				int ph = div == 6 ? cpu.bq.tclk_phase : clk128_phase;
				e += (((-(e + ph)) % (int)div) + (int)div) % (int)div;
				for (; e <= to; e += div) count(e);
			};
			if (!(c & 0x80)) {
				// TS cleared in this step: the timer counts until the write cycle ends, and an underflow up to then
				// still raises its request (bench q13b 39, 40, 43, 48-51: the chip makes the transfer)
				if (cpu.cycle_mode && (t.ctl & 0x80)) {
					int64_t stop = cpu.bq.t;
					for (auto &w : cpu.bq.tu_log) if (w.wr && w.addr == 0xff00 + tmc) stop = w.end;
					div = t.ctl & 0x40 ? 128 : 6;
					edges(stop);                        // [H] the edge in the last state of the write: not decided by the captures
					set_sfr16(tmo, t.cnt);
				}
				t.at = cpu.bq.t; t.start = false; t.ctl = c;
				return;
			}
			t.ctl = c;
			if (cpu.cycle_mode) {
				int64_t now = cpu.bq.t;
				if (t.start) {                       // TS set in this step: MDn loaded when the write cycle ends
					t.at = now;
					for (auto &w : cpu.bq.tu_log) if (w.wr && w.addr == 0xff00 + tmc) { t.at = w.end; t.cnt = sfr16(md); }
				}
				edges(now);
				if (now > t.at) t.at = now;
			} else {
				t.pre += n;
				while (t.pre >= div) { t.pre -= div; count(); }
				t.at = cpu.bq.t;
			}
			t.start = false;
			set_sfr16(tmo, t.cnt);
		};
		run(tm0, 0x80, 0x8a, 0x88, 0xffce, 0);
		run(tm1, 0x82, 0x8e, 0x8c, 0xffd0, 0xffd2);
		if (tm1_reloaded) { tm1_reloaded = false; if (!midi_sync.empty()) midi_sync_fire(); }
		if (cpu.cycle_mode) {
			int64_t now = cpu.bq.t;
			for (auto &w : cpu.bq.tu_log) if (w.wr && w.addr == 0xff7a) udc_at = w.end;   // counting starts (or stops) here
			if (cpu.sfr[0x7a] & 0x80) {
				if (now > udc_at) { set_sfr16(0x1e, udc_step(sfr16(0x1e), udc_edges(udc_at, now), true)); udc_at = now; }
			} else udc_at = now;
		} else if (cpu.sfr[0x7a] & 0x80) {
			udc_pre += n;
			while (udc_pre >= 3) {
				udc_pre -= 3;
				uint16_t u = sfr16(0x1e);
				if (u == sfr16(0x0e)) { u = 0; cpu.request_irq(0xffc6); } else u++;
				if (u == sfr16(0x0c)) cpu.request_irq(0xffc4);
				set_sfr16(0x1e, u);
			}
		}
	}
	// effect-control port F800-F804 (gate array IC28 -> chorus/reverb?): unit select in F800, 4 data
	// bytes F801-F804; completion is signalled on INTE1 (EXIF1) with status in F9BF
	// (bit 1 = accepted, bit 0 = resend). Model: always accept after a short delay.
	// The gate array's reports, as measured from the CPU's side on the D-550 (docs/system.md 4.1):
	// two sources with an interrupt-pending latch each, the reverb port's answer
	// (ip_r, with its status bits fx_st: bit 1 = taken, bit 0 = refused) and the end of an LCD send (ip_l, read as bit 2).
	// INT2 (P2.2, INTE1) is low while either latch is set. A read of F9BF presents one source (the reverb first), returns
	// its bits and clears them and its latch; if the other is still set, INT2 falls again behind the read (a new edge).
	// A write of F800 clears fx_st only.
	bool ip_r = false, ip_l = false;
	uint8_t fx_st = 0;
	int fx_ans = -1;             // crystal cycles until the pending answer; -1: none
	uint8_t fx_ans_bits = 0;
	int lcd_busy = 0;
	FILE *fx_log = nullptr;
	// The times (crystal cycles, 12 per microsecond), measured 2026-11-29; options for other values:
	//   --ga-fx-int US    the answer this fixed time after the write of F804 (default: the measured rule, the next
	//                     frame start + 25.5 us: 25.5 ... 56.75 us; frame start = the LA32 sample boundary, 375 cycles)
	//   --ga-lcd-byte US  the LCD send: 23 us + bytes x this (default 62.5 us: two frames)
	int fx_int_fixed = -1, lcd_byte = 750;
	static const int FX_ANS_C = 306, FRAME_X = 375, LCD_FIXED = 276;
	bool int2_low() const { return ip_r || ip_l; }   // a report pending (the bus log's INT2: its re-fall at the read's time)
	// The INT2 pin (CPU INTE1, P2.2; the CPU's noise remover and edge detector make EXIF1 from it: extint.h): low while a
	// report is pending, except during the release behind every read of F9BF: high for T_REL = 32 crystal cycles from
	// that read, also for a report set in or right behind it, then low again if a report is pending, a new falling edge
	// per report (docs/system.md 7.7 [O]; the clone's d550_ga `rel_cnt`).
	static constexpr int T_REL = 32;      // four system clocks at fXX / 8: NEC asks "wider than three"
	double int2_rel_x = -1;              // the release's end (crystal cycles); the pin is high before it
	bool int2_rel_due = false;           // the release's end has not been applied to the pin yet
	void int2_update(double x) {         // the pin's level at crystal time x
		bool low = int2_low() && !(x < int2_rel_x);
		if (low == !cpu.pin(1)) return;
		cpu.set_pin(1, !low, st_of_x(x));
	}
	void report(bool &ip, double x) { ip = true; int2_update(x); }
	uint8_t f9bf_read(bool peek) {
		uint8_t v = ip_r ? fx_st : ip_l ? 0x04 : 0x00;
		if (peek) return v;
		bool was = int2_low();
		if (ip_r) { ip_r = false; fx_st = 0; } else if (ip_l) ip_l = false;
		// INT2 high at the read's cycle for T_REL; low again behind it if a report is left or set meanwhile (resolve_pins,
		// behind the step)
		pin_acc.push_back({1, cur_addr, false});
		if (bus_log && was) {
			fprintf(bus_log, "I %llu 1\n", (unsigned long long)cpu.xtal);
			if (int2_low()) fprintf(bus_log, "I %llu 0\n", (unsigned long long)cpu.xtal);
		}
		return v;
	}
	// --bus-log FILE (branch hdl-ga, the reference of hdl/d550; logging only, nothing else changes): one line per event,
	// times in crystal cycles (cpu.xtal: the start of the instruction that makes an access; a time a counter of the board
	// model reaches inside an instruction is given exactly, not at the instruction's end where the model acts on it):
	//   P T P0 PM0            the port latch / mode after a write of P0 or PM0 (and at the start)
	//   A T R|W ADDR DATA K OFF   an external data access (no fetch): K = the board model's target (E EPROM, T tone RAM,
	//                         C card window, S the card's status byte, W work RAM, L LA32, H chorus, G gate array, U none),
	//                         OFF = the offset in that memory (EPROM, tone RAM, card image), else the address
	//   S T P2                a read of P2 (bit 2 = INT2, bit 1 = the LA32's /INT)
	//   X T BITS              a write of F804: the answer armed (BITS 2 taken, 1 refused)
	//   F T FRAME STEP W1 W2  a word taken (odd parity): FRAME = LA32 samples finished before it (the emulator's reverb
	//                         applies it from that frame on)
	//   R T BITS / D T        the reverb's answer / the end of an LCD send becomes a pending report (exact time)
	//   I T 0|1               INT2 falls / rises as the reports' level, without the pin's T_REL release (a read that
	//                         leaves a report pending: 1 and 0 at the same time; hdl/d550/tools/tbrun.py applies T_REL)
	//   B T K RS BYTE         byte K of an LCD send at its exact time (276 + 750 K after the start)
	//   K ON OFF SCAN RET     a key of the --keys script (at the start)
	FILE *bus_log = nullptr;
	uint64_t la32_now = 0;            // the LA32's cycle count at the last sync (256 per sample)
	uint64_t lcd_start_t = 0;         // the crystal cycle of the running send's start (--bus-log only)
	// --ga-fx-resend A[-B]: the reverb words number A ... B (the writes of F804, counted from 1) are answered with F9BF
	// bit 0 ("again": the reverb chip's parity error output) in place of bit 1. --chorus-busy A[-B] (repeatable): the
	// reads number A ... B of F007 return 80H (the chorus chip's busy bit). Both off by default: the two error paths
	// of the firmware's effect code that the model could not enter.
	typedef std::vector<std::pair<uint64_t, uint64_t>> Ranges;
	static bool in_ranges(const Ranges &r, uint64_t n) { for (auto &e : r) if (n >= e.first && n <= e.second) return true; return false; }
	Ranges fx_resend, cho_busy, card_drop, nv_drop;
	uint64_t fx_words = 0, cho_reads = 0, fx_resends = 0, fx_parity = 0, cho_busies = 0;
	// --nv-log FILE: every write to the window 8000-BFFF with the tone RAM or the card selected, "<us> W VIEW:ADDR VALUE
	// VIEW:PC" (the line of --watch-log; views T0 / T1 tone RAM, C2 / C3 card). Every write is logged, also one that is
	// not stored (no card, --card-protect, --card-drop, --nv-drop).
	FILE *nv_log = nullptr;
	void nv_write(uint16_t a, uint8_t v) {
		if (nv_log) fprintf(nv_log, "%12.1f W %s %02X %s\n", cpu.xtal / 12.0, view_addr(a).c_str(), v, la32_who().c_str());
	}
	FILE *tone_log = nullptr;
	int32_t st_acc = 0, st_xu = 0, st_xl = 0, st_ch = 0;   // peak statistics   // per frame: int32 acc[0..7], tone words 73 (upper) / 33 (lower) as fed to the reverb core
	uint8_t fx_regs[5] = {};
	// Dry mix done by the reverb chip (MB87126). The firmware writes one coefficient per partial
	// (tone balance x partial balance) and the total volume, each in the low 11 bits of the second
	// data word: registers 70/50 = upper partial 1/2, 30/10 = lower partial 1/2 (0..647; 508 at
	// balance 50/50), 01 (also 39, 41) = total volume (0..2024, linear).
	// Partials are routed by the firmware's CTRL values: partial 1 -> output 0, partial 2 -> output 2;
	// upper on side B / A, lower on side A / B. Stereo output stage: see mix() below.
	// Measured against captures of the D-550's outputs (docs/la32_registers.md).
	int coef[4] = {508, 508, 508, 508};   // U1, U2, L1, L2
	int coef_volume = 2024;
	void fx_coef(uint8_t reg, uint16_t w) {
		int c = w & 0x7ff;
		switch (reg) {
		case 0x70: coef[0] = c; break;
		case 0x50: coef[1] = c; break;
		case 0x30: coef[2] = c; break;
		case 0x10: coef[3] = c; break;
		case 0x01: coef_volume = c; break;
		}
		fx_word[reg & 0x7f] = w & 0x3fff;
		fx_written[reg & 0x7f] = true;
		for (auto *e : {&eq_upper, &eq_lower}) if (e->uses(reg & 0x7f)) e->update(fx_word, eprom);
	}
	// per-tone EQ (eq.h); register lists in ROM table column order
	uint16_t fx_word[128] = {};
	ToneEq eq_upper{{0x18, 0x17, 0x15, 0x14, 0x1a, 0x1b, 0x1c, 0x1e}, {0x23, 0x22},
	                {0x28, 0x25, 0x24, 0x27, 0x26, 0x29, 0x2a, 0x2b, 0x2c, 0x2e}, {0x32, 0x33}};
	ToneEq eq_lower{{0x59, 0x5c, 0x5d, 0x62, 0x63, 0x64, 0x65, 0x66}, {0x68, 0x69},
	                {0x67, 0x6a, 0x6b, 0x6c, 0x6d, 0x6e, 0x6f, 0x72, 0x73, 0x78}, {0x7b, 0x7c}};
	// (column orders determined by comparing emulator register writes for known settings with the tables)
	int16_t dry_mix(const int32_t *acc) {
		// acc[0..3] = side A of outputs 0..3, acc[4..7] = side B
		double u = (double)acc[4] * coef[0] + (double)acc[2] * coef[1];
		double l = (double)acc[0] * coef[2] + (double)acc[6] * coef[3];
		double v = (eq_upper.process(u) + eq_lower.process(l)) * 2 * coef_volume / (508.0 * 2024);
		return (int16_t)std::clamp<double>(std::lround(v), -32768, 32767);
	}
	// Stereo output stage, done by the reverb chip (docs/mb87126.md "Output stage", measured 2026-11-12):
	//   dry L = (1F upper + 20 lower) / 1.3242, dry R = (5F upper + 60 lower) / 1.3242   (1.3242 = chorus balance 0, mode 0)
	//   reverb input = 7F dry R + 7E dry L (0.5 / 0.5 in output mode 0 and 1; the chorus output is not fed to the reverb)
	//   wet L = 75 x reverb out 0 + 74 x reverb out 1, wet R = 34 x reverb out 1 + 35 x reverb out 0 (reverb.h)
	//   the chorus (chorus.h): input = EQ output >> 7, output returned into the dry sums (c21/c61 x (256 out + 255)), so it reaches
//   the outputs and the reverb input through them (core path); the reverb balance dry gain (36 R / 76 L) scales dry + chorus.
	Mb87137 chorus;                 // behavioural (float) model: the non-core path, and the core path with --chorus-float
	// The chorus chip (MB87137): its program ROM interpreted word by word (mb87137_rom.h; the ROM text loaded at start-up,
	// --chorus-rom FILE for another path; CHORUS_DUMP=FILE[:FROM:COUNT] = per-word dump). Its frame m is the reverb's frame m
	// (the chorus's word 00 = the reverb's step 00, docs/system.md 7.3.4): inputs x_up = Y3b of reverb frame m - 1 and
	// x_lo = Y3a of frame m (the DAC-bus words of the stores 79 / 39, hdl/mb87126/README.md workaround 5), its output read
	// by reverb frame m + 1 (steps 1F / 5F). Frame m runs at the mix of frame m + 1, before that reverb frame, so that the
	// CPU writes of frame m's time can be taken inside it (cho_take).
	Mb87137Rom cho;
	bool chorus_on = true, chorus_float = false;
	bool cho_audio = false;              // the audio path runs the chip (--wav, the core path, the chorus on and not --chorus-float)
	uint8_t cho_sel = 0, cho_hi = 0;     // the latched select and high byte
	struct ChoWr { uint64_t frame; int word; uint8_t sel, hi, lo; };
	std::vector<ChoWr> cho_q;            // commits not yet taken, in time order: the chorus frame and the word they act from
	uint64_t cho_f = 0;                  // the chorus frame to run next (frame f = crystal cycles 375 f ... 375 f + 374)
	int32_t cho_xu = 0;                  // x_up of that frame: Y3b of the reverb frame before
	uint64_t cho_late = 0;               // commits taken in the next frame (no free word left in theirs)
	// The take of a commit at crystal cycle x (cycle mode: the end of the F001 write cycle; fast mode: the end of the
	// instruction, the nearest time it has): its frame f = x / 375 (the frame starts at the crystal cycle 375 f, the clone's
	// frame phase: docs/system.md 7.3.4 [O]) and its system clock in the frame (98.304 MHz = 8.192 per crystal cycle; 3072
	// per frame); the chip takes it between two words (Mb87137Rom::take_word: the first word without a coefficient fetch,
	// hdl/mb87137/README.md 4.4 [C: docs/mb87137.md, the write timing of 63 registers]), else before word 00 of frame f + 1.
	void cho_take(double x, uint8_t sel, uint8_t hi, uint8_t lo) {
		if (x < 0) x = 0;
		uint64_t f = (uint64_t)(x / FRAME_X);
		int clk = std::min(3071, (int)((x - (double)f * FRAME_X) * 8.192));
		int w = cho.take_word(clk);
		if (w >= 128) { f++; w = 0; cho_late++; }
		cho_q.push_back({f, w, sel, hi, lo});
	}
	// one chorus frame (cho_f), its commits taken before their words; the output into the reverb's next frame
	void cho_frame() {
		const uint64_t f = cho_f++;
		int at = 0, l, r;
		size_t k = 0;
		for (; k < cho_q.size() && cho_q[k].frame <= f; k++) {
			const int w = cho_q[k].frame < f ? 0 : cho_q[k].word;
			if (w > at) { cho.words(at, w, cho_xu, rstep.y3a); at = w; }
			cho.write(7, cho_q[k].sel); cho.write(0, cho_q[k].hi); cho.write(1, cho_q[k].lo);
		}
		cho_q.erase(cho_q.begin(), cho_q.begin() + k);
		cho.words(at, 128, cho_xu, rstep.y3a);
		cho.finish(l, r);
		rstep.chorus_l = l; rstep.chorus_r = r;
		cho_xu = rstep.y3b;
	}
	Mb87126Reverb reverb;   // reverb.h
	bool reverb_on = true;
	bool use_core = true;   // the chips' bit-exact models (default; --reverb-behavioural for the fitted EQ and reverb models)
	// The reverb chip (MB87126) as its step machine (mb87126_step.h, chip-checked on the DRAM / DAC / la32map captures, the
	// clone's hdl/mb87126 word for word). It takes the four LA32 words of the frame separately (partial 2 enters the tone
	// input one frame after partial 1) as the 16 bits of the DR bus: saturated (docs/la32_registers.md); the chorus output
	// in its steps 1F / 5F. A program word written by the CPU acts from the next frame (the gate array presents it in step
	// 7F: docs/system.md 7.7; the emulator's frame computed at the next mix). REVERB_DUMP=FILE[:FROM:COUNT]: per-step dump.
	Mb87126Step rstep;
	// REVERB_SCRIPT=FILE: the step machine's inputs in the script format of rvstep_check dump / rvprog.py
	// run_script: 'p S ADDR COEF' (hex) for every word it takes, 'f L2 L1 U2 U1 CL CR' (decimal) for every frame it runs (the
	// VHDL testbench's stimulus, hdl/mb87126). Logging only.
	FILE *rstep_script = nullptr;
	// --reverb-check / --reverb-check-old: the frame core (mb87126_core.h; in chip timing, resp. its own timing with both
	// partials of a frame summed) and a second step machine run beside the output path with the same words and chorus
	// return; every stored word compared, counts at exit (make check-reverb: rvcheck.py emu). The frame core is kept only as
	// this reference.
	Mb87126Core core_chk;
	Mb87126Step step_chk;
	int reverb_check = 0;                 // 1 chip timing, 2 the frame core's own timing
	uint64_t chk_frames = 0, chk_words = 0, chk_diff = 0, chk_first = 0, chk_step[132] = {};
	int chk_first_s = -1;
	static int16_t sat16(int32_t x) { return (int16_t)std::clamp(x, -32768, 32767); }
	double fx_value(int reg) {
		int w = fx_word[reg], e = w >> 12 & 3, m = w & 0xfff;
		if (m & 0x800) m -= 4096;
		return e ? m * std::pow(4.0, e - 1) / 2048 : 0;
	}
	double fx_or(int reg, double dflt) { return fx_written[reg] ? fx_value(reg) : dflt; }
	bool fx_written[128] = {};
	bool output_hp = true;
	bool float_mix = false;          // core path: the earlier float output mix instead of the chip's DAC values (--float-mix)
	double hpL = 0, hpR = 0, hxL = 0, hxR = 0;
	// --reverb-check: one frame of the second frame core and the second step machine, every stored word compared
	void check_frame(const int16_t w4[4]) {
		core_chk.chorus_l = step_chk.chorus_l = rstep.chorus_l; core_chk.chorus_r = step_chk.chorus_r = rstep.chorus_r;
		if (reverb_check == 1) core_chk.frame_words(w4);
		else core_chk.frame(core_chk.prod(0x70, w4[3] * 256 + 255) + core_chk.prod(0x50, w4[2] * 256 + 255),
		                    core_chk.prod(0x30, w4[1] * 256 + 255) + core_chk.prod(0x10, w4[0] * 256 + 255));
		step_chk.frame(w4);
		if (chk_frames++ < 2) return;                    // the frame core holds no sums from before its first frame
		auto cmp = [&](int i, int32_t a, int32_t b) {
			chk_words++;
			if (a != b) { if (!chk_diff++) { chk_first = chk_frames - 1; chk_first_s = i; } chk_step[i]++; }
		};
		for (int s = 0; s < 128; s++) if (Mb87126Core::OPS[s] == 'W') cmp(s, core_chk.peek(s), step_chk.peek(s));
		cmp(128, core_chk.dac_l, step_chk.dac_l); cmp(129, core_chk.dac_u, step_chk.dac_u);
		cmp(130, core_chk.y3a, step_chk.y3a); cmp(131, core_chk.y3b, step_chk.y3b);
	}
	void mix(const int32_t *acc_in, int16_t &outL, int16_t &outR) {
		// the LA32's output words as the 16 bits the DR bus carries: saturated (as measured: docs/la32_registers.md, "The output
		// sum beyond 16 bits"). The LA32 model's sum is wider; test switch
		// LA32_SUM=wide: that sum as it is, LA32_SUM=wrap: its low 16 bits, LA32_SUM=sat: the default
		static const int sum_mode = [] {
			const char *e = getenv("LA32_SUM");
			if (!e || !strcmp(e, "sat")) return 0;
			if (!strcmp(e, "wide")) return 1;
			if (!strcmp(e, "wrap")) return 2;
			fprintf(stderr, "LA32_SUM=%s: sat (default), wide or wrap\n", e);
			exit(1);
		}();
		int32_t acc_w[8];
		for (int i = 0; i < 8; i++)
			acc_w[i] = sum_mode == 1 ? acc_in[i] : sum_mode == 2 ? (int16_t)acc_in[i] : std::clamp(acc_in[i], -32768, 32767);
		const int32_t *acc = acc_w;
		double u = (double)acc[4] * coef[0] + (double)acc[2] * coef[1];
		double l = (double)acc[0] * coef[2] + (double)acc[6] * coef[3];
		double k = 2.0 * coef_volume / (508.0 * 2024);
		double xu = eq_upper.process(u) * k, xl = eq_lower.process(l) * k;
		if (!chorus_on) {
			outL = outR = (int16_t)std::clamp<double>(std::lround(xu + xl), -32768, 32767);
			return;
		}
		const double D0 = 1.3242;
		double core_wl = 0, core_wr = 0;
		if (use_core) {
			// the four words on the DR bus (lower partial 2 = B6, lower 1 = A0, upper 2 = A2, upper 1 = B4), 16 bits (with LA32_SUM
			// unset acc is saturated already; LA32_SUM=wide reaches only the behavioural path)
			const int16_t w4[4] = {sat16(acc[6]), sat16(acc[0]), sat16(acc[2]), sat16(acc[4])};
			// the chorus's frame m - 1 (its output goes into this reverb frame m), the frame's CPU writes taken between its words
			if (!chorus_float) cho_frame();
			if (reverb_check) check_frame(w4);
			if (rstep_script) fprintf(rstep_script, "f %d %d %d %d %d %d\n", w4[0], w4[1], w4[2], w4[3], rstep.chorus_l, rstep.chorus_r);
			rstep.frame(w4);
			Mb87126Outputs &rv = rstep;
			if (tone_log) {   // per frame: acc[0..7] (the LA32 words after the LA32_SUM rule), tone words 73 / 33, then eq_u, eq_l, dry_l, dry_r, wet0, wet1 and the
			                  // chorus return (this frame's input to the dry sums) chorus_l, chorus_r, W25, W30, W6B, W7A: 22 x int32
				int32_t rec[22]; std::memcpy(rec, acc, 8 * sizeof(int32_t));
				rec[8] = rstep.peek(0x73); rec[9] = rstep.peek(0x33);
				rec[10] = rv.eq_u; rec[11] = rv.eq_l; rec[12] = rv.dry_l; rec[13] = rv.dry_r; rec[14] = rv.wet0; rec[15] = rv.wet1;
				rec[16] = rv.chorus_l; rec[17] = rv.chorus_r; rec[18] = rstep.peek(0x25); rec[19] = rstep.peek(0x30); rec[20] = rstep.peek(0x6B); rec[21] = rstep.peek(0x7A);
				fwrite(rec, sizeof rec, 1, tone_log);
			}
			for (int i = 0; i < 8; i++) st_acc = std::max(st_acc, std::abs(acc[i]));
			st_xu = std::max(st_xu, std::abs(rstep.peek(0x73))); st_xl = std::max(st_xl, std::abs(rstep.peek(0x33)));
			st_ch = std::max({st_ch, std::abs((int32_t)rv.y3a), std::abs((int32_t)rv.y3b)});
			// back to the emulator's scale: word = 31.75 x (emulator unit) at full volume; the chip's flat EQ gain is 1.584
			// (step 33 / 7C), the dry coefficient 1.3242 at chorus balance 0 is in the reverb input
			const double EQ0 = 1.58398;
			double conv = 16.0 * coef_volume / (508.0 * 2024);
			xu = rv.eq_u * conv / EQ0; xl = rv.eq_l * conv / EQ0;
			double kw = 0.955 / 2.6504 * conv / (EQ0 * D0);
			core_wl = kw * (fx_or(0x75, 0.954) * rv.wet0 + fx_or(0x74, 0) * rv.wet1);
			core_wr = kw * (fx_or(0x34, 0.954) * rv.wet1 + fx_or(0x35, 0) * rv.wet0);
		}
		double dryL = (xu * fx_or(0x1f, D0) + xl * fx_or(0x20, D0)) / D0;
		double dryR = (xu * fx_or(0x5f, D0) + xl * fx_or(0x60, D0)) / D0;
		if (use_core) {
			// the chip's dry sums (steps 23 / 63: one frame after the EQ outputs, with the constant c21 x 255 that the output
			// high pass removes); they also feed the reverb input, so dry and wet keep the hardware's relative timing
			double conv = 16.0 * coef_volume / (508.0 * 2024);
			dryL = rstep.dry_l * conv / (1.58398 * D0);
			dryR = rstep.dry_r * conv / (1.58398 * D0);
		}
		double cl = 0, cr = 0;
		if (use_core && chorus_float) {
			// --chorus-float (an emulator-only mode): the earlier behavioural chorus, fed with the EQ outputs >> 7 of the frame;
			// its output returns into the next frame's dry sums as 256 x output + 255 at c21 / c61
			double ch_l = 0, ch_r = 0;
			chorus.process(rstep.eq_u >> 7, rstep.eq_l >> 7, ch_l, ch_r);
			rstep.chorus_l = (int32_t)std::lround(ch_l);
			rstep.chorus_r = (int32_t)std::lround(ch_r);
		} else if (!use_core)
			chorus.process(xu, xl, cl, cr);
		// reverb balance: dry gain in steps 36/76 (2.6504 up to balance 50, then down to 0; measured dry 1/1/1/0.49/0).
		// Applied to the dry part only (measured without chorus; whether it also scales the chorus is open).
		double rbR = fx_or(0x36, 2.6504) / 2.6504, rbL = fx_or(0x76, 2.6504) / 2.6504;
		double L = dryL * rbL + cl, R = dryR * rbR + cr;
		if (reverb_on && use_core) { L += core_wl; R += core_wr; }
		else if (reverb_on) reverb.process(fx_or(0x7f, 0.5) * dryR + fx_or(0x7e, 0.5) * dryL, L, R);
		if (use_core && reverb_on && !float_mix) {
			// the chip's DAC values (the step machine's output stage, captured on the DAC bus 2026-11-15): the 20-bit DAC in units of its top
			// 16 bits (the PCM54 word), LOWER = L, UPPER = R
			L = rstep.dac_l / 16.0;
			R = rstep.dac_u / 16.0;
		}
		// analog output coupling: first-order high pass, 19.93 Hz = the clone's pole 1 - 1/256 (the instrument: 19.65 Hz left,
		// 20.05 Hz right, the A/B of 2026-12-07 evening over 2092 lines below 150 Hz; an onset fit to the captures of 2026-11-12 gave 25 Hz;
		// it removes the DC of narrow pulse waves within ~15 ms)
		if (output_hp) {
			const double a = 1.0 - 1.0 / 256;
			hpL = a * (hpL + L - hxL); hxL = L; L = hpL;
			hpR = a * (hpR + R - hxR); hxR = R; R = hpR;
		}
		outL = (int16_t)std::clamp<double>(std::lround(L), -32768, 32767);
		outR = (int16_t)std::clamp<double>(std::lround(R), -32768, 32767);
	}

	// LCD (HD44780-type, 2 x 40) behind a gate-array buffer: the firmware writes a command byte to F840,
	// data bytes to F841.., then any write to F87F sends the buffer (first byte = instruction, rest = data).
	std::vector<uint8_t> lcd_seq;
	uint8_t lcd_buf[0x3f] = {}, lcd_snap[0x3f] = {};
	int lcd_end = -1;            // the end register: the last buffer address written (measured 2026-11-29, tests L3 / L4)
	int lcd_send_end = -1, lcd_elapsed = 0;   // the running send: its last byte, crystal cycles since its start
	uint8_t ddram[0x80], cgram[0x40] = {};
	int lcd_addr = 0;
	bool lcd_cg = false, lcd_dirty = false;
	FILE *lcd_log = nullptr;
	// A write of F87F starts a send of buffer[0 ... end] (ignored while one runs); the bytes are the buffer as it was
	// at the start (L4: a byte rewritten 28 us into the send went out old); a buffer write during the send moves its
	// end, not before the byte in progress (L4: the send cut to two bytes); the LCD gets the bytes at the send's end.
	void lcd_start() {
		if (lcd_busy > 0 || lcd_end < 0) return;
		memcpy(lcd_snap, lcd_buf, sizeof lcd_snap);
		lcd_start_t = cpu.xtal;
		lcd_send_end = lcd_end;
		lcd_elapsed = 0;
		lcd_busy = LCD_FIXED + lcd_byte * (lcd_send_end + 1);
		if (lcd_busy < 1) lcd_busy = 1;
	}
	void lcd_buf_write(int idx, uint8_t v) {
		lcd_buf[idx] = v; lcd_end = idx;
		if (lcd_busy > 0) {
			int now = lcd_byte > 0 ? std::max(0, (lcd_elapsed - LCD_FIXED) / lcd_byte) : lcd_send_end;
			lcd_send_end = std::max(idx, std::min(now, lcd_send_end));
			lcd_busy = std::max(1, LCD_FIXED + lcd_byte * (lcd_send_end + 1) - lcd_elapsed);
		}
	}
	void lcd_trigger() {   // the send's end: its bytes to the LCD
		lcd_seq.assign(lcd_snap, lcd_snap + lcd_send_end + 1);
		if (bus_log)
			for (size_t k = 0; k < lcd_seq.size(); k++)
				fprintf(bus_log, "B %llu %zu %d %02X\n", (unsigned long long)(lcd_start_t + LCD_FIXED + (uint64_t)lcd_byte * k), k, k > 0, lcd_seq[k]);
		if (lcd_seq.empty()) return;
		uint8_t c = lcd_seq[0];
		if (c & 0x80) { lcd_addr = c & 0x7f; lcd_cg = false; }
		else if (c & 0x40) { lcd_addr = c & 0x3f; lcd_cg = true; }
		else if (c == 0x01) { memset(ddram, ' ', sizeof ddram); lcd_addr = 0; lcd_cg = false; lcd_dirty = true; }
		for (size_t i = 1; i < lcd_seq.size(); i++) {
			if (lcd_cg) { cgram[lcd_addr & 0x3f] = lcd_seq[i]; lcd_addr++; }
			else { ddram[lcd_addr & 0x7f] = lcd_seq[i]; lcd_addr++; lcd_dirty = true; }
		}
		lcd_seq.clear();
		if (lcd_dirty && lcd_log) { fprintf(lcd_log, "%10llu |%s|\n", (unsigned long long)cpu.cycles, lcd_line(0).c_str());
			fprintf(lcd_log, "%10s |%s|\n", "", lcd_line(1).c_str()); lcd_dirty = false; }
	}
	std::string lcd_line(int row) {
		std::string s;
		for (int i = 0; i < 40; i++) { uint8_t ch = ddram[row * 0x40 + i]; s += ch >= 0x20 && ch < 0x7f ? (char)ch : ch < 8 ? '#' : '?'; }
		return s;
	}

	// --- bank window 8000-BFFF, selected by P0[7:5] (see docs/hardware.md) ---
	// bank = P0.5*4 + P0.7*2 + P0.6, banks as in MAME's eram_map: 0-1 tone RAM, 2-3 card, 4-5 EPROM 8000,
	// 6-7 EPROM C000 (16 KiB each, odd banks = upper half for RAM/card; EPROM banks mirror).
	// Evidence: code runs at P0=20H/A0H, settings at BF00 with P0=40H (38D5), card at 80H/C0H (38DB, 38C3, BFFF).
	uint8_t p0() { return cpu.sfr[0x00]; }
	int bank() { return (p0() >> 5 & 1) << 2 | (p0() >> 7 & 1) << 1 | (p0() >> 6 & 1); }
	int bank_kind() { int b = bank(); return b >= 4 ? 0 : b >= 2 ? 2 : 1; }   // 0 EPROM, 1 tone RAM, 2 card
	uint32_t bank_off(uint16_t a) {
		int b = bank();
		if (b >= 4) return (a & 0x3fff) | (b >= 6 ? 0x4000 : 0);   // EPROM 8000 / C000
		return (a & 0x3fff) | (b & 1 ? 0x4000 : 0);
	}

	void io(const char *fmt, ...) {
		if (!io_log) return;
		va_list ap; va_start(ap, fmt);
		fprintf(io_log, "%10llu %04X ", (unsigned long long)cpu.cycles, cpu.current().pc);
		vfprintf(io_log, fmt, ap); fputc('\n', io_log);
		va_end(ap);
	}

	// --bus-log: the target of an external access as read() / write() decide it, and the offset in that memory
	char bus_target(uint16_t a, uint32_t &off) {
		off = a;
		if (a < 0x8000) return 'E';
		if (a < 0xc000) {
			switch (bank_kind()) {
			case 0: off = 0x8000 + bank_off(a); return 'E';
			case 1: off = bank_off(a); return 'T';
			default: off = bank_off(a); return a == 0xbfff && bank() == 3 ? 'S' : 'C';
			}
		}
		if (a < 0xe000) { off = a - 0xc000; return 'W'; }
		if (a < 0xe800) return 'L';
		if (a >= 0xf000 && a <= 0xf007) return 'H';
		if (a == 0xf9bf || a == 0xf97f || a == 0xf93f || (a >= 0xf800 && a <= 0xf804) || (a >= 0xf840 && a <= 0xf87f)) return 'G';
		return 'U';
	}
	void bus_access(uint16_t a, uint8_t v, bool wr) {
		uint32_t off;
		char k = bus_target(a, off);
		fprintf(bus_log, "A %llu %c %04X %02X %c %X\n", (unsigned long long)cpu.xtal, wr ? 'W' : 'R', a, v, k, off);
	}
	uint8_t read_ext(uint16_t a) { uint8_t v = read(a, false); if (bus_log) bus_access(a, v, false); return v; }
	void write_ext(uint16_t a, uint8_t v) { if (bus_log) bus_access(a, v, true); write(a, v); }
	uint8_t read(uint16_t a, bool peek) {
		if (a < 0x8000) return eprom[a];          // 0000-1FFF only reached when irom disabled
		if (a < 0xc000) {
			switch (bank_kind()) {
			case 0: return eprom[0x8000 + bank_off(a)];
			case 1: return tram[bank_off(a)];
			default:
				if (!peek) io("card rd %04X", a);
				if (a == 0xbfff && bank() == 3)   // the status byte; the empty slot reads F8H [D: bench T1]
					return card_status >= 0 ? card_status : card.empty() ? 0xf8 : card_protect ? 0xfe : 0xff;
				return card.empty() ? 0xff : card[bank_off(a)];   // no card: FFH
			}
		}
		if (a < 0xe000) return wram[a - 0xc000];
		if (a < 0xe800) return la32_read(a, peek);
		if (a >= 0xf000 && a <= 0xf007) {   // MB87137: never busy, except the reads of F007 that --chorus-busy names
			if (!peek) io("chorus rd %04X", a);
			if (a == 0xf007 && !peek && in_ranges(cho_busy, ++cho_reads)) { cho_busies++; return 0xff; }
			return 0x7f;            // F007 reads 7FH on the instrument, bit 7 never set [D: bench C2]
		}
		if (a == 0xf9bf || a == 0xf97f) { if (!peek) cur_addr = a; uint8_t v = f9bf_read(peek); if (!peek) io("rd F9BF=%02X", v); return v; }   // F97F: the alias [D]
		if (a == 0xf93f && keys_script) return key_read();
		if (!peek) { unknown_io[a]++; io("rd %04X", a); }
		return 0xff;
	}
	void write(uint16_t a, uint8_t v) {
		if (a < 0x8000) { io("WRITE TO ROM %04X=%02X", a, v); return; }
		if (a < 0xc000) {
			switch (bank_kind()) {
			case 0: io("WRITE TO EPROM BANK %04X=%02X P0=%02X", a, v, p0()); return;
			case 1:
				nv_write(a, v); tram_writes++;
				if (in_ranges(nv_drop, tram_writes)) { nv_dropped++; return; }
				tram[bank_off(a)] = v; return;
			default:
				nv_write(a, v); io("card wr %04X=%02X", a, v);
				if (card.empty() || card_protect || (a == 0xbfff && bank() == 3)) return;
				if (in_ranges(card_drop, ++card_writes)) { card_dropped++; return; }
				card[bank_off(a)] = v; return;
			}
		}
		if (a < 0xe000) { wram[a - 0xc000] = v; return; }
		if (a < 0xe800) { la32_write(a, v); return; }
		if (a >= 0xf000 && a <= 0xf007) {
			io("chorus wr %04X=%02X", a, v);
			if (fx_log) fprintf(fx_log, "%10llu chorus %X=%02X\n", (unsigned long long)cpu.cycles, a & 7, v);
			chorus.write(a & 7, v);
			// the chip latches the select (F007) and the high byte (F000) at once; the write of F001 commits, and the chip
			// takes it between two program words (cho_take), at the end of the access's cycle: resolved behind the step
			// (resolve_pins), as the pin changes made by an access. Without the audio path nothing reads the chip: at once.
			if ((a & 7) == 7) cho_sel = v;
			else if ((a & 7) == 0) cho_hi = v;
			else if ((a & 7) == 1 && cho_audio) { pin_acc.push_back({PIN_CHO, a, true, cho_sel, cho_hi, v}); return; }
			cho.write(a & 7, v);
			return;
		}
		if (a >= 0xf840 && a <= 0xf87e) { lcd_buf_write(a - 0xf840, v); return; }
		if (a == 0xf87f) { lcd_start(); return; }
		if (a == 0xf93f) { key_scan = v; if (keys_script) return; }
		if (a >= 0xf800 && a <= 0xf804) {
			fx_regs[a - 0xf800] = v;
			io("fx wr %04X=%02X", a, v);
			if (a == 0xf800) fx_st = 0;   // a write of F800 clears the status bits, not INT2 [D: bench G3b]
			if (a == 0xf804) {
				// the fx log has every word the CPU wrote, a refused one too
				if (fx_log) fprintf(fx_log, "%10llu reverb %02X %02X %02X %02X %02X\n", (unsigned long long)cpu.cycles,
					fx_regs[0], fx_regs[1], fx_regs[2], fx_regs[3], fx_regs[4]);
				int ones = 0;
				for (int i = 0; i < 5; i++) ones += __builtin_popcount(fx_regs[i]);
				bool again = !(ones & 1);   // even parity: refused and dropped [D: bench G4 / G5]
				if (again) fx_parity++;
				if (in_ranges(fx_resend, ++fx_words) && !again) { again = true; fx_resends++; }   // --ga-fx-resend: a refusal of a right word (a fault)
				// a refused word (even parity, or --ga-fx-resend) reaches no model: the D-550 drops it
				if (!again) {
					if (bus_log) fprintf(bus_log, "F %llu %llu %02X %04X %04X\n", (unsigned long long)cpu.xtal,
						(unsigned long long)(la32_now ? (la32_now - 1) / 256 : 0), fx_regs[0] & 0x7f,
						(fx_regs[2] << 8 | fx_regs[1]) & 0x3fff, (fx_regs[4] << 8 | fx_regs[3]) & 0x3fff);
					fx_coef(fx_regs[0], (uint16_t)(fx_regs[4] << 8 | fx_regs[3]));
					reverb.write(fx_regs[0], (uint16_t)(fx_regs[2] << 8 | fx_regs[1]), (uint16_t)(fx_regs[4] << 8 | fx_regs[3]));
					rstep.write(fx_regs[0], (uint16_t)(fx_regs[2] << 8 | fx_regs[1]), (uint16_t)(fx_regs[4] << 8 | fx_regs[3]));
					if (rstep_script) fprintf(rstep_script, "p %02X %04X %04X\n", fx_regs[0] & 0x7f, (fx_regs[2] << 8 | fx_regs[1]) & 0x3fff,
					                          (fx_regs[4] << 8 | fx_regs[3]) & 0x3fff);
					core_chk.write(fx_regs[0], (uint16_t)(fx_regs[2] << 8 | fx_regs[1]), (uint16_t)(fx_regs[4] << 8 | fx_regs[3]));
					step_chk.write(fx_regs[0], (uint16_t)(fx_regs[2] << 8 | fx_regs[1]), (uint16_t)(fx_regs[4] << 8 | fx_regs[3]));
				}
				if (bus_log) fprintf(bus_log, "X %llu %d\n", (unsigned long long)cpu.xtal, again ? 1 : 2);
				fx_ans_bits = again ? 0x01 : 0x02;
				fx_ans = fx_int_fixed >= 0 ? fx_int_fixed : FRAME_X - (int)(cpu.xtal % FRAME_X) + FX_ANS_C;
			}
			return;
		}
		unknown_io[a]++;
		io("wr %04X=%02X", a, v);
	}

	// --- LA32 (MB87136) at E000-E7FF: offset = A0-5 | A8-10 << 6 (Nuked-MT32 model, GPL) ---
	la32_t la32;
	std::vector<uint8_t> pcm = std::vector<uint8_t>(1 << 20, 0);   // LA32 byte addresses; ROMs at 0x40000-0xBFFFF
	// A/D converter (NEC manual 4.5, PDF 165-170). ADM: bit 7 CS = convert, bit 6
	// TRG = wait for the external trigger (not modelled: the converter stands still), bit 4 FR (one conversion = 120
	// states, else 180), bits 2-1 the input, bit 0 MS: 1 = select mode (that input again and again), 0 = scan mode (AN0
	// ... that input in turn). A write of ADM starts anew ("the conversion operation is stopped, then initialized"); at
	// the end of each conversion ADCR = the input's value and ADF (ADIC bit 7) is set. The inputs: --an N=VALUE per
	// input, --adcr VALUE for all four; 0 without either (ADCR then reads 0, as before the model).
	int an[4] = {0, 0, 0, 0};
	bool adc_on = false;
	int adc_left = 0, adc_ch = 0;
	void adc_start(uint8_t adm) {
		adc_on = (adm & 0x80) && !(adm & 0x40);
		adc_ch = adm & 0x01 ? adm >> 1 & 3 : 0;
		adc_left = adm & 0x10 ? 120 : 180;
	}
	uint64_t la32_ints = 0;    // falls of the LA32's /INT
	// ---- the external interrupt pins (cpu.set_pin; the CPU's noise remover: extint.h, docs/upd78312/cpu.md 6.9) ----
	// Pin times are on the CPU's state count (cpu.now_state()); between two steps cpu.xtal belongs to it.
	int cpu_div() const { return cpu.sfr[0x44] & 0x20 ? 8 : cpu.sfr[0x44] & 0x10 ? 4 : 2; }
	double st_of_x(double x) const { return cpu.now_state() + (x - (double)cpu.xtal) / cpu_div(); }
	double x_of_st(double st) const { return (double)cpu.xtal + (st - cpu.now_state()) * cpu_div(); }
	// A pin change made by a CPU access (the LA32's clear by a high-byte write, the read of F9BF) happens at that access's
	// bus cycle, whose state the cycle model knows only when the instruction has run: it is resolved behind the step
	// (resolve_pins) at the end of the access's cycle (its strobe's rise). Fast mode has no cycles: the end of the
	// instruction, the nearest time it has (the accesses of an instruction come at its end more than at its start).
	struct PinAcc { int pin; uint16_t addr; bool wr; uint8_t sel = 0, hi = 0, lo = 0; };   // pin 1 (INT2): a read of F9BF, the release
	static constexpr int PIN_CHO = 9;    // not a pin: the chorus chip's commit (F001), its select and data bytes (cho_take)
	std::vector<PinAcc> pin_acc;
	struct Cyc { uint64_t t; int len; uint16_t addr; bool wr; };
	std::vector<Cyc> step_cyc;           // cycle mode: the external data cycles of the step
	uint16_t cur_addr = 0;               // the address of the external access being made
	uint64_t pin_acc_unmatched = 0;      // cycle mode: an access without its cycle (none expected)
	void resolve_pins() {
		for (auto &pa : pin_acc) {
			double t = cpu.now_state();
			if (cpu.cycle_mode) {
				size_t i = 0;
				for (; i < step_cyc.size(); i++) if (step_cyc[i].addr == pa.addr && step_cyc[i].wr == pa.wr) break;
				if (i < step_cyc.size()) { t = (double)(step_cyc[i].t + step_cyc[i].len); step_cyc.erase(step_cyc.begin() + i); }
				else pin_acc_unmatched++;
			}
			if (pa.pin == PIN_CHO) cho_take(x_of_st(t), pa.sel, pa.hi, pa.lo);
			else if (pa.pin == 0) {   // the LA32's /INT rises in the clock of the clear; no test in front of it reports any more
				cpu.set_pin(0, true, t);
				la32.clear_at(x_of_st(t) * 256.0 / 375.0);
			}
			else {
				double x = x_of_st(t);
				int2_rel_x = x + T_REL; int2_rel_due = true;   // every read: high for T_REL (d550_ga rel_cnt)
				int2_update(x);
			}
		}
		pin_acc.clear(); step_cyc.clear();
	}
	static int la32_off(uint16_t a) { return (a & 0x3f) | ((a >> 8) & 7) << 6; }
	// --la32-log-pc: every line of the LA32 log gets a fourth column, VIEW:ADDR of the instruction that made the access
	// (the views of --cover), and the reads (the interrupt status) are logged too, as "<us> RD <value> VIEW:ADDR".
	// Off by default: the three-column log is what the shift test compares and what the other tools read; an
	// instruction's address moves in a shifted build.
	bool la32_log_pc = false;
	int view_id(uint16_t a) { return a < 0x2000 && !cpu.irom_enabled ? 1 : a < 0x8000 ? 0 : a < 0xc000 ? 2 + bank() : 10; }
	static const char *view_name(int id) {
		static const char *n[12] = {"L", "E", "T0", "T1", "C2", "C3", "B4", "B4", "B6", "B6", "R", "INT"};
		return n[id];
	}
	// VIEW:ADDR of an address as the CPU sees it now (the views of --cover: L, E with /EA low, the window's bank, R = C000 and up)
	std::string view_addr(uint16_t a) {
		char b[16];
		snprintf(b, sizeof b, "%s:%04X", view_name(view_id(a)), a);
		return b;
	}
	std::string la32_who() { return view_addr(cpu.current().pc); }

	// --watch LO[-HI][:r|w] (repeatable), --watch-log FILE: one line per data access of the CPU to an address of a range,
	// "<us> R|W VIEW:ADDR VALUE VIEW:PC" (time and views as in the LA32 log with --la32-log-pc). Every memory the CPU reads
	// or writes as data: mask ROM, EPROM, the window, work RAM, devices, internal RAM, SFRs; instruction fetches are not
	// accesses. The pushes and the vector read of an interrupt entry have INT in place of the instruction's address.
	// --watch-sum FILE: the same accesses counted instead of listed (a run of minutes makes millions): at exit one line
	// per address, direction and accessing instruction, "R|W VIEW:ADDR VIEW:PC COUNT". Both files can be asked for.
	struct Watch { uint16_t lo, hi; bool rd, wr; };
	std::vector<Watch> watches;
	FILE *watch_log = nullptr;
	bool watch_sum_on = false;
	std::map<uint64_t, uint64_t> watch_sum;   // (view of the address, address, direction, view of the PC, PC) -> count
	void watch(uint16_t a, uint8_t v, bool wr) {
		for (auto &w : watches) {
			if (a < w.lo || a > w.hi || !(wr ? w.wr : w.rd)) continue;
			bool irq = cpu.in_irq_entry || !cpu.has_current();
			if (watch_log) fprintf(watch_log, "%12.1f %c %s %02X %s\n", cpu.xtal / 12.0, wr ? 'W' : 'R', view_addr(a).c_str(), v,
				irq ? "INT" : la32_who().c_str());
			if (watch_sum_on) {
				uint16_t pc = irq ? 0 : cpu.current().pc;
				watch_sum[(uint64_t)view_id(a) << 40 | (uint64_t)a << 24 | (uint64_t)wr << 20 | (uint64_t)(irq ? 11 : view_id(pc)) << 16 | pc]++;
			}
			return;
		}
	}
	void watch_sum_write(const char *fn) {
		FILE *f = fopen(fn, "w");
		if (!f) { perror(fn); return; }
		for (auto &e : watch_sum) {
			uint64_t k = e.first;
			int pv = k >> 16 & 15;
			fprintf(f, "%c %s:%04X ", k >> 20 & 1 ? 'W' : 'R', view_name(k >> 40), (unsigned)(k >> 24 & 0xffff));
			if (pv == 11) fprintf(f, "INT"); else fprintf(f, "%s:%04X", view_name(pv), (unsigned)(k & 0xffff));
			fprintf(f, " %llu\n", (unsigned long long)e.second);
		}
		fclose(f);
	}

	// --calls FILE: a shadow call stack. A frame is opened by a CALL (C) and by an interrupt entry (I) and closed by the
	// RET / RETI that finds SP where the frame left it; frames whose return address was dropped from the stack are closed
	// without statistics ("abandoned"). Per entry: the number of calls; the stack it needed below the caller's SP, its
	// own return address (interrupt: PC and PSW) included, without and with the interrupts served inside it; the time
	// from the start of the CALL (the interrupt entry) to the end of the return, with and without those interrupts.
	// --mark VIEW:ADDR: the times at which an instruction is executed (distance min / mean / max); --mark-log FILE: each.
	struct Frame { std::string key; uint16_t base, sp_entry, own_min, all_min; uint64_t t0, irq_t; bool irq; };
	struct CallStat { uint64_t n = 0; int own = 0, all = 0; uint64_t t_sum = 0, t_min = UINT64_MAX, t_max = 0, o_sum = 0, o_min = UINT64_MAX, o_max = 0; };
	struct Mark { std::string key; uint64_t n = 0, last = 0, d_sum = 0, d_min = UINT64_MAX, d_max = 0; };
	bool calls_on = false;
	std::vector<Frame> frames;
	std::map<std::string, CallStat> call_stat;
	std::vector<Mark> marks;
	FILE *mark_log = nullptr;
	uint64_t frames_abandoned = 0, rets_unmatched = 0;
	uint16_t sp_low = 0xffff; std::string sp_low_at = "-";
	void frame_close(uint64_t now, bool stat) {
		Frame f = frames.back();
		frames.pop_back();
		if (stat) {
			CallStat &s = call_stat[f.key];
			uint64_t t = now - f.t0, o = t - f.irq_t;
			s.n++;
			s.own = std::max(s.own, f.base - f.own_min); s.all = std::max(s.all, f.base - f.all_min);
			s.t_sum += t; s.t_min = std::min(s.t_min, t); s.t_max = std::max(s.t_max, t);
			s.o_sum += o; s.o_min = std::min(s.o_min, o); s.o_max = std::max(s.o_max, o);
		} else frames_abandoned++;
		if (!frames.empty()) {
			Frame &p = frames.back();
			p.all_min = std::min(p.all_min, f.all_min);
			if (f.irq) p.irq_t += now - f.t0;
			else { p.own_min = std::min(p.own_min, f.own_min); p.irq_t += f.irq_t; }
		}
	}
	// after a step: sp0 / t0 = SP and time before it, irq = an interrupt was entered in front of the instruction
	void calls_step(uint16_t sp0, uint64_t t0, bool irq) {
		const upd78k3::Insn &in = cpu.current();
		uint16_t sp_pre = sp0;
		if (irq) {
			while (!frames.empty() && frames.back().sp_entry < sp0) frame_close(t0, false);
			sp_pre = sp0 - 4;
			frames.push_back({"I " + view_addr(in.pc), sp0, sp_pre, sp_pre, sp_pre, t0, 0, true});
		}
		bool call = in.mn.compare(0, 4, "CALL") == 0, ret = in.mn == "RET" || in.mn == "RETI";
		if (call || ret) while (!frames.empty() && frames.back().sp_entry < sp_pre) frame_close(t0, false);
		if (call && cpu.sp == (uint16_t)(sp_pre - 2))
			frames.push_back({"C " + view_addr(cpu.pc), sp_pre, cpu.sp, cpu.sp, cpu.sp, irq ? cpu.xtal - cpu.last_xtal : t0, 0, false});
		else if (ret) {
			if (!frames.empty() && frames.back().sp_entry == sp_pre) frame_close(cpu.xtal, true);
			else rets_unmatched++;
		}
		if (!frames.empty()) {
			Frame &f = frames.back();
			if (cpu.sp < f.own_min) f.own_min = cpu.sp;
			if (cpu.sp < f.all_min) f.all_min = cpu.sp;
		}
		uint16_t lowest = std::min(cpu.sp, sp_pre);
		if (lowest < sp_low && lowest >= 0xc000) { sp_low = lowest; sp_low_at = view_addr(in.pc); }
		for (auto &mk : marks) {
			if (mk.key != view_addr(in.pc)) continue;
			if (mk.n) { uint64_t d = t0 - mk.last; mk.d_sum += d; mk.d_min = std::min(mk.d_min, d); mk.d_max = std::max(mk.d_max, d); }
			mk.n++; mk.last = t0;
			if (mark_log) fprintf(mark_log, "%12.1f %s\n", t0 / 12.0, mk.key.c_str());
		}
	}
	void calls_write(const char *fn) {
		FILE *f = fopen(fn, "w");
		if (!f) { perror(fn); return; }
		fprintf(f, "# d550emu --calls. C / I VIEW:ADDR: an entry reached by CALL / by an interrupt; calls; stack bytes below the\n"
		           "# caller's SP (return address or PC + PSW included) without / with the interrupts served inside; time in us from the\n"
		           "# call to the end of the return min mean max; the same without those interrupts. S: the lowest SP of the run and the\n"
		           "# instruction that reached it. M VIEW:ADDR: executions of a marked instruction, distance in us min mean max.\n"
		           "# F: frames abandoned (return address dropped), RET / RETI without a frame, frames open at the end.\n");
		for (auto &c : call_stat) {
			const CallStat &s = c.second;
			fprintf(f, "%s %llu %d %d %.1f %.1f %.1f %.1f %.1f %.1f\n", c.first.c_str(), (unsigned long long)s.n, s.own, s.all,
				s.t_min / 12.0, s.t_sum / 12.0 / s.n, s.t_max / 12.0, s.o_min / 12.0, s.o_sum / 12.0 / s.n, s.o_max / 12.0);
		}
		fprintf(f, "S %04X %s\n", sp_low, sp_low_at.c_str());
		for (auto &mk : marks) {
			if (mk.n > 1) fprintf(f, "M %s %llu %.1f %.1f %.1f\n", mk.key.c_str(), (unsigned long long)mk.n, mk.d_min / 12.0, mk.d_sum / 12.0 / (mk.n - 1), mk.d_max / 12.0);
			else fprintf(f, "M %s %llu - - -\n", mk.key.c_str(), (unsigned long long)mk.n);
		}
		fprintf(f, "F %llu %llu %zu\n", (unsigned long long)frames_abandoned, (unsigned long long)rets_unmatched, frames.size());
		fclose(f);
	}
	uint8_t la32_read(uint16_t a, bool peek) {
		uint8_t v = la32.read(la32_off(a));
		if (!peek) io("la32 rd %03X=%02X", la32_off(a), v);
		if (!peek && la32_log && la32_log_pc) fprintf(la32_log, "%12.1f RD  %02X %s\n", cpu.xtal / 12.0, v, la32_who().c_str());
		return v;
	}
	void la32_write(uint16_t a, uint8_t v) {
		int off = la32_off(a);
		cur_addr = a;
		la32.write(off, v);
		if (la32_log && la32_log_pc) fprintf(la32_log, "%12.1f %03X %02X %s\n", cpu.xtal / 12.0, off, v, la32_who().c_str());
		else if (la32_log) fprintf(la32_log, "%12.1f %03X %02X\n", cpu.xtal / 12.0, off, v);
	}

	bool sfr_read(uint16_t a, uint8_t &v) {
		// A port read takes the pin of a bit in input mode and the output latch of a bit in output mode [M: Figures 4-2,
		// 4-3, PDF 81-82; Table 4-2, PDF 90]; the D-550's
		// pins: docs/system.md 3.2, the clone's 7.3.3.
		if ((a & 0xff) == 0x00) {   // P0: inputs read 1 (P0.4: the /EA net, R40 to +5 V; the others are not driven)
			v = (cpu.sfr[0x00] & ~cpu.sfr[0x20]) | cpu.sfr[0x20];
			return true;
		}
		if ((a & 0xff) == 0x02) {   // P2 (pins; .0 - .5 are control pins): .0 NMI (pull-up), .1 LA32 /INT, .2 INT2, .3 INTE2
			// (pull-up), .4 TxD and .5 RxD at the line's idle level 1 (the emulator's serial lines are byte-level), .6 the
			// latch as an output, else 1, .7 /CTS at ground
			uint8_t pm = cpu.sfr[0x22];
			v = (cpu.pin(3) ? 0x01 : 0x00) | (cpu.pin(0) ? 0x02 : 0x00) | (cpu.pin(1) ? 0x04 : 0x00) | (cpu.pin(2) ? 0x08 : 0x00) |
			    0x30 | ((pm & 0x40) ? 0x40 : (cpu.sfr[0x02] & 0x40));
			if (bus_log) fprintf(bus_log, "S %llu %02X\n", (unsigned long long)cpu.xtal, v);
			return true;
		}
		// (ADCR, FF6A, is the SFR as the converter model leaves it: adc_start and tick. The firmware converts AN1, the
		// tone RAM's battery, and AN2, the card's, and takes a result below 84H as an empty battery: docs/system.md 3.4.)
		if ((a & 0xff) == 0x56) rxb_full = false;   // RXB read: the receive buffer is free again (see midi_in)
		return false;
	}

	bool sfr_write(uint16_t a, uint8_t v) {
		uint8_t r = a & 0xff;
		switch (r) {
		case 0x57:   // TXB (write only): the transmitter takes it behind the step (ser_step)
			ser_wr.push_back({r, v});
			return true;
		case 0x50:   // SCM
			cpu.sfr[r] = v;
			if (!(v & 0x40)) rxb_full = false;   // RXE off: "reception hardware stands by in the initial state"
			ser_wr.push_back({r, v});
			return true;
		case 0x52: case 0x53: case 0x32:   // SCC, BRG, PMC2 (stored as written; the transmitter takes them behind the step)
			cpu.sfr[r] = v;
			ser_wr.push_back({r, v});
			return true;
		case 0x80: case 0x82: {   // TMC0/TMC1: setting TS loads MD into TM (also when already running)
			cpu.sfr[r] = v;
			if (v & 0x80) { Tmr &t = r == 0x80 ? tm0 : tm1; t.cnt = sfr16(r == 0x80 ? 0x8a : 0x8e); t.pre = 0; t.start = true; }
			return true;
		}
		case 0x68:   // ADM: every write stops the converter and starts it anew (if CS is set)
			cpu.sfr[r] = v;
			adc_start(v);
			return true;
		case 0x00:   // P0: bank select, and P0.4 = /EA
			if ((cpu.sfr[0] ^ v) & 0xe0) io("P0 %02X -> %02X", cpu.sfr[0], v);
			cpu.sfr[r] = v;
			ea_update();
			if (bus_log) fprintf(bus_log, "P %llu %02X %02X\n", (unsigned long long)cpu.xtal, cpu.sfr[0x00], cpu.sfr[0x20]);
			return true;
		case 0x20:   // PM0: P0.4 drives /EA only as an output
			cpu.sfr[r] = v;
			ea_update();
			if (bus_log) fprintf(bus_log, "P %llu %02X %02X\n", (unsigned long long)cpu.xtal, cpu.sfr[0x00], cpu.sfr[0x20]);
			return true;
		}
		return false;
	}

	// /EA (CPU pin 51) and P0.4 (pin 5) are one net with R40 (15 k) to +5 V (service notes p. 13).
	// The pin is low only while P0.4 is an output (PM0.4 = 0) and its latch is 0; then the CPU reads
	// 0000-1FFF from the EPROM instead of the mask ROM (manual 2.1.10). The firmware does this at 21A5 (L.A. chip test).
	void ea_update() {
		bool low = !(cpu.sfr[0x20] & 0x10) && !(cpu.sfr[0x00] & 0x10);
		if (cpu.irom_enabled == low) {
			cpu.irom_enabled = !low;
			io("/EA %s: 0000-1FFF = %s", low ? "low" : "high", low ? "EPROM" : "mask ROM");
		}
	}

	void tick(int n, int x) {   // n = fCLK states (on-chip peripherals), x = crystal cycles (external hardware)
		ser_step();
		resolve_pins();
		bool int2_was = int2_low();
		uint64_t t_int = UINT64_MAX;   // --bus-log: the exact time of the first report set in this step
		// the INT2 pin's events of this step in time order: the reports (exact crystal cycles) and the release's end
		double t_a = 1e300, t_l = 1e300;
		if (fx_ans >= 0 && (fx_ans -= x) <= 0) {
			t_a = (double)cpu.xtal + fx_ans;
			if (bus_log) { t_int = cpu.xtal + fx_ans; fprintf(bus_log, "R %llu %d\n", (unsigned long long)t_int, fx_ans_bits); }
			fx_ans = -1;
		}
		if (lcd_busy > 0) { lcd_elapsed += x; if ((lcd_busy -= x) <= 0) {
			t_l = (double)cpu.xtal + lcd_busy;
			if (bus_log) { uint64_t t = cpu.xtal + lcd_busy; t_int = std::min(t_int, t); fprintf(bus_log, "D %llu\n", (unsigned long long)t); }
			lcd_busy = 0; lcd_trigger();
		} }
		double t_r = int2_rel_due && int2_rel_x <= (double)cpu.xtal ? int2_rel_x : 1e300;
		for (;;) {
			double t = std::min({t_a, t_l, t_r});
			if (t == 1e300) break;
			if (t == t_r) { int2_rel_due = false; int2_update(t); t_r = 1e300; }
			else if (t == t_a) { fx_st = fx_ans_bits; report(ip_r, t); t_a = 1e300; }
			else { report(ip_l, t); t_l = 1e300; }
		}
		if (bus_log && !int2_was && int2_low()) fprintf(bus_log, "I %llu 0\n", (unsigned long long)t_int);
		if (adc_on) {
			adc_left -= n;
			while (adc_left <= 0) {   // a conversion ends: the result, ADF, and the next one starts
				uint8_t adm = cpu.sfr[0x68];
				cpu.sfr[0x6a] = (uint8_t)an[adc_ch];
				cpu.request_irq(0xffe0);
				if (!(adm & 0x01)) adc_ch = adc_ch < (adm >> 1 & 3) ? adc_ch + 1 : 0;
				adc_left += adm & 0x10 ? 120 : 180;
			}
		}
		timers(n);
		rx_poll();
	}
};

static std::vector<uint8_t> load(const char *fn) {
	FILE *f = fopen(fn, "rb");
	if (!f) { perror(fn); exit(1); }
	std::vector<uint8_t> v;
	int c;
	while ((c = fgetc(f)) != EOF) v.push_back(c);
	fclose(f);
	return v;
}

// the short usage; every option is listed with its comment in main() and in docs/firmware.md, "Emulator"
static void usage(FILE *f) {
	fprintf(f,
		"usage: d550emu --irom FILE --eprom FILE [--seconds S | --steps N] [options]\n"
		"defaults (as the D-550 was measured), each with the option for the one before:\n"
		"  CPU timing      cycle mode, state by state (busq.h; --cycle names it) --fast: the manual's estimate (about 3x faster)\n"
		"  LA32 word       saturated to 16 bits on the DR bus                    LA32_SUM=wide (the model's sum), LA32_SUM=wrap\n"
		"  reverb / chorus the chips' step machine and program ROM (mb87126_step.h, mb87137_rom.h)   --reverb-behavioural\n"
		"logs: --la32-log --lcd-log --midi-out --fx-log --io-log --bus-log --tone-log --wav --cover --calls --watch ... (docs/firmware.md)\n");
}

int main(int argc, char **argv) {
	Machine m;
	bool chorus_float = false, raw_mix = false, no_chorus = false, no_reverb = false, no_hp = false, rcore = true;
	const char *irom = nullptr, *eprom = nullptr, *wav_fn = nullptr, *ramdump_fn = nullptr, *nvram_fn = nullptr;
	const char *nvram_in = nullptr, *nvram_out = nullptr, *card_fn = nullptr, *card_out = nullptr;
	const char *pcm_a = "roms/pcm/D50-PCM-ROM-A-IC30.bin", *pcm_b = "roms/pcm/D50-PCM-ROM-B-IC29.bin";
	uint64_t steps = 20000000, max_xtal = UINT64_MAX;
	const char *tail_fn = nullptr, *prof_fn = nullptr, *cover_fn = nullptr, *calls_fn = nullptr, *wsum_fn = nullptr;
	const char *cho_rom = "model/tools/ramprog/mb87137_rom.txt";
	// --cover: executed instruction starts per memory view, and the transfers a tracer cannot read from the code
	std::map<std::pair<std::string, uint16_t>, uint64_t> cover;
	std::map<std::string, uint64_t> cover_flow;
	std::string cv_view, cv_text; uint16_t cv_pc = 0; uint64_t cv_irq = 0; bool cv_have = false;
	FILE *bus_trace = nullptr;
	int cycle_opt = -1;                // -1: not given (the cycle mode), 1: --cycle, 0: --fast
	size_t tail_n = 2000;
	std::vector<std::string> ring;
	size_t ring_pos = 0;
	std::vector<uint64_t> prof(0x10000);
	for (int i = 1; i < argc; i++) {
		std::string a = argv[i];
		auto next = [&]() { if (++i >= argc) { fprintf(stderr, "missing value for %s\n", a.c_str()); exit(1); } return argv[i]; };
		if (a == "--irom") irom = next();
		else if (a == "--eprom") eprom = next();
		else if (a == "--variant-a") m.cpu.variant_a = true;   // uPD78312A instruction set (MOVW rp,!addr16)
		// CPU timing: the cycle mode (state-by-state bus / queue timing, busq.h) is the bench's and the default;
		// --cycle names it (accepted, changes nothing); --fast: the manual's estimate per instruction (about three times
		// faster; logs and captures compared in it stay reproducible)
		else if (a == "--cycle") cycle_opt = 1;
		else if (a == "--fast") cycle_opt = 0;
		else if (a == "--bus-trace") bus_trace = fopen(next(), "w");   // one line per bus cycle (cycle mode only)
		else if (a == "--help" || a == "-h") { usage(stdout); return 0; }
		else if (a == "--clk-phase") m.cpu.bq.set_clk_phase(atoi(next()));  // phase (0-5) of the counter / timer unit clocks at reset
		else if (a == "--clk128-phase") m.clk128_phase = atoi(next());       // phase (0-127) of the fCLK/128 count clock at reset
		else if (a == "--pclk-phase") m.cpu.bq.pclk_phase = atoi(next());   // experiments: the counter-unit clock alone (0-2)
		else if (a == "--tclk-phase") m.cpu.bq.tclk_phase = atoi(next());   // experiments: the timer-unit clock alone (0-5)
		else if (a == "--steps") steps = strtoull(next(), nullptr, 0);
		else if (a == "--trace") m.trace = fopen(next(), "w");
		else if (a == "--tail") tail_fn = next();          // last --tail-n instructions, written at the end
		else if (a == "--tail-n") tail_n = strtoul(next(), nullptr, 0);
		else if (a == "--profile") prof_fn = next();       // PC histogram
		else if (a == "--cover") cover_fn = next();        // executed addresses per view (L, B4, B6, T0/T1, C2/C3, R) + indirect flow
		else if (a == "--la32-log") m.la32_log = fopen(next(), "w");
		else if (a == "--la32-log-pc") m.la32_log_pc = true;   // the LA32 log with the accessing instruction's address, and the reads
		else if (a == "--watch") {                           // --watch LO[-HI][:r|w]: data accesses to a range -> --watch-log
			const char *s = next(); char *e;
			Machine::Watch w{(uint16_t)strtoul(s, &e, 16), 0, true, true};
			w.hi = *e == '-' ? (uint16_t)strtoul(e + 1, &e, 16) : w.lo;
			if (*e == ':') { w.rd = strchr(e, 'r') != nullptr; w.wr = strchr(e, 'w') != nullptr; }
			if (w.hi < w.lo || (!w.rd && !w.wr)) { fprintf(stderr, "--watch %s: LO[-HI][:r|w], hexadecimal\n", s); return 1; }
			m.watches.push_back(w);
		}
		else if (a == "--watch-log") m.watch_log = fopen(next(), "w");
		else if (a == "--watch-sum") { wsum_fn = next(); m.watch_sum_on = true; }   // the watched accesses counted per address and instruction
		else if (a == "--calls") { calls_fn = next(); m.calls_on = true; }   // per entry: calls, stack depth, time; marks
		else if (a == "--mark") { Machine::Mark mk; mk.key = next(); m.marks.push_back(mk); m.calls_on = true; }   // VIEW:ADDR
		else if (a == "--mark-log") m.mark_log = fopen(next(), "w");
		else if (a == "--midi-out") m.midi_out = fopen(next(), "wb");
		else if (a == "--txd-log") m.txd_log = fopen(next(), "w");   // the TxD / /SCK pins: "STATE TXD SCK" per change, "STATE STF" (sertx.h)
		else if (a == "--io-log") m.io_log = fopen(next(), "w");
		else if (a == "--bus-log") m.bus_log = fopen(next(), "w");   // the board model's events for hdl/d550 (see Machine::bus_log)
		else if (a == "--fx-log") m.fx_log = fopen(next(), "w");
		else if (a == "--tone-log") m.tone_log = fopen(next(), "wb");   // LA32 outputs + tone words per frame (binary, 10 x int32)
		else if (a == "--lcd-log") m.lcd_log = fopen(next(), "w");
		else if (a == "--wav") wav_fn = next();
		else if (a == "--raw-mix") raw_mix = true;           // WAV L/R = LA32 sides A/B summed over outputs (Nuked style), no balance/volume
		else if (a == "--chorus-rom") cho_rom = next();      // the chorus chip's program words (default model/tools/ramprog/mb87137_rom.txt)
		else if (a == "--chorus-float") chorus_float = true; // core path: the earlier behavioural chorus instead of the chip's ROM
		else if (a == "--no-chorus") no_chorus = true;       // dry only (mono), as before the chorus model
		else if (a == "--no-reverb") no_reverb = true;       // dry + chorus, no reverb tail
		else if (a == "--no-output-hp") no_hp = true;        // no analog output high pass (25 Hz)
		else if (a == "--float-mix") m.float_mix = true;     // core path: the earlier float output mix (scaled dry + wet sums) instead of the DAC values
		else if (a == "--reverb-core") rcore = true;         // the chips' bit-exact models, the default (accepted, changes nothing)
		else if (a == "--reverb-behavioural") rcore = false; // fitted EQ (eq.h) and behavioural reverb (reverb.h) instead
		else if (a == "--reverb-step") {}                    // the reverb chip's step machine: the default (accepted,
		                                                     // changes nothing; the frame core is only --reverb-check's reference)
		else if (a == "--reverb-check") m.reverb_check = 1;  // step machine = frame core in chip timing, every stored word (counts at exit)
		else if (a == "--reverb-check-old") m.reverb_check = 2;   // the same against the frame core's own timing (where they first differ)
		else if (a == "--adcr") { int v = (int)strtol(next(), nullptr, 0) & 0xff; for (int &x : m.an) x = v; }   // all four A/D inputs (battery checks: >= 0x84 = good)
		else if (a == "--an") {                                // --an N=VALUE: one A/D input (N = 0-3; AN1 = tone RAM battery, AN2 = card battery)
			const char *s = next(); char *e;
			long ch = strtol(s, &e, 10);
			if (ch < 0 || ch > 3 || *e != '=' || !e[1]) { fprintf(stderr, "--an %s: N=VALUE with N = 0 ... 3\n", s); return 1; }
			m.an[ch] = (int)strtol(e + 1, nullptr, 0) & 0xff;
		}
		else if (a == "--ga-fx-busy") {
			fprintf(stderr, "--ga-fx-busy: removed: the status bits are held until F9BF is read "
				"(measured), not timed (docs/system.md 4.1)\n");
			return 1;
		}
		else if (a == "--ga-fx-int" || a == "--ga-lcd-byte") {   // the gate array model's times, microseconds
			const char *s = next(); char *e;
			double us = strtod(s, &e);
			if (e == s || *e || us < 0 || us > 1e8) { fprintf(stderr, "%s %s: microseconds\n", a.c_str(), s); return 1; }
			(a == "--ga-fx-int" ? m.fx_int_fixed : m.lcd_byte) = (int)llround(us * 12);
		}
		else if (a == "--ga-fx-resend" || a == "--chorus-busy" || a == "--card-drop" || a == "--nv-drop") {   // A[-B]: reverb words / reads of F007 / stores to the card / to the tone RAM, counted from 1
			const char *s = next(); char *e;
			uint64_t lo = strtoull(s, &e, 10), hi = lo;
			if (*e == '-') hi = strtoull(e + 1, &e, 10);
			if (e == s || *e || lo < 1 || hi < lo) { fprintf(stderr, "%s %s: A[-B], decimal, from 1\n", a.c_str(), s); return 1; }
			(a == "--ga-fx-resend" ? m.fx_resend : a == "--chorus-busy" ? m.cho_busy : a == "--card-drop" ? m.card_drop : m.nv_drop).push_back({lo, hi});
		}
		else if (a == "--nv-log") m.nv_log = fopen(next(), "w");   // writes to the tone RAM and the card window
		else if (a == "--nvram") nvram_fn = next();   // battery-backed tone RAM: loaded if present, saved at exit
		else if (a == "--nvram-in") nvram_in = next();     // the tone RAM's image at start; the file is only read
		else if (a == "--nvram-out") nvram_out = next();   // the tone RAM's image at exit
		else if (a == "--card") card_fn = next();          // a memory card: 32768 bytes, only read (see Machine::card)
		else if (a == "--card-out") card_out = next();     // the card's image at exit
		else if (a == "--card-protect") m.card_protect = true;   // C3:BFFF bit 0 = 0, writes to the card dropped
		else if (a == "--card-status") {                   // the byte read at C3:BFFF
			const char *s = next(); char *e;
			long v = strtol(s, &e, 0);
			if (e == s || *e || v < 0 || v > 255) { fprintf(stderr, "--card-status %s: a byte\n", s); return 1; }
			m.card_status = (int)v;
		}
		else if (a == "--dump-ram") ramdump_fn = next();   // wram (C000-DFFF) + tone RAM (32 KiB) + iram/sfr at exit
		else if (a == "--pcm-a") pcm_a = next();
		else if (a == "--pcm-b") pcm_b = next();
		else if (a == "--midi-in") { if (!m.load_midi_script(next())) return 1; }
		else if (a == "--keys") { if (!m.load_key_script(next())) return 1; }   // panel keys: <seconds> <scan> <return> [hold]
		else if (a == "--seconds") steps = UINT64_MAX, max_xtal = (uint64_t)(strtod(next(), nullptr) * 12e6);
		else { fprintf(stderr, "unknown option %s\n", a.c_str()); return 1; }
	}
	if (cycle_opt == 0 && bus_trace) { fprintf(stderr, "--bus-trace needs the cycle mode: not with --fast\n"); return 1; }
	m.cpu.cycle_mode = cycle_opt != 0;
	if (!irom || !eprom) { usage(stderr); return 1; }
	auto ir = load(irom), ep = load(eprom);
	if (ir.size() != 0x2000 || ep.size() != 0x10000) { fprintf(stderr, "irom must be 8 KiB, eprom 64 KiB\n"); return 1; }
	memcpy(m.cpu.irom, ir.data(), 0x2000);
	// Battery RAM without valid contents: fill with FF so the firmware's range check (2385/238F against
	// the limit table at 7D8E) fails and it loads its defaults (all zeros would pass with Exclusive off).
	memset(m.tram, 0xff, sizeof m.tram);
	if (nvram_fn) if (FILE *f = fopen(nvram_fn, "rb")) { size_t r = fread(m.tram, 1, sizeof m.tram, f); fclose(f); fprintf(stderr, "nvram: loaded %zu bytes\n", r); }
	if (nvram_in) {
		auto b = load(nvram_in);
		if (b.size() != sizeof m.tram) { fprintf(stderr, "--nvram-in %s: the image must be 32768 bytes\n", nvram_in); return 1; }
		memcpy(m.tram, b.data(), sizeof m.tram);
	}
	if (card_fn) {
		m.card = load(card_fn);
		if (m.card.size() != 0x8000) { fprintf(stderr, "--card %s: the image must be 32768 bytes\n", card_fn); return 1; }
	}
	if (card_out && !card_fn) { fprintf(stderr, "--card-out without --card\n"); return 1; }
	{   // PCM: each file is 512 KiB with identical halves (256 KiB mask ROM); A at 0x40000, B at 0x80000
		auto a = load(pcm_a), b = load(pcm_b);
		if (a.size() < 0x40000 || b.size() < 0x40000) { fprintf(stderr, "PCM ROMs too small\n"); return 1; }
		memcpy(&m.pcm[0x40000], a.data(), 0x40000);
		memcpy(&m.pcm[0x80000], b.data(), 0x40000);
	}
	m.eprom = ep;

	m.cpu.ext_read = [&](uint16_t a) { return m.read_ext(a); };
	m.cpu.ext_peek = [&](uint16_t a) { return m.read(a, true); };
	m.cpu.ext_write = [&](uint16_t a, uint8_t v) { m.write_ext(a, v); };
	m.cpu.sfr_write = [&](uint16_t a, uint8_t v) { return m.sfr_write(a, v); };
	if (!m.watches.empty()) {
		if (!m.watch_log && !wsum_fn) { fprintf(stderr, "--watch needs --watch-log FILE or --watch-sum FILE\n"); return 1; }
		m.cpu.on_access = [&](uint16_t a, uint8_t v, bool wr) { m.watch(a, v, wr); };
	}
	if (tail_fn) ring.resize(tail_n);
	if (m.trace || tail_fn || prof_fn || cover_fn) m.cpu.on_insn = [&](const Insn &in) {
		if (prof_fn) prof[in.pc]++;
		if (cover_fn) {
			// the view an address is fetched from: fixed ROM, the window's bank (docs/hardware.md), or RAM
			static const char *bank_name[8] = {"T0", "T1", "C2", "C3", "B4", "B4", "B6", "B6"};
			// 0000-1FFF with /EA low is the EPROM's own low 8 KiB: view E
			std::string v = in.pc < 0x2000 && !m.cpu.irom_enabled ? "E" : in.pc < 0x8000 ? "L" : in.pc < 0xc000 ? bank_name[m.bank()] : "R";
			cover[{v, in.pc}]++;
			// transfers whose target is not in the instruction: BR / CALL with a register or [register] operand; and every
			// entry into the window from outside it, which shows the bank. Not the first instruction of an interrupt handler.
			if (cv_have && cv_irq == m.cpu.irq_count) {
				bool brcall = (cv_text.compare(0, 2, "BR") == 0 || cv_text.compare(0, 4, "CALL") == 0) && cv_text.compare(0, 3, "BRK") != 0;
				bool reg = brcall && cv_text.find('!') == std::string::npos && cv_text.find('$') == std::string::npos;
				bool enter = brcall && in.pc >= 0x8000 && in.pc < 0xc000 && !(cv_pc >= 0x8000 && cv_pc < 0xc000);
				if (reg || enter) {
					char b[160];
					snprintf(b, sizeof b, "%s %04X %s %04X %s", cv_view.c_str(), cv_pc, v.c_str(), in.pc, cv_text.c_str());
					cover_flow[b]++;
				}
			}
			cv_view = v; cv_pc = in.pc; cv_text = in.text; cv_irq = m.cpu.irq_count; cv_have = true;
		}
		if (!m.trace && !tail_fn) return;
		char buf[200];
		snprintf(buf, sizeof buf, "%10llu %04X %-28s A=%02X X=%02X BC=%04X DE=%04X HL=%04X SP=%04X PSW=%04X P0=%02X ST=%llu",
			(unsigned long long)m.cpu.cycles, in.pc, in.text.c_str(),
			m.cpu.r8(m.cpu.rss() ? 5 : 1), m.cpu.r8(m.cpu.rss() ? 4 : 0), m.cpu.r16(m.cpu.rss() ? 3 : 1),
			m.cpu.r16(6), m.cpu.r16(7), m.cpu.sp, m.cpu.psw, m.cpu.sfr[0],
			(unsigned long long)m.cpu.states);   // CPU states before this step (interrupt entry + instruction)
		if (m.trace) fprintf(m.trace, "%s\n", buf);
		if (tail_fn) { ring[ring_pos] = buf; ring_pos = (ring_pos + 1) % ring.size(); }
	};

	memset(m.ddram, ' ', sizeof m.ddram);
	m.cpu.sfr_read = [&](uint16_t a, uint8_t &v) { return m.sfr_read(a, v); };
	m.cpu.late_read = [&](uint16_t a, int64_t t_end, uint8_t &v) { return m.late_read(a, t_end, v); };
	m.la32.pcm = m.pcm.data();
	// the LA32's /INT pin on INTE0 (P2.1): it falls at a slot start (the LA32 calls this between two steps, with the CPU
	// at or just behind that slot's start, la32_now) and rises at a clear, a CPU write (resolved behind the step at the
	// write's cycle). EXIF0 comes from the CPU's noise remover and edge detector (extint.h)
	m.la32.set_int = [&](bool on) {
		if (on) { m.cpu.set_pin(0, false, m.st_of_x(m.la32.int_time() * 375.0 / 256.0)); m.la32_ints++; }
		else m.pin_acc.push_back({0, m.cur_addr, true});
	};
	m.cpu.reset();
	m.tx.reset(0);
	m.tx.tbc_phase = m.clk128_phase;
	m.tx.stf = [&](int64_t when) { m.stf_due.push_back(when); if (m.txd_log) fprintf(m.txd_log, "%lld STF\n", (long long)when); };
	m.tx.sent = [&](uint8_t b) { m.midi_bytes++; if (m.midi_out) fputc(b, m.midi_out); };
	if (m.txd_log) m.tx.pin = [&](int64_t t, int txd, int sck) {
		if (txd != m.txd_last || sck != m.sck_last) fprintf(m.txd_log, "%lld %d %d\n", (long long)t, txd, sck);
		m.txd_last = txd; m.sck_last = sck;
	};
	m.cpu.sfr[0x20] = 0xff;   // PM0 = FFH after reset (manual, SFR table, PDF page 73): port 0 is an input, R40 holds /EA high
	if (m.bus_log) {
		fprintf(m.bus_log, "P 0 %02X %02X\n", m.cpu.sfr[0x00], m.cpu.sfr[0x20]);
		for (auto &k : m.keys) fprintf(m.bus_log, "K %llu %llu %d %d\n", (unsigned long long)k.on, (unsigned long long)k.off, k.scan, k.ret);
	}
	if (m.cpu.cycle_mode) {
		m.cpu.cycle_init();
		// bus trace: state, kind (F external fetch, f internal fetch, R / W external data, I internal cycle with ALE,
		// X bus held without ALE), r / w, address, data (-- unknown; 4 digits: a 16-bit internal transfer), length in states
		// every external data cycle of a step, for the pin changes made by an access (resolve_pins); and the bus trace
		m.cpu.bq.on_cycle = [&](const upd78k3::BusRec &r) {
			if ((r.kind == 'R' || r.kind == 'W') && r.addr >= 0) m.step_cyc.push_back({r.t, r.len, (uint16_t)r.addr, r.wr});
			if (r.kind == 'I' && r.wr && (r.addr == 0xff32 || (r.addr >= 0xff50 && r.addr <= 0xff57)))
				m.ser_cyc.push_back({(int64_t)r.t, (uint16_t)(r.addr & 0xff), r.dbytes});
			if (!bus_trace) return;
			char a[8] = "----", d[8] = "--";
			if (r.addr >= 0) snprintf(a, sizeof a, "%04X", r.addr);
			if (r.data >= 0) snprintf(d, sizeof d, r.dbytes == 2 ? "%04X" : "%02X", r.data);
			fprintf(bus_trace, "%10llu %c %c %s %s %d\n", (unsigned long long)r.t, r.kind, r.wr ? 'w' : 'r', a, d, r.len);
		};
	}
	uint64_t n = 0;
	bool stop = false;
	// one LA32 sample = 1/32000 s = 375 crystal (12 MHz) cycles = 256 la32 cycles
	m.la32.sync = [&](uint64_t la32_cycles) {
		uint64_t target = la32_cycles * 375 / 256;
		m.la32_now = la32_cycles;
		while (!stop && m.cpu.xtal < target) {
			if (m.calls_on) {
				uint16_t sp0 = m.cpu.sp; uint64_t t0 = m.cpu.xtal, irq0 = m.cpu.irq_count; bool h0 = m.cpu.halted;
				bool between = m.cpu.string_between();
				m.cpu.step();
				// a step that executed an instruction (not a halted one, not a fault before the first, not a string's
				// later element or its way out). An interrupt entry is taken as a vectored one (PSW and PC pushed); the
				// firmware uses no context switching
				if (!between && m.cpu.has_current() && !(h0 && m.cpu.halted) && m.cpu.fault.empty()) m.calls_step(sp0, t0, m.cpu.irq_count != irq0);
			} else
				m.cpu.step();
			m.tick(m.cpu.last_states, m.cpu.last_xtal);
			if (++n >= steps || m.cpu.xtal >= max_xtal || !m.cpu.fault.empty()) stop = true;
		}
	};
	std::vector<int16_t> wav;
	if (wav_fn && raw_mix) m.la32.sample = [&](int16_t l, int16_t r) { wav.push_back(l); wav.push_back(r); };
	m.chorus_on = !no_chorus;
	m.chorus_float = chorus_float;
	m.reverb_on = !no_reverb;
	m.output_hp = !no_hp;
	m.use_core = rcore;
	m.cho_audio = wav_fn && !raw_mix && rcore && !no_chorus && !chorus_float;
	if (m.cho_audio) {
		if (!m.cho.load(cho_rom)) { fprintf(stderr, "the chorus chip's program: cannot load 128 words from %s (--chorus-rom)\n", cho_rom); return 1; }
		if (const char *d = getenv("CHORUS_DUMP")) {   // per-word dump of the chorus chip, frames FROM .. FROM + COUNT - 1
			std::string spec = d; unsigned long from = 0, cnt = 0; size_t c = spec.find(':');
			if (c != std::string::npos) { sscanf(spec.c_str() + c + 1, "%lu:%lu", &from, &cnt); spec.resize(c); }
			m.cho.dump = fopen(spec.c_str(), "w");
			if (!m.cho.dump) { fprintf(stderr, "CHORUS_DUMP: cannot open %s\n", spec.c_str()); return 1; }
			m.cho.dump_from = (uint32_t)from; if (cnt) m.cho.dump_to = (uint32_t)(from + cnt);
		}
	}
	if (rcore) {
		if (const char *d = getenv("REVERB_DUMP")) {   // per-step dump of the reverb chip, frames FROM .. FROM + COUNT - 1
			std::string spec = d; unsigned long from = 0, cnt = 0; size_t c = spec.find(':');
			if (c != std::string::npos) { sscanf(spec.c_str() + c + 1, "%lu:%lu", &from, &cnt); spec.resize(c); }
			m.rstep.dump = fopen(spec.c_str(), "w");
			if (!m.rstep.dump) { fprintf(stderr, "REVERB_DUMP: cannot open %s\n", spec.c_str()); return 1; }
			m.rstep.dump_from = (uint32_t)from; if (cnt) m.rstep.dump_to = (uint32_t)(from + cnt);
		}
		if (const char *d = getenv("REVERB_SCRIPT")) {
			m.rstep_script = fopen(d, "w");
			if (!m.rstep_script) { fprintf(stderr, "REVERB_SCRIPT: cannot open %s\n", d); return 1; }
		}
	}
	if (wav_fn && !raw_mix) m.la32.sample_acc = [&](const int32_t *acc) { int16_t l, r; m.mix(acc, l, r); wav.push_back(l); wav.push_back(r); };
	while (!stop) m.la32.clock(1);
	if (wav_fn) {
		FILE *f = fopen(wav_fn, "wb");
		uint32_t bytes = wav.size() * 2, rate = 32000;
		auto u32 = [&](uint32_t v) { fwrite(&v, 4, 1, f); };
		auto u16 = [&](uint16_t v) { fwrite(&v, 2, 1, f); };
		fwrite("RIFF", 1, 4, f); u32(36 + bytes); fwrite("WAVEfmt ", 1, 8, f);
		u32(16); u16(1); u16(2); u32(rate); u32(rate * 4); u16(4); u16(16);
		fwrite("data", 1, 4, f); u32(bytes); fwrite(wav.data(), 2, wav.size(), f);
		fclose(f);
	}
	if (nvram_fn) { FILE *f = fopen(nvram_fn, "wb"); fwrite(m.tram, 1, sizeof m.tram, f); fclose(f); }
	if (nvram_out) { FILE *f = fopen(nvram_out, "wb"); if (!f) { fprintf(stderr, "--nvram-out: cannot write %s\n", nvram_out); return 1; } fwrite(m.tram, 1, sizeof m.tram, f); fclose(f); }
	if (card_out) { FILE *f = fopen(card_out, "wb"); if (!f) { fprintf(stderr, "--card-out: cannot write %s\n", card_out); return 1; } fwrite(m.card.data(), 1, m.card.size(), f); fclose(f); }
	if (card_fn || m.card_protect || m.card_status >= 0 || !m.card_drop.empty() || !m.nv_drop.empty())
		fprintf(stderr, "card: %s, status byte %02X, %llu writes stored, %llu dropped (--card-drop); tone RAM: %llu writes dropped (--nv-drop)\n",
			card_fn ? "inserted" : "none", m.card_status >= 0 ? m.card_status : m.card_protect ? 0xfe : 0xff,
			(unsigned long long)(m.card_writes - m.card_dropped), (unsigned long long)m.card_dropped, (unsigned long long)m.nv_dropped);
	if (ramdump_fn) {
		FILE *f = fopen(ramdump_fn, "wb");
		fwrite(m.wram, 1, sizeof m.wram, f); fwrite(m.tram, 1, sizeof m.tram, f);
		fwrite(m.cpu.iram, 1, 0x100, f); fwrite(m.cpu.sfr, 1, 0x100, f);
		fclose(f);
	}
	{ size_t nz = 0; for (auto b : m.tram) nz += b != 0; fprintf(stderr, "tone RAM: %zu non-zero bytes, %llu writes\n", nz, (unsigned long long)m.tram_writes); }
	if (!m.fx_resend.empty() || !m.cho_busy.empty())
		fprintf(stderr, "effect ports: %llu reverb words, %llu refused for their parity, %llu answered \"again\" by --ga-fx-resend; %llu reads of F007, %llu busy\n", (unsigned long long)m.fx_words,
			(unsigned long long)m.fx_parity, (unsigned long long)m.fx_resends, (unsigned long long)m.cho_reads, (unsigned long long)m.cho_busies);
	if (m.nv_log) fclose(m.nv_log);
	if (m.bus_log) fclose(m.bus_log);
	if (tail_fn) {
		FILE *f = fopen(tail_fn, "w");
		for (size_t i = 0; i < ring.size(); i++) { auto &l = ring[(ring_pos + i) % ring.size()]; if (!l.empty()) fprintf(f, "%s\n", l.c_str()); }
		fclose(f);
	}
	if (calls_fn) m.calls_write(calls_fn);
	if (m.watch_log) fclose(m.watch_log);
	if (wsum_fn) m.watch_sum_write(wsum_fn);
	if (m.mark_log) fclose(m.mark_log);
	if (cover_fn) {
		// X view addr count: an executed instruction start;  J view addr view addr count text: a transfer (from, to)
		FILE *f = fopen(cover_fn, "w");
		for (auto &c : cover) fprintf(f, "X %s %04X %llu\n", c.first.first.c_str(), c.first.second, (unsigned long long)c.second);
		for (auto &c : cover_flow) {
			std::string k = c.first; size_t p = 0; for (int i = 0; i < 4; i++) p = k.find(' ', p) + 1;
			fprintf(f, "J %s%llu %s\n", k.substr(0, p).c_str(), (unsigned long long)c.second, k.substr(p).c_str());
		}
		fclose(f);
	}
	if (prof_fn) {
		FILE *f = fopen(prof_fn, "w");
		for (int a = 0; a < 0x10000; a++) if (prof[a]) fprintf(f, "%04X %llu\n", a, (unsigned long long)prof[a]);
		fclose(f);
	}
	fprintf(stderr, "%.3f s emulated, ", m.cpu.xtal / 12e6);
	if (m.cpu.cycle_mode) {
		if (bus_trace) fclose(bus_trace);
		fprintf(stderr, "cycle mode: %llu states, %llu fetches (%llu dropped), %llu resyncs, %llu access mismatches\n",
			(unsigned long long)m.cpu.bq.t, (unsigned long long)m.cpu.bq.fetches, (unsigned long long)m.cpu.bq.dropped,
			(unsigned long long)m.cpu.bq.resync, (unsigned long long)m.cpu.log_mismatch);
		for (auto &u : m.cpu.unmeasured) fprintf(stderr, "  not chip-measured: %-55s %llu\n", u.first.c_str(), (unsigned long long)u.second);
	}
	fprintf(stderr, "%llu untimed instructions, ", (unsigned long long)m.cpu.untimed);
	fprintf(stderr, "%llu instructions, PC=%04X, MIDI bytes out: %llu\n", (unsigned long long)n, m.cpu.pc,
		(unsigned long long)m.midi_bytes);
	fprintf(stderr, "LA32 interrupts: %llu (falls of /INT); external pins: %llu changes given behind a later one, %llu access "
	        "changes without their cycle; NMI entries %llu\n", (unsigned long long)m.la32_ints, (unsigned long long)m.cpu.pin_reordered(),
	        (unsigned long long)m.pin_acc_unmatched, (unsigned long long)m.cpu.nmi_count);
	if (m.cho.dump) fclose(m.cho.dump);
	if (m.rstep.dump) fclose(m.rstep.dump);
	if (m.rstep_script) fclose(m.rstep_script);
	if (m.reverb_check) {
		static const char *ext[] = {"DAC L", "DAC U", "Y3a", "Y3b"};
		fprintf(stderr, "reverb check (%s): %llu frames, %llu words compared, %llu differ", m.reverb_check == 1 ? "chip timing" : "frame core's own timing",
		        (unsigned long long)m.chk_frames, (unsigned long long)m.chk_words, (unsigned long long)m.chk_diff);
		if (m.chk_diff) {
			if (m.chk_first_s < 128) fprintf(stderr, "; first: frame %llu W%02X", (unsigned long long)m.chk_first, m.chk_first_s);
			else fprintf(stderr, "; first: frame %llu %s", (unsigned long long)m.chk_first, ext[m.chk_first_s - 128]);
			fprintf(stderr, "; per store:");
			for (int i = 0; i < 132; i++) if (m.chk_step[i]) {
				if (i < 128) fprintf(stderr, " W%02X:%llu", i, (unsigned long long)m.chk_step[i]);
				else fprintf(stderr, " %s:%llu", ext[i - 128], (unsigned long long)m.chk_step[i]);
			}
		}
		fprintf(stderr, "\n");
	}
	if (m.use_core && getenv("CORE_DUMP")) {   // coefficient / address words of the reverb program at exit
		fprintf(stderr, "core words:");
		for (int i = 0; i < 128; i++) fprintf(stderr, " %02X:%04X/%04X", i, m.rstep.addr[i], m.rstep.coefw[i]);
		fprintf(stderr, "\n");
	}
	if (m.use_core && wav_fn && !raw_mix) {
		fprintf(stderr, "reverb step overflows (step: writes):");
		for (int i = 0; i < 128; i++) if (m.rstep.ovf_step[i]) fprintf(stderr, " %02X:%llu", i, (unsigned long long)m.rstep.ovf_step[i]);
		fprintf(stderr, "\nLA32 output peak %d, tone word peak %d / %d, chorus input peak %d (16-bit range 32767)\n", m.st_acc, m.st_xu, m.st_xl, m.st_ch);
		if (m.cho_audio) fprintf(stderr, "chorus: %llu frames, %llu commits taken in the next frame (no word without a fetch left)\n",
		                         (unsigned long long)m.cho_f, (unsigned long long)m.cho_late);
	}
	for (auto *e : {&m.eq_upper, &m.eq_lower})
		fprintf(stderr, "EQ %s: low freq %d gain %d, high freq %d Q %d gain %d\n", e == &m.eq_upper ? "upper" : "lower", e->lf, e->lg, e->hf, e->hq, e->hg);
	fprintf(stderr, "MIDI bytes in: %llu of %zu", (unsigned long long)m.midi_in_bytes, m.midi_in.size());
	if (m.rx_overruns || m.rx_framing) fprintf(stderr, "; reception errors: %llu overrun, %llu framing", (unsigned long long)m.rx_overruns, (unsigned long long)m.rx_framing);
	fprintf(stderr, "\n");
	fprintf(stderr, "interrupts taken: %llu  PSW=%04X ISPR=%02X  IC:", (unsigned long long)m.cpu.irq_count, m.cpu.psw, m.cpu.sfr[0x4a]);
	for (int a = 0xc0; a <= 0xe2; a += 2) fprintf(stderr, " %02X", m.cpu.sfr[a]);
	fputc('\n', stderr);
	if (m.midi_out) fclose(m.midi_out);
	if (!m.cpu.fault.empty()) fprintf(stderr, "FAULT: %s\n", m.cpu.fault.c_str());
	fprintf(stderr, "LCD |%s|\n    |%s|\n", m.lcd_line(0).c_str(), m.lcd_line(1).c_str());
	if (!m.unknown_io.empty()) {
		fprintf(stderr, "unmapped I/O accesses:");
		for (auto &e : m.unknown_io) fprintf(stderr, " %04X:%llu", e.first, (unsigned long long)e.second);
		fputc('\n', stderr);
	}
	return m.cpu.fault.empty() ? 0 : 2;
}
