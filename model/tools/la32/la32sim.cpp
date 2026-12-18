/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
// LA32 model on its own (model/emu/la32), driven by a command script on stdin, for comparisons with the LA32 output words
// captured on the D-550's DR bus (docs/la32_registers.md, "DR bus words"). Build: make build/la32sim.
//
//   la32sim               la32.cpp (the emulator's model)
//   la32sim --sched       the scheduled reference (la32sched.h: the cycle table executed literally)
//   la32sim --both        both side by side on the same commands: every frame's 8 accumulators, every slot's output (before
//                         and after the ring stage), the status byte and INTF after every slot (and its writes), the /INT pin
//                         at every slot start (la32.cpp's pin as it takes INTF there, the reference's `pin` as it stands
//                         then: docs/la32_registers.md "/INT step"), the ramp / phase state and the file-5 working copies
//                         after every frame compared; the commands print la32.cpp's values; at the end "both: ..." with the
//                         counts (exit code 1 on any difference)
//   la32sim --table       print the cycle table;  --table-check  check it (resources per clock, data flow), exit code = violations
//
// Commands (one per line, '#' comments):
//   w OFF VAL        write a 16-bit register (OFF = file * 64 + partial * 2, low byte then high byte, like the firmware)
//   b OFF VAL        write one byte (OFF 0x000-0x1FF; 1C0-1C3 = control)
//   slotw S OFF VAL  write a 16-bit register between slot S and S + 1 of the next frame that is clocked (a write in mid-frame)
//   slotm S C CC OFF VAL   (--sched only) write one byte inside slot S of the next frame that is clocked, at the start of
//                    the reference's clock C (0-95: the operations of clock C and later see it); CC is the core's clock
//                    the test bench applies it in (hdl/la32/tools/tbrun.py collide maps one onto the other); LA32_DUMP
//                    carries it as 'M OFF VAL CC' before the slot's S line
//   log FILE T0 T1 G replay the writes of a d550emu --la32-log between T0 and T1 s, G frames between two writes
//   logt FILE T0 T1  replay them at their own times, each between the slots its time falls in (the first write in the current
//                    frame's slot 0; 1.024 slots per us), clocking frames until the last one is written
//   rst              (--sched only) the core's reset: the persistent registers, the latch, the accumulators, the words and
//                    the bank to 0; the memories keep their contents (hdl/stage2's preamble starts from it)
//   run N            advance N frames
//   out N            advance N frames, print per frame: the 8 accumulators (side A out 0-3, side B out 0-3)
//   slots N P...     advance N frames, print per frame the pre-pan output (oo) of partials P...
//   ram F I V        set state word F (0 = file-0 ramp, 1 = file-2 ramp, 2 = phase) of partial I
//   get F I          print state word F of partial I
//   status           print the status byte (a read of offset 000) and /INT (1 = asserted)
//   cmp ACC N v...   clock N frames and count the frames where accumulator ACC differs from v...
//   save / restore   keep / bring back the whole model state
//   getreg F I       print register word F (file) of entry I (file 5: the smoothing targets and working copies)
//   maxhits N        phasefit lists at most N candidates (default 50); N = 0: all.  The list stops at the cap, and "end" then
//                    says FOUND = N: a caller that needs every candidate must check FOUND < N or set the cap (the first 50 of
//                    thousands taken as the whole set can miss the true phase: slew.py)
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include <deque>
#include <algorithm>
#include "la32.h"
#include "la32sched.h"

static std::vector<uint8_t> load(const char *fn) {
	std::vector<uint8_t> d;
	FILE *f = fopen(fn, "rb");
	if (!f) { fprintf(stderr, "cannot open %s\n", fn); exit(1); }
	int c;
	while ((c = fgetc(f)) != EOF) d.push_back((uint8_t)c);
	fclose(f);
	return d;
}

// LA32_DUMP of the scheduled reference: every byte write as it is applied ('W OFF VAL' between the S lines of the slots it
// falls between), so that a testbench can replay the run (hdl/la32/tools/tbrun.py); the state set by 'ram' cannot be replayed
// and is marked 'X'
static void wtrace(la32_t &, uint16_t, uint8_t) {}
static bool in_dump(la32sched_t &m) {
	return la32sched_t::dump && (long)m.frame >= la32sched_t::dump_from &&
	       (la32sched_t::dump_count < 0 || (long)m.frame < la32sched_t::dump_from + la32sched_t::dump_count);
}
static void wtrace(la32sched_t &m, uint16_t a, uint8_t v) { if (in_dump(m)) fprintf(la32sched_t::dump, "W %03X %02X\n", a, v); }
static void xtrace(la32_t &) {}
static void xtrace(la32sched_t &m) { if (in_dump(m)) fprintf(la32sched_t::dump, "X\n"); }

// a mid-slot write (slotm): absolute slot, the reference's clock, the core's clock, offset, byte
struct MidWrite { uint64_t at; int c, cc; uint16_t off; uint8_t v; };
static void mid_hook(la32_t &, std::deque<MidWrite> *) {}
static void mid_hook(la32sched_t &m, std::deque<MidWrite> *q) {
	la32sched_t *mp = &m;
	m.slot_begin = [mp, q](uint64_t s) {
		while (!q->empty() && q->front().at < s) { fprintf(stderr, "slotm: a write for slot %llu was not applied\n", (unsigned long long)q->front().at); exit(1); }
		while (!q->empty() && q->front().at == s) {
			const MidWrite &w = q->front();
			if (in_dump(*mp)) fprintf(la32sched_t::dump, "M %03X %02X %d\n", w.off, w.v, w.cc);
			mp->mid.push_back({w.c, w.off, w.v});
			q->pop_front();
		}
	};
}
static bool mid_ok(la32_t &) { return false; }
static bool mid_ok(la32sched_t &) { return true; }
static bool reset_regs(la32_t &) { return false; }
static bool reset_regs(la32sched_t &m) { if (in_dump(m)) fprintf(la32sched_t::dump, "Z\n"); m.reset_regs(); return true; }

// a write that waits for a slot boundary: absolute slot number (frame * 32 + slot), offset, byte
struct SlotWrite { uint64_t at; uint16_t off; uint8_t v; };

// one model with the interface the commands need; the queued writes are applied in the model's own sync callback
template <class M> struct Single {
	M m;
	std::deque<SlotWrite> q;
	std::deque<MidWrite> mq;
	int32_t acc[8] = {}, oo[32] = {}, pre[32] = {}, rop[32] = {};
	bool intl = false;
	void hook() {
		m.sample_acc = [this](const int32_t *x) { memcpy(acc, x, sizeof acc); };
		m.slot_out = [this](int i, int32_t v) { oo[i] = v; };
		m.slot_pre = [this](int i, int32_t v, int32_t r) { pre[i] = v; rop[i] = r; };
		m.set_int = [this](bool on) { intl = on; };
		m.sync = [this](uint64_t c) {
			uint64_t s = c / 8 - 1;
			while (!q.empty() && q.front().at <= s) { wtrace(m, q.front().off, q.front().v); m.write(q.front().off, q.front().v); q.pop_front(); }
		};
		mid_hook(m, &mq);
	}
	Single() { hook(); }
	Single(const Single &o) : m(o.m), q(o.q), mq(o.mq), intl(o.intl) { memcpy(acc, o.acc, sizeof acc); hook(); }
	Single &operator=(const Single &o) { m = o.m; q = o.q; mq = o.mq; intl = o.intl; memcpy(acc, o.acc, sizeof acc); hook(); return *this; }
	void setpcm(uint8_t *p) { m.pcm = p; }
	void write(uint16_t a, uint8_t v) { wtrace(m, a, v); m.write(a, v); }
	uint8_t read(uint16_t a) { return m.read(a); }
	void clock(uint32_t n) { m.clock(n); }
	uint32_t ram_get(int f, int i) { return m.ram(f, i); }
	void ram_set(int f, int i, uint32_t v) { xtrace(m); m.ram(f, i) = v; }
	uint16_t reg_get(int f, int i) { return m.reg(f, i); }
	void queue(uint64_t at, uint16_t off, uint8_t v) { q.push_back({at, off, v}); }
	bool queue_mid(uint64_t at, int c, int cc, uint16_t off, uint8_t v) {
		if (!mid_ok(m)) return false;
		if (!mq.empty() && (mq.back().at > at || (mq.back().at == at && mq.back().c > c))) return false;   // in order
		mq.push_back({at, c, cc, off, v});
		return true;
	}
	bool queued() { return !q.empty() || !mq.empty(); }
	bool rst() { return reset_regs(m); }
};

// both models: commands go to both, the values printed are la32.cpp's, everything is compared after every frame
struct Pair {
	Single<la32_t> a;
	Single<la32sched_t> b;
	uint8_t ast[32], bst[32];
	bool aint[32], bint[32], apin[32], bpin[32];
	uint64_t frames = 0, n_acc = 0, n_slot = 0, n_int = 0, n_state = 0, n_pin = 0, d_acc = 0, d_slot = 0, d_int = 0, d_state = 0,
	         d_pin = 0, shown = 0;
	int32_t *acc = a.acc, *oo = a.oo, *pre = a.pre, *rop = a.rop;
	void hook() {
		acc = a.acc; oo = a.oo; pre = a.pre; rop = a.rop;
		auto sa = a.m.sync, sb = b.m.sync;
		auto gb = b.m.slot_begin;
		// la32.cpp: the pin it took at the slot's start (the slot's writes come in sa); INTF after the slot and its writes
		a.m.sync = [this, sa](uint64_t c) { int s = (int)((c / 8 - 1) & 31); apin[s] = a.m.pin(); sa(c); ast[s] = a.m.read(0); aint[s] = a.m.intf(); };
		b.m.sync = [this, sb](uint64_t c) { int s = (int)((c / 8 - 1) & 31); sb(c); bst[s] = b.m.read(0); bint[s] = b.m.r[la32s::INTF] != 0; };
		// the reference: its pin as it stands at the slot's start (INTF at the end of the slot before, dropped by a clear since)
		b.m.slot_begin = [this, gb](uint64_t s) { bpin[s & 31] = b.m.pin; if (gb) gb(s); };
	}
	Pair() { hook(); }
	Pair(const Pair &o) : a(o.a), b(o.b) { hook(); }
	Pair &operator=(const Pair &o) { a = o.a; b = o.b; hook(); return *this; }
	void setpcm(uint8_t *p) { a.setpcm(p); b.setpcm(p); }
	void write(uint16_t ad, uint8_t v) { a.write(ad, v); b.write(ad, v); }
	uint8_t read(uint16_t ad) { return a.read(ad); }
	void diff(const char *what, int k, long x, long y) {
		if (shown++ < 12) fprintf(stderr, "both: frame %llu %s %d: la32.cpp %ld, scheduled %ld\n", (unsigned long long)frames, what, k, x, y);
	}
	void clock(uint32_t n) {
		for (uint32_t f = 0; f < n; f++) {
			a.clock(1); b.clock(1);
			for (int k = 0; k < 8; k++) { n_acc++; if (a.acc[k] != b.acc[k]) { d_acc++; diff("accumulator", k, a.acc[k], b.acc[k]); } }
			for (int s = 0; s < 32; s++) {
				n_slot += 2;
				if (a.oo[s] != b.oo[s]) { d_slot++; diff("slot output", s, a.oo[s], b.oo[s]); }
				if (a.pre[s] != b.pre[s]) { d_slot++; diff("slot pre-ring output", s, a.pre[s], b.pre[s]); }
				n_int += 2;
				if (ast[s] != bst[s]) { d_int++; diff("status byte after slot", s, ast[s], bst[s]); }
				if (aint[s] != bint[s]) { d_int++; diff("INTF after slot", s, aint[s], bint[s]); }
				n_pin++;
				if (apin[s] != bpin[s]) { d_pin++; diff("/INT pin at the start of slot", s, apin[s], bpin[s]); }
			}
			for (int fl = 0; fl < 3; fl++)
				for (int i = 0; i < 32; i++) { n_state++; if (a.m.ram(fl, i) != b.m.ram(fl, i)) { d_state++; diff("state word", fl * 32 + i, a.m.ram(fl, i), b.m.ram(fl, i)); } }
			for (int i = 0; i < 32; i++) { n_state++; if (a.m.reg(5, i) != b.m.reg(5, i)) { d_state++; diff("file-5 entry", i, a.m.reg(5, i), b.m.reg(5, i)); } }
			frames++;
		}
	}
	uint32_t ram_get(int f, int i) { return a.ram_get(f, i); }
	void ram_set(int f, int i, uint32_t v) { a.ram_set(f, i, v); b.ram_set(f, i, v); }
	uint16_t reg_get(int f, int i) { return a.reg_get(f, i); }
	void queue(uint64_t at, uint16_t off, uint8_t v) { a.queue(at, off, v); b.queue(at, off, v); }
	bool queue_mid(uint64_t, int, int, uint16_t, uint8_t) { return false; }
	bool rst() { return false; }
	bool queued() { return a.queued() || b.queued(); }
	bool intl() { return a.intl; }
	int report() {
		uint64_t d = d_acc + d_slot + d_int + d_state + d_pin;
		printf("both: %llu frames; accumulator words %llu, differ %llu; slot outputs %llu, differ %llu; status / INTF %llu, differ %llu; "
		       "state words %llu, differ %llu; /INT pin %llu, differ %llu\n", (unsigned long long)frames, (unsigned long long)n_acc,
		       (unsigned long long)d_acc, (unsigned long long)n_slot, (unsigned long long)d_slot, (unsigned long long)n_int,
		       (unsigned long long)d_int, (unsigned long long)n_state, (unsigned long long)d_state, (unsigned long long)n_pin,
		       (unsigned long long)d_pin);
		return d ? 1 : 0;
	}
};

template <class L> static bool intline(L &la) { return la.intl; }
static bool intline(Pair &p) { return p.a.intl; }

template <class L> static int run(L &la, std::vector<uint8_t> &pcm, bool searches) {
	la.setpcm(pcm.data());
	L snap;
	uint64_t frames = 0;           // frames clocked so far (the absolute slot of a queued write is counted from it)
	auto clk = [&](uint32_t n) { la.clock(n); frames += n; };
	static char line[1 << 20];
	int maxhits = 50;
	while (fgets(line, sizeof line, stdin)) {
		char cmd[16] = {};
		if (sscanf(line, "%15s", cmd) != 1 || cmd[0] == '#') continue;
		std::string c = cmd;
		const char *rest = line + strlen(cmd) + (line[strlen(cmd)] ? 1 : 0);
		if (c == "w" || c == "b") {
			unsigned off, v;
			sscanf(rest, "%x %x", &off, &v);
			if (c == "w") { la.write(off & ~1, v & 255); la.write(off | 1, v >> 8); }
			else la.write(off, v);
		} else if (c == "slotw") {
			unsigned s, off, v;
			sscanf(rest, "%u %x %x", &s, &off, &v);
			la.queue(frames * 32 + s, off & ~1, v & 255);
			la.queue(frames * 32 + s, off | 1, v >> 8);
		} else if (c == "slotm") {
			unsigned s, off, v; int cr, cc;
			if (sscanf(rest, "%u %d %d %x %x", &s, &cr, &cc, &off, &v) != 5 || s > 31 || cr < 0 || cr > 95 ||
			    !la.queue_mid(frames * 32 + s, cr, cc, off, v)) {
				fprintf(stderr, "slotm: not taken (--sched only, slot 0-31, clock 0-95, in order): %s", line);
				return 1;
			}
		} else if (c == "log" || c == "logt") {
			char fn[512]; double t0, t1; int g = 0;
			sscanf(rest, "%511s %lf %lf %d", fn, &t0, &t1, &g);
			FILE *f = fopen(fn, "r");
			if (!f) { fprintf(stderr, "cannot open %s\n", fn); return 1; }
			double t, first = -1; unsigned off, v;
			char l2[256];
			while (fgets(l2, sizeof l2, f)) {
				if (sscanf(l2, "%lf %x %x", &t, &off, &v) != 3) continue;    // (lines 'RD ...' of --la32-log-pc are reads)
				if (t < t0 * 1e6 || t >= t1 * 1e6) continue;
				if (c == "log") { la.write(off, v); if (g) clk(g); continue; }
				if (first < 0) first = t;
				la.queue(frames * 32 + (uint64_t)((t - first) * 1.024), off, v);
			}
			fclose(f);
			if (c == "logt") while (la.queued()) clk(1);
		} else if (c == "rst") {
			if (!la.rst()) { fprintf(stderr, "rst: --sched only\n"); return 1; }
		} else if (c == "run") {
			clk(atoi(rest));
		} else if (c == "out") {
			int n = atoi(rest);
			for (int k = 0; k < n; k++) {
				clk(1);
				for (int j = 0; j < 8; j++) printf("%d%c", la.acc[j], j == 7 ? '\n' : ' ');
			}
		} else if (c == "slots") {
			std::vector<int> ps; int n = 0, pos = 0, x;
			sscanf(rest, "%d%n", &n, &pos);
			const char *r = rest + pos;
			while (sscanf(r, "%d%n", &x, &pos) == 1) { ps.push_back(x); r += pos; }
			for (int k = 0; k < n; k++) {
				clk(1);
				for (size_t j = 0; j < ps.size(); j++) printf("%d%c", la.oo[ps[j]], j + 1 == ps.size() ? '\n' : ' ');
			}
		} else if (c == "cmp") {
			// cmp ACC N v0 .. vN-1: clock N frames, compare accumulator ACC, print "cmp MISMATCHES FIRST" (FIRST = N if none)
			int accn, n, pos;
			sscanf(rest, "%d %d%n", &accn, &n, &pos);
			const char *r = rest + pos;
			int bad = 0, first = n;
			for (int k = 0; k < n; k++) {
				int v; sscanf(r, "%d%n", &v, &pos); r += pos;
				clk(1);
				if (la.acc[accn] != v) { bad++; if (first == n) first = k; }
			}
			printf("cmp %d %d\n", bad, first);
		} else if (c == "save") {
			snap = la;                                        // save / restore the whole state (searches)
		} else if (c == "restore") {
			la = snap;
		} else if (c == "ring") {
			// ring N P: per frame the output of P, its value before the ring stage and the ring operand
			int n, p;
			sscanf(rest, "%d %d", &n, &p);
			for (int k = 0; k < n; k++) { clk(1); printf("%d %d %d\n", la.oo[p], la.pre[p], la.rop[p]); }
		} else if (c == "ram") {
			int f, i; unsigned v;
			sscanf(rest, "%d %d %x", &f, &i, &v);
			la.ram_set(f, i, v);
		} else if (c == "get") {
			int f, i;
			sscanf(rest, "%d %d", &f, &i);
			printf("%08X\n", la.ram_get(f, i));
		} else if (c == "status") {
			printf("status %02X int %d\n", la.read(0), intline(la) ? 1 : 0);
		} else if (c == "phasefit") {
			if (!searches) { fprintf(stderr, "phasefit: not with --both\n"); return 1; }
			// phasefit P ACC START STEP COUNT TOL N v0 .. vN-1: for each candidate phase START + j * STEP of partial P (the phase
			// before the frame), clock N frames from the current state and compare accumulator ACC with v0..; print the candidates
			// whose frames all lie within TOL ("phase maxdiff"), at most maxhits (default 50), then "end FOUND BEST_PHASE BEST_FRAMES" (the candidate
			// with the longest run of frames within TOL); the state is restored afterwards
			// P may be a list "16,24": all of them get the candidate phase (partials released together)
			int accn, n, pos, tol; long long start, step, count; char plist[64];
			sscanf(rest, "%63s %d %lld %lld %lld %d %d%n", plist, &accn, &start, &step, &count, &tol, &n, &pos);
			// "F:P" fits state word F (0 / 1 = ramps of files 0 / 2, 2 = phase) instead of the phase
			int fw = 2;
			char *pl = plist;
			if (char *col = strchr(plist, ':')) { *col = 0; fw = atoi(plist); pl = col + 1; }
			std::vector<int> ps;
			for (char *t = strtok(pl, ","); t; t = strtok(nullptr, ",")) ps.push_back(atoi(t));
			std::vector<int> v(n);
			const char *r = rest + pos;
			for (int k = 0; k < n; k++) { sscanf(r, "%d%n", &v[k], &pos); r += pos; }
			static int skip = getenv("LA32SIM_SKIP") ? atoi(getenv("LA32SIM_SKIP")) : 0;   // frames not compared (state set mid-pipeline)
			L saved = la;
			int found = 0, bestk = -1; long long bestp = -1;
			for (long long j = 0; j < count; j++) {
				la = saved;
				long long ph = (start + j * step) & 0x3ffffff;
				for (int q : ps) la.ram_set(fw, q, (uint32_t)ph);
				int k = 0, md = 0;
				for (; k < n; k++) { la.clock(1); if (k < skip) continue; int d = abs(la.acc[accn] - v[k]); if (d > tol) break; md = std::max(md, d); }
				if (k > bestk) { bestk = k; bestp = ph; }
				if (k == n) { printf("%lld %d\n", ph, md); if (++found >= maxhits && maxhits) break; }
			}
			la = saved;
			printf("end %d %lld %d\n", found, bestp, bestk);
		} else if (c == "maxhits") {
			maxhits = atoi(rest);
		} else if (c == "getreg") {
			int f, i;
			sscanf(rest, "%d %d", &f, &i);
			printf("%04X\n", la.reg_get(f, i));
		} else {
			fprintf(stderr, "unknown command: %s", line);
			return 1;
		}
		fflush(stdout);
	}
	return 0;
}

int main(int argc, char **argv) {
	const char *pa = "roms/pcm/D50-PCM-ROM-A-IC30.bin", *pb = "roms/pcm/D50-PCM-ROM-B-IC29.bin";
	int mode = 0;   // 0 la32.cpp, 1 scheduled, 2 both
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--pcm-a") && i + 1 < argc) pa = argv[++i];
		else if (!strcmp(argv[i], "--pcm-b") && i + 1 < argc) pb = argv[++i];
		else if (!strcmp(argv[i], "--sched")) mode = 1;
		else if (!strcmp(argv[i], "--both")) mode = 2;
		else if (!strcmp(argv[i], "--table")) { la32s::table_print(stdout); return 0; }
		else if (!strcmp(argv[i], "--table-check")) return la32s::table_check(stdout, true) ? 1 : 0;
		else { fprintf(stderr, "unknown option %s\n", argv[i]); return 2; }
	}
	std::vector<uint8_t> pcm(1 << 20, 0);
	auto a = load(pa), b = load(pb);
	memcpy(&pcm[0x40000], a.data(), 0x40000);
	memcpy(&pcm[0x80000], b.data(), 0x40000);
	if (mode == 0) { static Single<la32_t> la; return run(la, pcm, true); }
	if (mode == 1) { static Single<la32sched_t> la; return run(la, pcm, true); }
	static Pair p;
	int r = run(p, pcm, false);
	return r ? r : p.report();
}
