#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The obligation T_REL (docs/system.md 7.7, 9.5; hdl/stage1/README.md 10): d550_ga releases INT2 for T_REL crystal
periods between two pending reports; the CPU's INTE1 edge detector must turn every release into a new request.
tb/tb_trel.vhd measures the shortest release the detector takes at every phase of the state (fXX / 8 and fXX / 2);
this tool compares T_REL (d550_ga's generic default) with the longer of the two and prints one verdict line.

  trelcheck.py TREL.OUT D550_GA.VHD      exit 1 when T_REL is below the measured minimum
"""
import re
import sys

mins = {int(m.group(1)): int(m.group(2)) for m in re.finditer(r'^TREL min P (\d+) (\d+)', open(sys.argv[1]).read(), re.M)}
trel = int(re.search(r'T_REL\s*:\s*natural\s*:=\s*(\d+)', open(sys.argv[2]).read()).group(1))
need = max(mins.values()) if mins and all(mins.values()) else None
ok = need is not None and set(mins) == {2, 8} and trel >= need
print(f'trel: T_REL {trel} crystal periods, the edge detector takes a release of {mins.get(8)} at fXX / 8, '
      f'{mins.get(2)} at fXX / 2 (every phase): {"PASS" if ok else "FAIL"}, margin {trel - need if need else "?"}')
sys.exit(0 if ok else 1)
