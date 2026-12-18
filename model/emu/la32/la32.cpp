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
#include <string.h>
/* Adapted for the D-550 emulator: see la32.h. */
#include "la32.h"

#include "la32_rom.h"

la32_t::la32_t()
{
    la32_cycles = 0;
    reg_1c0 = 0;
    reg_1c1 = 0;
    reg_1c2 = 0;
    reg_1c3 = 0;
    reg_data_l = 0;
    memset(reg_file, 0, sizeof(reg_file));
    memset(ram2, 0, sizeof(ram2));          // phase / ramp state (was left uninitialised: renders were not reproducible)
    int_status = 0;
    w46 = 0;
    int_state = false;
    pin_state = false;
    clear_t = -1e300;
    int_t = 0;
    w186 = 0;
    w187 = 0;
    w188 = 0;

    memset(accum, 0, sizeof(accum));
    oddeven = 0;

    mem[0] = mem[1] = 0;
    prev = 0;
    memset(prev_cur, 0, sizeof(prev_cur));
    memset(prev_last, 0, sizeof(prev_last));

}

void la32_t::write(uint16_t address, uint8_t data)
{
    //printf("la32wr: %lld %x %x\n", la32_cycles, address, data);
    if ((address & 0x1c0) == 0x1c0)
    {
        switch (address & 3)
        {
            case 0:
                reg_1c0 = data;
                break;
            case 1:
                reg_1c1 = data;
                break;
            case 2:
                reg_1c2 = data;
                break;
            case 3:
                reg_1c3 = data & 0xf3;
                break;
        }
    }
    else
    {
        if ((address & 1) == 0)
            reg_data_l = data;
        else
        {
            uint32_t dest_r = address >> 6;
            uint32_t dest_v = (address >> 1) & 31;
            if (dest_r < 6)
                reg_file[dest_r][dest_v] = (data << 8) | reg_data_l;
            //if (dest_r == 0)
            //    printf("la32wr: %lf %x %x\n", la32_cycles / (256.0*32000.0), address, (data << 8) | reg_data_l);

            //if (dest_r == 3)
            //    printf("pitch %x %x %x %x %x\n", *(uint16_t*)&mt32->ram[0x2fc0 + dest_v * 2], *(uint16_t*)&mt32->ram[0x3080 + dest_v * 2], *(uint16_t*)&mt32->ram[0x3040 + dest_v * 2], dest_v, (data << 8) | reg_data_l);

            if (int_state)
            {
                int_state = false;
                if (pin_state)
                {
                    pin_state = false;
                    if (set_int) set_int(false);   // /INT rises in the clock of the clear
                }
            }
        }
    }
}

// a test in clock clk of the slot (the reference's table: ramps 7 / 8, PCM ends 9 / 10) set INTF (the status byte is set
// with it). The pin follows at the next slot start (clock()), not here.
void la32_t::report_int(int clk)
{
#ifdef LA32_PLANT_INT_AT_TEST
    pin_state = true;                              // the planted fault: the old rule, /INT falls in the test's clock
    int_t = (double)la32_cycles + clk / 12.0;
    if (set_int) set_int(true);
#else
    (void)clk;
#endif
}

// A test can report only behind the last clear: a test that lies in front of the clear's time found INTF still set (that
// is what the clear cleared) and made no report. The time order matters where the board applies a CPU write before
// slots that lie in front of it in time (the emulator couples the CPU by whole instructions: an instruction that runs
// past a slot start has made its write before that slot is computed); clear_at() gives the write's time. A slot is 8
// la32 cycles = 96 clocks, so clock c of a slot is c / 12 la32 cycles into it.
bool la32_t::after_clear(int clk) const
{
    return (double)la32_cycles + clk / 12.0 >= clear_t;
}

uint8_t la32_t::read(uint16_t address)
{
    if ((address & 0x1c0) != 0x1c0)
    {
        //printf("la32 read: %x\n", address);
        return int_status;
    }

    return 0xff;
}

#include <stdlib.h>
// ring modulation: the ring slot multiplies with the output of the slot before it from the previous frame (D-550 DR bus
// words captured 2026-11-15: r_ss 500 / 500 exact with it, 1 / 500 with Nuked's same-frame value); LA32_RING_DELAY=0: Nuked's
static int ring_delay = getenv("LA32_RING_DELAY") ? atoi(getenv("LA32_RING_DELAY")) : 1;

int32_t la32_t::ring_src(uint32_t i)
{
    if (ring_delay) return prev_last[(i - 1) & 31];
    return prev;
}

static int32_t mul(int32_t a, int32_t b)
{
    a = (int16_t)(a << 2) >> 2;
    b = (int8_t)b;
    return a * b;
}

static uint32_t calc_pow(uint32_t v)
{
    uint32_t ix = (v >> 3) & 511;
    uint32_t hi = (v >> 12) & 15;
    uint32_t low = v & 7;

    uint32_t pow_o = powrom[ix];
    uint32_t pow_d_o = powdrom[ix];

#if 0

    bool w253 = (pow_d_o & 4) != 0 && (low & 1) != 0;
    bool w255 = (pow_d_o & 8) != 0 && (low & 1) != 0;
    bool w256 = ((pow_d_o & 4) != 0 && (low & 4) != 0) || ((pow_d_o & 8) != 0 && (low & 2) != 0);
    bool w257 = (pow_d_o & 1) != 0 && (low & 4) != 0;
    bool w258 = (pow_d_o & 2) != 0 && (low & 2) != 0;
    bool w259 = (pow_d_o & 2) != 0 && (low & 4) != 0;
    bool w260 = (pow_d_o & 4) != 0 && (low & 2) != 0;
    bool w261 = (pow_d_o & 8) != 0 && (low & 4) != 0;

    uint32_t s1 = w257 + w253 + w258;
    uint32_t w254 = ((pow_d_o & 3) == 3 && (low & 3) == 3) && (s1 & 1) != 0;
    uint32_t s2 = w259 + w255 + w260;

    uint32_t a = ((s1 >> 1) & 1) + (s2 & 2);
    uint32_t b = w256 * 2 + ((s2 & 1) != 0);
    uint32_t c = w254;
    uint32_t diff1 = a + b + c;
    a = (diff1 & 4) != 0;
    b = w261;
    uint32_t diff2 = a + b;
    uint32_t diff = diff2 * 4 + (diff1 & 3);

    uint32_t p = (pow_o + diff) & 0xfff;
    p |= 0x1000;
#endif

    uint32_t p = pow_o + ((pow_d_o * low) >> 3);
    p |= 0x1000;

    return (p << hi) >> 9; // (p << hi) >> 9 (p << 6) >> (15 - hi)
}

void la32_t::clock(uint32_t samples)
{
    uint64_t cycles = la32_cycles + 256 * samples;
    uint32_t sample_dst = 0;
    while (la32_cycles < cycles)
    {
        int16_t output[8] = {};

        memset(accum, 0, sizeof(accum)); // TEMP

        for (uint32_t i = 0; i < 32; i++)
        {
            bool sync_cpu = false;

            // clock 0 of the slot: the /INT pin takes INTF (docs/la32_registers.md "/INT step"); the CPU has run to here
            if (int_state && !pin_state)
            {
                pin_state = true;
                int_t = (double)la32_cycles;
                if (set_int) set_int(true);
            }

            // FIXME:
            bool w49 = false;
            bool w50 = false;

            switch ((i >> 3) & 3)
            {
                case 0:
                    w50 = (reg_1c0 & 1) != 0;
                    w49 = (reg_1c0 & 2) != 0;
                    break;
                case 1:
                    w50 = (reg_1c0 & 4) != 0;
                    w49 = (reg_1c0 & 8) != 0;
                    break;
                case 2:
                    w50 = (reg_1c0 & 16) != 0;
                    w49 = (reg_1c0 & 32) != 0;
                    break;
                case 3:
                    w50 = (reg_1c0 & 64) != 0;
                    w49 = (reg_1c0 & 128) != 0;
                    break;
            }

            bool w51 = true;
            bool w52 = true;
            bool w53 = true;

            switch ((reg_1c1 >> 4) & 3)
            {
                case 0:
                    w51 = !w50;
                    w52 = !w49;
                    w53 = true;
                    break;
                case 1:
                    w51 = (reg_1c1 & 4) == 0;
                    w52 = (reg_1c1 & 8) == 0;
                    w53 = (i & 24) == 0;
                    break;
                case 2:
                    w51 = (reg_1c1 & 4) == 0;
                    w52 = (reg_1c1 & 8) == 0;
                    w53 = (i & 8) == 0;
                    break;
                case 3:
                    w51 = (reg_1c1 & 4) != 0;
                    w52 = !(((reg_1c1 & 4) != 0) ^ ((reg_1c1 & 8) != 0));
                    w53 = (i & 16) == 0;
                    break;
            }

            int w47 = (reg_1c1 >> 2) & 3;
            if (w53)
                w47 = 3;

            int w48 = w47 ^ 3;
            if (w49)
                w48 = 0;

            bool w65 = (i & 2) != 0 || (i & 1) != 0;
            bool w66 = (i & 4) != 0 || (i & 2) != 0 || (i & 1) != 0;
            bool w67 = w47 == 2;
            bool w68 = w47 == 3;
            bool w69 = w47 == 1;
            bool w64 = !((w65 && w67) || w68 || ((i & 1) != 0 && w69));
            bool w71 = w51 && !w52;
            bool w72 = !w51 && w52;
            bool w73 = !w51 && !w52;
            bool w70 = !((w72 && (i & 1) != 0) || (w71 && w65) || (w73 && w66));
            bool w63 = !((w64 && !w53) || (w70 && w53));

            if (!w63)
            {
                int bit = 0;
                if (w48 == 0)
                    bit |= (reg_file[3][i] & 0xf000) == 0xf000;
                if (w48 == 1)
                    bit |= (w46 & 2) != 0;
                if (w48 == 2)
                    bit |= (w46 & 8) != 0;
                if (w48 == 3)
                    bit |= (w46 & 128) != 0;
                w46 = ((w46 << 1) | bit) & 255;
            }


            // tva/tvf

            uint32_t tvv[2];

            for (uint32_t tv = 0; tv < 2; tv++)
            {
                uint32_t dest = (reg_file[tv * 2][i] >> 8) & 255;
                int32_t p = calc_pow((reg_file[tv * 2][i] << 9) & 0xffff);
                bool s = (reg_file[tv * 2][i] & 128) != 0;
                bool zero = (reg_file[tv * 2][i] & 127) == 0;
                if (zero)
                    p &= ~8;
                else if (s)
                    p ^= 0x3ffffff;

                int32_t v = ram2[tv][i];
                int32_t sum = v + p;

                uint32_t sum_cmp = (sum >> 18) & 0xff;

                bool cmp = sum_cmp >= dest;


                bool neg = (p & 0x2000000) != 0;

                bool stop;
                if (neg)
                    stop = (sum & 0x4000000) == 0 || !cmp;
                else
                    stop = (sum & 0x4000000) != 0 || cmp;

                bool status = (w46 & 1) == 0 && !zero && stop;

                uint32_t val2 = sum & 0xffff;
                if (!status && (w46 & 1) == 0)
                    val2 |= sum & 0x3ff0000;
                if (tv == 1 && (w46 & 1) != 0)
                    val2 |= (reg_1c3 & 0xf0) << 18;
                if (status) {
                    val2 |= dest << 18;
                    val2 &= ~0xffff;
                }

                tvv[tv] = ram2[tv][i] = val2 & 0x3ffffff;

                if (status && !int_state && after_clear(7 + tv))
                {
                    int_state = true;
                    
                    int_status = 0xc0 | i | (tv << 5);   // bit 6 set on the chip [D: bench, D0H for partial 16]

                    report_int(7 + tv);

                    sync_cpu = true;
                }
            }

            uint16_t ctrl = reg_file[4][i];

            bool wave = (ctrl & 128) != 0;
            bool mode = (ctrl & 64) != 0;
            bool ring = (ctrl & 32) != 0;
            int outch = 0;
            if (ctrl & 8)
                outch |= 1;
            if (ctrl & 16)
                outch |= 2;
            uint8_t pan1 = 0;
            if (ctrl & 4)
                pan1 |= 0x49;
            if (ctrl & 2)
                pan1 |= 0x24;
            if (ctrl & 1)
                pan1 |= 0x12;

            //tvv[0] = 4095 << 12;

            // wg
            {
                uint32_t p = calc_pow(reg_file[3][i]);
                uint32_t phase = ram2[2][i];

                phase += p;

                if ((w46 & 1) != 0)
                    phase = 0;

                ram2[2][i] = phase & 0x3ffffff;


                uint32_t t10 = tvv[0] >> 12; // 4
                uint32_t t17 = tvv[1] >> 12; // 6

                bool sign_flip;
                {
                    int slot = (i + 2) & 31;
                    int w60 = (slot & 30) != 0;
                    int w61 = (slot & 16) == 0 || (slot & 14) == 0;
                    int w59 = !((w60 && w61) || (reg_1c1 & 32) == 0 || (reg_1c1 & 16) == 0);
                    int w62 = ((slot & 4) != 0) ^ ((slot & 2) != 0);
                    sign_flip = !((w59 || w62) && (!w59 || (slot & 2) != 0));
                }

                int32_t oo = 0;

                if (wave)
                {
                    uint32_t t13 = t10;
                    uint32_t t16 = (0x7ffe >> 1) & ~1;

                    uint32_t t14 = t13 + t16 + 1;
                    uint32_t t14c = (t14 >> 14) & 1;
                    t14 &= 0x3fff; // 6
                    uint32_t t27 = t14 & 0x1fff;
                    if (!t14c)
                        t27 = 0;
                    if (t14c && (t14 & 0x2000) != 0)
                        t27 |= 0x2000;

                    //uint32_t e2 = t14c ? (t5 & 0xfff) : (~t12 & 0xfff);
                    //e2 <<= 2;
                    //e2 |= 0x8003;
                    //uint32_t p2 = calc_pow(e2);

                    //uint32_t t21 = (p2 >> 5) & 0x7fff;

                    uint32_t t18 = (0x7ffe >> 1) & ~1;

                    uint32_t t19 = t17 + t18 + 1;
                    uint32_t t19c = (t19 >> 14) & 1;
                    t19 &= 0x3fff; // 0
                    uint32_t t22 = t19 & 0x1fff;
                    if (!t19c)
                        t22 = 0;
                    if (t19c && (t19 & 0x2000) != 0)
                        t22 |= 0x2000;

                    uint32_t ph = (phase >> 8) & 0x3ffff;

                    uint32_t wave_cfg = (ctrl >> 12) & 15;

                    uint32_t w271 = 0;

                    bool w278 = (wave_cfg & 1) != 0;
                    bool w283 = (wave_cfg & 2) != 0;
                    bool w284 = (wave_cfg & 4) != 0;
                    bool w282 = (wave_cfg & 8) != 0;

                    bool w285 = !(w284 || w283);
                    bool w286 = !(w284 && w283);
                    if (!w278 && w285)
                        w271 |= 1;
                    if (w285)
                        w271 |= 2;
                    if (!(w283 && w278) && !w284)
                        w271 |= 4;
                    if (!w284)
                        w271 |= 8;
                    if (!(w284 && w278) && w286)
                        w271 |= 16;
                    if (w286)
                        w271 |= 32;
                    if (!(w284 && w283 && w278))
                        w271 |= 64;

                    bool end = ((ph >> 11) & (w271 & 127)) != 0 && !w282;

                    if (end && !int_state && after_clear(9))
                    {
                        int_state = true;

                        int_status = 0x40 | ((i + 1) & 31);   // bit 6 set on the chip [D: bench, 51H for partial 16]

                        report_int(9);

                        sync_cpu = true;
                    }

                    uint32_t base = reg_file[1][i];
                    uint32_t base_l = base & 255;
                    uint32_t base_h = (base >> 8) & 255;

                    uint32_t wa1 = (ph & 0x7ff) << 1;
                    wa1 |= (w271 & base_h) << 12;
                    wa1 |= ((w271 ^ 127) & (ph >> 11)) << 12;
                    if (base_h & 0x80)
                        wa1 |= 0x80000;

                    if (mode)
                        ph = (ph + 1) & 0x3ffff;
                    else
                    {
                        wave_cfg = (ctrl >> 8) & 15;

                        w271 = 0;

                        bool w278 = (wave_cfg & 1) != 0;
                        bool w283 = (wave_cfg & 2) != 0;
                        bool w284 = (wave_cfg & 4) != 0;
                        w282 = (wave_cfg & 8) != 0;

                        bool w285 = !(w284 || w283);
                        bool w286 = !(w284 && w283);
                        if (!w278 && w285)
                            w271 |= 1;
                        if (w285)
                            w271 |= 2;
                        if (!(w283 && w278) && !w284)
                            w271 |= 4;
                        if (!w284)
                            w271 |= 8;
                        if (!(w284 && w278) && w286)
                            w271 |= 16;
                        if (w286)
                            w271 |= 32;
                        if (!(w284 && w283 && w278))
                            w271 |= 64;
                    }

                    bool end2 = ((ph >> 11) & (w271 & 127)) != 0 && !w282;

                    if (end2 && !int_state && after_clear(10))
                    {
                        int_state = true;

                        int_status = 0x40 | ((i + 1) & 31) | 32;   // bit 6 as above (this kind not read on the bench)

                        report_int(10);

                        sync_cpu = true;
                    }

                    uint32_t wa2 = (ph & 0x7ff) << 1;
                    wa2 |= ((w271 ^ 127) & (ph >> 11)) << 12;
                    if (mode)
                    {
                        wa2 |= (w271 & base_h) << 12;
                        if (base_h & 0x80)
                            wa2 |= 0x80000;
                    }
                    else
                    {
                        wa2 |= (w271 & base_l) << 12;
                        if (base_l & 0x80)
                            wa2 |= 0x80000;
                    }

                    uint16_t s1l = pcm[wa1 & 0xfffff];
                    uint16_t s1h = pcm[(wa1|1) & 0xfffff];

                    uint32_t s1d = 0;

                    bool sign1 = (s1l & 0x80) != 0;
                    if (!end)
                    {
                        if (reg_1c1 & 0x40)
                            s1d = (s1h & 0x3f) | ((s1l & 0x7f) << 6) | ((s1h & 0x40) << 7);
                        else if (s1l & 0x3f)
                            s1d |= 0x2000;
                    }

                    uint32_t t23 = s1d + t27 + 1;
                    uint32_t t23c = (t23 >> 14) & 1;
                    t23 &= 0x3fff;

                    uint32_t t24 = t23c ? t23 : 0;

                    bool zero1 = ((t23 & 0x3800) == 0 || !t23c) && mode;

                    uint32_t w1 = calc_pow(t24 << 2);

                    if (!zero1 && (sign_flip ^ sign1))
                        w1 = ~w1;

                    uint16_t s2l = pcm[wa2 & 0xfffff];
                    uint16_t s2h = pcm[(wa2|1) & 0xfffff];

                    uint32_t s2d = 0;

                    bool sign2 = (s2l & 0x80) != 0;
                    if (!end2)
                    {
                        if (reg_1c1 & 0x40)
                            s2d = (s2h & 0x3f) | ((s2l & 0x7f) << 6) | ((s2h & 0x40) << 7);
                        else if (s2l & 0x3f)
                            s2d |= 0x2000;
                    }

                    uint32_t t28 = mode ? t27 : t22;
                    uint32_t t25 = s2d + t28 + 1;
                    uint32_t t25c = (t25 >> 14) & 1;
                    t25 &= 0x3fff;

                    uint32_t t26 = t25c ? t25 : 0;

                    bool zero2 = (t25 & 0x3800) == 0 || !t25c;

                    uint32_t w2 = calc_pow(t26 << 2);

                    if (!zero2 && (sign_flip ^ sign2))
                        w2 = ~w2;

                    uint32_t interp = (phase >> 1) & 127;


                    if (mode)
                    {
                        int32_t o1 = mul(w1 >> 6, interp ^ 127) >> 7;
                        int32_t o2 = mul(w2 >> 6, interp) >> 7;
                        //mem[i & 1] = o1 >> 7;

                        int32_t o3 = o1 + o2;
                        oo = o3;
                        mem[0] = mem[1] = prev = o3;
                    }
                    else
                    {
                        int32_t o1 = w1 >> 5;
                        int32_t o2 = w2 >> 5;

                        int32_t ot4 = (o1 << 17) >> 17;
                        int32_t ot3 = (o2 << 17) >> 17;
                        int32_t c = (ot4 & 1) != 0;
                        oo = ot3 + (ot4 >> 1) + c;

                        if (ring)
                        {
                            c = (ot4 & 1) != 0;
                            int32_t ot7 = (ot4 >> 1) + ot3 + c;
                            int32_t ot8 = (ot7 >> 7) & 127; if (ot7 & 0x2000) ot8 |= 128;
                            int32_t rs = ring_src(i);
                            int32_t ot5 = mul(rs, ot8) >> 6;
                            int32_t ot6 = mul(rs, ot7 & 127) >> 13;
                            prev = oo;
                            oo = ot5 + ot6;
                        }
                        else
                            prev = oo;
                    }
                }
                else
                {
#if 0
                    if (i == 0)
                    {
                        if (la32_cycles % 16384 == 0)
                        {
                            printf("tvf: %x\n", t10);
                        }
                    }
                    t10 = 0x1086;
#endif

                    uint32_t t1 = (reg_file[1][i] << 6) & 0x3fc0;
                    uint32_t t2 = (w186 >> 1) & 0x3ffe; // 2
                    uint32_t t3 = t1 + t2;
                    uint32_t t3c = (t3 >> 14) & 1;
                    t3 &= 0x3fff; // 3

                    uint32_t t4 = t3 & 0x1fff;
                    if (t3c && (t3 & 0x2000) != 0)
                        t4 |= 0x1fff;
                    if (!t3c && (t3 & 0x2000) == 0)
                        t4 = 0;
                    if (t3c)
                        t4 |= 0x2000;

                    uint32_t t5 = (t4 >> 2) | 0x2000;

                    uint32_t t6 = (reg_file[1][i] >> 8) << 6;

                    uint32_t t7 = (w187 >> 1) & 0x3ffe; // 3

                    uint32_t t8 = t6 + t7;
                    uint32_t t8c = (t8 >> 14) & 1;
                    t8 &= 0x3fff; // 4

                    uint32_t t9 = t8 & 0x1fff;
                    if (t8c && (t8 & 0x2000) != 0)
                        t9 |= 0x1fff;
                    if (!t8c && (t8 & 0x2000) == 0)
                        t9 = 0;
                    if (t8c)
                        t9 |= 0x2000;

                    uint32_t t11 = t9 + (t10 & 0x3fff);
                    uint32_t t11c = (t11 >> 14) & 1;
                    t11 &= 0x3fff; // 5

                    uint32_t t31 = t11 & 0x1fff;
                    if ((t11 & 0x2000) != 0 || t11c)
                        t31 = 0x1fff;

                    uint32_t t12 = t11 & 0x1fff;
                    //if (!wave)
                    //{
                        if (t11c || (t11 & 0x3c00) == 0x3c00)
                            t12 = 0x1bff;
                        if (!t11c && (t11 & 0x2000) == 0)
                            t12 = 0;
                        t12 |= 0x2000;
                    //}
                    //else
                    //{
                    //    if (!t11c)
                    //        t12 = 0;
                    //    if (t11c && (t11 & 0x2000) != 0)
                    //        t12 |= 0x2000;
                    //}

                    uint32_t e1 = t12 & 0x1fff;
                    e1 <<= 2;
                    e1 |= 0x8000;
                    uint32_t p1 = calc_pow(e1);

                    uint32_t t13 = t5 ^ 0x3fff;
                    uint32_t t16 = t12;

                    uint32_t t14 = t13 + t16 + 1;
                    uint32_t t14c = (t14 >> 14) & 1;
                    t14 &= 0x3fff; // 6

                    uint32_t e2 = t14c ? (~t5 & 0xfff) : (~t12 & 0xfff);
                    e2 |= 0x1000;
                    e2 <<= 2;
                    e2 |= 0x8003;
                    uint32_t p2 = calc_pow(e2);

                    uint32_t t21 = (p2 >> 4) & 0x7fff;

                    uint32_t t18 = (ring && (i & 1) != 0) ? 0x7ffe : w188; // 6
                    t18 = (t18 >> 1) & 0x3ffe;

                    uint32_t t19 = (t17 & 0x3fff) + t18 + 1;
                    uint32_t t19c = (t19 >> 14) & 1;
                    t19 &= 0x3fff; // 7

                    uint32_t t30 = t19 & 0x1fff;
                    if (!t19c)
                        t30 = 0;
                    if (t19c && (t19 & 0x2000) != 0)
                        t30 |= 0x2000;

                    int32_t m1 = (phase >> 6) & 0xfff;
                    if (phase & 0x40000)
                        m1 |= 0x3000;

                    uint32_t t29 = t30 + (t31 << 1) + 1; // 0
                    uint32_t t29c = (t29 >> 14) & 1;
                    t29 &= 0x3fff;

                    uint32_t t32 = t29 & 0x1fff;
                    if (!t29c)
                        t32 = 0;
                    if (t29c && (t29 & 0x2000) != 0)
                        t32 |= 0x2000;


                    uint32_t l1 = (~phase >> 3) & 0xffff;

                    uint32_t l2 = l1 + t21 + 0x10001;
                    l2 &= 0x1ffff;



                    int32_t m2 = mul(m1, (p1 >> 4) & 127);
                    int32_t m3 = mul(m1, (p1 >> 11) & 127);
                    int32_t m4 = mul(l2 >> 3, (p1 >> 4) & 127);
                    int32_t m5 = mul(l2 >> 3, (p1 >> 11) & 127);

                    if (i == 0)
                    {
                        if (la32_cycles % 65536 == 0)
                        {
                            //printf("t14c t11, t12, e1, p1, p1m, m2+m3, m4+m5, t21, l2: %x %x %x %x %x %x %i %i %x %x\n", t14c, t11, t12, e1, p1, p1 & 0x3fff0, m2+m3, m4+m5, t21, l2);
                        }
                    }

                    uint32_t l3 = ((m2 >> 8) & 0xffff) + ((m3 >> 1) & 0xffff);
                    uint32_t l3c = (l3 >> 16) & 1;
                    l3 &= 0xffff;
                    uint32_t l3_ = ((m2 >> 8) & 0x3ffff) + ((m3 >> 1) & 0x3ffff);
                    uint32_t l3c_ = (l3_ >> 18) & 1;
                    l3_ &= 0x3ffff;
                    uint32_t l4 = ((m4 >> 8) & 0xffff) + ((m5 >> 1) & 0xffff);
                    uint32_t l4c = (l4 >> 16) & 1;
                    l4 &= 0xffff;
                    uint32_t l4_ = ((m4 >> 8) & 0x3ffff) + ((m5 >> 1) & 0x3ffff);
                    uint32_t l4c_ = (l4_ >> 18) & 1;
                    l4_ &= 0x3ffff;

                    bool w403 = !(l3c || (l3 & 0xfc00) != 0 || ((m3 >> 8) & 0x1e00) != 0); // 3
                    bool w408 = !(!l3c && !((((m3 >> 8) & 0x1000) != 0) ^ (((m2 >> 8) & 0x8000) != 0))) && ((m3 >> 8) & 0x1e00) == 0x1e00 && (l3 & 0xfc00) == 0xfc00;
                    bool w404 = !(l4c || (l4 & 0xfc00) != 0 || ((m5 >> 8) & 0x1e00) != 0);
                    bool w409 = !(!l4c && !((((m5 >> 8) & 0x1000) != 0) ^ (((m4 >> 8) & 0x8000) != 0))) && ((m5 >> 8) & 0x1e00) == 0x1e00 && (l4 & 0xfc00) == 0xfc00;

                    bool w326 = (l2 & 0x10000) != 0;

                    int w417 = !(w326 || w403);
                    int w402 = !(!w326 && w403);

                    int w419 = !(w408 || !w326);
                    int w407 = !(w326 && w408);

                    int w418 = !(w326 || w404);
                    int w429 = !(!w326 && w404);

                    int w413 = !(!w326 || w409);
                    int w430 = !(w326 && w409);

                    uint32_t ix1 = (l1 >> 5) & 0x7ff;
                    if ((ix1 & 0x200) != 0)
                        ix1 ^= 0x400;
                    ix1 ^= 0x200;
                    if (!mode)
                        ix1 &= ~0x400;

                    bool w467 = (ix1 & 0x400) != 0;

                    uint32_t ix1q = ix1 & 0x1ff;
                    if (ix1 & 0x200)
                        ix1q ^= 0x1ff;

                    uint32_t ls1 = logsin[ix1q]; // 0

                    uint32_t l5 = ~t12 & 0x1fff;
                    uint32_t l6 = 0x1ff;
                    if ((l5 & 0x1c00) == 0x1c00)
                        l6 = (~l5 >> 1) & 0x1ff;
                    uint32_t ix2 = l6 & 0x1ff;
                    uint32_t ls2 = logsin[ix2 & 0x1ff]; // 1

                    uint32_t ix3 = (l3 >> 1) & 0x7ff;
                    if (ix3 & 0x200)
                        ix3 ^= 0x1ff;
                    uint32_t ls3 = logsin[ix3 & 0x1ff]; // 3

                    uint32_t ix4 = (l4 >> 1) & 0x7ff;
                    if (ix4 & 0x200)
                        ix4 ^= 0x1ff;
                    uint32_t ls4 = logsin[ix4 & 0x1ff]; // 5

                    bool w464 = false;
                    if (w326)
                        w464 = w467 ^ ((ix4 & 0x400) == 0);
                    else
                        w464 = w467 ^ ((ix3 & 0x400) == 0);

                    uint32_t l7 = (ls1 ^ 0x3fff);
                    uint32_t l8 = mode ? l7 : 0x3fff;

                    uint32_t t36 = (ctrl >> 8) & 31;
                    uint32_t t37 = t36 << 8;
                    if (t36)
                        t37 |= 0x2000;
                    uint32_t t38 = ls2 ^ 0x3fff;
                    uint32_t t35 = t37 + t38 + 1; // 3
                    uint32_t t35c = (t35 >> 14) & 1;
                    t35 &= 0x3fff;
                    uint32_t t50 = t35c ? t35 : 0;

                    uint32_t t33 = l8 + t32 + 1; // 4
                    uint32_t t33c = (t33 >> 14) & 1;
                    t33 &= 0x3fff;
                    uint32_t t34 = t33c ? t33 : 0;

                    uint32_t t51 = t50 + t34 + 1; // 5
                    uint32_t t51c = (t51 >> 14) & 1;
                    t51 &= 0x3fff;
                    uint32_t t52 = t51c ? t51 : 0;

                    uint32_t t40 = 0;
                    if (!w407 || !w402)
                        t40 = (ls3 ^ 0x1fff) << 1;
                    if (w417)
                        t40 = ls3 ^ 0x3fff;
                    if (w419)
                        t40 = 0x3fff;

                    uint32_t t39 = t52 + t40 + 1; // 6
                    uint32_t t39c = (t39 >> 14) & 1;
                    t39 &= 0x3fff;
                    uint32_t t53 = t39c ? t39 : 0;

                    uint32_t t55 = 0;
                    if (!(w429 && w430))
                        t55 |= ls4 ^ 0x3fff;
                    if (!(w402 && w407))
                        t55 |= ls3 ^ 0x3fff;
                    if ((w417 && w418) || (w419 && w413))
                        t55 |= 0x3fff;

                    uint32_t t54 = t34 + t55 + 1; // 7
                    uint32_t t54c = (t54 >> 14) & 1;
                    t54 &= 0x3fff;
                    uint32_t t56 = t54c ? t54 : 0;

                    uint32_t t44 = la32_resrom[(ctrl >> 13) & 7];
                    if (w326)
                        t44 ^= 255;

                    uint32_t t45 = 0;
                    if (w326)
                    {
                        t45 |= (l4_ >> 5) & 0x1ff;

                        int w348 = (m5 >> 8) & 0xffff;
                        int w352 = !(((w348 & 0x1000) != 0) ^ (((m4 >> 8) & 0x8000) != 0));
                        int w353 = !(w352 && !l4c_);
                        int w354 = w353 && (w348 & 0x800) != 0;
                        int w518 = w354 ? (l4_ >> 14) & 15 : 0;
                        t45 |= w518 << 9;
                        t45 |= 0x2000;
                    }
                    else
                    {
                        t45 |= (l3_ >> 5) & 0x1ff;

                        int w348 = (m3 >> 8) & 0xffff;
                        int w355 = !(l3c_ != 0 || (w348 & 0x800) != 0);
                        int w518 = w355 ? ((l3_ >> 14) & 15) : 15;
                        t45 |= w518 << 9;
                    }

                    uint32_t t42 = mul(t45, t44);
                    bool w437 = !((t42 >> 18) != 0 || (t42 >> 19) != 0);
                    bool w438 = !((t42 >> 15) != 0 || (t42 >> 16) != 0 || (t42 >> 17) != 0);
                    bool w439 = w437 && w438;
                    uint32_t t43 = (~t42 >> 1) & 0x3ff;
                    if (w439)
                        t43 |= (~t42 >> 1) & 0x3c00;

                    uint32_t t41 = t53 + t43 + 1; // 0
                    uint32_t t41c = (t41 >> 14) & 1;
                    t41 &= 0x3fff;
                    uint32_t t46 = t41c ? t41 : 0;

                    uint32_t t48 = 0;
                    if (!(w430 && w429))
                        t48 = (ls4 ^ 0x1fff) << 1;
                    if (w418)
                        t48 |= 0x3fff;
                    if (w413)
                        t48 = ls4 ^ 0x3fff;

                    uint32_t t47 = t46 + t48 + 1; // 1
                    uint32_t t47c = (t47 >> 14) & 1;
                    t47 &= 0x3fff;
                    uint32_t t49 = t47c ? t47 : 0;


                    bool w469 = !(w467 ^ w326);
                    bool sign1 = !w469;

                    uint32_t w1 = calc_pow(t56 << 2);

                    if (sign_flip ^ sign1)
                        w1 = ~w1;

                    uint32_t w2 = calc_pow(t49 << 2);

                    bool sign2 = !w464;

                    bool zero = (t47 & 0x3800) == 0 || !t47c;

                    if (!zero && (sign_flip ^ sign2))
                        w2 = ~w2;

                    //w1 = 0;

                    int32_t o1 = w1 >> 5;
                    int32_t o2 = w2 >> 5;

                    int32_t ot4 = (o1 << 17) >> 17;
                    int32_t ot3 = (o2 << 17) >> 17;
                    int32_t c = (ot4 & 1) != 0;
                    oo = ot3 + (ot4 >> 1) + c;

                    if (ring)
                    {
                        c = (ot4 & 1) != 0;
                        int32_t ot7 = (ot4 >> 1) + ot3 + c;
                        int32_t ot8 = (ot7 >> 7) & 127; if (ot7 & 0x2000) ot8 |= 128;
                        int32_t rs = ring_src(i);
                        int32_t ot5 = mul(rs, ot8) >> 6;
                        int32_t ot6 = mul(rs, ot7 & 127) >> 13;
                        prev = oo;
                        oo = ot5 + ot6;
                    }
                    else
                        prev = oo;
                }

                if (slot_out) slot_out(i, oo);
                prev_cur[i] = prev;
                if (slot_pre) slot_pre(i, prev, ring_src(i));
                // an even slot with the ring bit adds nothing (Nuked-MT32 5dc6688, not measured by us: the D-550 firmware never
                // sets the bit on an even slot); its output before the ring stage still feeds the odd slot after it
                if (!(ring && (i & 1) == 0))
                {
                    int32_t ot1 = mul(oo, pan1);
                    // side A rounds like side B (the carry from bit 6): D-550 DR bus words captured 2026-11-15 (Nuked truncated here)
                    accum[oddeven][outch] += (ot1 >> 7) + ((ot1 >> 6) & 1);

                    int32_t c = (~ot1 >> 6) & 1;
                    int32_t ot2 = oo + (~ot1 >> 7) + c;

                    if ((ctrl & 7) != 7)
                        accum[oddeven][outch | 4] += ot2;
                }
            }

            if ((i & 7) == 1 || (i & 7) == 2 || (i & 7) == 3)
            {
                uint32_t c1 = 0;
                if ((i & 7) == 1)
                    c1 |= w186;
                if ((i & 7) == 2)
                    c1 |= w187;
                if ((i & 7) == 3)
                    c1 |= w188;

                uint32_t t1 = ~(c1 >> 1) & 0x3fff;

                uint32_t prev = (i - 1) & 31;
                uint32_t addr = 0;
                if (prev & 16)
                    addr |= 0x10;
                if (prev & 8)
                    addr |= 0x8;
                if (prev & 2)
                    addr |= 0x2;
                if (prev & 1)
                    addr |= 0x1;

                uint32_t t2 = (reg_file[5][addr] >> 2) & 0x3ffe;
                uint32_t t3 = t1 + t2 + 1;

                uint32_t t4 = (t3 >> 6) & 0xff;
                if ((t3 & 0x4000) == 0)
                    t4 |= 0xff00;

                uint32_t t5 = c1 + t4;
                if ((t3 & 0x4000) != 0)
                    t5 += 1;

                addr = 4;
                if (i & 16)
                    addr |= 0x10;
                if (i & 8)
                    addr |= 0x8;
                if (i & 2)
                    addr |= 0x2;
                if (i & 1)
                    addr |= 0x1;

                reg_file[5][addr] = t5 & 0x7fff;
            }

            if ((i & 7) == 7)
            {
                uint32_t addr = 4;
                if (((i >> 4) ^ (i >> 3)) & 1)
                    addr |= 0x10;
                if ((i & 8) == 0)
                    addr |= 0x8;

                w186 = reg_file[5][addr + 1] & 0x7fff;
                w187 = reg_file[5][addr + 2] & 0x7fff;
                w188 = reg_file[5][addr + 3] & 0x7fff;

                //w186 = 0x2000; //0x2;
                //w187 = 0x4000; //0x4002;
                //w188 = 0x7fff; //0x7fff;
            }

            la32_cycles += 8;

            //if (i == 15 || i == 31 || sync_cpu)
            {
                if (sync) sync(la32_cycles);
            }
        }

        memcpy(prev_last, prev_cur, sizeof prev_last);
        if (sample_acc) sample_acc(accum[oddeven]);

        // the 8 sums clamped to 16 bits before use (Nuked-MT32 8998a09; the D-550's DR-bus words are saturated:
        // docs/la32_registers.md). sample_acc above gets them unclamped: its user clamps (d550.cpp, LA32_SUM)
        int32_t a[8];
        for (int k = 0; k < 8; k++)
            a[k] = accum[oddeven][k] > 32767 ? 32767 : accum[oddeven][k] < -32768 ? -32768 : accum[oddeven][k];
        // D-550: all four output channels are used (the MT-32 mixes only 2 and 3); mix them all for the dry output
        int32_t s_l = a[0] + a[1] + a[2] + a[3];
        int32_t s_r = a[4] + a[5] + a[6] + a[7];
        s_l *= 2;
        s_r *= 2;

        if (s_l < -32768)
            s_l = -32768;
        else if (s_l > 32767)
            s_l = 32767;
        if (s_r < -32768)
            s_r = -32768;
        else if (s_r > 32767)
            s_r = 32767;

        if (sample) sample(s_l, s_r);

        sample_dst++;

        oddeven ^= 1;
    }

}
