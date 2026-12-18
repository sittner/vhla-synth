#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# refcheck.sh FCPU-REF DIR: fcpu-ref's two board-side rules (the power-cut campaign's readbacks): a file that is not a whole 8 MiB
# image exits non-zero with a message (it printed nothing useful before); a slot whose header page reads blank with
# bits behind it is "blank-header-bits", not "blank"; the signature's words [D]: clean, opened, and
# clean-bits / opened-bits with bits behind
ref=$1; d=$2
mkdir -p "$d"
head -c 1000000 /dev/zero > "$d/short.bin"
"$ref" "$d/short.bin" --slots > "$d/short.out" 2> "$d/short.err"
rc=$?
[ $rc -ne 0 ] && grep -q "the store ends at" "$d/short.err" || { echo "refcheck: a short file gave exit $rc, no message"; exit 1; }
# 8 MiB of FFH, slot 0 (300000) with one data byte 00 at +8000
head -c 8388608 /dev/zero | tr '\0' '\377' > "$d/bits.bin"
printf '\000' | dd of="$d/bits.bin" bs=1 seek=$((0x308000)) conv=notrunc 2>/dev/null
"$ref" "$d/bits.bin" --slots > "$d/bits.out"
grep -q "^slot  0  300000  blank-header-bits: " "$d/bits.out" || { echo "refcheck: slot 0 not blank-header-bits"; head -2 "$d/bits.out"; exit 1; }
grep -q "^slot  1  310000  blank$" "$d/bits.out" || { echo "refcheck: slot 1 not blank"; sed -n 2p "$d/bits.out"; exit 1; }
# slot 2 signed (clean), slot 3 signed with a data byte (clean-bits), slot 4 cancelled (opened), slot 5 cancelled
# with a data page (opened-bits)
sig='\247\074\131\342\033\306\164\215\066\331\142\265\016\361\112\233'
for s in 2 3; do printf "$sig" | dd of="$d/bits.bin" bs=1 seek=$((0x300030 + s * 0x10000)) conv=notrunc 2>/dev/null; done
for s in 4 5; do head -c 16 /dev/zero | dd of="$d/bits.bin" bs=1 seek=$((0x300030 + s * 0x10000)) conv=notrunc 2>/dev/null; done
for s in 3 5; do printf '\000' | dd of="$d/bits.bin" bs=1 seek=$((0x308000 + s * 0x10000)) conv=notrunc 2>/dev/null; done
"$ref" "$d/bits.bin" --slots > "$d/sig.out"
for w in "2  320000  clean$" "3  330000  clean-bits: " "4  340000  opened$" "5  350000  opened-bits: "; do
    grep -q "^slot  $w" "$d/sig.out" || { echo "refcheck: no line 'slot  $w'"; sed -n 3,6p "$d/sig.out"; exit 1; }
done
echo "refcheck: PASS"
