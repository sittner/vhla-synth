#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The build identity of a full-design bitstream (hdl/vhla_synth/README.md 6, 8): 32 bits of the SHA-256 over the build's
inputs (each by its content, model/tools/vhdlhash.py: a .vhd file without its comments) and its generics, given to
synthesis as BUILD_ID and sent in the debug port's START record. The build keeps it in its output folder (the Makefile's S5_OUT) as build_id.txt;
the board gate (tools/s5board.py) reads it from the running design before it judges anything, so that a result is never
attributed to another bitstream.

  buildid.py "GENERICS" INPUT ...      prints the identity as 8 hex digits
"""
import hashlib
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import vhdlhash  # noqa: E402
import cpuroot  # noqa: E402


def build_id(generics, inputs):
    # each input by the name it has in its own tree (cpuroot.name: a CPU file without the submodule's folder), so that
    # the same sources give the same identity whether the CPU tree lies in this tree or in its submodule
    h = hashlib.sha256(f'vhla_synth build id 1\0{generics}\0'.encode())
    paths = {cpuroot.name(os.path.join(ROOT, x)): os.path.abspath(os.path.join(ROOT, x)) for x in inputs}
    missing = [f for f in sorted(paths) if not os.path.isfile(paths[f])]
    if missing:
        sys.exit('buildid: missing: ' + ' '.join(missing))
    for f in sorted(paths):
        h.update(f.encode() + b'\0' + hashlib.sha256(vhdlhash.content(paths[f])).digest())
    return h.hexdigest()[:8]


if __name__ == '__main__':
    print(build_id(sys.argv[1], sys.argv[2:]))
