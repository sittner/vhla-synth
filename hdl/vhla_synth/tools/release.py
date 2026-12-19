#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The files of a release (hdl/vhla_synth/README.md 13). A tag vX.Y.Z or vX.Y.Z-rcN starts .github/workflows/release.yml,
which makes a draft release with the document, the licences and the sources; the bitstream is added from the machine
that built it and has the board (make release). Nobody but a person publishes the draft.

  release.py source TAG OUTDIR        the sources with the submodules the build needs, as one archive
  release.py notes TAG                the release's text
  release.py files BUILD OUTDIR ID    the bitstream's files from the build folder BUILD into OUTDIR, after the checks:
                                      the tree is exactly the tag's; the build identity in BUILD is ID (the one of these
                                      sources); the timing is met; romcheck says PASS; a board gate passed with this very
                                      bitstream; no name of this machine in any file
  release.py upload OUTDIR            these files and SHA256SUMS over all the release's files to the tag's draft

Only the files named here are ever uploaded. The flash images stay out: they hold ROM images."""
import getpass
import gzip
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tarfile
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
TAG = re.compile(r'v\d+\.\d+\.\d+(-rc\d+)?')
ASL = 'vhdl78312/asm/asl-current'
# the submodules in the archive, and the one that is not: nothing is built from it
SUBS = ['vhdl78312', ASL, 'hdl/ext/neorv32']
LEFT_OUT = 'ref/Nuked-MT32'
REPORTS = {'timing.rpt': 'timing.rpt', 'utilization.rpt': 'utilization.rpt'}
SUMS = 'SHA256SUMS'


def die(text):
    sys.exit(f'release: {text}')


def git(*args, cwd=ROOT):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def tag_of_head():
    tags = [t for t in git('tag', '--points-at', 'HEAD').split() if TAG.fullmatch(t)]
    if len(tags) != 1:
        die(f'the checked-out commit must carry exactly one release tag, it has {" and ".join(tags) or "none"}')
    return tags[0]


def check_tag(tag):
    if not TAG.fullmatch(tag):
        die(f'{tag} is not a release tag (vX.Y.Z or vX.Y.Z-rcN)')
    return tag


def check_tree():
    """nothing changed and nothing added, here and in the submodules the build reads, each at its recorded commit"""
    bad = []
    for d in ['.'] + SUBS:
        # the assembler's tree does not ignore its own build products
        untracked = 'no' if d == ASL else 'normal'
        out = git('status', '--porcelain', '--ignore-submodules=all', f'--untracked-files={untracked}',
                  cwd=os.path.join(ROOT, d))
        bad += [f'{d}: {line}' for line in out.splitlines()]
    for parent, d in (('.', 'vhdl78312'), ('.', 'hdl/ext/neorv32'), ('vhdl78312', 'asm/asl-current')):
        want = git('ls-tree', 'HEAD', d, cwd=os.path.join(ROOT, parent)).split()[2]
        have = git('rev-parse', 'HEAD', cwd=os.path.join(ROOT, parent, d)).strip()
        if want != have:
            bad.append(f'{d}: at {have[:12]}, recorded {want[:12]}')
    if bad:
        die('the tree is not the tag\'s:\n  ' + '\n  '.join(bad[:20]))


def source(tag, out):
    check_tag(tag)
    top = f'vhla-synth-{tag[1:]}'
    files, subs = [], []
    for d in ['.'] + SUBS:
        if not os.path.exists(os.path.join(ROOT, d, '.git')):
            die(f'the submodule {d} is not checked out')
        for line in git('ls-files', '-s', '-z', cwd=os.path.join(ROOT, d)).split('\0'):
            if line:
                meta, name = line.split('\t', 1)
                if meta.split()[0] != '160000':               # a submodule's entry: its files come on their own
                    files.append(os.path.normpath(os.path.join(d, name)))
        if d != '.':
            subs.append(f'{d}  {git("rev-parse", "HEAD", cwd=os.path.join(ROOT, d)).strip()}')
    left = git('ls-tree', 'HEAD', LEFT_OUT).split()[2]
    when = int(git('log', '-1', '--format=%ct'))
    info = (f'vhla-synth {tag}, commit {git("rev-parse", "HEAD").strip()}\n\nSubmodules in this archive:\n  ' +
            '\n  '.join(subs) + f'\n\nNot in it, because nothing is built from it:\n  {LEFT_OUT}  {left}\n  '
            'https://github.com/nukeykt/Nuked-MT32\n')
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, f'vhla-synth-{tag}-source.tar.gz')

    def plain(t):                                             # the same tree gives the same archive
        t.uid = t.gid = 0
        t.uname = t.gname = ''
        t.mtime = when
        t.mode = 0o755 if t.mode & 0o100 else 0o644
        return t
    with open(path, 'wb') as raw, gzip.GzipFile('', 'wb', mtime=when, fileobj=raw) as z, \
            tarfile.open(fileobj=z, mode='w', format=tarfile.PAX_FORMAT) as tar:
        with tempfile.NamedTemporaryFile('w') as f:
            f.write(info)
            f.flush()
            tar.add(f.name, f'{top}/SOURCE.txt', filter=plain)
        for name in sorted(files):
            tar.add(os.path.join(ROOT, name), f'{top}/{name}', recursive=False, filter=plain)
    print(f'release: {path}: {len(files)} files, {os.path.getsize(path) / 1e6:.1f} MB')


def notes(tag):
    check_tag(tag)
    return f"""An FPGA clone of the Roland D-550 in VHDL, for the Trenz TE0890 module (Xilinx XC7S25).

| File | What it is |
|---|---|
| `vhla-synth-{tag}.bit` | the bitstream |
| `vhla-synth-{tag}-build.txt` | its build identity, timing, size and board test |
| `vhla-synth-{tag}-timing.rpt`, `-utilization.rpt` | Vivado's reports of that build |
| `d50-research-{tag}.pdf` | the research document |
| `vhla-synth-{tag}-source.tar.gz` | the complete sources with the submodules the build needs |
| `NOTICE.md` and the licence texts | the licences of all parts |
| `{SUMS}` | the checksums |

**No ROM image is in any of these files.** The instrument needs the firmware, the CPU's mask ROM and the PCM samples
from your own D-50 or D-550; the README says how to put them into the module's flash.

Take the source archive named above: GitHub's own "Source code" archives lack the submodules.
"""


def figures(build):
    out = open(os.path.join(build, 'vivado.out'), errors='replace').read()
    m = re.search(r'^vhla_synth: worst setup slack (\S+) ns, worst hold slack (\S+) ns;', out, re.M)
    timing = open(os.path.join(build, 'timing.rpt')).read()
    if not m or min(float(m[1]), float(m[2])) < 0 or 'All user specified timing constraints are met.' not in timing:
        die('the build\'s reports do not say that the timing is met')
    util = open(os.path.join(build, 'utilization.rpt')).read()
    used = {}
    for key in ('Slice LUTs', 'Slice Registers', 'Block RAM Tile', 'DSPs'):
        u = re.search(rf'^\| {key}\*? +\| +([\d.]+) \|(?:[^|]*\|)+$', util, re.M)
        if not u:
            die(f'utilization.rpt has no row {key}')
        used[key] = u[1]
    tool = re.search(r'^\| Tool Version : (Vivado \S+)', timing, re.M)
    return float(m[1]), float(m[2]), used, tool[1] if tool else 'Vivado'


def private_names():
    host = socket.gethostname()
    return [n for n in {ROOT, os.path.expanduser('~'), getpass.getuser(), host, host.split('.')[0]} if len(n) > 2]


def check_private(path):
    d = open(path, 'rb').read()
    # whole words in a text; in the bitstream only paths (a short word may be there by chance)
    for n in private_names():
        hit = n.encode() in d if '/' in n else not path.endswith('.bit') and re.search(rb'(?<!\w)' + re.escape(n.encode()) + rb'(?!\w)', d)
        if hit:
            die(f'{os.path.basename(path)} names this machine or its user; nothing is released')


def files(build, out, want):
    tag = tag_of_head()
    check_tree()
    bit = os.path.join(build, 'vhla_synth_top.bit')
    for f in ('build_id.txt', 'romcheck.txt', 'timing.rpt', 'utilization.rpt', 'vivado.out'):
        if not os.path.exists(os.path.join(build, f)):
            die(f'the build folder has no {f}: run make bitfile')
    bid = open(os.path.join(build, 'build_id.txt')).read().strip()
    if bid != want:
        die(f'the bitstream is build {bid}, the sources of {tag} give {want}: run make bitfile')
    if open(os.path.join(build, 'romcheck.txt')).read().split('\n')[-2:] != ['romcheck: PASS', '']:
        die('the bitstream is not checked for Roland data, or the check failed')
    rec = os.path.join(build, 'gate.json')
    if not os.path.exists(rec):
        die('no passed board gate for this build: run make board-gate')
    g = json.load(open(rec))
    if not (g['result'] == 'PASS' and g['build_id'] == bid and g['bitstream_sha256'] == sha(bit)
            and g['checks_passed'] == g['checks'] > 0 and g['loaded'] == 'ram'):
        die('the board gate\'s record is not a pass of this very bitstream loaded into the RAM: run make board-gate')
    setup, hold, used, tool = figures(build)
    os.makedirs(out, exist_ok=True)
    name = os.path.join(out, f'vhla-synth-{tag}')
    with open(bit, 'rb') as a, open(f'{name}.bit', 'wb') as b:
        b.write(a.read())
    with open(f'{name}-build.txt', 'w') as f:
        f.write(f'vhla-synth {tag}\n\n'
                f'build identity   {bid} (the running design sends it on the debug port)\n'
                f'device           XC7S25-1FTGB196C (Trenz TE0890)\n'
                f'tool             {tool}\n'
                f'bitstream        SHA-256 {sha(bit)}\n'
                f'timing           met: worst setup slack {setup:+.3f} ns, worst hold slack {hold:+.3f} ns\n'
                f'size             {used["Slice LUTs"]} LUT, {used["Slice Registers"]} flip-flops, '
                f'{used["Block RAM Tile"]} block RAM tiles, {used["DSPs"]} DSP\n'
                f'board gate       {g["checks_passed"]} / {g["checks"]} checks passed with this bitstream\n'
                f'Roland data      none found (hdl/vhla_synth/tools/romcheck5.py)\n')
    for src, dst in REPORTS.items():
        text = open(os.path.join(build, src)).read()
        with open(f'{name}-{dst}', 'w') as f:
            f.write(re.sub(r'^\| Host +:.*\n', '', text, flags=re.M))
    for f in sorted(os.listdir(out)):
        check_private(os.path.join(out, f))
        print(f'release: {os.path.join(out, f)}')


def gh(*args, **kw):
    return subprocess.run(['gh', *args], cwd=ROOT, check=True, text=True, **kw)


def upload(out):
    tag = tag_of_head()
    there = git('ls-remote', 'origin', f'refs/tags/{tag}', f'refs/tags/{tag}^{{}}').split()
    if git('rev-parse', 'HEAD').strip() not in there:
        die(f'the tag {tag} on GitHub is missing or names another commit')
    mine = [f'vhla-synth-{tag}{x}' for x in ('.bit', '-build.txt', *(f'-{r}' for r in REPORTS.values()))]
    if sorted(os.listdir(out)) != sorted(mine):
        die(f'{out} does not hold exactly the files of {tag}: run make release-files')
    r = subprocess.run(['gh', 'release', 'view', tag, '--json', 'isDraft,assets,url'], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        die(f'no release for {tag} on GitHub: wait for its workflow ({r.stderr.strip()})')
    rel = json.loads(r.stdout)
    if not rel['isDraft']:
        die(f'the release {tag} is published already: its files are not changed')
    have = {a['name'] for a in rel['assets']}
    missing = {f'd50-research-{tag}.pdf', f'vhla-synth-{tag}-source.tar.gz', 'NOTICE.md'} - have
    if missing:
        die(f'the draft lacks {", ".join(sorted(missing))}: look at its workflow run')
    with tempfile.TemporaryDirectory() as tmp:
        sums = {f: sha(os.path.join(out, f)) for f in mine}
        for f in sorted(have - set(mine) - {SUMS}):
            gh('release', 'download', tag, '--dir', tmp, '--pattern', f)
            sums[f] = sha(os.path.join(tmp, f))
        path = os.path.join(tmp, SUMS)
        with open(path, 'w') as f:
            f.writelines(f'{h}  {n}\n' for n, h in sorted(sums.items()))
        gh('release', 'upload', tag, '--clobber', *(os.path.join(out, f) for f in mine), path)
    print(f'release: the draft {tag} is complete: {rel["url"]}\nrelease: look at it and publish it by hand')


if __name__ == '__main__':
    cmds = {'source': (source, 2), 'notes': (lambda t: print(notes(t), end=''), 1), 'files': (files, 3), 'upload': (upload, 1)}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds or len(sys.argv) - 2 != cmds[sys.argv[1]][1]:
        sys.exit(__doc__)
    cmds[sys.argv[1]][0](*sys.argv[2:])
