/* Copyright (C) 2026 Sascha Ittner */
/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * fcpu.h: what the flash CPU's modules share (docs/system.md 7.4.1 / 7.4.2).
 *
 *   flash.c  the flash operations: READ, PROGRAM (with its read back), ERASE (its wait at the next operation)
 *   store.c  the slot store's format: headers, records, logs, entries, the format, the boot's repair of the slots
 *   boot.c   the directory and the fixed images; the boot sequence
 *   save.c   the save loop (counters, quiet time, snapshot, compare, entry or record) and the power-fail save
 *   cmd.c    the command channel: dispatch and every command's body
 *   main.c   the job loop
 */
#ifndef FCPU_H
#define FCPU_H

#include <stdint.h>
#include "hw.h"

/* ---- the HyperRAM map (docs/system.md 6.2; the rows from 108000 proposed there, the labels and the fixed
        images' staging proposed by this session [O]) */
#define HR_PCM_A        0x040000u
#define HR_PCM_B        0x080000u
#define HR_TONE         0x100000u
#define HR_EPROM_LO     0x110000u
#define HR_TONE_SHADOW  0x120000u
#define HR_HARBOR       0x128000u
#define HR_LABELS       0x138000u   /* [O] 65 labels of 16 bytes, index 0-63 cards, 64 the tone RAM */
#define HR_CARDS        0x200000u
#define HR_CARD_SHADOWS 0x400000u
#define HR_STAGE        0x600000u   /* the staging area, 256 KiB (a fixed image or a record) [D: docs/system.md 6.2] */

/* ---- the flash (7.4.1) */
#define FL_DIR          0x200000u
#define FL_STORE        0x300000u
#define NSLOTS          80
#define SLOT_SIZE       0x10000u
#define IMAGE_SIZE      0x8000u
#define HDR_SIZE        48
#define SIG_OFF         0x30        /* the clean-erase signature [D]: +0030-003F, outside the header's CRC */
#define SIG_LEN         16
#define ENTRY_SIZE      32
#define ENTRY_MARK      0x1B        /* the taken mark [D]: the padding byte, 00H, programmed
                                       alone before the rest of the entry; FFH: the place is blank */
#define LOG_ENTRIES     1016
#define NIDS            65          /* index 0-63 cards, 64 the tone RAM */
#define IDX_TONE        64
#define ID_TONE         0xFFFFu
#define NO_CARD         0xFFu

/* ---- times in clocks of the system clock (98.304 MHz) */
#define CLK_MS          98304u
#define T_PROGRAM       (5u * CLK_MS)       /* the longer of both parts' page program maxima (Micron) */
#define T_ERASE         (3000u * CLK_MS)    /* the longer 64 KiB erase maximum (Micron) */
#define T_QUIET         (2000u * CLK_MS)    /* 7.4.2 "Quiet" */
/* 7.4.2 "The power-fail input" [D]: the deadline (one constant, until the carrier is measured)
   and the time a record needs (the Micron part's maximum without a restart, 677 ms in the host judge's figures, rounded up):
   the power-fail save starts a record only if this much is left before the deadline. A host build may set both
   (-DT_PF_DEADLINE_MS / -DT_PF_RECORD_MS: the judge's long build) */
#ifndef T_PF_DEADLINE_MS
#define T_PF_DEADLINE_MS 30u
#endif
#ifndef T_PF_RECORD_MS
#define T_PF_RECORD_MS  700u
#endif
#define T_PF_DEADLINE   (T_PF_DEADLINE_MS * CLK_MS)
#define T_PF_RECORD     (T_PF_RECORD_MS * CLK_MS)

/* the look (save_sample: both write counters and the power-fail input) every 4 KiB of every long loop over the
   flash or the HyperRAM and at every progress step: the counters at least every 10 ms and the input's hold within
   10 ms after "loaded", the hold following the input within 5 ms in the boot (7.4.2) */
#define LOOK_STEP       4096u

/* ---- flash.c */
enum { FL_OK = 0, FL_FAIL = -1, FL_ABORT = -2 };
extern uint8_t fl_micron;           /* RDID told the Micron part: send 50H after a failure */
void     fl_rdid(void);
void     fl_read_begin(uint32_t addr);   /* S# low, READ, the first byte under way; the CRC restarted */
/* the next byte (auto mode: the read starts the one after); always inlined: it is the body of the boot's load */
static inline __attribute__((always_inline)) uint32_t fl_next(void)
{
    while ((int32_t)hw_rd32(R_SPI_CTRL) < 0)   /* bit 31: busy */
        ;
    return hw_rd8(R_SPI_DATA);
}
void     fl_read_end(void);
void     fl_read(uint32_t addr, uint8_t *dst, uint32_t n);
void     fl_stream_hr(uint32_t hr, uint32_t n);              /* n bytes (a multiple of 4) to one HyperRAM sink */
void     fl_stream_hr2(uint32_t hr_a, uint32_t hr_b, uint32_t n);  /* the same bytes to two sinks */
int      fl_ready(void);                 /* the operation before finished (WIP 0), within its time-out */
int      fl_program(uint32_t addr, const uint8_t *src, uint32_t n);   /* n <= 256, one page; read back */
int      fl_program_want(uint32_t addr, const uint8_t *src, const uint8_t *want, uint32_t n);   /* src's FFH bytes
                                           left as they are; the read back against want */
int      fl_erase(uint32_t sector);      /* started; its end waited for by the next operation */

/* ---- store.c */
struct slot {
    uint32_t seq;
    uint8_t  idx;                   /* the id as an index, 0-64 */
    uint8_t  state;                 /* SL_* */
};
enum { SL_CLEAN, SL_VALID, SL_GARBAGE, SL_COUNTED, SL_OLD };   /* CLEAN: erased and signed, nothing programmed since
                                                         [D]; GARBAGE: anything else the boot repairs;
                                                         OLD: a valid header whose data fail (repaired last) */
struct img {
    uint8_t  slot;                  /* the counted record's slot, 0xFF none */
    uint8_t  flags;                 /* bit 0 writable (the header's, then the log's last flags entry) */
    uint16_t append;                /* the log's append point (an entry index); LOG_ENTRIES = full */
};
extern struct slot slots[NSLOTS];
extern struct img img[NIDS];
extern uint32_t next_seq;
extern uint8_t selection;           /* the mounted card's index or NO_CARD */
extern uint8_t failure;             /* 7.4.2 "Tries": no more saves until the next power-on */
extern uint8_t pg[256];             /* the page under way (a header, an entry, a record's page) */

static inline uint32_t hr_work(int idx)   { return idx == IDX_TONE ? HR_TONE : HR_CARDS + ((uint32_t)idx << 15); }
static inline uint32_t hr_shadow(int idx) { return idx == IDX_TONE ? HR_TONE_SHADOW : HR_CARD_SHADOWS + ((uint32_t)idx << 15); }
static inline uint32_t hr_label(int idx)  { return HR_LABELS + ((uint32_t)idx << 4); }
static inline uint32_t slot_addr(int s)   { return FL_STORE + ((uint32_t)s << 16); }

void store_load(void);              /* 7.4.2 "The boot" step 3: headers, records, logs, the slots' repair (the format), the
                                       ids' repair */
#define SRC_FF 0xFFFFFFFFu          /* write_record's source: an all-FFH image (a default) */
int  write_record(int idx, uint32_t src_hr);   /* a record of idx from src (the label and flags as they stand) */
int  append_entry(int idx);         /* pg[0..31] (its CRC filled here) into idx's log; FL_FAIL: the log is full */
void make_entry_crc(uint8_t *e);
void log_entry(const uint8_t *e, int idx, uint32_t crc);   /* one entry at the load: checked, applied */
void read_log(int idx, int s);      /* the load's log loop (also the cycle bench's (d)) */
void set_default_label(int idx);
void hr_fill_ff(uint32_t hr, uint32_t n);
void hr_copy(uint32_t dst, uint32_t src, uint32_t n);
int  select_entry(uint8_t card);    /* a selection entry in the tone RAM's log (log full: a record from its shadow) */
void mount(void);                   /* the card base and the card register from `selection` */

/* ---- boot.c */
int  load_fixed(void);              /* the directory and the fixed images; 0 or the failure of 7.4's list */
int  dir_write(int n, uint32_t length, uint32_t crc, int settings);   /* the directory with entry n (or the settings) changed */
int  store_fixed(int n, uint32_t length, uint32_t crc);   /* 0 or a RESULT code */
void fcpu_boot(void);
extern uint8_t boot_code;           /* the boot's RESULT (or RELOAD's): what the boot ROM decides by at every restart */

/* ---- save.c */
struct win {
    uint32_t seen;                  /* the counter at the last poll */
    uint32_t saved;                 /* the counter when the stored state was taken */
    uint32_t t_change;              /* the timer when `seen` last changed */
};
extern struct win win[2];           /* 0 the tone RAM window, 1 the card window */
void save_init(void);
void save_poll(void);               /* the counters and the quiet times; saves what is due */
void save_sample(void);             /* the counters and the power-fail input (the 10 ms bound) */
int  save_now(int w);                /* a save of window w without the quiet time (FLUSH, a switch) */
int  save_diff(uint32_t a, uint32_t b);   /* (b): the differing bytes as a delta entry's pairs in pg; 6 = more than 5 */
int  pf_check(void);                /* the power-fail input; 1 while its save runs (operations are refused) */
static inline void look(void) { save_sample(); }   /* the look every LOOK_STEP (a plant takes it away) */
void pf_save(void);

/* ---- cmd.c */
void cmd_poll(void);

/* ---- main.c */
extern uint32_t status_bits;        /* STATUS bits 6-0 as the flash CPU sets them */
void set_status(uint32_t set, uint32_t clear);
void fcpu_step(void);
void progress(uint32_t v);
void main_restart(void);            /* the main CPU into the boot ROM, RESULT holding the boot's code again */

/* ---- small helpers (util.c: no libc on the target) */
void *memcpy(void *d, const void *s, unsigned long n);
void *memset(void *d, int c, unsigned long n);
int   memcmp(const void *a, const void *b, unsigned long n);
static inline uint32_t get32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static inline void put32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static inline uint32_t timer(void) { return hw_rd32(R_TIMER); }
uint32_t crc_buf(const uint8_t *p, uint32_t n);   /* the CRC unit over a buffer (n a multiple of 4) */

#endif
