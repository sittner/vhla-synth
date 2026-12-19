<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/stage3`: what is left of the third-stage top level (the reverb and the chorus joined)

This file describes the current state.

Stage 3 was stage 2 with the reverb core (`hdl/mb87126`) and the chorus core (`hdl/mb87137`) joined into the chain
LA32 → reverb → chorus, and a test block that stepped the chain by whole frames. **Retired**:
the full design (`hdl/vhla_synth`) replaced it. Stage 3's top level, core, test block, chain bench, build, board gate and their
tools are deleted; what stays here is what the full design shares by reference.

Checks: `docs/checks.md`, level-2 line `synth` (the full design's gates build and test the two units below).

## 1. The units and who uses them

| Unit | What it is | Used by |
|---|---|---|
| `rtl/stage3_clkgen.vhd` | the enables and resets of `docs/system.md` 7.1 with the sound cores' own reset (3) | `vhla_synth_top` (`u_cg`), the full design's benches `tb_s5fw`, `tb_s5join` |
| `rtl/stage3_snd.vhd` | the sound chain: the LA32, the reverb core and memory, the chorus core and lines, wired (2) | `vhla_synth_core` (`u_snd`, with `clr_en = '0'`) |
| `tools/s3chain.cpp` | the stage-3 chain reference (6.2); nothing builds it | the base of `hdl/vhla_synth/tools/s5chain.cpp` (the Makefile's `S3_CHREF`, among `build/s5chain`'s prerequisites) |

The Makefile keeps `S3_RV` / `S3_CHO` (the sound cores as `stage3_snd` uses them), `S3_GEN` and `S3_PRE` for the full design.

## 2. `stage3_snd`: the chain

The cores and memories are the blocks' own files, unchanged; `stage3_snd` places core and memory itself instead of
the blocks' `mb87126_wrap` / `mb87137_wrap` (the `_wrap` are the blocks' synthesis units), so that a 2:1 select can sit
in front of each memory port (below). The wiring is `docs/system.md` 7.3.3's:

- the reverb's `frame_sync` (high during step 7F) → the chorus's `frame_sync`; the LA32's `frame_start` (`la_fs`) is
  given from outside (the top level: the reverb's `frame_sync and step_ce`, the free-running `step_ce`);
- the LA32's `la_word(0 to 3)` → the reverb's `la32_l2`, `la32_l1`, `la32_u2`, `la32_u1` (held from slot 31 clock 95 for a
  frame);
- the reverb's `dcbus` with `y3a_stb` / `y3b_stb` → the chorus's `x_lo` / `x_up` with their strobes (stores 39 / 79);
- the chorus's `out_l` / `out_r` → the reverb's `chorus_l` / `chorus_r` (held; read at steps 1F / 5F);
- the reverb's `dac_lower` / `dac_upper` with their strobes → out (the full design: `stage4_audio`).

**What reads what in frame m** (from a hand drawing of one frame): the reverb reads the LA32's
words of frame m − 1 and the chorus's outputs of frame m − 1; the chorus reads Y3a of frame m and Y3b of frame m − 1
(its `x_up` reads, words 64-77, come before the reverb's store 79), in the core as on the board (section 11 item 4).

Ports: `clk`; `rst_la` (the LA32's reset) and `rst_fx` (the reverb's and the chorus's), registers only; `snd_ce` (the
reverb's and the chorus's `step_ce`); `la_ce` (the LA32's `ce`); `la_fs`; `frame_sync` out; `clr_en`, `clr_a` (the
clear, below); the LA32's CPU port (`la_cs`, `la_wr`, `la_addr` 9 bits, `la_din`, `la_dout`, `la_int_n`) and PCM port
(`pcm_req`, `pcm_addr`, `pcm_valid`, `pcm_data`), `la_word`; the reverb's word port from `d550_ga` (`rv_wr`, `rv_step`,
`rv_word1`, `rv_word2`); the chorus's CPU port from `d550_bus` (`ch_cs`, `ch_wr`, `ch_rd`, `ch_addr` 3 bits, `ch_din`,
`ch_dout`); out for watching: `dcbus`, `y3a_stb`, `y3b_stb`, `ch_out_l`, `ch_out_r`, `dac_lower`, `dac_upper` and their
strobes. In the full design: `snd_ce` = `step_ce`, `la_ce` = 1 (the chain free, the instrument's form).

**The clear select (test only)**: each memory port has a 2:1 select through which a test block wrote zeros into every
word (`clr_en`, `clr_a`: the reverb's 16 K words, the chorus's 4 K) while it held the two cores in reset. The memories
are not cleared by `rst` (`hdl/mb87126/README.md` workaround 3, `hdl/mb87137/README.md` workaround 2). The full design ties
`clr_en` to '0': the selects are constant and synthesis removes them; the memories start from their configuration
contents (zero).

## 3. `stage3_clkgen`: clocks, enables, reset

`stage1_clkgen`'s counters (`hdl/stage1/rtl/stage1_clkgen.vhd`, without its planted fault) and one change the real
reverb core needs as the frame master. Both enables are registers (the next clock's value computed one clock ahead).

- `rst`: high until the MMCMs' lock has been seen and one frame (3 072 clocks) behind it, and again for one frame from a
  restart (the boot block's done), as `stage1_clkgen`. `rst_cfg`: the first of them only.
- `xtal_ce`: clock n behind `rst` (n = 0 the first clock with `rst` low) belongs to crystal cycle floor(125 n / 1024);
  `xtal_ce` is high in its last clock.
- `step_ce`: high in the last of every 24 clocks (clocks 23, 47, ...) **and in clock −1, `rst`'s last clock**.
- `rst_snd`: `rst`, but low in clock −1: the sound cores' reset.

**Why**: the reverb core resets to step 7F (its reference's constructor, `hdl/mb87126/README.md` 1.3); the `step_ce` of
clock −1, with `rst_snd` already low, moves it to step 00 at clock 0, so its frame k starts at clock 3 072 k = crystal
cycle 375 k (`docs/system.md` 7.1 step 4, 7.3.4). With `stage1_clkgen` the reverb would leave 7F at clock 23 and every
frame would start 24 clocks (2 crystal cycles) late (the gate array's answer two crystal cycles late against the
emulator: `hdl/d550/README.md` 4.1 row 21).

The LA32's slot 0 clock 0 is the first clock of the reverb's step 00 (its `frame_start` is the reverb's `frame_sync and
step_ce`, the last clock of step 7F, `hdl/la32/README.md` 1.3); the chorus's word 00 is the reverb's step 00 (it samples
`frame_sync` with its `step_ce`). The sound cores are held in reset while `boot` = 1 (`docs/system.md` 7.1 step 2) and
released with `rst_snd`.

`stage3_clkgen.vhd` is a file of its own, not a generic of `stage1_clkgen`, so that stage 1's bitstream inputs stay
unchanged.

## 6. The test block's rules that the full design still uses

### 6.1 The chain's record

The order in which the chain's words of one frame are recorded and checked, kept by the full design's debug port (its BLK
record's running CRC32, `hdl/vhla_synth/rtl/vhla_synth_dbg.vhd`): 12 words, the LA32's four (`la_word` 0-3, latched in the
frame's last clock), Y3a and Y3b (the reverb's `dcbus` at `y3a_stb` / `y3b_stb`), the chorus's `out_l`, `out_r`, the
reverb's `dac_lower` bits 15-0 and bits 19-16 sign-extended, `dac_upper` likewise. CRC32 (zlib, each word low byte
first): the LA32's over words 0-3, the reverb's over 4, 5, 8-11, the chorus's over 6, 7.

### 6.2 The chain reference (`tools/s3chain.cpp`)

The reverb's step machine (`model/emu/mb87126_step.h`) and the chorus's ROM interpreter (`model/emu/mb87137_rom.h`)
joined frame by frame as the cores are (section 2): reverb frame m with the LA32's words of frame m − 1 and the
chorus's outputs of frame m − 1; chorus frame m with Y3a of frame m and Y3b of frame m − 1. The tool checks the ROM's
reads against that at its start (a word that reads `x_lo` before 39 or `x_up` after 79 stops it). Writes only between
frames; the full design's `s5chain.cpp` adds the chorus writes inside a frame where the core takes them. The models are the
blocks' judges (their gates); the tool only joins them.

## 11. Differences with `docs/system.md` and other blocks

The items were folded into `docs/system.md` and the blocks' READMEs; the two that other documents cite:

4. **7.3.3** "the chorus reads its inputs only in its words 63-77, so the word is the same": true; the chorus uses in
   frame m Y3b of frame m − 1 (its `x_up` reads, 64-77, come before the store 79), on the board and in the core.
8. **The LA32's output form**: the four held words `la_word(0 to 3)`, wired directly to the reverb's four inputs
   (`docs/system.md` 7.3.2, 9.5 item 4: discharged).

## 12. Limits

1. **`stage3_snd` places the cores and memories, not the blocks' `_wrap`** (section 2); its per-block figures are the
   cores' and memories'.
2. **The chorus reads 7FH at F007** (its own, bit 7 never set: `hdl/mb87137/README.md` 1.2), so the monitor's `chwait`
   never waits.
