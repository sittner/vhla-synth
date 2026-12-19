#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""What is hashed of an input file: a VHDL file without its comments, every
other file as it is. Used by the build identity (hdl/vhla_synth/tools/buildid.py), so that a comment-only edit of an RTL
file leaves the hash and a change to the code changes it.

A `.vhd` file is hashed as: each line with its comment removed (`--` to the end of the line, not inside a string
literal "..." or a character literal '.'), trailing blanks removed, empty lines dropped; **except** a comment that a
tool reads stays whole in its line: synthesis / simulation pragmas (`-- synthesis ...`, `-- synopsys ...`,
`-- pragma ...`, `translate_off` / `translate_on`, `-- vhdl_comp_off` / `_on`, `-- rtl_synthesis ...`, `-- psl ...`).
The project's own tools that read VHDL (survey of 2026-12-03): `hdl/upd78312/tools/writers.py` and
`tools/phasemon.py` strip the comments before they parse; the generators write comments but read none. So no project tool reads a comment's text: only the pragma forms above are
kept (no RTL file has one today). Non-VHDL inputs (Python, shell, Tcl, data, the Makefile's commands) are hashed as
they are.

  vhdlhash.py selftest      a comment edit keeps the hash, a one-token code edit and a pragma edit change it
"""
import hashlib
import os
import re
import sys
import tempfile

PRAGMA = re.compile(r'--\s*(synthesis|synopsys|pragma|translate_off|translate_on|vhdl_comp_off|vhdl_comp_on|'
                    r'rtl_synthesis|psl)\b', re.I)


def strip_line(line):
    """the line without its comment (a pragma comment kept), trailing blanks removed"""
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c == "'" and i + 2 < n and line[i + 2] == "'":
            i += 3                      # a character literal ('-', '"')
            continue
        if c == '"':
            j = line.find('"', i + 1)   # a string literal; "" inside it is two literals back to back
            i = n if j < 0 else j + 1
            continue
        if line.startswith('--', i):
            return line.rstrip() if PRAGMA.match(line, i) else line[:i].rstrip()
        i += 1
    return line.rstrip()


def vhdl_text(text):
    return '\n'.join(s for s in (strip_line(l) for l in text.split('\n')) if s.strip()) + '\n'


def content(path):
    """the bytes hashed of one input file"""
    data = open(path, 'rb').read()
    if path.endswith('.vhd'):
        return vhdl_text(data.decode('utf-8', errors='surrogateescape')).encode('utf-8', errors='surrogateescape')
    return data


def sha256(path):
    return hashlib.sha256(content(path)).hexdigest()


BASE = '''-- a test entity
library ieee; use ieee.std_logic_1164.all;
entity t is port (a : in std_logic; y : out std_logic); end;
architecture rtl of t is
  constant S : string := "x -- not a comment";   -- the string's dashes are code
begin
  y <= not a;   -- README 14.5
  -- synthesis translate_off
  assert a /= '-' report "--";
  -- synthesis translate_on
end;
'''


def selftest(who='vhdlhash'):
    """three unlike cases and the literals; prints one line per case, returns True when all pass"""
    cases = [
        ('a comment edit (README 14.5 -> README 4.5, a new comment line)', BASE.replace('README 14.5', 'README 4.5')
         .replace('-- a test entity', '-- a test entity\n-- a second comment line\n'), True),
        ('a one-token code edit (not a -> a)', BASE.replace('y <= not a;', 'y <= a;'), False),
        ('a pragma comment edit (translate_off removed)', BASE.replace('  -- synthesis translate_off\n', ''), False),
        ('dashes inside a string literal edited', BASE.replace('"x -- not a comment"', '"x -- not a comment!"'),
         False),
    ]
    ok = True
    with tempfile.TemporaryDirectory() as d:
        p0 = os.path.join(d, 'base.vhd')
        open(p0, 'w').write(BASE)
        h0 = sha256(p0)
        for i, (what, text, same) in enumerate(cases):
            p = os.path.join(d, f'c{i}.vhd')
            open(p, 'w').write(text)
            res = (sha256(p) == h0) == same
            ok &= res
            print(f'{who} selftest: {what}: hash {"unchanged" if sha256(p) == h0 else "changed"} '
                  f'(want {"unchanged" if same else "changed"}): {"pass" if res else "FAIL"}')
        p = os.path.join(d, 'c.py')         # a non-VHDL input: a comment edit changes its hash
        open(p, 'w').write('x = 1  # a\n')
        h1 = sha256(p)
        open(p, 'w').write('x = 1  # b\n')
        res = sha256(p) != h1
        ok &= res
        print(f'{who} selftest: a comment edit in a Python input: hash {"changed" if res else "unchanged"} '
              f'(want changed): {"pass" if res else "FAIL"}')
    return ok


if __name__ == '__main__':
    if sys.argv[1:] == ['selftest']:
        sys.exit(0 if selftest() else 1)
    sys.exit(__doc__)
