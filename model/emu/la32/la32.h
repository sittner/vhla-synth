/*
 * Copyright (C) 2024, 2025 nukeykt
 * Changes: Copyright (C) 2026 Sascha Ittner (changed in 2026: adapted for the D-550 emulator; the list is in la32.h)
 *
 * This file is part of Nuked-MT32.
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License
 * as published by the Free Software Foundation; either version 2
 * of the License, or (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 *  Thanks:
 *      John McMaster (https://siliconprawn.org):
 *          LA32 chip decap
 *
 */
#pragma once
// Adapted for the D-550 emulator (model/emu). Original: ref/Nuked-MT32, la32.cpp / la32.h as of upstream commit 5b4e239
// (the submodule's pinned commit), GPL-2.0-or-later. Upstream's changes since our first copy (53e7ed0) that touch the chip's code are
// in: 5dc6688 (an even slot with the ring bit adds nothing to the accumulators: not measured by us, the D-550 firmware never
// sets the bit there; docs/la32_registers.md CTRL b5) and 8998a09's clamp of the 8 sums to 16 bits after slot 31 (here in the
// `sample` mix; `sample_acc` hands the sums unclamped and its user clamps: d550.cpp LA32_SUM, la32sched.h / the RTL at the
// output latch). Not taken: 8998a09's output from the other bank (accum[oddeven ^ 1]), 84c0823 / 3cc3dd8 (the MT-32 board's
// reverb chip and mix). Our differences from Nuked-MT32:
//   integration: the MT-32 coupling replaced by callbacks (set_int, sync, sample, sample_acc, slot_out, slot_pre); pcm public,
//     1 MiB, 20-bit addresses; the tables in la32_rom.h (shared with la32sched.h); ram2 cleared in the constructor; the dry
//     mix of `sample` sums all four outputs per side (the MT-32: 2 and 3)
//   clone definitions: /INT taken at every slot start, raised at once by a clear (pin_state, LA32_PLANT_INT_AT_TEST); a test
//     before a clear's time reports nothing (after_clear / clear_at)
//   chip findings from the D-550 bench (docs/la32_registers.md): status byte bit 6 set; the ring operand from the previous
//     frame (ring_src; LA32_RING_DELAY=0 restores upstream's); pan side A rounds like side B
#include <stdint.h>
#include <functional>

class la32_t
{
public:
    uint8_t* pcm = nullptr;                          // 1 MiB, LA32 byte addresses 0x00000-0xFFFFF
    // the /INT pin (true = asserted, low) as the clone defines it (docs/la32_registers.md "/INT step" [O]): INTF taken at
    // every slot start (it falls at clock 0 of the slot behind the test that set INTF, i.e. before that slot is computed
    // here, with the CPU at its start), raised at once by a clear. Compiled with LA32_PLANT_INT_AT_TEST (a planted fault
    // for the tests only, never a product option): the old rule, the pin follows INTF (falls at the test)
    std::function<void(bool)> set_int;
    std::function<void(uint64_t)> sync;              // called after each partial slot with la32_cycles (256 per sample)
    std::function<void(int16_t, int16_t)> sample;    // one stereo output sample (32 kHz), MT-32 style mix
    // the 8 output accumulators of one sample, before the mix: [0..3] = side A of output 0-3 (CTRL pan 7),
    // [4..7] = side B (pan 0); see docs/la32_registers.md
    std::function<void(const int32_t *)> sample_acc;
private:

    uint64_t la32_cycles;

    uint8_t reg_1c0; // 0
    uint8_t reg_1c1; // 192
    uint8_t reg_1c2; // 0
    uint8_t reg_1c3; // 0
    uint8_t reg_data_l;
    uint16_t reg_file[6][32];
    uint32_t ram2[3][32];

    uint32_t w46;

    uint16_t w186;
    uint16_t w187;
    uint16_t w188;

    uint8_t int_status;
    bool int_state;                                  // INTF: a report pending (set at the test, cleared by a write)
    bool pin_state;                                  // the /INT pin (asserted)
    void report_int(int clk);                        // a test in clock clk of the slot set INTF
    double clear_t;                                  // the time of the last clear (la32 cycles), from clear_at()
    double int_t;                                    // the time of the pin's last fall (la32 cycles)
    bool after_clear(int clk) const;

    int32_t accum[2][8];
    uint32_t oddeven;

    int32_t mem[2];
    int32_t prev;
    int32_t prev_cur[32], prev_last[32];   // each slot's output (before ring) in this / the previous frame
    int32_t ring_src(uint32_t i);

public:

    la32_t();

    // introspection for model/tools/la32/la32sim.cpp (bench comparison)
    bool intf() const { return int_state; }
    bool pin() const { return pin_state; }
    // the board: the time (la32 cycles, 8 per slot, fractional) at which the last clear (a high-byte write below 1C0) was
    // made, given when it is known (behind the CPU's instruction, before the next slot is computed); without it a clear
    // counts from its slot boundary, as the reference has its writes (la32sim). int_time(): when the pin fell (set_int(true))
    void clear_at(double t) { clear_t = t; }
    double int_time() const { return int_t; }
    uint32_t &ram(int f, int i) { return ram2[f][i]; }
    uint16_t &reg(int f, int i) { return reg_file[f][i]; }
    std::function<void(int, int32_t)> slot_out;      // per slot: the partial's output before pan (oo)
    std::function<void(int, int32_t, int32_t)> slot_pre;   // per slot: its output before the ring stage, the ring operand

    void write(uint16_t address, uint8_t data);
    uint8_t read(uint16_t address);
    void clock(uint32_t samples);

};

