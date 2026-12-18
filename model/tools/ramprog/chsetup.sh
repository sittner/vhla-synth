#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# Bring the D-550 under the monitor EPROM (fw/remon) into the chorus bench state (docs/mb87137.md, "Bench through the monitor"):
# monitor loaded through the EPROM emulator, LA32 initialised, reverb chip configured (the firmware's P0.3-low word), then the
# effect setup of a patch and a held chord replayed from emulator logs. Needs the factory patch bank and the bench host (model/tools/benchhost.py).
# CHDIR / CHPATCH select another log directory and d50syx.py options, e.g. a loud lower tone:
#   CHDIR=build/chbench2 CHPATCH="--copy-upper --set 417=50" sh chsetup.sh
set -e
cd "$(dirname "$0")/../../.."
D=${CHDIR:-build/chbench}
CR=$(python3 model/tools/cpuroot.py cpu)     # the CPU tree (model/tools/cpuroot.py): benchhost.py, the monitor
B=$(python3 $CR/model/tools/benchhost.py host) || exit 1
H="ssh -o BatchMode=yes $B"
R="python3 remon.py --dev /dev/snd/midiC1D0"
C="python3 remonchips.py --dev /dev/snd/midiC1D0"     # the chip log replays (model/tools/remonchips.py)
N="python3 model/tools/need.py --path"     # the images' and the bank's places (docs/checks.md "Inputs outside the public tree")
EMU="build/d550emu --irom $($N ic25) --eprom $($N eprom)"
if [ ! -s $D/chord.la32 ]; then
    mkdir -p $D
    python3 model/tools/d50syx.py temp $($N sysex) 0 $CHPATCH -o $D/p11.syx > /dev/null
    printf "10.0 @$D/p11.syx 50\n13.0 90 3C 7F\n13.01 90 40 7F\n13.02 90 43 7F\n" > $D/chord.txt
    $EMU --seconds 16 --midi-in $D/chord.txt --la32-log $D/chord.la32 --fx-log $D/chord_fx.txt > /dev/null 2>&1
fi
python3 $CR/model/tools/benchhost.py eprom build/remon/remon.bin
sleep 2
scp -q -o BatchMode=yes $CR/fw/remon/remon.py model/tools/remonchips.py $D/chord.la32 $D/chord_fx.txt $B:
# LA32 init (the first second of the boot), reverb configuration word with P0.3 low, patch effect setup, chord
$H "$R ping; $C la32 chord.la32 --from 0 --to 1.0; $R write 0xFF00 20; $R poke F800=00 F801=80 F802=FE F803=FF F804=7F; $R write 0xFF00 28; $C fx chord_fx.txt; $C la32 chord.la32 --from 13.0 --to 14.5; $R ping"
