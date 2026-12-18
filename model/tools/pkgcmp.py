#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The check of a committed chip-data package (make check-<block>-pkg, docs/checks.md level 2): the file under the
block's rtl/ must be, byte for byte, what its generator gives from today's sources (the generator wrote GENERATED
into build/ just before). Prints one line and exits 0 when they are equal; otherwise prints the first differing line
of each and exits 1.

  pkgcmp.py COMMITTED GENERATED"""
import os
import sys


def main(committed, generated):
    a, b = open(committed, 'rb').read(), open(generated, 'rb').read()
    if a == b:
        print(f'pkgcmp: {committed} is what its generator gives ({a.count(10)} lines, {len(a)} bytes)')
        return 0
    la, lb = a.split(b'\n'), b.split(b'\n')
    n = next((i for i in range(min(len(la), len(lb))) if la[i] != lb[i]), min(len(la), len(lb)))
    show = lambda ls: ls[n].decode('utf-8', 'replace')[:160] if n < len(ls) else '(end of file)'
    print(f'FAIL pkgcmp: {committed} is not what its generator gives ({generated}); first difference in line {n + 1}:\n'
          f'  committed: {show(la)}\n  generated: {show(lb)}\n'
          f'(the committed file was edited, or a source changed: make write-chip-pkgs writes the generated files)')
    return 1


if __name__ == '__main__':
    if len(sys.argv) != 3 or not all(os.path.isfile(p) for p in sys.argv[1:]):
        sys.exit('usage: pkgcmp.py COMMITTED GENERATED (both files)')
    sys.exit(main(*sys.argv[1:]))
