#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The firmware source as an annotation over your own ROM images, and patches against it (fw/ann/README.md).

  fwann.py unbake   [--src fw/d550] [--listing build/fw/d550.lst] [-o fw/ann]
        the hand-kept source + the ASL listing of `make check-fw` -> the annotation package (private direction: it
        reads the source, which holds Roland's code). Only the differences from the default rendering are stored.
  fwann.py generate --eprom IMG --irom IMG [--ann fw/ann] [--patch P ...] [-o DIR] [--assemble]
        your own images + the annotation (+ patches) -> the annotated source; with --assemble also the images it
        assembles to, compared with the stored hashes
  fwann.py make-patch --edited DIR --name NAME --eprom IMG --irom IMG [--ann fw/ann] [--base P] [-o FILE]
        an edited source tree -> a patch against the annotation (or against the patch --base)
  fwann.py rebase PATCH ... --eprom IMG --irom IMG [--ann fw/ann] [--old-ann DIR | --old-rev REV] [-o DIR]
        carry the patches (and their bases, in chain order) from the annotation they were made against (A0) to this
        one: renames followed, the same change or a refusal with the conflicts; all or nothing (fw/ann/README.md)
  fwann.py check-patches DIR ... --eprom IMG --irom IMG   every patch in DIR regenerates its stored hashes
  fwann.py render-check --eprom IMG --irom IMG          the default rendering assembles back to its bytes
  fwann.py leakcheck [--ann fw/ann] [PATCH_DIR ...]     no instruction, no image number in the published part
  fwann.py comments [--src fw/d550] [--ann fw/ann]      the comment report: comments that quote 4 or more instructions
  fwann.py plants --eprom IMG --irom IMG --v101 IMG     the planted faults, each with its diagnostic (once, rule 3)

The annotation (one FILE.ann per output file, a line per source line):
  |TEXT                          our text as is (comment, blank, label, directive, equ)
  KIND VIEW:ADDR LEN [OVR ...][<tab>; comment]
        KIND code: one instruction, rendered by dasm78k3 in the default form, then the overrides:
                   opN={expr}    the number of operand N (opN.K: its K-th number) is written as expr; expr must
                                 contain a symbol and evaluate, in the original layout, to the value in the bytes
                   opN=hex / opN=hex+1 / opN=dec   a number form (hex+1: value-1 in hex, then "+1"); no number stored
                   gap=\\t...     the white space before the comment, where it is not one tab
             db:   bytes as 0xxh; form=x2,s14,d16 (hex bytes, a string, a dup) where the line mixes them
             text: bytes as strings of fwsrc.py's STR_OK characters, the rest 0xxh
             fill: N dup (0xxh)
             dw:   words as 0xxxxh; opN={expr} per word (a label name, an expression)
  A line of a patch's block may also be `=KIND ...`: a copy of an original item (rendered from the bytes, not
  counted by the coverage).
Default rendering of an instruction: tab, the mnemonic in lower case, tab, dasm78k3's operands as MAME prints them
(upper case, hex as 0ABCDH), branch targets (! or $ operands of a flow instruction) as the label VIEW_xxxx of the
target, MAME's PSW bit names as PSWL.n / PSWH.n (the form fwsrc.py first wrote, which fw/d550 keeps).
Item ids: a byte item is VIEW:ADDR (its original address); a text line is NEXT/k, the k-th text line in front of the
byte item NEXT (FILE:end/k behind the last one); a line a patch adds is PATCH#n.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import fwtrace  # noqa: E402
import fwsrc    # noqa: E402

FORMAT = 'fwann 1'
PATCH_FORMAT = 'fwpatch 1'
LEAK_RUN = 4          # a run of this many instructions copied from the original is a copy (leak guard, comment report)
BYTE_KINDS = ('code', 'db', 'text', 'fill', 'dw')
GAP = '\t'            # the default white space in front of a line's comment


class Fault(Exception):
    pass


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode('utf-8')).hexdigest()


# ---- the profile: images, views, files (one table, written by unbake, read by everything else) ---------------------
def d550_profile():
    """The D-550 v1.02 profile from the tables the tracer and the source writer use (fwtrace.VIEWS, fwsrc.FILES).
    fwtrace.load: the CPU's view L is the mask ROM at 0000-1FFF over the EPROM; view E is the EPROM's own 0000-1FFF."""
    views = {}
    for v, (off, base, size) in fwtrace.VIEWS.items():
        if v == 'L':
            views[v] = [['irom', 0, 0, 0x2000], ['eprom', 0x2000, 0x2000, size - 0x2000]]
        else:
            views[v] = [['eprom', off, base, size]]
    images = {}
    for key, name in (('eprom', 'D550-V1.02.bin'), ('irom', 'D550-uPD78312G-022-irom.bin')):
        data = open(os.path.join(ROOT, 'roms', 'firmware', name), 'rb').read()
        images[key] = {'name': name, 'size': len(data), 'sha256': sha(data)}
    return {
        'format': FORMAT,
        'firmware': 'Roland D-550 v1.02 (EPROM) with the mask ROM uPD78312G-022',
        'images': images,
        'views': views,
        'files': [{'name': n, 'view': v, 'lo': lo, 'hi': hi} for n, v, lo, hi, _ in fwsrc.FILES],
        'text_files': ['d550.asm', 'd550.inc', 'names.map', 'sessions.map', 'shift.cfg', 'shift.ref'],
        'top': 'd550.asm',
        'assemble': {'eprom': '$0-$ffff', 'irom': '$10000-$11fff'},
        'sources': {},
    }


def out_files(prof):
    return prof['text_files'][:1] + [f['name'] for f in prof['files']] + prof['text_files'][1:]


def file_info(prof, name):
    for f in prof['files']:
        if f['name'] == name:
            return f
    return None


def load_images(prof, paths):
    """{key: bytes}, each image identified by its hash; any other image is refused."""
    imgs = {}
    for key, want in prof['images'].items():
        p = paths.get(key)
        if not p:
            raise Fault(f'image {key} not given (want {want["name"]})')
        data = open(p, 'rb').read()
        if sha(data) != want['sha256']:
            raise Fault(f'image {key}: {p} refused: sha256 {sha(data)[:16]}... is not {want["name"]} '
                        f'({want["sha256"][:16]}...); this annotation needs exactly that image')
        imgs[key] = data
    return imgs


class View:
    def __init__(self, name, segs, imgs):
        self.name = name
        self.base = segs[0][2]
        data = bytearray()
        for key, off, cpu, size in segs:
            if cpu != self.base + len(data):
                raise Fault(f'view {name}: segments not contiguous')
            data += imgs[key][off:off + size]
        self.data = bytes(data)
        self._dis = None

    def dis(self):
        if self._dis is None:
            self._dis = fwtrace.disasm(self.data, self.base)
        return self._dis

    def bytes(self, a, n):
        if a < self.base or a + n > self.base + len(self.data):
            raise Fault(f'{self.name}:{a:04X}: {n} bytes outside the view')
        return self.data[a - self.base:a - self.base + n]


def make_views(prof, imgs):
    return {v: View(v, segs, imgs) for v, segs in prof['views'].items()}


# ---- items ----------------------------------------------------------------------------------------------------------
class Item:
    __slots__ = ('kind', 'id', 'view', 'addr', 'n', 'ov', 'comment', 'text', 'copy', 'at')

    def __init__(self, kind, view=None, addr=None, n=0, ov=None, comment=None, text=None, copy=False):
        self.kind, self.view, self.addr, self.n = kind, view, addr, n
        self.ov = ov or []          # [(key, value)]
        self.comment, self.text, self.copy = comment, text, copy
        self.id = None
        self.at = None              # a literal that stands in the place of an original byte item: its address

    @property
    def ref(self):
        return f'{self.view}:{self.addr:04X}'

    def line(self):
        if self.kind == 'lit':
            return '|' + self.text
        s = ('=' if self.copy else '') + f'{self.kind} {self.ref} {self.n}' + ''.join(f' {k}={v}' for k, v in self.ov)
        return s + ('\t' + self.comment if self.comment is not None else '')


RE_OV = re.compile(r'\s*([a-z]+[0-9]*(?:\.[0-9]+)?)=(\{[^}]*\}|\S+)')
RE_REF = re.compile(r'^(L|E|B4|B6|[A-Z][A-Z0-9]?):([0-9A-F]{4})$')


def parse_item(line, where):
    if line.startswith('|'):
        return Item('lit', text=line[1:])
    copy = line.startswith('=')
    body, _, comment = line[1 if copy else 0:].partition('\t')
    p = body.split(None, 3)
    if len(p) < 3 or p[0] not in BYTE_KINDS:
        raise Fault(f'{where}: not an item: {line!r}')
    m = RE_REF.match(p[1])
    if not m:
        raise Fault(f'{where}: bad reference {p[1]!r}')
    ov, rest = [], p[3] if len(p) > 3 else ''
    pos = 0
    while pos < len(rest):
        mo = RE_OV.match(rest, pos)
        if not mo:
            raise Fault(f'{where}: bad override {rest[pos:]!r}')
        ov.append((mo.group(1), mo.group(2)))
        pos = mo.end()
    return Item(p[0], m.group(1), int(m.group(2), 16), int(p[2]), ov, comment if _ else None, copy=copy)


def read_ann(path):
    out = []
    with open(path, encoding='utf-8') as f:
        for i, ln in enumerate(f.read().split('\n')[:-1]):
            if ln.startswith('#') or ln == '':
                continue
            out.append(parse_item(ln, f'{os.path.basename(path)}:{i + 1}'))
    return out


def assign_ids(name, items):
    """Base ids: VIEW:ADDR for byte items, NEXT/k for the text lines in front of them, NAME:end/k behind the last."""
    pend = []
    for it in items:
        if it.kind == 'lit':
            pend.append(it)
        else:
            it.id = it.ref
            for k, t in enumerate(pend):
                t.id = f'{it.ref}/{k + 1}'
            pend = []
    for k, t in enumerate(pend):
        t.id = f'{name}:end/{k + 1}'


def load_ann(ann_dir):
    prof = json.load(open(os.path.join(ann_dir, 'profile.json')))
    if prof.get('format') != FORMAT:
        raise Fault(f'{ann_dir}/profile.json: not {FORMAT}')
    files = {}
    for name in out_files(prof):
        files[name] = read_ann(os.path.join(ann_dir, name + '.ann'))
        assign_ids(name, files[name])
    return prof, files


def ann_hash(ann_dir, prof):
    h = hashlib.sha256()
    for name in ['profile.json'] + [n + '.ann' for n in out_files(prof)]:
        h.update(name.encode() + b'\0' + open(os.path.join(ann_dir, name), 'rb').read())
    return h.hexdigest()


# ---- expressions ----------------------------------------------------------------------------------------------------
RE_TOK = re.compile(r"\s*(?:(?P<num>[0-9][0-9A-Fa-f]*[Hh](?![\w])|[0-9]+(?![\w]))|(?P<id>[A-Za-z_][A-Za-z0-9_]*)"
                    r"|(?P<op>>>|<<|[-+*/()&|^~])|(?P<pc>\$)|(?P<chr>'[^']'))")


def num_value(tok):
    t = tok.strip()
    neg = t.startswith('-')
    t = t.lstrip('-')
    v = int(t[:-1], 16) if t[-1:] in 'hH' else int(t)
    return -v if neg else v


def has_symbol(expr):
    return any(m.group('id') and m.group('id') not in ('low', 'high') for m in RE_TOK.finditer(expr))


def evaluate(expr, syms, pc=0):
    """An ASL expression of numbers, symbols, + - * / >> << & | ^ ~ ( ), low() / high(), $ and 'c'."""
    out, pos = [], 0
    expr = expr.strip()
    while pos < len(expr):
        m = RE_TOK.match(expr, pos)
        if not m or m.end() == pos:
            raise Fault(f'cannot read the expression {expr!r} at {expr[pos:]!r}')
        pos = m.end()
        if m.group('num'):
            out.append(str(num_value(m.group('num'))))
        elif m.group('id'):
            nm = m.group('id')
            if nm in ('low', 'high'):
                out.append('_' + nm)
            elif nm in syms:
                out.append(str(syms[nm]))
            else:
                raise Fault(f'{nm} is not defined in the original layout')
        elif m.group('op'):
            out.append('//' if m.group('op') == '/' else m.group('op'))
        elif m.group('pc'):
            out.append(str(pc))
        else:
            out.append(str(ord(m.group('chr')[1])))
    try:
        return eval(' '.join(out), {'__builtins__': {}, '_low': lambda x: x & 0xff, '_high': lambda x: (x >> 8) & 0xff})
    except Exception as e:
        raise Fault(f'cannot evaluate {expr!r}: {e}')


def same_value(e, v):
    if (e - v) % 0x10000 == 0:
        return True
    return -0x100 < v < 0x100 and -0x80 <= e < 0x100 and (e - v) % 0x100 == 0


RE_LABEL = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):')
RE_EQU = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)\s+equ\s+([^;]+)')


def is_plain_text(t):
    """A text line that produces no bytes: blank, comment, label (with a comment), equ / macro definition."""
    s = t.strip()
    return s == '' or s.startswith(';') or bool(re.match(r'^[A-Za-z_][A-Za-z0-9_]*:\s*(;.*)?$', t)) or bool(RE_EQU.match(t))


def symbols(prof, files):
    """The symbol table of the original layout: a label stands at the original address of the byte item behind it
    (a label in front of a line a patch adds has no original address, except where the patch's line replaces the
    original byte item that stood behind the label: apply_patch marks it); equ lines of every file; NEC's SFR names."""
    syms = dict(fwsrc.sfr_names())
    for f in prof['files']:
        pend = []
        for it in files[f['name']]:
            if it.kind == 'lit':
                m = RE_LABEL.match(it.text)
                if m:
                    pend.append(m.group(1))
                elif not is_plain_text(it.text):
                    for nm in pend if it.at is not None else []:
                        syms[nm] = it.at    # the literal stands where the original item stood (apply_patch)
                    pend = []
            elif not it.copy:
                for nm in pend:
                    syms[nm] = it.addr
                pend = []
            else:
                pend = []
        for nm in pend:
            syms[nm] = f['hi']
    equs = []
    for name in out_files(prof):
        for it in files[name]:
            if it.kind == 'lit':
                m = RE_EQU.match(it.text)
                if m:
                    equs.append((m.group(1), m.group(2).strip()))
    for _ in range(6):
        todo = False
        for nm, ex in equs:
            if nm in syms:
                continue
            try:
                syms[nm] = evaluate(ex, syms)
            except Fault:
                todo = True
        if not todo:
            break
    return syms


# ---- the default rendering and the overrides --------------------------------------------------------------------------
RE_NUM = re.compile(r'(?<![A-Za-z0-9_])(-?[0-9][0-9A-F]*H|-?[0-9]+)(?![0-9A-Za-z_])')


def split_ops(s):
    if not s:
        return []
    res, d, cur, q = [], 0, '', None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
            continue
        if ch in '"\'':
            q = ch
        elif ch in '([':
            d += 1
        elif ch in ')]':
            d -= 1
        if ch == ',' and d == 0:
            res.append(cur)
            cur = ''
        else:
            cur += ch
    res.append(cur)
    return res


def split_comment(body):
    """(operands, white space, comment) of the text behind the mnemonic; strings may hold ';'."""
    q = None
    for i, ch in enumerate(body):
        if q:
            if ch == q:
                q = None
            continue
        if ch in '"\'':
            q = ch
        elif ch == ';':
            ops = body[:i]
            st = ops.rstrip(' \t')
            return st, ops[len(st):], body[i:]
    st = body.rstrip(' \t')
    return st, body[len(st):], None


class Operand:
    """One MAME operand: literal pieces and number slots [(text, value, default text, is a branch target)]."""

    def __init__(self, text, flow, v):
        self.pieces, self.slots = [], []
        pos = 0
        for m in RE_NUM.finditer(text):
            self.pieces.append(text[pos:m.start()])
            tok = m.group(1)
            val = num_value(tok)
            branch = flow and m.start() > 0 and text[m.start() - 1] in '!$'
            self.slots.append((tok, val, fwtrace.lab(fwtrace.rom_view(v, val), val) if branch else tok, branch))
            pos = m.end()
        self.pieces.append(text[pos:])

    def render(self, texts):
        return ''.join(p + (texts[i] if i < len(texts) else '') for i, p in enumerate(self.pieces))

    def match(self, src):
        """The slot texts that make src out of this operand, or None."""
        rx = '^' + '(.+?)'.join(re.escape(p) for p in self.pieces) + '$'
        m = re.match(rx, src)
        return list(m.groups()) if m else None


def mame_insn(view, a):
    n, fl, txt = view.dis()[a]
    mn = txt.split()[0]
    if mn == 'DB':
        raise Fault(f'{view.name}:{a:04X}: no instruction decodes there')
    ops = split_ops(txt[len(mn):].strip())
    if mn in fwsrc.BIT_INSNS:
        ops = [('/' if o.startswith('/') else '') + fwsrc.PSW_BITS[o.lstrip('/')] if o.lstrip('/') in fwsrc.PSW_BITS
               else o for o in ops]
        b0, b1 = view.bytes(a, 2)
        if b0 == 0x02:
            # the PSW bit forms (02 xx): MAME names PSWL bit 0 "CY", which the assembler reads as the carry operand
            # of the instructions of their own (SET1 CY, MOV1 CY,...): the bit operand is written PSWL.0
            k = 0 if (b1 & 0xf0) == 0x10 or b1 >= 0x70 else 1
            if k < len(ops) and ops[k].lstrip('/') == 'CY':
                ops[k] = ops[k][:-2] + 'PSWL.0'
    return n, mn, [Operand(o, mn in fwtrace.FLOW, view.name) for o in ops]


def hexform(val, tok):
    """val written in dasm78k3's hex form with the digit count of its token tok."""
    digits = tok.lstrip('-')[:-1]
    if len(digits) > 1 and digits[0] == '0' and digits[1] in 'ABCDEF':
        digits = digits[1:]
    s = '%0*XH' % (len(digits), val & (0xffff if len(digits) > 2 else 0xff) if val >= 0 else val)
    return '0' + s if s[0] in 'ABCDEF' else s


def slot_text(ov, tok, val, ref, syms, pc):
    if ov.startswith('{'):
        ex = ov[1:-1]
        e = evaluate(ex, syms, pc)
        if not same_value(e, val):
            raise Fault(f'{ref}: {ex} = {e & 0xffff:04X}H in the original layout, the bytes hold {val & 0xffff:04X}H '
                        '(wrong image or annotation fault)')
        return ex
    m = re.fullmatch(r'hex((?:[+-][0-9][0-9A-Fa-f]*[Hh]?)*)', ov)
    if m:
        off = evaluate(m.group(1), {}) if m.group(1) else 0
        return hexform(val - off, tok) + m.group(1)
    if ov == 'dec':
        return str(val)
    raise Fault(f'{ref}: unknown form {ov!r}')


def ov_key(k):
    m = re.fullmatch(r'op([0-9]+)(?:\.([0-9]+))?', k)
    return (int(m.group(1)), int(m.group(2) or 1)) if m else None


def render(it, views, syms):
    """The source line of a byte item, from the bytes and the overrides."""
    if it.view not in views:
        raise Fault(f'{it.ref}: no view {it.view}')
    view = views[it.view]
    ovs = dict(it.ov)
    gap = ovs.pop('gap', '\\t').replace('\\t', '\t').replace('\\s', ' ')
    if it.kind == 'code':
        n, mn, ops = mame_insn(view, it.addr)
        if n != it.n:
            raise Fault(f'{it.ref}: LEN {it.n}, the instruction there is {n} bytes')
        texts = [[s[2] for s in o.slots] for o in ops]
        for k, val in ovs.items():
            kk = ov_key(k)
            if kk is None:
                raise Fault(f'{it.ref}: unknown override {k}')
            i, j = kk
            if i < 1 or i > len(ops):
                raise Fault(f'{it.ref}: override {k}: the instruction has {len(ops)} operand(s)')
            if j > len(ops[i - 1].slots):
                raise Fault(f'{it.ref}: override {k}: operand {i} has {len(ops[i - 1].slots)} number(s)')
            tok, v, _, _ = ops[i - 1].slots[j - 1]
            texts[i - 1][j - 1] = slot_text(val, tok, v, f'{it.ref} {k}', syms, it.addr)
        body = '\t' + mn.lower() + ('\t' + ','.join(o.render(t) for o, t in zip(ops, texts)) if ops else '')
    else:
        data = view.bytes(it.addr, it.n)
        if it.kind == 'dw':
            if it.n % 2:
                raise Fault(f'{it.ref}: dw with an odd length {it.n}')
            words = [data[i] | data[i + 1] << 8 for i in range(0, it.n, 2)]
            texts = ['0%04xh' % w for w in words]
            for k, val in ovs.items():
                kk = ov_key(k)
                if kk is None or kk[1] != 1:
                    raise Fault(f'{it.ref}: unknown override {k}')
                if kk[0] > len(words):
                    raise Fault(f'{it.ref}: override {k}: the line has {len(words)} word(s)')
                texts[kk[0] - 1] = slot_text(val, '0%04XH' % words[kk[0] - 1], words[kk[0] - 1], f'{it.ref} {k}',
                                             syms, it.addr)
            body = '\tdw\t' + ','.join(texts)
        else:
            if it.kind == 'fill':
                form = [('d', it.n)]
            elif it.kind == 'text':
                form = text_form(data)
            elif 'form' in ovs:
                form = parse_form(ovs.pop('form'), it)
            else:
                form = [('x', it.n)]
            for k in ovs:
                raise Fault(f'{it.ref}: override {k} on a {it.kind} line')
            body = '\tdb\t' + render_form(form, data, it.ref)
    return body + (gap + it.comment if it.comment is not None else '')


def text_form(data):
    form = []
    for ch in data:
        kind = 's' if chr(ch) in fwsrc.STR_OK else 'x'
        if form and form[-1][0] == kind == 's':
            form[-1] = ('s', form[-1][1] + 1)
        elif form and form[-1][0] == kind == 'x':
            form[-1] = ('x', form[-1][1] + 1)
        else:
            form.append((kind, 1))
    return form


def parse_form(s, it):
    out = []
    for p in s.split(','):
        m = re.fullmatch(r'([xsd])([0-9]+)', p)
        if not m:
            raise Fault(f'{it.ref}: bad form {s!r}')
        out.append((m.group(1), int(m.group(2))))
    if sum(n for _, n in out) != it.n:
        raise Fault(f'{it.ref}: form {s} covers {sum(n for _, n in out)} bytes, LEN is {it.n}')
    return out


def render_form(form, data, ref):
    parts, pos = [], 0
    for kind, n in form:
        chunk = data[pos:pos + n]
        pos += n
        if kind == 'x':
            parts += ['0%02xh' % c for c in chunk]
        elif kind == 's':
            if any(chr(c) not in fwsrc.STR_OK for c in chunk):
                raise Fault(f'{ref}: a string segment holds a byte that is not a plain character')
            parts.append('"' + chunk.decode('latin-1') + '"')
        else:
            if len(set(chunk)) != 1:
                raise Fault(f'{ref}: dup of {n} bytes that are not all equal')
            parts.append('%d dup (0%02xh)' % (n, chunk[0]))
    return ','.join(parts)


def form_text(form):
    out = []
    for k, n in form:
        out.append(f'{k}{n}')
    return ','.join(out)


# ---- unbake: one source line against the bytes ------------------------------------------------------------------------
RE_INSN = re.compile(r'^\t([a-z][a-z0-9]*)(?:\t(.*))?$')


def unbake_line(line, view, addr, n, syms, kind_hint=None):
    """The byte item that renders as `line` at view:addr with n bytes, or raise Fault (why)."""
    m = RE_INSN.match(line)
    if not m:
        raise Fault('not an instruction or data line')
    mn = m.group(1)
    ops_s, gap, comment = split_comment(m.group(2) or '')
    if ops_s == '' and gap == '' and comment is not None:
        gap = '\t'                    # no operands: the tab behind the mnemonic is the comment's gap
    ov = []
    if mn == 'db' or mn == 'dw':
        ops = split_ops(ops_s)
        data = view.bytes(addr, n)
        if mn == 'dw':
            it = Item('dw', view.name, addr, n)
            if n != 2 * len(ops):
                raise Fault(f'{len(ops)} words, {n} bytes')
            for i, o in enumerate(ops):
                w = data[2 * i] | data[2 * i + 1] << 8
                if o == '0%04xh' % w:
                    continue
                if not has_symbol(o):
                    raise Fault(f'word {i + 1}: {o!r} is a number in a form the default does not write')
                ov.append((f'op{i + 1}', '{' + o + '}'))
        else:
            form = []
            for o in ops:
                if re.fullmatch(r'0[0-9a-f]{2}h', o):
                    seg = ('x', 1)
                elif re.fullmatch(r'"[^"]*"', o):
                    seg = ('s', len(o) - 2)
                elif re.fullmatch(r'[0-9]+ dup \(0[0-9a-f]{2}h\)', o):
                    seg = ('d', int(o.split()[0]))
                else:
                    raise Fault(f'db operand {o!r}: not a form the annotation knows (0xxh, a string, N dup (0xxh))')
                if form and seg[0] == 'x' == form[-1][0]:
                    form[-1] = ('x', form[-1][1] + 1)
                else:
                    form.append(seg)
            if sum(c for _, c in form) != n:
                raise Fault(f'the db line has {sum(c for _, c in form)} bytes, the listing {n}')
            if form == [('d', n)]:
                it = Item('fill', view.name, addr, n)
            elif form == [('x', n)]:
                it = Item('db', view.name, addr, n)
            elif form == text_form(data):
                it = Item('text', view.name, addr, n)
            else:
                it = Item('db', view.name, addr, n)
                ov.append(('form', form_text(form)))
    else:
        nn, mmn, mops = mame_insn(view, addr)
        if nn != n:
            raise Fault(f'the instruction at {view.name}:{addr:04X} is {nn} bytes, the line has {n}')
        if mmn.lower() != mn:
            raise Fault(f'mnemonic {mn}, the bytes decode as {mmn.lower()}')
        sops = split_ops(ops_s)
        if len(sops) != len(mops):
            raise Fault(f'{len(sops)} operand(s), the instruction has {len(mops)}')
        it = Item('code', view.name, addr, n)
        for i, (so, mo) in enumerate(zip(sops, mops)):
            texts = mo.match(so)
            if texts is None:
                raise Fault(f'operand {i + 1} {so!r} does not fit the instruction\'s operand '
                            f'{mo.render([s[0] for s in mo.slots])!r}')
            for j, (t, (tok, val, dflt, br)) in enumerate(zip(texts, mo.slots)):
                if t == dflt:
                    continue
                key = f'op{i + 1}' + (f'.{j + 1}' if j else '')
                if has_symbol(t):
                    ov.append((key, '{' + t + '}'))
                    continue
                mm = re.fullmatch(r'(-?[0-9][0-9A-F]*H)((?:[+-][0-9][0-9A-Fa-f]*[Hh]?)*)', t)
                if mm and hexform(val - (evaluate(mm.group(2), {}) if mm.group(2) else 0), tok) == mm.group(1):
                    ov.append((key, 'hex' + mm.group(2)))
                elif re.fullmatch(r'-?[0-9]+', t) and int(t) == val:
                    ov.append((key, 'dec'))
                else:
                    raise Fault(f'operand {i + 1}: {t!r} is a number in a form the annotation does not know')
    if comment is not None and gap != GAP:
        ov.append(('gap', gap.replace('\t', '\\t').replace(' ', '\\s')))
    elif comment is None and gap:
        raise Fault('trailing white space')
    it.ov, it.comment = ov, comment
    got = render(it, {view.name: view}, syms)
    if got != line:
        raise Fault(f'renders as {got!r}')
    return it


def listing_rows(lst):
    """{file: {line number: address}} of the files included at depth 1 (fwsrc.listing_lines)."""
    return {f: dict(r) for f, r in fwsrc.listing_lines(lst).items()}


def cmd_unbake(a):
    prof = d550_profile()
    imgs = {k: open(os.path.join(ROOT, 'roms', 'firmware', v['name']), 'rb').read() for k, v in prof['images'].items()}
    views = make_views(prof, imgs)
    rows = listing_rows(a.listing)
    files, srcs = {}, {}
    for name in out_files(prof):
        srcs[name] = open(os.path.join(a.src, name), encoding='utf-8').read()
        if not srcs[name].endswith('\n'):
            raise Fault(f'{name}: no newline at the end')
    # pass 1: text lines and the byte lines with their address and length (from the listing)
    raw = {}
    for name in out_files(prof):
        fi = file_info(prof, name)
        lines = srcs[name].split('\n')[:-1]
        if fi is None:
            files[name] = [Item('lit', text=t) for t in lines]
            continue
        addr = rows.get(name)
        if addr is None:
            raise Fault(f'{name} is not in the listing {a.listing}: make check-fw')
        if max(addr) not in (len(lines), len(lines) + 1):     # ASL lists the empty line behind the last newline
            raise Fault(f'the listing {a.listing} is not of this {name} ({max(addr)} lines, the file {len(lines)}): '
                        'make check-fw')
        byte_lines = [i for i, t in enumerate(lines) if RE_INSN.match(t)]
        raw[name] = (lines, byte_lines, addr)
    # pass 2: the items; the symbol table needs the labels' addresses, so the code items are checked after it
    pending = {}
    for name, (lines, byte_lines, addr) in raw.items():
        fi = file_info(prof, name)
        items = []
        nxt = {i: addr[j + 1] for i, j in zip(byte_lines, byte_lines[1:])}
        if byte_lines:
            nxt[byte_lines[-1]] = fi['hi']
        for i, t in enumerate(lines):
            if i in nxt:
                st, end = addr[i + 1], nxt[i]
                it = Item('code', fi['view'], st, end - st)
                pending[(name, len(items))] = t
                items.append(it)
            else:
                if not is_plain_text(t):
                    raise Fault(f'{name}:{i + 1}: a line that is neither text nor an instruction / data: {t!r}')
                items.append(Item('lit', text=t))
        files[name] = items
    syms = symbols(prof, files)
    for (name, k), t in pending.items():
        it = files[name][k]
        try:
            files[name][k] = unbake_line(t, views[it.view], it.addr, it.n, syms)
        except Fault as e:
            raise Fault(f'{name} {it.ref}: {t.strip()!r}: {e}')
    for name in out_files(prof):
        assign_ids(name, files[name])
        prof['sources'][name] = sha(srcs[name])
    cover(prof, files, {})
    write_ann(a.o, prof, files)
    # the round trip, at once
    got = generate_files(a.o, {'eprom': os.path.join(ROOT, 'roms', 'firmware', prof['images']['eprom']['name']),
                               'irom': os.path.join(ROOT, 'roms', 'firmware', prof['images']['irom']['name'])}, [])
    for name in out_files(prof):
        if got[0][name] != srcs[name]:
            raise Fault(f'round trip: {name} differs from the source')
    n_items = sum(1 for f in files.values() for it in f if it.kind != 'lit')
    n_ov = sum(len([o for o in it.ov]) for f in files.values() for it in f if it.kind != 'lit')
    print(f'unbake: {a.o}: {sum(len(f) for f in files.values())} lines, {n_items} byte items, {n_ov} overrides; '
          f'annotation {ann_hash(a.o, prof)[:16]}...; the round trip gives {a.src} text-identically')


def write_ann(out, prof, files):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'profile.json'), 'w') as f:
        json.dump(prof, f, indent=1, sort_keys=True)
        f.write('\n')
    for name in out_files(prof):
        fi = file_info(prof, name)
        head = f'# {FORMAT} {name}' + (f' view {fi["view"]} {fi["lo"]:04X}-{fi["hi"]:04X}' if fi else ' (text)')
        with open(os.path.join(out, name + '.ann'), 'w', encoding='utf-8') as f:
            f.write(head + '\n' + ''.join(it.line() + '\n' for it in files[name]))


# ---- coverage, patches, generate ------------------------------------------------------------------------------------------
def cover(prof, files, removed):
    """Every byte of every file's range is referenced once by a byte item that is no copy, or removed by a patch.
    removed: {view: set of addresses}."""
    for fi in prof['files']:
        lo, hi, v = fi['lo'], fi['hi'], fi['view']
        cnt = bytearray(hi - lo)
        for it in files[fi['name']]:
            if it.kind == 'lit' or it.copy:
                continue
            if it.view != v or it.addr < lo or it.addr + it.n > hi:
                raise Fault(f'coverage: {it.ref} (+{it.n}) lies outside {fi["name"]} ({v}:{lo:04X}-{hi - 1:04X})')
            for b in range(it.addr - lo, it.addr - lo + it.n):
                cnt[b] += 1
        gone = removed.get(v, set())
        for b in range(hi - lo):
            if cnt[b] > 1:
                raise Fault(f'coverage: overlap at {v}:{lo + b:04X} (referenced {cnt[b]} times)')
        b = 0
        while b < hi - lo:
            if cnt[b] == 0 and lo + b not in gone:
                e = b
                while e < hi - lo and cnt[e] == 0 and lo + e not in gone:
                    e += 1
                raise Fault(f'coverage: gap at {v}:{lo + b:04X}-{lo + e - 1:04X} (no item references these bytes)')
            b += 1


class Patch:
    def __init__(self, path):
        self.path = path
        self.text = open(path, encoding='utf-8').read()
        self.hash = sha(self.text)
        self.name = None
        self.base = None            # ('annotation', hash) or ('patch', name, hash)
        self.sources, self.images = {}, {}
        self.ops = []               # (file, op, a, b, [items])
        cur_file = op = None
        n = 0
        for i, ln in enumerate(self.text.split('\n')):
            where = f'{os.path.basename(path)}:{i + 1}'
            if ln == '' or ln.startswith('#'):
                continue
            w = ln.split()
            if w[0] == 'name':
                self.name = w[1]
            elif w[0] == 'base':
                self.base = tuple(w[1:])
            elif w[0] == 'source':
                self.sources[w[1]] = w[2]
            elif w[0] == 'image':
                self.images[w[1]] = w[2]
            elif w[0] == '@':
                cur_file = w[1]
            elif w[0] in ('insert', 'replace', 'remove'):
                if cur_file is None:
                    raise Fault(f'{where}: operation before "@ FILE"')
                if w[0] == 'insert':
                    op = [cur_file, 'insert-' + w[1], w[2], None, []]
                else:
                    op = [cur_file, w[0], w[1], w[3] if len(w) > 3 else w[1], []]
                self.ops.append(op)
            else:
                if op is None or op[1] == 'remove':
                    raise Fault(f'{where}: a block line outside an insert / replace')
                it = parse_item(ln, where)
                n += 1
                it.id = f'{self.name}#{n}'
                if it.kind != 'lit' and not it.copy:
                    it.id = it.ref
                op[4].append(it)
        if not self.name or not self.base:
            raise Fault(f'{path}: no name / base line')


def apply_patch(files, p, removed, touched):
    """Apply p to the item lists in place; record the original bytes it removes and the ids it touches."""
    def index(lst, id_, fname):
        for k, it in enumerate(lst):
            if it.id == id_:
                return k
        raise Fault(f'patch {p.name}: no item {id_} in {fname} (wrong base?)')
    mine = set()
    for fname, op, a, b, block in p.ops:
        lst = files.get(fname)
        if lst is None:
            raise Fault(f'patch {p.name}: no file {fname}')
        i = index(lst, a, fname)
        if op == 'insert-after':
            lst[i + 1:i + 1] = block
            mine.add(a)
            continue
        if op == 'insert-before':
            lst[i:i] = block
            mine.add(a)
            continue
        j = index(lst, b, fname)
        if j < i:
            raise Fault(f'patch {p.name}: range {a}..{b} runs backwards')
        for it in lst[i:j + 1]:
            mine.add(it.id)
            if it.kind != 'lit' and not it.copy:
                removed.setdefault(it.view, set()).update(range(it.addr, it.addr + it.n))
        if op == 'replace':
            # the range's first byte line and the block's: when both are the first bytes of their side (only text
            # without bytes in front) and the block's is a literal, the literal stands in the original item's place,
            # so a label in front of the range keeps that item's address (symbols); a replaced routine entry
            old = next((it for it in lst[i:j + 1] if not (it.kind == 'lit' and is_plain_text(it.text))), None)
            new = next((it for it in block if not (it.kind == 'lit' and is_plain_text(it.text))), None)
            if old is not None and old.kind != 'lit' and not old.copy and new is not None and new.kind == 'lit':
                new.at = old.addr
        lst[i:j + 1] = block if op == 'replace' else []
    # a fill that a patch shortened (`replace ID` with `fill ID shorter`): the bytes behind its LEN stay removed
    for id_ in mine:
        if id_ in touched and touched[id_][0] == p.base:
            raise Fault(f'patches {touched[id_][1]} and {p.name} on one base both touch {id_}: refused')
        touched.setdefault(id_, (p.base, p.name))


def patch_chain(paths):
    """The patches to apply, each after its base, from the paths given (a base patch is looked up beside it)."""
    order, seen = [], {}

    def add(path):
        p = Patch(path)
        if p.name in seen:
            if seen[p.name].hash != p.hash:
                raise Fault(f'two different patches named {p.name}')
            return p
        if p.base[0] == 'patch':
            bp = add(os.path.join(os.path.dirname(path), p.base[1] + '.patch'))
            if bp.hash != p.base[2]:
                raise Fault(f'patch {p.name} is stale: its base {p.base[1]} has changed (hash {bp.hash[:16]}..., '
                            f'the patch was made against {p.base[2][:16]}...): make fw-rebase')
        seen[p.name] = p
        order.append(p)
        return p
    for path in paths:
        add(path)
    return order


def generate_files(ann_dir, img_paths, patch_paths, want_hashes=True):
    """-> ({file: text}, prof, files, views, syms, patches, whether the stored hashes were compared)."""
    prof, files = load_ann(ann_dir)
    imgs = load_images(prof, img_paths)
    views = make_views(prof, imgs)
    ah = ann_hash(ann_dir, prof)
    patches = patch_chain(patch_paths)
    removed, touched = {}, {}
    for p in patches:
        if p.base[0] == 'annotation' and p.base[1] != ah:
            raise Fault(f'patch {p.name} is stale: made against the annotation {p.base[1][:16]}..., this one is '
                        f'{ah[:16]}...: make fw-rebase')
        apply_patch(files, p, removed, touched)
    cover(prof, files, removed)
    syms = symbols(prof, files)
    out = {}
    for name in out_files(prof):
        lines = []
        for it in files[name]:
            lines.append(it.text if it.kind == 'lit' else render(it, views, syms))
        out[name] = '\n'.join(lines) + '\n'
    bases = {p.base[1] for p in patches if p.base[0] == 'patch'}
    leaves = [p for p in patches if p.name not in bases]
    if len(leaves) > 1:
        want_hashes = False     # patches side by side on one base: no patch stores the hashes of their sum
        print(f'generate: {", ".join(p.name for p in leaves)} side by side: no stored hashes to compare')
    elif patches:
        patches.remove(leaves[0])
        patches.append(leaves[0])
    if want_hashes:
        want = patches[-1].sources if patches else prof['sources']
        for name in out_files(prof):
            if name in want and sha(out[name]) != want[name]:
                raise Fault(f'{name}: the generated text has sha256 {sha(out[name])[:16]}..., the '
                            f'{"patch " + patches[-1].name if patches else "annotation"} stores {want[name][:16]}...')
    return out, prof, files, views, syms, patches, want_hashes


def asl_paths():
    import cpuroot
    asl = cpuroot.cpu('asm', 'asl-current', 'asl')
    p2b = cpuroot.cpu('asm', 'asl-current', 'p2bin')
    inc = cpuroot.cpu('asm', 'asl-current', 'include')
    for x in (asl, p2b):
        if not os.path.exists(x):
            raise Fault(f'{x} is not built: make -C vhdl78312/asm/asl-current asl p2bin (README, First commands)')
    return asl, p2b, inc


def assemble(prof, src_dir, out_dir):
    """Assemble src_dir with the vendored ASL as make check-fw does -> ({image key: bytes}, listing path)."""
    asl, p2b, inc = asl_paths()
    os.makedirs(out_dir, exist_ok=True)
    lst, p = os.path.join(out_dir, 'out.lst'), os.path.join(out_dir, 'out.p')
    r = subprocess.run([asl, '-q', '-L', '-i', inc, '-i', src_dir, '-olist', lst, '-o', p,
                        os.path.join(src_dir, prof['top'])], capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not os.path.exists(p):
        raise Fault(f'the assembler fails on {src_dir}:\n{r.stdout}{r.stderr}')
    out = {}
    for key, rng in prof['assemble'].items():
        b = os.path.join(out_dir, key + '.bin')
        subprocess.run([p2b, '-q', p, b, '-r', rng, '-l', '255'], check=True, timeout=120)
        out[key] = open(b, 'rb').read()
    return out, lst


def write_tree(out, texts):
    os.makedirs(out, exist_ok=True)
    for name, t in texts.items():
        with open(os.path.join(out, name), 'w', encoding='utf-8') as f:
            f.write(t)


def cmd_generate(a):
    texts, prof, files, views, syms, patches, checked = generate_files(a.ann, {'eprom': a.eprom, 'irom': a.irom}, a.patch)
    write_tree(a.o, texts)
    what = f'with {", ".join(p.name for p in patches)}' if patches else 'unpatched'
    print(f'generate: {a.o}: {len(texts)} files ({what})' + ('; their hashes are the stored ones' if checked else ''))
    if a.assemble:
        imgs, _ = assemble(prof, a.o, a.o + '.asm')
        if not checked:
            print('generate: assembled (no stored image hashes to compare)')
            return
        for key, data in imgs.items():
            want = patches[-1].images[key] if patches else prof['images'][key]['sha256']
            if sha(data) != want:
                raise Fault(f'the assembled image {key} has sha256 {sha(data)[:16]}..., want {want[:16]}...')
        print(f'generate: assembled; the images ({", ".join(imgs)}) have the stored hashes'
              + ('' if patches else ' (the input images)'))


# ---- make-patch and the leak guard ---------------------------------------------------------------------------------------
def opcodes(a, b):
    """difflib opcodes of two long line lists that differ in a few places (common head and tail cut first)."""
    h = 0
    while h < len(a) and h < len(b) and a[h] == b[h]:
        h += 1
    t = 0
    while t < len(a) - h and t < len(b) - h and a[-1 - t] == b[-1 - t]:
        t += 1
    sm = difflib.SequenceMatcher(None, a[h:len(a) - t], b[h:len(b) - t], autojunk=False)
    return [(op, i1 + h, i2 + h, j1 + h, j2 + h) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != 'equal']


def masked(view, a):
    """dasm78k3's text of the instruction at a with the branch targets and 16-bit addresses masked (code that moved
    has other addresses but is the same code)."""
    n, fl, txt = view.dis()[a]
    mn = txt.split()[0]
    ops = txt[len(mn):].strip()
    ops = re.sub(r'([!$])-?[0-9][0-9A-F]*H', r'\1N', ops)
    ops = re.sub(r'(?<![#A-Z0-9])0?[0-9A-F]{4}H', 'N', ops)
    return mn + ' ' + ops


LEAK_DATA = 8         # a run of this many bytes of literal db / dw lines found in an image is a copy (leak guard)


def data_bytes(text):
    """the bytes of a literal db / dw line (numbers, 'strings', N dup V), or None if it cannot be read"""
    m = re.match(r'^\s*(?:[A-Za-z_]\w*:?\s+)?d([bw])\s+(.*)$', text)
    if not m:
        return None
    body = split_comment(m.group(2))[0]
    out = bytearray()
    w = m.group(1) == 'w'
    for tok in re.findall(r"'[^']*'|\"[^\"]*\"|[^,]+", body):
        tok = tok.strip()
        if not tok:
            continue
        if tok[0] in '\'"':
            out += tok[1:-1].encode('latin-1', 'replace')
            continue
        d = re.match(r'^(\S+)\s+dup\s*\(?\s*(\S+?)\s*\)?$', tok, re.I)
        reps, tok = (num(d.group(1)), d.group(2)) if d else (1, tok)
        v = num(tok)
        if v is None or reps is None:
            return None
        out += (v.to_bytes(2, 'little') if w else bytes([v & 0xff])) * reps
    return bytes(out)


def num(t):
    t = t.strip()
    try:
        if re.fullmatch(r'[0-9][0-9A-Fa-f]*[Hh]', t):
            return int(t[:-1], 16)
        if re.fullmatch(r'[01]+[Bb]', t):
            return int(t[:-1], 2)
        if re.fullmatch(r'[0-9]+', t):
            return int(t)
    except ValueError:
        pass
    return None


def comment_copies(name, lines, mn):
    """[(line, text)] of the copies in the comments of a patch block's literal lines [(line number, text)]: prose that
    quotes LEAK_RUN or more instructions (the comment report's rule), and LEAK_RUN or more comment lines in a row that
    are source lines (";<tab>mov<tab>A,B", any case)"""
    out = []
    text = '\n'.join(t for _, t in lines)
    for line, c in comment_blocks(name, text):
        if max(quote_runs(c, mn), default=0) >= LEAK_RUN:
            no = lines[line - 1][0] if line - 1 < len(lines) else line
            out.append((no, f'{name} line {no}: a comment quotes {LEAK_RUN} or more instructions'))
    run = []
    for no, t in lines + [(None, '')]:
        m = no is not None and re.match(r'^\s*;+\s*(?:[A-Za-z_]\w*:\s*)?([A-Za-z][A-Za-z0-9]*)(?:\s+\S.*)?$', t)
        if m and m.group(1).upper() in mn:
            run.append(no)
            continue
        if len(run) >= LEAK_RUN:
            out.append((run[0], f'{name} lines {run[0]}-{run[-1]}: {len(run)} comment lines written as instructions'))
        run = []
    return out


def leak_guard_part2(prof, files, views, ops, rows, pviews, img_paths, edited):
    """[(FILE:LINE, text)] of the copies the literal lines of a patch hold (docs: fw/patches/README.md, the leak guard):
    a window of LEAK_RUN literal instructions of which LEAK_RUN - 1 equal the original's at the same places (masked
    addresses: a copied run with one line changed or one of ours put between is still a copy), LEAK_DATA or more bytes
    of literal db / dw lines (not all one value) found in an image (a table, or code written as bytes), and a comment
    of the patch that quotes LEAK_RUN or more instructions. FILE:LABEL names the run by the edited file's last label in
    front of it (it survives a rebase; FILE:LINE when the file has none above it)."""
    grams, tri, oref = {}, {}, []                     # LEAK_RUN-grams -> where; 3-grams -> [index into oref]
    for name in out_files(prof):
        fi = file_info(prof, name)
        if not fi:
            continue
        seq = [(it.ref, masked(views[it.view], it.addr)) for it in files[name] if it.kind == 'code']
        base = len(oref)
        oref += [r for r, _ in seq] + [None, None, None, None]     # a gap: no run crosses two files
        for i in range(len(seq) - LEAK_RUN + 1):
            grams.setdefault(tuple(s for _, s in seq[i:i + LEAK_RUN]), seq[i][0] + '..' + seq[i + LEAK_RUN - 1][0])
        for i in range(len(seq) - 2):
            tri.setdefault(tuple(s for _, s in seq[i:i + 3]), []).append(base + i)
    images = [open(p, 'rb').read() for p in img_paths.values()]
    mn = mnemonics()
    out = []
    labels = {}

    def key(name, no):
        if name not in labels:
            labels[name] = [m.group(1) if m else None for m in
                            (re.match(r'^([A-Za-z_]\w*):', t) for t in edited[name].split('\n'))]
        lab = next((labels[name][k] for k in range(min(no, len(labels[name])) - 1, -1, -1) if labels[name][k]), None)
        return f'{name}:{lab or no}'
    for o in ops:
        fi = file_info(prof, o[0])
        addr = rows.get(o[0], {})
        seq, data, dstart = [], bytearray(), None

        def flush_data():
            if dstart is not None and len(data) >= LEAK_DATA and len(set(data)) > 1:
                for i in range(len(data) - LEAK_DATA + 1):
                    if any(bytes(data[i:i + LEAK_DATA]) in img for img in images):
                        out.append((key(o[0], dstart), f'{o[0]} lines from {dstart}: {len(data)} bytes of literal '
                                    f'db / dw lines hold {LEAK_DATA} or more bytes of an original image'))
                        break
        for it, no in zip(o[4], o[5]):
            if it.kind != 'lit':
                flush_data()
                data, dstart = bytearray(), None
                continue
            b = data_bytes(it.text)
            if b is not None:
                if dstart is None:
                    dstart = no
                data += b
            elif not is_plain_text(it.text) or it.text.strip() and not it.text.strip().startswith(';'):
                flush_data()
                data, dstart = bytearray(), None
            if fi and RE_INSN.match(it.text) and not re.match(r'^\td[bw]\t', it.text):
                ad = addr.get(no)
                if ad is not None and ad in pviews[fi['view']].dis():
                    seq.append((no, masked(pviews[fi['view']], ad)))
        flush_data()
        # (1) LEAK_RUN literal instructions in a row equal to the original's (masked addresses); (2) three and three
        # copied from one original run with one line between them changed, inserted or left out (the 3 + 3 pattern)
        hits = []
        for i in range(len(seq) - LEAK_RUN + 1):
            g = tuple(s for _, s in seq[i:i + LEAK_RUN])
            if g in grams:
                hits.append((i, i + LEAK_RUN - 1, grams[g]))
        t3 = [tri.get(tuple(s for _, s in seq[i:i + 3]), []) for i in range(len(seq) - 2)]
        for i in range(len(t3)):
            for j in (i + 3, i + 4):
                if j >= len(t3) or not t3[i] or not t3[j]:
                    continue
                qs = set(t3[j])
                p = next((p for p in t3[i] for d in (j - i - 1, j - i, j - i + 1) if p + d in qs), None)
                if p is not None:
                    q = next(p + d for d in (j - i - 1, j - i, j - i + 1) if p + d in qs)
                    hits.append((i, j + 2, f'{oref[p]}..{oref[q + 2]}'))
        hits.sort()
        while hits:                                   # overlapping windows are one run
            i, j, w0 = hits.pop(0)
            wj = w0
            while hits and hits[0][0] <= j:
                j2, wj = hits[0][1], hits[0][2]
                j = max(j, j2)
                hits.pop(0)
            out.append((key(o[0], seq[i][0]), f'{o[0]} lines {seq[i][0]}-{seq[j][0]} (literal, {j - i + 1} '
                        f'instructions) match the original instructions {w0.split("..")[0]}..{wj.split("..")[1]} '
                        f'(masked addresses; one line between may differ)'))
        for no, text in comment_copies(o[0], [(no, it.text) for it, no in zip(o[4], o[5]) if it.kind == 'lit'], mn):
            out.append((key(o[0], no), text))
    return out


def cmd_make_patch(a):
    img_paths = {'eprom': a.eprom, 'irom': a.irom}
    base_paths = [a.base] if a.base else []
    texts, prof, files, views, syms, bpatches, _ = generate_files(a.ann, img_paths, base_paths)
    base = ('patch', bpatches[-1].name, bpatches[-1].hash) if bpatches else ('annotation', ann_hash(a.ann, prof))
    cache_base(a.ann, prof, bpatches)
    edited = {}
    for name in out_files(prof):
        p = os.path.join(a.edited, name)
        if not os.path.exists(p):
            raise Fault(f'{p} missing in the edited tree')
        edited[name] = open(p, encoding='utf-8').read()
    # the lines of the base, text -> where (for the copies)
    where = {}
    for name in out_files(prof):
        for k, it in enumerate(files[name]):
            if it.kind != 'lit':
                where.setdefault(render(it, views, syms), []).append((name, k))
    blines = {name: texts[name].split('\n')[:-1] for name in out_files(prof)}
    ops = []          # [file, op, a, b, block, edited line numbers of the block]
    for name in out_files(prof):
        old, new = blines[name], edited[name].split('\n')
        if new and new[-1] == '':
            new = new[:-1]
        else:
            raise Fault(f'{name}: no newline at the end')
        items = files[name]
        for op, i1, i2, j1, j2 in opcodes(old, new):
            block = [Item('lit', text=t) for t in new[j1:j2]]
            nos = list(range(j1 + 1, j2 + 1))
            if op == 'replace':
                # a changed line of ours stays a reference where it renders from the same bytes
                for k in range(min(i2 - i1, j2 - j1)):
                    it = items[i1 + k]
                    if it.kind == 'lit' or it.copy:
                        continue
                    t = new[j1 + k]
                    try:
                        n = it.n
                        if it.kind == 'fill':
                            m = re.match(r'^\tdb\t([0-9]+) dup', t)
                            if m and 0 < int(m.group(1)) <= it.n:
                                n = int(m.group(1))
                        block[k] = unbake_line(t, views[it.view], it.addr, n, syms)
                    except Fault:
                        pass
            if op == 'insert':
                if i1 > 0:
                    ops.append([name, 'insert-after', items[i1 - 1].id, None, block, nos])
                else:
                    ops.append([name, 'insert-before', items[0].id, None, block, nos])
            elif op == 'delete':
                ops.append([name, 'remove', items[i1].id, items[i2 - 1].id, [], []])
            else:
                ops.append([name, 'replace', items[i1].id, items[i2 - 1].id, block, nos])
    # the leak guard, part 1: exact copies of original lines become references
    notes = []
    for o in ops:
        block = o[4]
        k = 0
        while k < len(block):
            best = None
            if block[k].kind == 'lit' and block[k].text in where:
                for fname, p0 in where[block[k].text]:
                    L = 0
                    while k + L < len(block) and block[k + L].kind == 'lit' and p0 + L < len(blines[fname]) \
                            and blines[fname][p0 + L] == block[k + L].text:
                        L += 1
                    ncode = sum(1 for x in range(L) if files[fname][p0 + x].kind == 'code')
                    ndata = sum(1 for x in range(L) if files[fname][p0 + x].kind in ('db', 'dw', 'text'))
                    if (ncode >= LEAK_RUN or ndata) and (best is None or L > best[2]):
                        best = (fname, p0, L)
            if best is None:
                k += 1
                continue
            fname, p0, L = best
            refs = []
            for x in range(L):
                src = files[fname][p0 + x]
                if src.kind != 'lit':
                    c = Item(src.kind, src.view, src.addr, src.n, list(src.ov), src.comment, copy=True)
                    block[k + x] = c
                    refs.append(src.ref)
            notes.append(f'copy of {refs[0]}..{refs[-1]}: {len(refs)} lines of {o[0]} written as references to the '
                         'original (leak guard)')
            k += L
    # demote references whose overrides do not hold in the original layout of the patched list (iterate: labels)
    for _ in range(5):
        changed = False
        tmp = {n: list(files[n]) for n in files}
        pt = _ops_patch(a.name, base, ops)
        rem, tch = {}, {}
        try:
            apply_patch(tmp, pt, rem, tch)
        except Fault as e:
            raise Fault(f'make-patch: {e}')
        s2 = symbols(prof, tmp)
        for o in ops:
            for k, it in enumerate(o[4]):
                if it.kind == 'lit':
                    continue
                try:
                    render(it, views, s2)
                except Fault:
                    o[4][k] = Item('lit', text=edited[o[0]].split('\n')[o[5][k] - 1])
                    changed = True
        if not changed:
            break
    # write the patched tree, assemble it: the hashes, and the leak guard, part 2
    work = os.path.join(a.work, a.name)
    if os.path.exists(work):
        shutil.rmtree(work)
    write_tree(work + '/src', edited)
    imgs, lst = assemble(prof, work + '/src', work + '/asm')
    pviews = make_views(prof, imgs)
    rows = listing_rows(lst)
    copies = leak_guard_part2(prof, files, views, ops, rows, pviews, img_paths, edited)
    accept = set(getattr(a, 'accept_copy', None) or [])
    refused = [c for c in copies if c[0] not in accept]
    for key, text in copies:
        notes.append(text + (f': accepted (--accept-copy {key})' if key in accept else ''))
    if refused:
        for key, text in refused:
            print(f'make-patch: leak guard: {text} [{key}]')
        raise Fault(f'make-patch: the leak guard refuses {len(refused)} copied run(s) of the original (first: '
                    f'{refused[0][1]}); nothing written. Write them in other words, or name each with '
                    f'--accept-copy FILE:LABEL if it is not a copy (the key in brackets)')
    out = [f'# {PATCH_FORMAT}', f'name {a.name}', 'base ' + ' '.join(base)]
    out += [f'source {n} {sha(edited[n])}' for n in out_files(prof)]
    out += [f'image {k} {sha(v)}' for k, v in imgs.items()]
    out += ['# leak guard: ' + n for n in notes]
    cur = None
    for o in ops:
        if o[0] != cur:
            out.append(f'@ {o[0]}')
            cur = o[0]
        if o[1].startswith('insert'):
            out.append(f'insert {o[1][7:]} {o[2]}')
        else:
            out.append(f'{o[1]} {o[2]} .. {o[3]}')
        out += [it.line() for it in o[4]]
    path = a.o or os.path.join(ROOT, 'fw', 'patches', a.name + '.patch')
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    # proof: generate with the patch gives the edited tree
    got = generate_files(a.ann, img_paths, base_paths + [path])[0]
    for n in out_files(prof):
        if got[n] != edited[n]:
            raise Fault(f'make-patch: generate with {path} does not give {n} of the edited tree')
    nlit = sum(1 for o in ops for it in o[4] if it.kind == 'lit')
    nref = sum(1 for o in ops for it in o[4] if it.kind != 'lit' and not it.copy)
    ncopy = sum(1 for o in ops for it in o[4] if it.copy)
    print(f'make-patch: {path}: {len(ops)} operations; block lines: {nlit} literal, {nref} references with overrides, '
          f'{ncopy} copies; generate with it gives the edited tree; it assembles')
    for n in notes:
        print('  leak guard: ' + n)
    return path, notes


def accepted_copies(p):
    """the --accept-copy keys a patch was made with (its '# leak guard: ... accepted (--accept-copy KEY)' lines)"""
    return re.findall(r'^# leak guard: .*: accepted \(--accept-copy (\S+)\)$', p.text, re.M)


def _ops_patch(name, base, ops):
    p = Patch.__new__(Patch)
    p.name, p.base, p.ops = name, tuple(base), []
    n = 0
    for o in ops:
        for it in o[4]:
            n += 1
            it.id = f'{name}#{n}' if (it.kind == 'lit' or it.copy) else it.ref
        p.ops.append([o[0], o[1], o[2], o[3], o[4]])
    return p


def cmd_check_patches(a):
    n, stale = 0, []
    for d in a.dirs:
        if not os.path.isdir(d):
            raise Fault(f'check-patches: {d} is not a folder (a check over nothing must not pass)')
        for f in sorted(os.listdir(d)):
            if not f.endswith('.patch'):
                continue
            path = os.path.join(d, f)
            try:
                texts, prof, files, views, syms, patches, _ = generate_files(a.ann, {'eprom': a.eprom, 'irom': a.irom},
                                                                             [path])
            except Fault as e:
                if ' is stale: ' not in str(e):
                    raise
                print(f'check-patches: {path}: {e}')
                stale.append(path)
                continue
            out = os.path.join(a.work, 'check', f[:-6])
            write_tree(out + '/src', texts)
            imgs, _ = assemble(prof, out + '/src', out + '/asm')
            for key, data in imgs.items():
                if sha(data) != patches[-1].images[key]:
                    raise Fault(f'{path}: the image {key} it assembles to is not the stored one')
            # the leak guard once more on the committed patch: made again from the tree it gives, with the runs it
            # was made with accepted (a patch written by hand or by an older make-patch is judged as a new one)
            # (in a folder of its own beside copies of the patches it rests on: a base is found beside the patch)
            p = patches[-1]
            rd = os.path.join(out, 'remade')
            os.makedirs(rd, exist_ok=True)
            for q in patches[:-1]:
                shutil.copy(q.path, os.path.join(rd, os.path.basename(q.path)))
            ns = argparse.Namespace(ann=a.ann, eprom=a.eprom, irom=a.irom, edited=out + '/src', name=p.name,
                                    base=os.path.join(rd, p.base[1] + '.patch') if p.base[0] == 'patch' else None,
                                    o=os.path.join(rd, f), work=os.path.join(out, 'make-patch'),
                                    accept_copy=accepted_copies(p))
            cmd_make_patch(ns)
            print(f'check-patches: {path}: the stored source and image hashes ({len(patches)} patch(es) applied); '
                  f'the leak guard passes it')
            n += 1
    if stale:
        raise Fault(f'check-patches: {len(stale)} stale patch(es) ({", ".join(stale)}): make fw-rebase')
    if not n:
        raise Fault(f'check-patches: no patch in {", ".join(a.dirs)} (a check over nothing must not pass)')
    print(f'check-patches: {n} patch(es) regenerate their stored hashes')


# ---- rebase: a patch carried from its old annotation A0 to the current one A1 -----------------------------------------
BASES = os.path.join(ROOT, 'build', 'fw-ann', 'bases')
RENAME_FILES = ('.asm', '.inc', '.cfg', '.ref')     # the files fwsrc.py rename rewrites
RE_IDENT = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]*(?![A-Za-z0-9_])')


def ann_names(prof):
    return ['profile.json'] + [n + '.ann' for n in out_files(prof)]


def cache_base(ann_dir, prof, bpatches=()):
    """Keep a copy of the annotation (and the base patches) a patch is made against, under its hash, so that a later
    rebase finds its A0 even if that annotation was never committed (build/fw-ann/bases, local, not in git)."""
    d = os.path.join(BASES, 'ann-' + ann_hash(ann_dir, prof))
    if not os.path.exists(d):
        tmp = d + '.tmp'
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        for n in ann_names(prof):
            shutil.copy(os.path.join(ann_dir, n), tmp)
        os.rename(tmp, d)
    for p in bpatches:
        cache_patch(p.name, p.text)


def cache_patch(name, text):
    path = os.path.join(BASES, f'patch-{name}-{sha(text)}.patch')
    if not os.path.exists(path):
        os.makedirs(BASES, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)


def git_out(*args):
    r = subprocess.run(['git', '-C', ROOT] + list(args), capture_output=True, timeout=120)
    return r.stdout if r.returncode == 0 else None


def ann_at_rev(rev, rel='fw/ann'):
    """{file name: bytes} of the annotation at a commit, or None."""
    pj = git_out('show', f'{rev}:{rel}/profile.json')
    if pj is None:
        return None
    try:
        prof = json.loads(pj)
    except ValueError:
        return None
    out = {'profile.json': pj}
    for n in ann_names(prof)[1:]:
        b = git_out('show', f'{rev}:{rel}/{n}')
        if b is None:
            return None
        out[n] = b
    return out


def hash_of_files(blobs):
    prof = json.loads(blobs['profile.json'])
    h = hashlib.sha256()
    for name in ann_names(prof):
        h.update(name.encode() + b'\0' + blobs[name])
    return h.hexdigest()


def write_blobs(d, blobs):
    tmp = d + '.tmp'
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    for n, b in blobs.items():
        with open(os.path.join(tmp, n), 'wb') as f:
            f.write(b)
    os.rename(tmp, d)
    return d


def find_ann(h, old_ann=None, old_rev=None, patch_name='?'):
    """The directory of the annotation with the hash h: --old-ann, --old-rev, the cache, the git history of fw/ann."""
    if old_ann:
        prof = json.load(open(os.path.join(old_ann, 'profile.json')))
        got = ann_hash(old_ann, prof)
        if got != h:
            raise Fault(f'rebase {patch_name}: the old annotation {old_ann} has the hash {got[:16]}..., the patch was '
                        f'made against {h[:16]}...')
        return old_ann
    d = os.path.join(BASES, 'ann-' + h)
    if old_rev:
        blobs = ann_at_rev(old_rev)
        if blobs is None:
            raise Fault(f'rebase {patch_name}: {old_rev} has no fw/ann')
        got = hash_of_files(blobs)
        if got != h:
            raise Fault(f'rebase {patch_name}: the old annotation fw/ann at {old_rev} has the hash {got[:16]}..., the '
                        f'patch was made against {h[:16]}...')
        return d if os.path.isdir(d) else write_blobs(d, blobs)
    if os.path.isdir(d):
        return d
    idx_path = os.path.join(BASES, 'git-ann-hashes.json')
    idx = json.load(open(idx_path)) if os.path.exists(idx_path) else {}
    revs = (git_out('log', '--format=%H', '--', 'fw/ann') or b'').decode().split()
    found = None
    for rev in revs:
        if rev not in idx:
            blobs = ann_at_rev(rev)
            idx[rev] = hash_of_files(blobs) if blobs else None
        if idx[rev] == h:
            found = rev
            break
    os.makedirs(BASES, exist_ok=True)
    with open(idx_path, 'w') as f:
        json.dump(idx, f, indent=0, sort_keys=True)
    if found:
        return write_blobs(d, ann_at_rev(found))
    raise Fault(f'rebase {patch_name}: A0 not found: the annotation {h[:16]}... that the patch was made against is in no '
                f'commit of fw/ann ({len(revs)} searched) and not in {os.path.relpath(BASES, ROOT)}; give it with '
                '--old-ann DIR or --old-rev REV, or make the patch again from its edited tree (make fw-patch)')


def find_patch(name, h, beside, memory):
    """The text of the patch NAME with the hash h: this run's old texts, the file beside, the cache, the git history."""
    for t in memory.get(name, []):
        if sha(t) == h:
            return t
    path = os.path.join(beside, name + '.patch')
    if os.path.exists(path):
        t = open(path, encoding='utf-8').read()
        if sha(t) == h:
            return t
    c = os.path.join(BASES, f'patch-{name}-{h}.patch')
    if os.path.exists(c):
        return open(c, encoding='utf-8').read()
    rel = os.path.relpath(os.path.abspath(path), ROOT)
    for rev in (git_out('log', '--format=%H', '--', rel) or b'').decode().split():
        b = git_out('show', f'{rev}:{rel}')
        if b is not None and sha(b.decode('utf-8')) == h:
            return b.decode('utf-8')
    raise Fault(f'rebase: the base patch {name} with the hash {h[:16]}... is not found (this run, {path}, '
                f'{os.path.relpath(BASES, ROOT)}, the git history of {rel})')


def names_map_of(files):
    m = {}
    for it in files.get('names.map', []):
        if it.kind == 'lit' and not it.text.startswith('#'):
            w = it.text.split()
            if len(w) >= 2:
                m[w[0]] = w[1]
    return m


VALUE_ONLY = 'the value alone'


def rename_map(s0, s1, m0, m1, accept=None):
    """A0 -> A1: {old: (new, evidence)} for the symbols gone in A1 that a symbol new in A1 with the same original value
    replaces (names.map decides between several; accept = {old: new} from --accept-rename confirms one by hand); the
    gone ones without a rename; those whose value changed. A rename with the evidence VALUE_ONLY is one that neither
    names.map nor accept confirms: rebase refuses it where the patch uses the symbol."""
    accept = accept or {}
    gone = {n: v for n, v in s0.items() if n not in s1}
    new = {n: v for n, v in s1.items() if n not in s0}
    for g, n in accept.items():
        if g not in gone:
            raise Fault(f'--accept-rename {g}={n}: {g} is not a symbol of A0 that is gone in A1')
        if n not in new:
            raise Fault(f'--accept-rename {g}={n}: {n} is not a symbol new in A1')
        if new[n] != gone[g]:
            raise Fault(f'--accept-rename {g}={n}: {g} = {gone[g] & 0xffff:04X}H in A0, {n} = {new[n] & 0xffff:04X}H '
                        'in A1 (the original layout): not one value')
    inv0 = {h: g for g, h in m0.items()}
    ren, unresolved = {}, {}
    for g, v in gone.items():
        gen = inv0.get(g, g)
        n1 = m1.get(gen, gen)
        cands = [n for n, w in new.items() if w == v]
        if g in accept:
            ren[g] = (accept[g], '--accept-rename and the value')
        elif n1 != g and n1 in new and new[n1] == v:
            ren[g] = (n1, 'names.map and the value')
        elif len(cands) == 1 and sum(1 for w in gone.values() if w == v) == 1:
            ren[g] = (cands[0], VALUE_ONLY)
        else:
            unresolved[g] = cands
    changed = {n: (s0[n], s1[n]) for n in s0 if n in s1 and s0[n] != s1[n]}
    return ren, unresolved, changed


def apply_renames(texts, ren):
    if not ren:
        return dict(texts)
    rx = re.compile(r'(?<![A-Za-z0-9_])(' + '|'.join(re.escape(k) for k in sorted(ren, key=len, reverse=True))
                    + r')(?![A-Za-z0-9_])')
    return {n: rx.sub(lambda m: ren[m.group(1)][0], t) if n.endswith(RENAME_FILES) else t for n, t in texts.items()}


def lines_of(text):
    return text.split('\n')[:-1]


def change_of(a, b):
    """The change a -> b as (removed lines, added lines) per hunk, without positions."""
    return [(tuple(a[i1:i2]), tuple(b[j1:j2])) for op, i1, i2, j1, j2 in opcodes(a, b)]


def clash(p, q):
    """The conflict rule: p is a hunk of the patch, q one of A0 -> A1, each (i1, i2) on A0's lines.
    A range the patch replaces or removes conflicts with every A1 change that overlaps it and every A1 insertion strictly
    inside it. An insertion of the patch conflicts with an A1 change of its anchor line and with an A1 insertion at the
    same place; its anchor is the line in front of it (insert after), or the line behind it at the top of a file
    (insert before, the only place make-patch writes that)."""
    pi1, pi2 = p
    qi1, qi2 = q
    if pi1 < pi2:
        return pi1 < qi2 and qi1 < pi2 if qi1 < qi2 else pi1 < qi1 < pi2
    if qi1 == qi2:
        return qi1 == pi1
    anchor = pi1 - 1 if pi1 > 0 else 0
    return qi1 <= anchor < qi2


def merge3(base, a1, pt, drop=False):
    """Three-way merge of the lines A0 -> A1 and A0 -> patched under clash(). -> (merged lines, conflicts), a conflict
    being (c1, c2, A1's lines, the patch's lines) for the A0 lines c1..c2. drop: a fault planted on purpose (the first
    line the patch adds is lost)."""
    H1 = [(i1, i2, a1[j1:j2]) for op, i1, i2, j1, j2 in opcodes(base, a1)]
    HP = [(i1, i2, pt[j1:j2]) for op, i1, i2, j1, j2 in opcodes(base, pt)]
    if drop:
        k = next(k for k, h in enumerate(HP) if h[2])
        HP[k] = (HP[k][0], HP[k][1], HP[k][2][1:])
    bad1, badp = set(), set()
    for x, p in enumerate(HP):
        for y, q in enumerate(H1):
            if clash(p[:2], q[:2]):
                badp.add(x)
                bad1.add(y)
    if badp:
        spans = []
        for x in sorted(badp):
            i1, i2 = HP[x][:2]
            if i1 == i2:            # an insertion and its anchor line
                spans.append([i1 - 1, i1] if i1 > 0 else [0, 1])
            else:
                spans.append([i1, i2])
        for y in sorted(bad1):
            spans.append([H1[y][0], H1[y][1]])
        spans.sort()
        clusters = []
        for s in spans:
            if clusters and s[0] <= clusters[-1][1]:
                clusters[-1][1] = max(clusters[-1][1], s[1])
            else:
                clusters.append(list(s))
        conf = []
        for c1, c2 in clusters:
            def side(H):
                out, pos = [], c1
                for i1, i2, new in sorted(H, key=lambda h: (h[0], h[1] > h[0])):
                    if c1 <= i1 and i2 <= c2:
                        out += base[pos:i1] + new
                        pos = i2
                return out + base[pos:c2]
            conf.append((c1, c2, side(H1), side(HP)))
        return None, conf
    ed = sorted(H1 + HP, key=lambda h: (h[0], h[1] > h[0]))
    out, pos = [], 0
    for i1, i2, new in ed:
        out += base[pos:i1] + new
        pos = i2
    return out + base[pos:], []


def order_patches(paths):
    """Patch objects of the paths and of their bases beside them, each after its base (no hash check: bases change)."""
    byname, order = {}, []

    def add(path):
        p = Patch(path)
        if p.name in byname:
            if byname[p.name].hash != p.hash:
                raise Fault(f'two different patches named {p.name}')
            return
        if p.base[0] == 'patch':
            bp = os.path.join(os.path.dirname(path), p.base[1] + '.patch')
            if not os.path.exists(bp):
                raise Fault(f'patch {p.name}: its base {bp} is missing')
            add(bp)
        byname[p.name] = p
        order.append(p)
    for path in paths:
        add(path)
    return order


def chain_dir(d, texts):
    """Write the patch texts [(name, text)] into d; -> the path of the last one (generate finds the others beside)."""
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    for n, t in texts:
        with open(os.path.join(d, n + '.patch'), 'w', encoding='utf-8') as f:
            f.write(t)
    return os.path.join(d, texts[-1][0] + '.patch') if texts else None


def rebase(paths, ann, img_paths, work, old_ann=None, old_rev=None, out_dir=None, drop=False, accept=None):
    """Carry every patch of paths (with its bases) onto the annotation ann. All or nothing: on any conflict or refusal
    nothing is written. accept = {old: new}: renames confirmed by hand (--accept-rename). -> the report lines."""
    prof1, files1 = load_ann(ann)
    ah1 = ann_hash(ann, prof1)
    patches = order_patches(paths)
    work = os.path.join(work, 'rebase')
    if os.path.exists(work):
        shutil.rmtree(work)
    os.makedirs(work)
    new_text, old_texts, done = {}, {}, []
    report, faults = [], []
    for p in patches:
        cache_patch(p.name, p.text)
        old_texts.setdefault(p.name, []).append(p.text)
        beside = os.path.dirname(os.path.abspath(p.path))
        if p.base[0] == 'annotation':
            stale = p.base[1] != ah1
        else:
            if p.base[1] not in new_text:
                faults.append(f'rebase {p.name}: its base {p.base[1]} was not rebased')
                continue
            stale = p.base[2] != sha(new_text[p.base[1]])
        if not stale:
            new_text[p.name] = p.text
            report.append(f'rebase {p.name}: up to date')
            continue
        try:
            # the old chain (A0 and the old texts of the bases) and the new one (A1 and the rebased bases)
            old_chain, q = [(p.name, p.text)], p
            while q.base[0] == 'patch':
                t = find_patch(q.base[1], q.base[2], beside, old_texts)
                cache_patch(q.base[1], t)
                old_chain.insert(0, (q.base[1], t))
                q = Patch.__new__(Patch)
                q.base = None
                for ln in t.split('\n'):
                    if ln.startswith('base '):
                        q.base = tuple(ln.split()[1:])
                if q.base is None:
                    raise Fault(f'rebase {p.name}: the old base {old_chain[0][0]} has no base line')
            a0 = find_ann(q.base[1], old_ann, old_rev, p.name)
            new_chain, n = [], p.base
            while n[0] == 'patch':
                new_chain.insert(0, (n[1], new_text[n[1]]))
                n = next(tuple(ln.split()[1:]) for ln in new_text[n[1]].split('\n') if ln.startswith('base '))
            wd = os.path.join(work, p.name)
            leaf0 = chain_dir(os.path.join(wd, 'old'), old_chain)
            leafb = chain_dir(os.path.join(wd, 'oldbase'), old_chain[:-1])
            leaf1 = chain_dir(os.path.join(wd, 'new'), new_chain)
            g0 = generate_files(a0, img_paths, [leafb] if leafb else [])
            s0 = g0[0]
            s0p = generate_files(a0, img_paths, [leaf0])[0]
            s1 = generate_files(ann, img_paths, [leaf1] if leaf1 else [])[0]
            # renames, and the symbols the patch's own lines use
            prof0, files0 = load_ann(a0)
            ren, unresolved, changed = rename_map(symbols(prof0, files0), symbols(prof1, files1),
                                                  names_map_of(files0), names_map_of(files1), accept)
            used = {}
            for name in out_files(prof1):
                for _, added in change_of(lines_of(s0[name]), lines_of(s0p[name])):
                    for ln in added:
                        for w in RE_IDENT.findall(ln.split(';')[0]):
                            used.setdefault(w, f'{name}: {ln.strip()[:60]!r}')
            for w, where in sorted(used.items()):
                if w in unresolved:
                    why = (f'{len(unresolved[w])} symbols new in A1 have its value ({", ".join(unresolved[w])}) and '
                           'names.map does not decide' if unresolved[w] else 'nothing new in A1 has its value')
                    raise Fault(f'rebase {p.name}: {w} (used by the patch: {where}) is gone in A1 without a rename '
                                f'({why})')
                if w in ren and ren[w][1] == VALUE_ONLY:
                    raise Fault(f'rebase {p.name}: {w} (used by the patch: {where}) is gone in A1 and {ren[w][0]} has '
                                f'its value, but names.map does not confirm the rename (found by {VALUE_ONLY}): '
                                f'refused; if it is one, record it with fwsrc.py rename or rerun with '
                                f'--accept-rename {w}={ren[w][0]}')
                if w in changed:
                    raise Fault(f'rebase {p.name}: {w} (used by the patch: {where}) has the value '
                                f'{changed[w][0] & 0xffff:04X}H in A0 and {changed[w][1] & 0xffff:04X}H in A1')
            applied = sorted((w, ren[w]) for w in used if w in ren)
            s0r, s0pr = apply_renames(s0, ren), apply_renames(s0p, ren)
            # the merge
            merged, conflicts = {}, []
            ids0 = {nm: [it.id for it in g0[2][nm]] for nm in out_files(prof1)}
            plant = drop and not done and next(nm for nm in out_files(prof1) if s0pr[nm] != s0r[nm])
            for name in out_files(prof1):
                b, x1, xp = lines_of(s0r[name]), lines_of(s1[name]), lines_of(s0pr[name])
                m, conf = merge3(b, x1, xp, drop=name == plant)
                if conf:
                    for c1, c2, v1, vp in conf:
                        ids = ids0[name][c1:c2]
                        conflicts.append((name, (ids[0] + (' .. ' + ids[-1] if len(ids) > 1 else '')) if ids else
                                          f'{name}:{c1 + 1}', b[c1:c2], v1, vp))
                    continue
                merged[name] = '\n'.join(m) + '\n'
            if conflicts:
                tree = os.path.join(os.path.dirname(work), 'rebase-conflict', p.name)
                if os.path.exists(tree):
                    shutil.rmtree(tree)
                texts = {}
                for name in out_files(prof1):
                    if name in merged:
                        texts[name] = merged[name]
                        continue
                    b, x1, xp = lines_of(s0r[name]), lines_of(s1[name]), lines_of(s0pr[name])
                    texts[name] = '\n'.join(conflict_text(b, x1, xp, p.name)) + '\n'
                write_tree(tree, texts)
                msg = [f'rebase {p.name}: {len(conflicts)} conflict(s) between A0 -> A1 and the patch; nothing written']
                for name, ids, v0, v1, vp in conflicts:
                    msg.append(f'  conflict {name} {ids}:')
                    for tag, v in (('A0   ', v0), ('A1   ', v1), ('patch', vp)):
                        msg += [f'    {tag} | {ln}' for ln in v] or [f'    {tag} | (no line)']
                msg.append(f'  the merged tree with conflict markers: {tree}; resolve it, then make fw-patch NAME={p.name}'
                           f' EDITED={tree}' + (f' BASE=fw/patches/{p.base[1]}.patch' if p.base[0] == 'patch' else ''))
                raise Fault('\n'.join(msg))
            # the invariant: the patch's own change is the same text before and after (renames applied)
            for name in out_files(prof1):
                c0 = change_of(lines_of(s0r[name]), lines_of(s0pr[name]))
                c1 = change_of(lines_of(s1[name]), lines_of(merged[name]))
                if c0 != c1:
                    k = next((k for k, (x, y) in enumerate(zip(c0, c1)) if x != y), min(len(c0), len(c1)))
                    raise Fault(f'rebase {p.name}: the patch\'s change in {name} is not the same after the merge '
                                f'(hunk {k + 1}: {len(c0)} hunks before, {len(c1)} after; '
                                f'before {c0[k] if k < len(c0) else None!r:.200}, after {c1[k] if k < len(c1) else None!r:.200}); '
                                'refused')
            # the patch against A1, made from the merged tree (anchors, hashes, the leak guard)
            write_tree(os.path.join(wd, 'merged'), merged)
            outp = os.path.join(wd, 'new', p.name + '.patch')
            ns = argparse.Namespace(ann=ann, eprom=img_paths['eprom'], irom=img_paths['irom'],
                                    edited=os.path.join(wd, 'merged'), name=p.name, base=leaf1, o=outp,
                                    work=os.path.join(wd, 'make-patch'), accept_copy=accepted_copies(p))
            cmd_make_patch(ns)
            np_ = Patch(outp)
            if np_.images != p.images:
                raise Fault(f'rebase {p.name}: the rebased patch assembles to other images than the old one '
                            f'({", ".join(k for k in p.images if np_.images.get(k) != p.images[k])}): refused')
            new_text[p.name] = np_.text
            done.append(p.name)
            moved = []
            if len(np_.ops) == len(p.ops):
                for o, n2 in zip(p.ops, np_.ops):
                    if (o[2], o[3]) != (n2[2], n2[3]):
                        moved.append(f'{o[2]}{" .. " + o[3] if o[3] and o[3] != o[2] else ""} -> '
                                     f'{n2[2]}{" .. " + n2[3] if n2[3] and n2[3] != n2[2] else ""}')
            report.append(f'rebase {p.name}: base {" ".join(p.base[:-1])} {p.base[-1][:12]}... -> '
                          f'{np_.base[-1][:12]}...; {len(np_.ops)} operations carried '
                          f'({len(p.ops)} before); renames: '
                          + (', '.join(f'{w} -> {r[0]} ({r[1]})' for w, r in applied) or 'none')
                          + '; anchors moved: ' + (', '.join(moved) or 'none')
                          + '; the change is the same text, the images the same')
        except Fault as e:
            faults.append(str(e))
    if faults:
        raise Fault('\n'.join(faults + ['rebase: nothing written']))
    leak = leak_faults(ann, [os.path.join(work, n, 'new') for n in done])[0]
    if leak:
        raise Fault('rebase: the leak check fails on the rebased patches: ' + ' '.join(leak[0]) + '; nothing written')
    for p in patches:
        if p.name in done:
            dest = os.path.join(out_dir, p.name + '.patch') if out_dir else p.path
            os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
            with open(dest, 'w', encoding='utf-8') as f:
                f.write(new_text[p.name])
            report.append(f'rebase {p.name}: written to {dest}')
        elif out_dir:
            shutil.copy(p.path, os.path.join(out_dir, p.name + '.patch'))
    return report


def conflict_text(base, a1, pt, name):
    """The lines A0 -> A1 merged with the patch, each conflict as diff3 markers (A1, A0, the patch)."""
    H1 = [(i1, i2, a1[j1:j2]) for op, i1, i2, j1, j2 in opcodes(base, a1)]
    HP = [(i1, i2, pt[j1:j2]) for op, i1, i2, j1, j2 in opcodes(base, pt)]
    _, conf = merge3(base, a1, pt)
    out, pos = [], 0
    events = [(c1, c2, ['<<<<<<< A1'] + v1 + ['||||||| A0'] + base[c1:c2] + ['======='] + vp + [f'>>>>>>> {name}'])
              for c1, c2, v1, vp in conf]
    inside = [(c1, c2) for c1, c2, _, _ in conf]
    for i1, i2, new in H1 + HP:
        if not any(c1 <= i1 and i2 <= c2 for c1, c2 in inside):
            events.append((i1, i2, new))
    for i1, i2, new in sorted(events, key=lambda h: (h[0], h[1] > h[0])):
        out += base[pos:i1] + new
        pos = i2
    return out + base[pos:]


def cmd_rebase(a):
    if not a.patches:
        print('rebase: no patches')
        return
    accept = {}
    for x in a.accept_rename:
        if x.count('=') != 1 or not all(x.split('=')):
            raise Fault(f'--accept-rename {x}: the form is OLD=NEW')
        accept[x.split('=')[0]] = x.split('=')[1]
    for ln in rebase(a.patches, a.ann, {'eprom': a.eprom, 'irom': a.irom}, a.work, a.old_ann, a.old_rev, a.o,
                     accept=accept):
        print(ln)


# ---- the leak check and the comment report ----------------------------------------------------------------------------------
DIRECTIVES = {'cpu', 'page', 'include', 'org', 'phase', 'dephase', 'end', 'if', 'ifdef', 'ifndef', 'else', 'endif',
              'endm', 'error', 'fatal', 'message', 'macro', 'equ', 'save', 'restore', 'listing'}


def mnemonics():
    """Every mnemonic dasm78k3 can print (the instruction set as MAME decodes it), from a decode of every two-byte
    start with a few third bytes."""
    path = os.path.join(ROOT, 'build', 'fw-ann', 'mnemonics.txt')
    if os.path.exists(path):
        return set(open(path).read().split())
    data = bytearray()
    for b0 in range(256):
        for b1 in range(256):
            data += bytes([b0, b1, 0x00, 0x00])
    for b1 in range(256):
        for b2 in range(256):
            for b0 in (0x01, 0x05, 0x09, 0x0a, 0x0b, 0x0d, 0x0e, 0x0f, 0x15, 0x16, 0x07):
                data += bytes([b0, b1, b2, 0x00])
    out = set()
    for start in range(0, len(data), 0xfffc):
        tab = fwtrace.disasm(bytes(data[start:start + 0xfffc]), 0)
        out.update(t[2].split()[0] for t in tab.values())
    out.discard('DB')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').write('\n'.join(sorted(out)) + '\n')
    return out


def macros_of(files):
    return {m.group(1).lower() for f in files.values() for it in f if it.kind == 'lit'
            for m in [re.match(r'^([A-Za-z_]\w*)\s+macro\b', it.text)] if m}


def leak_lines(name, items, mn, macros):
    """Faults of one annotation file: literal lines that are not ours by form, overrides that store a number."""
    bad = []
    asm = name.endswith('.asm') or name.endswith('.inc')
    for it in items:
        if it.kind == 'lit':
            t = it.text
            if not asm:
                if name.endswith('.ref') and not re.fullmatch(r'(#.*|[\w.]+:\w+ [0-9]+( [EI]:[0-9A-F]{4})*)', t):
                    bad.append((it.id, 'a line of shift.ref that is not FILE:LABEL N and image offsets'))
                continue
            if is_plain_text(t):
                continue
            m = re.match(r'^\s+([A-Za-z_]\w*)\b', t) or re.match(r'^[A-Za-z_]\w*\s+(macro)\b', t)
            if m and (m.group(1).lower() in DIRECTIVES or m.group(1).lower() in macros) \
                    and m.group(1).upper() not in mn:
                continue
            bad.append((it.id, f'literal line that is no comment, label, equ or directive: {t.strip()[:40]!r}'))
        else:
            for k, v in it.ov:
                if v.startswith('{') and not has_symbol(v[1:-1]):
                    bad.append((it.id, f'override {k} holds a number without a symbol'))
    return bad


def leak_faults(ann_dir, patch_dirs):
    """-> (faults, lines, mnemonics known, patches, literal code / data lines of the patches)."""
    prof, files = load_ann(ann_dir)
    mn = mnemonics()
    macros = macros_of(files)
    bad = []
    for name in out_files(prof):
        bad += [(name,) + b for b in leak_lines(name, files[name], mn, macros)]
    npatch = nlit = 0
    for d in patch_dirs:
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if not f.endswith('.patch'):
                continue
            p = Patch(os.path.join(d, f))
            npatch += 1
            # a copy make-patch reported and nobody accepted (older patches kept it as a comment), and the comment rules
            for ln in re.findall(r'^# leak guard: (.*)$', p.text, re.M):
                if not (ln.endswith('written as references to the original (leak guard)') or
                        re.search(r': accepted \(--accept-copy \S+\)$', ln)):
                    bad.append((f, 'leak guard', ln))
            for fname, op, x, y, block in p.ops:
                for k, text in comment_copies(fname, [(it.id, it.text) for it in block if it.kind == 'lit'], mn):
                    bad.append((f, str(k), text))
                for it in block:
                    if it.kind == 'lit':
                        if not is_plain_text(it.text):
                            nlit += 1           # the patch's own code: judged by make-patch's leak guard
                    else:
                        for k, v in it.ov:
                            if v.startswith('{') and not has_symbol(v[1:-1]):
                                bad.append((f, it.id, f'override {k} holds a number without a symbol'))
    return bad, sum(len(f) for f in files.values()), len(mn), npatch, nlit


def cmd_leakcheck(a):
    bad, nlines, nmn, npatch, nlit = leak_faults(a.ann, a.patches)
    for b in bad:
        print('leakcheck: ' + ' '.join(b))
    if bad:
        raise Fault(f'leakcheck: {len(bad)} line(s) hold what is not ours, first: {" ".join(bad[0])}')
    print(f'leakcheck: {a.ann}: no instruction, no image number ({nlines} lines, {nmn} mnemonics known); '
          f'{npatch} patch(es): {nlit} literal code / data lines of their own (judged by make-patch\'s leak guard)')


RE_SEP = r'(?:[\s;,/`|>:.()…]|->|then|and|or|\.\.\.|(?:L|E|B4|B6):[0-9A-F]{4}|\b[0-9A-F]{4}\b)*'


def insn_mentions(text, mn):
    """[(start, end)] of the instructions a comment quotes: an upper case mnemonic with operands that look like
    operands (a register, #, !, $, [ ], a number, a symbol with _ or digits), a bare RET-like mnemonic, and inside
    backticks any case, `;` separating several."""
    out = []
    sym = r'(?:[a-z_]*_\w*|[a-z]\w*(?=[,.\[]))'
    opnd = r'(?:[#!$\[]\S*|[A-Z][A-Z0-9/]*(?:\.[0-7])?|-?[0-9][0-9A-F]*H(?:\[\w+\])?|' + sym + r'(?:[.+\-\[]\S*)?)'
    rx = r'(?<![\w`])([A-Z][A-Z0-9]{1,6})(?![\w])(?:\s+' + opnd + r'(?:,' + opnd + r')*)?'
    bare = ('RET', 'RETI', 'NOP', 'EI', 'DI', 'BRK', 'RETCS', 'RETB')
    for m in re.finditer(rx, text):
        if m.group(1) in mn and (m.group(0) != m.group(1) or m.group(1) in bare):
            out.append((m.start(), m.end()))
    for m in re.finditer(r'`([^`]+)`', text):
        pos = m.start() + 1
        for part in m.group(1).split(';'):
            w = part.split()
            if w and w[0].upper() in mn:
                out.append((pos, pos + len(part)))
            pos += len(part) + 1
    out.sort()
    keep = []
    for s_, e in out:                       # a mention inside a backtick quote counts once
        if keep and s_ < keep[-1][1]:
            continue
        keep.append((s_, e))
    return keep


def quote_runs(text, mn):
    """The lengths of the runs of instructions a comment quotes (mentions with only separators between them)."""
    ms = insn_mentions(text, mn)
    runs, cur = [], []
    for s, e in ms:
        if cur and re.fullmatch(RE_SEP, text[cur[-1][1]:s]):
            cur.append((s, e))
        else:
            if cur:
                runs.append(cur)
            cur = [(s, e)]
    if cur:
        runs.append(cur)
    return [len(r) for r in runs]


def comment_blocks(name, text):
    """[(line number, comment text)]: a block of full comment lines joined, and each trailing comment alone."""
    out, block, start = [], [], 0
    cm = '#' if name.endswith(('.map', '.cfg', '.ref', '.sig')) else ';'
    for i, ln in enumerate(text.split('\n')):
        s = ln.lstrip()
        if s.startswith(cm):
            if not block:
                start = i + 1
            block.append(s[1:])
            continue
        if block:
            out.append((start, '\n'.join(block)))
            block = []
        if cm == ';' and ';' in ln:
            _, _, c = split_comment(ln)
            if c:
                out.append((i + 1, c[1:]))
        elif cm == '#' and '#' in ln:
            out.append((i + 1, ln.split('#', 1)[1]))
    if block:
        out.append((start, '\n'.join(block)))
    return out


def cmd_comments(a):
    mn = mnemonics()
    prof = json.load(open(os.path.join(a.ann, 'profile.json')))
    names = out_files(prof)
    total = {}
    detail = []
    for name in names + ['../d550-v102.sig']:
        p = os.path.join(a.src, name)
        if not os.path.exists(p):
            continue
        text = open(p, encoding='utf-8').read()
        c = {'quotes': 0, 'insns': 0, 'short': 0, 'data': 0, 'all': 0}
        for ln, cm in comment_blocks(name, text):
            c['all'] += len(insn_mentions(cm, mn))
            for r in quote_runs(cm, mn):
                if r >= LEAK_RUN:
                    c['quotes'] += 1
                    c['insns'] += r
                    detail.append(f'{name}:{ln}: {r} instructions')
                elif r >= 2:
                    c['short'] += 1
        # data quoted: a db / dw line whose comment restates 4 or more byte values (7FH, BE>BE, ->C0H)
        for ln in text.split('\n'):
            if re.match(r'^\td[bw]\t', ln):
                _, _, cmt = split_comment(ln[4:])
                if cmt and len(re.findall(r'(?<![\w])(?:[0-9A-F]{2}H|[0-9A-F]{2}>[0-9A-F-]{1,2})(?![\w])', cmt)) >= 4:
                    c['data'] += 1
        total[name] = c
    print(f'comment report: comments that quote {LEAK_RUN} or more instructions in a row (code again), per file')
    cols = (('quotes', 'quotes', 6), ('insns', 'insns', 6), ('short', '2-3 in a row', 12),
            ('all', 'instructions cited', 18), ('data', 'data lines restating >=4 values', 32))
    print(f'  {"file":<22}' + ''.join(f' {h:>{w}}' for _, h, w in cols))
    for name, c in list(total.items()) + [('total', {k: sum(c[k] for c in total.values()) for k, _, _ in cols})]:
        print(f'  {name:<22}' + ''.join(f' {c[k]:>{w}}' for k, _, w in cols))
    if a.list:
        for d in detail:
            print('  ' + d)


# ---- the default rendering against the assembler ---------------------------------------------------------------------
def assemble_rendered(view, items, work, tag):
    """Render each (addr, n) of view in the default form, assemble them all at their addresses -> [(addr, line, why)]
    of the lines that the vendored assembler refuses or encodes into other bytes."""
    asl, p2b, inc = asl_paths()
    os.makedirs(work, exist_ok=True)
    labs, body = {}, []
    for a, n in items:
        nn, mn, ops = mame_insn(view, a)
        for o in ops:
            for tok, val, dflt, br in o.slots:
                if br:
                    labs[dflt] = val & 0xffff
        body.append((a, n, render(Item('code', view.name, a, n), {view.name: view}, {})))
    head = ['\tcpu\t78310', '\tpage\t0', '\tinclude\t"reg78310.inc"'] + ['%s\tequ\t0%xh' % kv for kv in labs.items()]
    src = head + [x for a, n, line in body for x in ('\torg\t0%xh' % a, line)]
    asm, lst, pp, bn = (os.path.join(work, tag + e) for e in ('.asm', '.lst', '.p', '.bin'))
    with open(asm, 'w') as f:
        f.write('\n'.join(src) + '\n')
    r = subprocess.run([asl, '-q', '-L', '-i', inc, '-olist', lst, '-o', pp, asm], capture_output=True, text=True,
                       timeout=300)
    err = {int(m.group(1)) for m in re.finditer(r'\.asm\(([0-9]+)\)', r.stdout + r.stderr)}
    got = b''
    if os.path.exists(pp):
        subprocess.run([p2b, '-q', pp, bn, '-r', '$%x-$%x' % (view.base, view.base + len(view.data) - 1), '-l', '255'],
                       check=True, timeout=120)
        got = open(bn, 'rb').read()
    bad = []
    for k, (a, n, line) in enumerate(body):
        if len(head) + 2 * k + 2 in err:
            bad.append((a, line, 'the assembler refuses it'))
        elif got[a - view.base:a - view.base + n] != view.bytes(a, n):
            bad.append((a, line, 'assembles to other bytes'))
    if r.returncode and not err:
        raise Fault(f'render check {tag}: the assembler fails:\n{r.stdout}{r.stderr}')
    return bad


def synthetic_view(name, base, data):
    v = View.__new__(View)
    v.name, v.base, v.data, v._dis = name, base, bytes(data), None
    return v


def render_check(ann_dir, img_paths, work):
    """The default rendering assembles back to its bytes: (1) every instruction of the annotation (its code items,
    rendered without their overrides), (2) every PSW bit form 02 xx (synthetic bytes, none of them from an image)."""
    prof, files = load_ann(ann_dir)
    views = make_views(prof, load_images(prof, img_paths))
    bad, n = [], 0
    for v in views:
        items = [(it.addr, it.n) for name in out_files(prof) for it in files[name] if it.kind == 'code' and it.view == v]
        n += len(items)
        bad += [(f'{v}:{a:04X}',) + b[1:] for b in assemble_rendered(views[v], items, work, 'ann-' + v)
                for a in [b[0]]]
    data = bytearray()
    for b1 in range(256):
        data += bytes([0x02, b1, 0x10])
    sv = synthetic_view('L', 0x1000, data)
    items = []
    for k in range(256):
        a = 0x1000 + 3 * k
        nn, fl, txt = sv.dis()[a]
        if txt.split()[0] in fwsrc.BIT_INSNS:
            items.append((a, nn))
    n += len(items)
    bad += [(f'02 {(b[0] - 0x1000) // 3:02X}',) + b[1:] for b in assemble_rendered(sv, items, work, 'psw-bits')]
    return n, bad


def cmd_render_check(a):
    n, bad = render_check(a.ann, {'eprom': a.eprom, 'irom': a.irom}, os.path.join(a.work, 'render-check'))
    for ref, line, why in bad:
        print(f'render check: {ref}: {line.strip()!r}: {why}')
    if bad:
        raise Fault(f'render check: {len(bad)} of {n} default renderings do not assemble back to their bytes')
    print(f'render check: {n} instructions (the annotation\'s code items and the PSW bit forms 02 xx) render in the '
          'default form and assemble back to their bytes')


# ---- plants -----------------------------------------------------------------------------------------------------------
def cmd_plants(a):
    work = os.path.join(a.work, 'plants')
    if os.path.exists(work):
        shutil.rmtree(work)
    imgs = {'eprom': a.eprom, 'irom': a.irom}
    results = []

    def expect(label, fn, want):
        try:
            fn()
            got = 'no fault'
        except Fault as e:
            got = str(e)
        ok = re.search(want, got) is not None
        results.append(ok)
        print(f'plant {label}: {"caught" if ok else "NOT CAUGHT"}: {got.splitlines()[0][:150]}')

    def variant(tag, fname, edit):
        d = os.path.join(work, tag)
        shutil.copytree(a.ann, d)
        p = os.path.join(d, fname + '.ann')
        t = open(p, encoding='utf-8').read()
        t2 = edit(t)
        if t2 == t:
            raise SystemExit(f'plant {tag}: the edit found nothing to change')
        open(p, 'w', encoding='utf-8').write(t2)
        return d

    def sub(old, new):
        return lambda t: t.replace(old, new, 1)

    expect('wrong EPROM (v1.01)', lambda: generate_files(a.ann, {'eprom': a.v101, 'irom': a.irom}, []),
           r'image eprom: .* refused: sha256 .* is not D550-V1\.02\.bin')
    d = variant('op3', 'bank6.asm', sub('code B6:8006 4 op2={voice_partials_ptr}',
                                         'code B6:8006 4 op2={voice_partials_ptr} op3={voice_partials_ptr}'))
    expect('op3 on a two-operand instruction', lambda: generate_files(d, imgs, [], False),
           r'B6:8006: override op3: the instruction has 2 operand')
    d = variant('len', 'bank6.asm', lambda t: re.sub(r'code B6:8006 4 (op2=\{voice_partials_ptr\})\ncode B6:800A 1\n',
                                                      r'code B6:8006 5 \1\n', t, count=1))
    expect('LEN wrong', lambda: generate_files(d, imgs, [], False), r'B6:8006: LEN 5, the instruction there is 4 bytes')
    d = variant('gap', 'bank6.asm', sub('code B6:800A 1\n', ''))
    expect('coverage gap', lambda: generate_files(d, imgs, [], False), r'coverage: gap at B6:800A-800A')
    d = variant('overlap', 'bank6.asm', sub('code B6:800A 1\n', 'code B6:800A 1\ncode B6:800A 1\n'))
    expect('coverage overlap', lambda: generate_files(d, imgs, [], False), r'coverage: overlap at B6:800A')
    d = variant('value', 'bank6.asm', sub('code B6:8006 4 op2={voice_partials_ptr}', 'code B6:8006 4 op2={voice_partials_ptr_h}'))
    expect('override with another value', lambda: generate_files(d, imgs, [], False),
           r'B6:8006 op2: voice_partials_ptr_h = CDA5H in the original layout, the bytes hold CDA4H')
    # the leak check: an instruction as literal text, a number as an override
    def leak(d):
        bad = leak_faults(d, [])[0]
        if bad:
            raise Fault(' '.join(bad[0]))
    d = variant('leak-insn', 'bank6.asm', sub('code B6:800A 1\n', '|\txch\tA,R0\n'))
    expect('leak check: an instruction as text', lambda: leak(d),
           r"bank6.asm B6:800B/1 literal line that is no comment, label, equ or directive: 'xch\\tA,R0'")
    d = variant('leak-num', 'bank6.asm', sub('code B6:8006 4 op2={voice_partials_ptr}', 'code B6:8006 4 op2={0CDA4H}'))
    expect('leak check: a number as an override', lambda: leak(d),
           r'bank6.asm B6:8006 override op2 holds a number without a symbol')
    # the patch plants: a six-instruction routine copied as literal text, exactly and with a target renamed
    import fwann_test
    for tag, want in (('copy6', r'copy of L:[0-9A-F]{4}\.\.L:[0-9A-F]{4}: 6 lines'),
                      ('copy6b', r'match the original instructions L:[0-9A-F]{4}\.\.L:[0-9A-F]{4}')):
        tree = fwann_test.edited_tree(tag, os.path.join(work, tag + '-tree'))

        def mk(tree=tree, tag=tag):
            ns = argparse.Namespace(ann=a.ann, eprom=a.eprom, irom=a.irom, edited=tree, name=tag, base=None,
                                    o=os.path.join(work, tag + '.patch'), work=work)
            path, notes = cmd_make_patch(ns)
            raise Fault('\n'.join(notes) or 'no leak guard note')
        expect(f'patch copies a routine ({tag})', mk, want)
    # the leak guard's other copy forms: each refused, nothing written (fwann_test.leak_tree)
    L = make_views(load_ann(a.ann)[0], load_images(load_ann(a.ann)[0], imgs))['L']
    for tag, want in (('lk33', r'one line between may differ'),
                      ('lkdbcode', r'literal db / dw lines hold 8 or more bytes of an original image'),
                      ('lkdbtab', r'literal db / dw lines hold 8 or more bytes of an original image'),
                      ('lkcmt', r'comment lines written as instructions|a comment quotes')):
        tree = fwann_test.leak_tree(tag, os.path.join(work, tag + '-tree'), L.bytes)
        out = os.path.join(work, tag + '.patch')

        def mk(tree=tree, tag=tag, out=out):
            ns = argparse.Namespace(ann=a.ann, eprom=a.eprom, irom=a.irom, edited=tree, name=tag, base=None,
                                    o=out, work=work)
            cmd_make_patch(ns)
            raise Fault('the patch was written')
        expect(f'leak guard refuses ({tag})', mk, 'the leak guard refuses .*' + want)
        if os.path.exists(out):
            results.append(False)
            print(f'plant leak guard ({tag}): a patch was written although refused')
    # two patches on one base that touch one item
    pp = []
    for tag in ('touch1', 'touch2'):
        tree = fwann_test.edited_tree(tag, os.path.join(work, tag + '-tree'))
        ns = argparse.Namespace(ann=a.ann, eprom=a.eprom, irom=a.irom, edited=tree, name=tag, base=None,
                                o=os.path.join(work, tag + '.patch'), work=work)
        pp.append(cmd_make_patch(ns)[0])
    expect('two patches on one item', lambda: generate_files(a.ann, imgs, pp, False),
           r'patches touch1 and touch2 on one base both touch B6:8017: refused')
    # the rebase plants: rb1 (fwann_test.py) made against this annotation, A1 = a comment line added (a1b)
    rw = os.path.join(work, 'rebase')
    tree = fwann_test.edited_tree('rb1', os.path.join(rw, 'rb1-tree'))
    rb1 = cmd_make_patch(argparse.Namespace(ann=a.ann, eprom=a.eprom, irom=a.irom, edited=tree, name='rb1', base=None,
                                            o=os.path.join(rw, 'patches', 'rb1.patch'), work=rw))[0]
    a1b = fwann_test.make_ann(fwann_test.a1_tree('a1b', os.path.join(rw, 'a1b-tree'), rb1), os.path.join(rw, 'ann-a1b'),
                              os.path.join(rw, 'a1b-asm'))
    os.makedirs(os.path.join(rw, 'fake'))
    fake = os.path.join(rw, 'fake', 'rb1.patch')
    open(fake, 'w', encoding='utf-8').write(re.sub(r'^base annotation [0-9a-f]+$', 'base annotation ' + 'ab' * 32,
                                                   open(rb1, encoding='utf-8').read(), count=1, flags=re.M))
    expect('rebase: A0 not found', lambda: rebase([fake], a1b, imgs, os.path.join(rw, 'w1')),
           r'rebase rb1: A0 not found: the annotation abababababababab\.\.\. that the patch was made against is in no '
           r'commit of fw/ann')
    expect('rebase: an old annotation with another hash', lambda: rebase([rb1], a1b, imgs, os.path.join(rw, 'w2'),
                                                                        old_ann=a1b),
           r'rebase rb1: the old annotation \S+ has the hash [0-9a-f]{16}\.\.\., the patch was made against '
           r'[0-9a-f]{16}\.\.\.')
    d = variant('no-delay', 'main.asm', lambda t: t.replace('|delay_120:\n', '', 1).replace(' op1={delay_120}', ''))
    texts, prof = generate_files(d, imgs, [], False)[:2]      # an A1 as unbake writes it: its sources' hashes
    prof['sources'] = {n: sha(x) for n, x in texts.items()}
    with open(os.path.join(d, 'profile.json'), 'w') as f:
        json.dump(prof, f, indent=1, sort_keys=True)
        f.write('\n')
    expect('rebase: a symbol of the patch deleted in A1 without a rename',
           lambda: rebase([rb1], d, imgs, os.path.join(rw, 'w3'), old_ann=a.ann),
           r'rebase rb1: delay_120 \(used by the patch: main\.asm: .*\) is gone in A1 without a rename \(nothing new in A1 '
           r'has its value\)')
    # a rename by hand that names.map does not record: found by the value alone, refused unless accepted
    d = variant('ren-value', 'main.asm', lambda t: t.replace('|delay_120:\n', '|fwann_rb_hand:\n', 1)
                .replace(' op1={delay_120}', ' op1={fwann_rb_hand}'))
    texts, prof = generate_files(d, imgs, [], False)[:2]
    prof['sources'] = {n: sha(x) for n, x in texts.items()}
    with open(os.path.join(d, 'profile.json'), 'w') as f:
        json.dump(prof, f, indent=1, sort_keys=True)
        f.write('\n')
    expect('rebase: a rename found by the value alone',
           lambda: rebase([rb1], d, imgs, os.path.join(rw, 'w5'), old_ann=a.ann, out_dir=os.path.join(rw, 'o5')),
           r'rebase rb1: delay_120 \(used by the patch: main\.asm: .*\) is gone in A1 and fwann_rb_hand has its value, '
           r'but names\.map does not confirm the rename \(found by the value alone\): refused')
    expect('rebase: the same rename with --accept-rename',
           lambda: rebase([rb1], d, imgs, os.path.join(rw, 'w6'), old_ann=a.ann, out_dir=os.path.join(rw, 'o6'),
                          accept={'delay_120': 'fwann_rb_hand'}), r'^no fault$')
    expect('rebase: --accept-rename with another value',
           lambda: rebase([rb1], d, imgs, os.path.join(rw, 'w7'), old_ann=a.ann, out_dir=os.path.join(rw, 'o7'),
                          accept={'delay_120': 'delay_100'}),
           r'--accept-rename delay_120=delay_100: delay_100 is not a symbol new in A1')
    expect('rebase: a merge that drops a line of the patch', lambda: rebase([rb1], a1b, imgs, os.path.join(rw, 'w4'),
                                                                           old_ann=a.ann, drop=True),
           r"rebase rb1: the patch's change in main\.asm is not the same after the merge")
    n_ok = sum(results)
    print(f'plants: {n_ok} of {len(results)} caught with their diagnostic')
    if n_ok != len(results):
        raise Fault('a plant was not caught')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    ann = os.path.join(ROOT, 'fw', 'ann')
    work = os.path.join(ROOT, 'build', 'fw-ann')

    def images(p):
        p.add_argument('--eprom', required=True)
        p.add_argument('--irom', required=True)
        p.add_argument('--ann', default=ann)
        p.add_argument('--work', default=work)
    p = sp.add_parser('unbake')
    p.add_argument('--src', default=os.path.join(ROOT, 'fw', 'd550'))
    p.add_argument('--listing', default=os.path.join(ROOT, 'build', 'fw', 'd550.lst'))
    p.add_argument('-o', default=ann)
    p = sp.add_parser('generate')
    images(p)
    p.add_argument('--patch', action='append', default=[])
    p.add_argument('-o', default=os.path.join(work, 'src'))
    p.add_argument('--assemble', action='store_true')
    p = sp.add_parser('make-patch')
    images(p)
    p.add_argument('--edited', required=True)
    p.add_argument('--name', required=True)
    p.add_argument('--base')
    p.add_argument('-o')
    p.add_argument('--accept-copy', action='append', default=[], metavar='FILE:LABEL',
                   help='a run the leak guard reports that is not a copy (named in the patch)')
    p = sp.add_parser('check-patches')
    images(p)
    p.add_argument('dirs', nargs='+')
    p = sp.add_parser('leakcheck')
    p.add_argument('--ann', default=ann)
    p.add_argument('patches', nargs='*')
    p = sp.add_parser('comments')
    p.add_argument('--src', default=os.path.join(ROOT, 'fw', 'd550'))
    p.add_argument('--ann', default=ann)
    p.add_argument('--list', action='store_true')
    p = sp.add_parser('rebase')
    images(p)
    p.add_argument('patches', nargs='*')
    g = p.add_mutually_exclusive_group()
    g.add_argument('--old-ann')
    g.add_argument('--old-rev')
    p.add_argument('-o', help='write the rebased patches into this directory (default: in place)')
    p.add_argument('--accept-rename', action='append', default=[], metavar='OLD=NEW',
                   help='accept a rename that only the value shows (names.map does not record it)')
    p = sp.add_parser('render-check')
    images(p)
    p = sp.add_parser('plants')
    images(p)
    p.add_argument('--v101', required=True)
    a = ap.parse_args()
    try:
        {'unbake': cmd_unbake, 'generate': cmd_generate, 'make-patch': cmd_make_patch, 'check-patches': cmd_check_patches,
         'leakcheck': cmd_leakcheck, 'comments': cmd_comments, 'plants': cmd_plants,
         'render-check': cmd_render_check, 'rebase': cmd_rebase}[a.cmd](a)
    except Fault as e:
        sys.exit(f'fwann: {e}')


if __name__ == '__main__':
    main()
