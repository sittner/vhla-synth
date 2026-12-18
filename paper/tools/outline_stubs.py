#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Section stubs from paper/outline.md: prints, for chapter N, one \\section per '### N.M title' with a \\todo pointing
at the outline and a \\src{} with the section's Sources line. Used once per chapter to start its file; chapter sessions
replace the stubs with text.

  outline_stubs.py N
"""
import re
import sys

ESC = str.maketrans({'_': r'\_', '&': r'\&', '#': r'\#', '%': r'\%', '~': r'\textasciitilde{}', '^': r'\^{}',
                     '`': ''})


def main():
    n = sys.argv[1]
    text = open(__file__.replace('tools/outline_stubs.py', 'outline.md')).read()
    out, cur, src = [], None, []

    def flush():
        if cur:
            out.append(rf'\section{{{cur[1].translate(ESC)}}}')
            out.append(rf'\todo{{outline.md {cur[0]}}}')
            if src:
                out.append(r'\src{' + ' '.join(src).translate(ESC) + '}')
            out.append('')

    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = re.match(r'### (\d+)\.(\d+) (.*)', ln)
        if m:
            flush()
            cur, src = (f'{m[1]}.{m[2]}', m[3]) if m[1] == n else None, []
            continue
        if ln.startswith('## '):
            flush()
            cur, src = None, []
            continue
        if cur and ln.startswith('- **Sources**:'):
            src = [ln.split(':', 1)[1].strip()]
            j = i + 1
            while j < len(lines) and lines[j].startswith('  '):
                src.append(lines[j].strip())
                j += 1
    flush()
    print('\n'.join(out))


if __name__ == '__main__':
    main()
