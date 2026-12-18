#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# fwstate-check.sh OBJ: the program's host object has no writable allocated section but fwdata and fwbss, so that
# host/fwstate.c resets every static of the program at a power-on (a new section kind would escape the reset).
set -e
bad=$(readelf -SW "$1" | awk '/^ *\[/ { sub(/^ *\[ *[0-9]+\] */, ""); name = $1; flags = $(NF-3);
      if (flags ~ /W/ && flags ~ /A/ && name != "fwdata" && name != "fwbss") print name }')
if [ -n "$bad" ]; then
    echo "fwstate-check: writable sections outside fwdata / fwbss in $1: $bad" >&2
    exit 1
fi
readelf -SW "$1" | grep -q ' fwdata ' || { echo "fwstate-check: no fwdata in $1" >&2; exit 1; }
readelf -SW "$1" | grep -q ' fwbss ' || { echo "fwstate-check: no fwbss in $1" >&2; exit 1; }
