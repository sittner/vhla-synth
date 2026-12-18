#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The public set's text check (make check-public-text, make check-public-fw; docs/split-map.md).

    pubscan.py check [--images] [--rest FILE] [--class C ...] [--path P ...] [--hits] [--examples N]
    pubscan.py selftest

The public set is every tracked path docs/split-map.txt sends to cpu, clone or both (model/tools/splitmap.py). Each
file is scanned line by line for five classes; a hit is printed `CLASS FOLDER PATH:LINE rule: text`, the summary
gives the count per class and folder.

  machine    the owner's machines and person: home paths (also flattened into a name, -home-USER-), a host's private
             folders, user@host and ssh targets (ssh:HOST:/dev/... with an upper-case placeholder is the form a tool
             documents, no hit), private-network addresses, a serial adapter's own name under /dev/serial/by-id or
             by-path, scratchpad and /tmp session paths; the hosts' and private folders' names (this machine's name,
             read at run time, and the private word list docs/public-text-words.txt, one pattern per line: never
             written here, the map keeps the list private; a public tree runs without it); the name and mail of the
             git user and the login outside a licence or author line (read from `git config` at run time)
  private    references to private places: briefs, history/ folders, docs/review/, the status pages, ext-storage, a path
             under assets/, roms/ or captures/ outside a need line (docs/checks.md "Inputs outside the public tree";
             also the SKIP line need.py prints), any other path the map sends private; the tools whose job is to tell
             private places from public ones (NEED_FILES: need.py, splitmap.py, livepaths.py, a tree's treedata.py) are exempt, and so is
             the section of docs/checks.md that documents the inputs' places (INPUT_DOC). Not private: a path into a
             fork (a third-party tree the public trees get as a submodule), the bare name of a file a
             generator writes from a public folder (generated_names: a private source may have the same names; a path
             into the private source still is a hit), a third-party program's own name (THIRD_PARTY: eprom-emu.py; our private
             copy's path still is a hit)
  shorthand  project shorthand: the evidence tags [D] / [O] / [F] / [M], session names (S1-S11, "session 12b"), "row 9c"
             and "9b's" (not "stage 1b's"), "question 9" / Q9, finding numbers ("cpu F3"), bench question sets (q58),
             "the owner", "the supervisor". The tags and the bench sets' names are kept where a legend defines them: a
             public file of the side cpu or clone is no hit for a tag letter or a set name its side's legend page
             defines (LEGENDS: one page per repository, a table row "| `[D]` | meaning |", "| `qN` | meaning |"; a file
             of the side both needs it in both pages). A tag with a date or "the owner" inside it is always a hit (rule
             tag-dated): the legend says what a mark means, not who set it when; a capture set's name in it
             (`2026-11-12/dac`) is no date. Names that only look like shorthand: the S-numbers of a file whose own
             vocabulary they are (OWN_S_FILES, a tree's own list), of a key-matrix
             line ("(S3, R0)") or a line naming S0, a Python attribute (`S2.CASES`); a bit Q15 in an expression; a
             numbered question of the public open-questions.md named with it ("`open-questions.md` question 1", "open
             question 1") or in that document (OWN_Q_FILES); "row 15" of a micro-program table (a mnemonic follows) or
             of a numbered table ("4.1 row 15"). Two rules for the history behind a line: date, a date used as a pointer
             (when a session ran, a version of a tool, "since", "fixed", "bench DATE", "[E: DATE]"), not a date that is
             part of a name (a capture set DATE/NAME, a file name, a string literal that is the date alone) or the date
             of a measurement ("measured / recorded / captured / taken / dumped / read / seen / heard" before it in the
             clause, "the run / captures / board gate / A/B / campaign / build / synthesis run / logs of DATE", a date
             field; "since / until / before /
             fixed DATE" stays a pointer); commit, a hex token git resolves to a commit of this repository (the public
             trees get fresh histories, so the hash points nowhere there)
  firmware   firmware content beyond the kept classes (with --images only: it needs the owner's images): a run of 4 or
             more instructions that is a run of the firmware's code (its source or the images' disassembly,
             16-bit numbers masked), and a run of 8 literal bytes (hex tokens, db / dw lines) found in an image;
             runs of 4 or more quoted instructions that match no firmware code are listed as `insn-run-unmatched`
             (the matcher could not settle whether they are copies); a run of 8 or more 16-bit hex words (rule
             words) or a comma list of 8 or more decimal numbers (rule decimals) whose bytes (or words, in either
             byte order) hold 8 bytes of an image, a counting or repeating run of words excepted
  data       factory data as files: by name (.syx, RAM and card images, flash readbacks, *_program.json) and,
             with --images, any public file that holds 32 bytes in a row of an image (gzip files unpacked)
  product    (files of the sides cpu and both only) a product, its maker or the other public repository named: the
             CPU repository is a generic µPD78312 core (PRODUCT_RULES). One section is exempt by design: ORIGIN, the
             CPU README's paragraph on where the core was started; a second mention anywhere is a hit.

--images reads the images, the data folder and the firmware source a tree names (model/tools/cpuroot.py tree_data;
the need line names them); without it the classes firmware and data's content rule are not run and say so. A hit listed in the rest file (`CLASS PATH RULE COUNT reason`,
docs/public-text-rest.txt) is allowed at exactly that count (a group split over several lines, one per later piece, at
the sum of their counts); the check fails on any other hit, on a listed hit that is gone or changed, and on an empty
public set. --path P (repeatable) scans only the public files at or under P and holds only the rest list's lines for
them. This file and the rest list are exempt from the scan (they hold the patterns and quote the hits they allow); its
self-test gives each rule a line it must find and one it must not, and each exception a line it must let pass beside one
that must still hit.
"""
import getpass
import gzip
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import splitmap                                              # noqa: E402
import cpuroot                                               # noqa: E402

# a tree's own entries (model/tools/cpuroot.py tree_data: PUBSCAN_*): its review units, the private folders of its
# hosts, the files whose S-numbers are their own vocabulary, the images and the source of the firmware class
_MORE = cpuroot.tree_data()


def _more(name, default):
    return getattr(_MORE, 'PUBSCAN_' + name, default) if _MORE else default

REST = os.path.join(ROOT, 'docs', 'public-text-rest.txt')
# the legend page of each repository side: what the evidence tags and the bench sets' names mean
LEGENDS = {'cpu': 'docs/upd78312/marks.md', 'clone': 'docs/marks.md'}
LEGEND_ROW = re.compile(r'^\|\s*`(?:\[([DOFM])[^`\]]*\]|(q)N[a-z]?)`\s*\|\s*[^|\s]')
WORDS = os.path.join(ROOT, 'docs', 'public-text-words.txt')      # private: the owner's host and folder names
CLASSES = ('machine', 'private', 'shorthand', 'firmware', 'data', 'product')
MAX_TEXT = 4_000_000
ME = os.path.relpath(os.path.abspath(__file__), ROOT)
REST_REL = os.path.relpath(REST, ROOT)

# ---- the rules: (class, name, pattern, a line it must find, a line it must not find) ------------------------------
# a licence or author line may carry the name and the mail
AUTHOR_LINE = re.compile(r'(?i)copyright|spdx|\bauthor|co-authored-by|licen[cs]e')
# a need line: the Makefile's NEED_ / N_ variables, a tool's need(...) call, and the SKIP line need.py prints
NEED_LINE = re.compile(r'\bNEED_|\bN_[A-Z0-9]+\s*[:?]?=|\bneed\(|\$\(N_[A-Z0-9]+\)|\bSKIP [\w-]+: needs\b')
# the tools whose job is to tell the private places from the public ones: they name them by design (the class
# private is no hit there): the need mechanism's table of where each private input comes from, the split map's
# reader (its rules and self-test place history/ folders and briefs; each public tree gets its own side's map, part
# D), the live-path derivation (the private folders it does not follow)
NEED_FILES = {'model/tools/need.py', 'model/tools/splitmap.py', 'model/tools/livepaths.py',
              'model/tools/treedata.py'}       # treedata.py: a superproject's entries for these tables
# the one page that documents the inputs' places (need.py's INPUTS): its section names them by design (the rules
# private-input and private-file are no hit there; the rest of the page is scanned as any page)
INPUT_DOC = ('docs/checks.md', '## Inputs outside the public tree')
# the class product, over the files of the sides cpu and both: the CPU repository names no product, no maker of one
# and not the repository that uses the core. (rule, pattern, a line it must find, a line it must not find)
PRODUCT_RULES = [
    ('product-name', r'(?i)(?<![a-z0-9])d-?(?:550|50)(?![0-9])', 'measured in a D-550 (d550emu)', 'the word at D500H'),
    ('maker', r'(?i)\broland\b', 'Roland\'s code', 'a rolling count'),
    ('instrument', r'(?i)\binstruments?\b', 'on the instrument', 'the instrumentation amplifier'),
    ('synthesizer', r'(?i)\bsynthesi[sz]ers?\b|\bsynths?\b', 'the chip sits in a synthesizer', 'the synthesis run'),
    ('sound-chip', r'(?i)\bla-?32\b', 'the LA32 writes', 'the constant LA320H'),
    ('repository', r'(?i)vhla', 'the repository vhla-synth', 'the vhdl78312 core'),
    ('clone', r"(?i)\bthe clone\b|(?<!side )\bclone(?:'s|\s+repositor(?:y|ies)|\s+tree)\b", "the clone's top level",
     "the side clone's repository"),
    ('maker-program', r"(?i)\bthe maker\b|\bmaker's\b", "the maker's program", 'a file maker'),
]
COMPILED_PRODUCT = [(n, re.compile(p)) for n, p, _, _ in PRODUCT_RULES]
# the one exception to the class product: the section "Origin" of the CPU repository's README (pub/cpu/README.md here,
# README.md in the CPU repository), which says where the core was started and where that project lives
ORIGIN = (('pub/cpu/README.md', 'README.md'), '## Origin')
# a date: YYYY-MM-DD or YYYY-MM, not part of a name (a capture set DATE/NAME, a file or folder name, a tag name)
DATE = r'(?<![\w./-])(?:19|20)\d\d-[01]\d(?:-[0-3]\d)?(?![\w/-]|\.\w)'
# the date of a measurement: "measured / recorded / captured / taken / dumped / read (out) / seen / heard" in the
# same clause before it, a measuring event named by it ("the run of DATE", "the captures of DATE", "the board gate
# of DATE", "the A/B of DATE", "the power-cut campaign of DATE", "the build / synthesis run of DATE", "the logs of
# DATE"), or a date field (`date: `, `"date": `). Every other
# date is a pointer (when a session ran, a version of a tool or a model, "since", "fixed", "bench DATE", "[E: DATE]").
DATE_FACT = re.compile(r'(?i)\b(?:measured|recorded|captured|taken|dumped|read(?: out)?(?!-)|seen|heard)\b[^.;:\[\]]{0,30}$'
                       r'|\b(?:runs?|captures?|(?:board )?gate|A/B|campaigns?|readbacks?|builds?|logs?'
                       r'|synthesis(?: runs?)?) of $'
                       r'|["\']?\bdate["\']?\s*[:=]\s*["\']?$')
# a pointer word right in front of the date makes it a pointer even in a measurement's clause ("measured defaults
# since DATE", "read back before DATE")
DATE_SINCE = re.compile(r'(?i)\b(?:since|until|till|before|fixed|decided)\s+(?:on\s+)?$')
# a commit hash candidate: 7-40 lower-case hex digits with a letter and a digit, standing alone; it is a hit only
# when git resolves it to a commit of this repository (the public trees get fresh histories)
COMMIT_TOKEN = r'(?<![\w./-])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}(?![\w-])'
# the rule session in two parts: the S-forms (S1-S11 of the plan) and the word form ("session 12b")
SESSION_S = re.compile(r'\b(?:by|in|from|since|after|before|of|for|until|and|session) S(?:[1-9]|1[01])\b(?!\.\w)'
                       r'|\(S(?:[1-9]|1[01])[,);]|\bS(?:[1-9]|1[01])(?:\'s\b| merged\b| `)')
SESSION_WORD = re.compile(r'\b[Ss]ession \d+[a-z]?\b')
# a line whose S-numbers are the line's own names, not sessions: a key-matrix scan line with its return line
# ("(S3, R0)", "S0 R2", "R5 of S3"), or a line naming S0 (the plan's sessions began at S1)
OWN_S_LINE = re.compile(r'\bS\d{1,2},? R\d\b|\bR\d of S\d{1,2}\b|\bS0\b')
# a line whose Q-numbers are transistors of the schematic ("the LEDs' transistors Q5, Q7, Q6"), not questions
OWN_Q_LINE = re.compile(r'\btransistors? Q\d')
# files whose S-numbers are their own vocabulary (the S-forms are no hit there; "session N" still is)
OWN_S_FILES = dict(_more('OWN_S_FILES', {}))
# files whose numbered questions are their own (the rule question is no hit there)
OWN_Q_FILES = {
    'docs/upd78312/open-questions.md': 'the document\'s own numbered questions (section 3)',
}
# third-party programs whose name is theirs, not a pointer at our private copy (a bare name; a path still hits)
THIRD_PARTY = {
    'eprom-emu.py': 'the EPROM emulator\'s loader script, as its vendor ships it',
}
RULES = [
    ('machine', 'home-path', r'/home/[A-Za-z_][\w.-]*', 'cd /home/alice/src/proj', 'the /homework folder'),
    ('machine', 'host-folder', r'(?<![\w/~.])~/(?:' + '|'.join(('jobs', 'hostjobs', 'bl-', 'ext-storage', 'source')
                                                         + tuple(_more('HOST_FOLDERS', ()))) + r')[\w.-]*',
     'rsync main to ~/jobs', 'a file in ~/.cache'),
    ('machine', 'user-path', r'(?<![\w-])-home-[a-z_][\w.]*-|/Users/[A-Za-z_][\w.-]*|\b[A-Za-z]:\\Users\\',
     'in ~/.claude/projects/-home-alice-src-proj/', 'the -home-dir option'),
    ('machine', 'user-at-host', r'(?<![\w.@-])[a-z_][\w-]*@\d{1,3}(?:\.\d{1,3}){3}\b'
     r'|\b(?:ssh|scp|rsync)\b[^\n]*?[\s`\'"][a-z_][\w-]*@[a-z][\w.-]*', 'ssh alice@bench make',
     "EXTRA = {'pcm@early': 1}"),
    ('machine', 'ssh-port', r'\bssh:(?![A-Z_]+:)[\w.@-]+:', 'BOARD_PORT=ssh:bench:/dev/ttyUSB0',
     'port = ssh:HOST:/dev/...'),
    ('machine', 'bench-device', r'/dev/serial/by-(?:id|path)/[\w:.@+-]{4,}',
     '--port /dev/serial/by-id/usb-Prolific_Technology_Inc-if00-port0', 'better: its /dev/serial/by-path name'),
    ('machine', 'private-ip', r'(?<![\d.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])'
     r'(?:\.\d{1,3}){2})(?![\d.]*\d)', 'the Pi at 10.0.1.9', 'section 10.2.3 of the manual'),
    ('machine', 'session-path', r'/tmp/claude[\w./-]*|\bscratchpad\b', 'see /tmp/claude-1000/s/x/a.txt',
     'write /tmp/out.txt'),
    ('private', 'brief', r'brief-[\w.-]*\.md|\bdocs/brief-', 'as docs/brief-fix-common.md says',
     'in brief, the chip'),
    ('private', 'history', r'(?<![\w-])history/', 't/flash/history/2026-12-09.md', 'the history of the chip'),
    ('private', 'review', r'\bdocs/review\b|\breview/(?:' + '|'.join(('plan', 'README', 'cpu') + tuple(_more('REVIEW_UNITS', ())))
     + r')\.md', 'docs/review/plan.md section 3', 'a review of the code'),
    ('private', 'status-page', r'\b(?:status|status-log|project_notes|firmware-bench-list)\.md\b|\bassessment-[\d-]+\.md'
     r'|\bchecks-review-[\d-]+\.md|\bab-\d{4}-\d\d-\d\d\.md', 'docs/status.md says', 'the status register'),
    ('private', 'ext-storage', r'\bext-storage\b', 'logs in ext-storage/baseline/', 'external storage'),
    ('private', 'private-input', r'(?<![\w/.-])(?:assets|roms|captures)/[\w./*{}-]*',
     'open("roms/firmware/x.bin")', 'the roms of the chip'),
    # a date followed by "/" is a capture set's name (DATE/NAME, docs/marks.md "Capture sets"): no hit
    ('shorthand', 'tag-dated', r'\[[DOFM][ :][^\]\n]{0,60}?(?:\b(?:19|20)\d\d-\d\d(?:-\d\d)?(?![\d/-])|\b[Tt]he owner\b)'
     r'[^\]\n]{0,60}\]', 'decided [D 2026-12-05: the owner]', 'seen [D: the capture set 2026-11-12/dac, 8 records]'),
    ('shorthand', 'tag', r'\[[DOF](?:[ :][^\]\n]{0,60})?\]', 'measured [D 2026-11-28]', 'x = a[0] + b[DE]'),
    ('shorthand', 'tag-M', r'\[M(?:[ :][^\]\n]{0,60})?\]', 'the manual [M p.35]', 'the mode [MS]'),
    # S-forms (SESSION_S) and the word form (SESSION_WORD); a Python attribute (`S2.CASES`) is no session
    ('shorthand', 'session', r'\b(?:by|in|from|since|after|before|of|for|until|and|session) S(?:[1-9]|1[01])\b(?!\.\w)'
     r'|\(S(?:[1-9]|1[01])[,);]|\bS(?:[1-9]|1[01])(?:\'s\b| merged\b| `)|\b[Ss]ession \d+[a-z]?\b',
     'deleted by S7', 'for f in S2.CASES[name]:'),
    # "row 15" of a micro-program table (a mnemonic follows) or of a document's numbered table ("4.1 row 15") is no
    # plan row; a bare plan row or session in the possessive ("9b's runs", "7b's rule") is one, a build stage
    # ("stage 1b's image") is not
    ('shorthand', 'row', r'\brows? \d+[a-z]\b|(?<!\d\.\d )(?<!\d\.\d\d )\brow ?15\b(?! [A-Z][A-Z0-9]{1,5}\b)'
     r"|(?<![\w.-])(?<![Ss]tage )\d{1,2}[a-z]'s\b",
     'row 9c on the board', '| row 15 CALLT [S] | 32: E0 E1 E2 E3 |'),
    # Q15 as an operand of an expression ("| Q15)") is a bit, not a question; a numbered question of the public
    # document open-questions.md named with it ("`open-questions.md` question 1", "open question 1") is a pointer a
    # reader can follow (in that document itself: OWN_Q_FILES)
    ('shorthand', 'question', r'(?<!open-questions\.md` )(?<!open-questions\.md`, )(?<!\bopen )\b[Qq]uestion \d+\b'
     r'|(?<=[\s(*])(?<!\| )Q\d{1,2}(?=\*{0,2}[):,]|\s+of\b)',
     'the owner\'s question 9', '-- (TB << 1 | Q15) - TA'),
    ('shorthand', 'finding', r'\b(?:' + '|'.join(('cpu',) + tuple(_more('REVIEW_UNITS', ()))) + r') F\d{1,2}\b',
     'as cpu F3 found', 'cpu F000-F007'),
    ('shorthand', 'bench-set', r'(?<![\w/.-])q\d{1,3}[a-z]?\b(?![_.])', 'the record q31 tests 41', 'file q31_sel.json'),
    ('shorthand', 'owner', r'\b[Tt]he owner\b', 'the owner\'s word', 'owners of a board'),
    ('shorthand', 'supervisor', r'\b[Tt]he supervisor\b', 'the supervisor merges', 'a supervisory circuit'),
    # a date used as a pointer (DATE_FACT below takes out the dates of a measurement); a date that is part of a name
    # (a capture set `2026-11-12/dac`, a file `ab_2026-12-07.json`, `audit-2026-12.md`) is no hit
    ('shorthand', 'date', DATE, 'fixed since 2026-12-03', 'the capture set 2026-11-12/dac'),
    # a token that names a commit of this repository's history (resolved by git at run time: COMMIT_TOKEN, commits())
    ('shorthand', 'commit', COMMIT_TOKEN, 'the core document at 976f0aa',
     'sha256 2a031796ea4e81fbcde92611c21a24483d5ea617cb10ccfa1c255e9d6b7ade46'),
]
DATA_NAMES = [
    ('data', 'syx', r'\.syx$', 't/bank-00.syx', 't/syx.py'),
    ('data', 'ram-image', r'\.(?:nvram|card)$', 't/a.nvram', 't/a.keys'),
    ('data', 'flash-readback', r'(?:^|/)testdata/|\.(?:store|ring|s\d{4})(?:\.gz)?$', 't/testdata/a/base.store.gz',
     't/tools/store.py'),
    ('data', 'program-json', r'_program\.json$', 't/t5_program.json', 't/program.py'),
]
COMPILED = [(c, n, re.compile(p)) for c, n, p, _, _ in RULES]
COMPILED_NAMES = [(c, n, re.compile(p)) for c, n, p, _, _ in DATA_NAMES]
COMPILED_BY_NAME = {n: rx for _, n, rx in COMPILED}


def person_rules():
    """The git user's name and mail, the login (from the environment, never written in a file)."""
    out = []
    for key in ('user.name', 'user.email'):
        try:
            v = subprocess.run(['git', 'config', key], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        except OSError:
            v = ''
        if v:
            out.append(v)
            if key == 'user.name':
                out += [w for w in v.split() if len(w) > 3]
    try:
        out.append(getpass.getuser())
    except Exception:
        pass
    words = sorted({w for w in out if w and w.lower() not in ('root', 'user', 'claude')}, key=len, reverse=True)
    return re.compile(r'(?i)(?<![\w.-])(?:' + '|'.join(map(re.escape, words)) + r')(?![\w-])') if words else None


def host_rules(words=WORDS):
    """This machine's name (read at run time) and the private word list (one pattern per line, `#` a comment; absent
    in a public tree): the rule host-name. Never written in a public file."""
    pats = []
    try:
        import socket
        h = socket.gethostname().split('.')[0]
        if h and h.lower() not in ('localhost', 'debian', 'ubuntu'):
            pats.append(r'(?<![\w.-])' + re.escape(h) + r'(?![\w-])')
    except OSError:
        pass
    if os.path.exists(words):
        for ln in open(words, encoding='utf-8'):
            t = ln.strip()
            if t and not t.startswith('#'):
                pats.append(t)
    return re.compile('|'.join('(?:%s)' % q for q in pats)) if pats else None


# ---- the scan --------------------------------------------------------------------------------------------------------
def folder(p):
    parts = p.split('/')
    return '/'.join(parts[:2]) if len(parts) > 2 else parts[0]


def read(p):
    try:
        b = open(os.path.join(ROOT, p), 'rb').read()
    except OSError:
        return None, None
    if p.endswith('.gz'):
        try:
            b = gzip.decompress(b)
        except OSError:
            pass
    if b'\0' in b[:8192] or len(b) > MAX_TEXT:
        return b, None
    try:
        return b, b.decode('utf-8')
    except UnicodeDecodeError:
        return b, None


class PrivateNames:
    """Tokens of a line that name a path the map sends private (resolved from the tree's root or the file's folder)."""
    TOK = re.compile(r'[\w.-]+(?:/[\w.-]+)+|[\w-]+\.(?:md|py|txt|json|asm|vhd|tex|sh|cpp|h|c)\b')

    def __init__(self, private_paths, all_paths, generated=()):
        """private_paths: what the map sends private (a fork's paths are not in it: a third-party tree reaches the
        public trees as a submodule); generated: the file names `fwann.py generate` writes from the public annotation
        (fw/ann/X.ann -> X), public as bare names though the private source has files of the same names."""
        self.priv = set(private_paths)
        self.pub = set(all_paths) - self.priv
        self.public_names = set(generated) | set(THIRD_PARTY)
        self.priv_dirs = set()
        pub_dirs = set()
        for p in self.pub:
            d = os.path.dirname(p)
            while d:
                pub_dirs.add(d)
                d = os.path.dirname(d)
        for p in self.priv:
            d = os.path.dirname(p)
            while d and d not in pub_dirs:
                self.priv_dirs.add(d)
                d = os.path.dirname(d)
        self.by_base = {}
        for p in all_paths:
            self.by_base.setdefault(os.path.basename(p), set()).add(p)

    def hits(self, path, line):
        out = []
        for m in self.TOK.finditer(line):
            t = m.group(0).rstrip('.')
            if '/' in t:
                for base in ('', os.path.dirname(path)):
                    q = os.path.normpath(os.path.join(base, t))
                    if q in self.priv or q in self.priv_dirs:
                        out.append(t)
                        break
                    if q in self.pub:
                        break
            elif t not in self.public_names:
                cand = self.by_base.get(t, set())
                if cand and cand <= self.priv:
                    out.append(t)
        return out


def generated_names(paths):
    """the file names `fwann.py generate` writes: one per annotation file fw/ann/X.ann"""
    return {os.path.basename(p)[:-4] for p in paths if p.startswith('fw/ann/') and p.endswith('.ann')}


def commits(tokens, root=ROOT):
    """the tokens git resolves to a commit of this repository (one `git cat-file --batch-check` for all)"""
    tokens = sorted(set(tokens))
    if not tokens:
        return set()
    try:
        r = subprocess.run(['git', 'cat-file', '--batch-check'], cwd=root, capture_output=True, text=True,
                           input=''.join(t + '^{commit}\n' for t in tokens))
    except OSError:
        return set()
    out = r.stdout.split('\n')
    return {t for t, o in zip(tokens, out) if o and not o.endswith(('missing', 'ambiguous'))}


def legend_keys(text):
    """The marks a legend page defines: the tag letters (D, O, F, M) of its rows "| `[D]` | ..." and `q` for a row
    "| `qN` | ..." (the bench sets' names)."""
    keys = set()
    for ln in text.split('\n'):
        m = LEGEND_ROW.match(ln)
        if m:
            keys.add(m.group(1) or m.group(2))
    return keys


def legends(root=ROOT):
    """{side: the keys its legend page defines}; a side whose page is absent defines nothing"""
    out = {}
    for side, p in LEGENDS.items():
        f = os.path.join(root, p)
        out[side] = legend_keys(open(f, encoding='utf-8').read()) if os.path.exists(f) else set()
    return out


def defined_for(side, legs):
    """the keys a file of this side may use without a hit (a file of the side both: what both pages define)"""
    if side == 'both':
        return set.intersection(*legs.values()) if legs else set()
    return legs.get(side, set())


def kept(n, line, defined):
    """True when every tag (rule tag / tag-M) or set name (bench-set) of the line is one the legend defines"""
    if not defined:
        return False
    if n == 'bench-set':
        return 'q' in defined
    rx = COMPILED_BY_NAME[n]
    return all(m.group(0)[1] in defined for m in rx.finditer(line))


def own_s(path, line):
    """True when the line's S-numbers are its own names (OWN_S_LINE) or its file's vocabulary (OWN_S_FILES)"""
    return bool(OWN_S_LINE.search(line)) or any(path == f or (f.endswith('/') and path.startswith(f))
                                                for f in OWN_S_FILES)


def date_pointer(line):
    """True when a date of the line is a pointer: not part of a name (DATE; a string literal that is the date alone,
    a capture set's folder in a path join), not the date of a measurement (DATE_FACT)"""
    for m in COMPILED_BY_NAME['date'].finditer(line):
        q = line[m.start() - 1:m.start()]
        if q and q in '\'"' and line[m.end():m.end() + 1] == q:
            continue
        if not DATE_FACT.search(line[:m.start()]) or DATE_SINCE.search(line[:m.start()]):
            return True
    return False


def scan_text(path, text, person, privnames, hosts=None, defined=None, known_commits=None, product=False):
    """the hits of one file's text; known_commits: the tokens that name a commit (commits()), None = rule off;
    product: the class product is scanned (a file of the side cpu or both)"""
    hits = []
    in_doc = in_origin = False
    for no, line in enumerate(text.split('\n'), 1):
        if len(line) > 4000:
            line = line[:4000]
        if path == INPUT_DOC[0] and line.startswith('## '):
            in_doc = line.startswith(INPUT_DOC[1])
        if path in ORIGIN[0] and line.startswith('## '):
            in_origin = line.rstrip() == ORIGIN[1]
        if product and not in_origin:
            for n, rx in COMPILED_PRODUCT:
                if rx.search(line):
                    hits.append(('product', n, no, line))
        for c, n, rx in COMPILED:
            m = rx.search(line)
            if not m:
                continue
            if n in ('tag', 'tag-M', 'bench-set') and kept(n, line, defined):
                continue
            if n == 'private-input' and (NEED_LINE.search(line) or in_doc):
                continue
            if c == 'private' and path in NEED_FILES:
                continue
            if n == 'session' and own_s(path, line) and not SESSION_WORD.search(line):
                continue
            if n == 'question' and (path in OWN_Q_FILES or (OWN_Q_LINE.search(line)
                                                            and not re.search(r'\b[Qq]uestion \d', line))):
                continue
            if n == 'date' and not date_pointer(line):
                continue
            if n == 'commit' and not (known_commits and any(t.group(0) in known_commits for t in rx.finditer(line))):
                continue
            hits.append((c, n, no, line))                            # one hit per rule and line
        if hosts and hosts.search(line):
            hits.append(('machine', 'host-name', no, line))
        if person:
            m = person.search(line)
            if m and not AUTHOR_LINE.search(line):
                hits.append(('machine', 'person', no, line))
        if privnames and path not in NEED_FILES and not NEED_LINE.search(line) and not in_doc:
            names = privnames.hits(path, line)
            if names:
                hits.append(('private', 'private-file', no, line))
    return hits


# ---- the firmware and data classes (the owner's images) ----------------------------------------------------------------
# the images, the data folder and the firmware source a tree's --images run reads (PUBSCAN_IMAGES / _SYSEX / _SOURCE);
# a tree without them has no firmware class to run
IMAGES = list(_more('IMAGES', []))
SYSEX = _more('SYSEX', None)
SOURCE = _more('SOURCE', None)
LEAK_RUN = 4
LEAK_DATA = 8
DATA_RUN = 32


def need_images():
    if not IMAGES or not SYSEX or not SOURCE:
        return ['the firmware class\'s images and source (this tree names none: model/tools/cpuroot.py tree_data)']
    miss = [p for p in IMAGES + [SYSEX, SOURCE] if not os.path.exists(os.path.join(ROOT, p))]
    return miss


def norm_insn(mn, ops):
    """An instruction in one spelling: upper case, no blanks in the operands, numbers in hex, 16-bit numbers masked."""
    def num(m):
        t = m.group(0)
        try:
            if t.lower().startswith('0x'):
                v = int(t[2:], 16)
            elif t[-1] in 'hH':
                v = int(t[:-1], 16)
            else:
                v = int(t)
        except ValueError:
            return t
        return 'N' if v > 0xff else '%XH' % v
    ops = re.sub(r'\s+', '', ops.upper())
    ops = re.sub(r'(?<![\w])(?:0X[0-9A-F]+|[0-9][0-9A-F]*H|[0-9]+)(?![\w])', num, ops)
    return mn.upper() + ' ' + ops


class Firmware:
    def __init__(self):
        import fwann
        self.fwann = fwann
        self.mn = fwann.mnemonics()
        self.images = [open(os.path.join(ROOT, p), 'rb').read() for p in IMAGES]
        for f in sorted(os.listdir(os.path.join(ROOT, SYSEX))):
            if f.endswith('.syx'):
                self.images.append(open(os.path.join(ROOT, SYSEX, f), 'rb').read())
        self.keys = set()
        for img in self.images:
            for i in range(len(img) - LEAK_DATA + 1):
                self.keys.add(img[i:i + LEAK_DATA])
        self.grams = set()
        for p in sorted(os.listdir(os.path.join(ROOT, SOURCE))):
            if p.endswith('.asm'):
                self.add_seq(self.asm_insns(open(os.path.join(ROOT, SOURCE, p), encoding='utf-8',
                                                errors='replace').read()))
        import fwtrace
        for img, base in ((self.images[0], 0), (self.images[1], 0), (self.images[2], 0), (self.images[3], 0)):
            tab = {}
            for start in range(0, len(img), 0x8000):
                part = fwtrace.disasm(img[start:start + 0x8000], start)
                tab.update(part)
            for a in tab:
                seq, x = [], a
                while len(seq) < LEAK_RUN and x in tab:
                    n, _, txt = tab[x]
                    w = txt.split(None, 1)
                    if w[0] == 'DB':
                        break
                    seq.append(norm_insn(w[0], w[1] if len(w) > 1 else ''))
                    x += n
                if len(seq) == LEAK_RUN:
                    self.grams.add(tuple(seq))

    def add_seq(self, seq):
        for i in range(len(seq) - LEAK_RUN + 1):
            self.grams.add(tuple(s for _, s in seq[i:i + LEAK_RUN]))

    def asm_insns(self, text):
        """[(line, normalised instruction)] of the code lines of a 78K/3 source"""
        out = []
        for no, ln in enumerate(text.split('\n'), 1):
            code = ln.split(';', 1)[0]
            m = re.match(r'^(?:[A-Za-z_]\w*:)?\s+([A-Za-z][A-Za-z0-9]*)(?:\s+(.*))?$', code)
            if m and m.group(1).upper() in self.mn:
                out.append((no, norm_insn(m.group(1), m.group(2) or '')))
        return out

    def is_copy(self, seq):
        return any(tuple(seq[i:i + LEAK_RUN]) in self.grams for i in range(len(seq) - LEAK_RUN + 1))

    def copied_runs(self, seq):
        """[(i, j)]: the stretches seq[i..j] made of windows of LEAK_RUN instructions found in the firmware's code"""
        out = []
        for i in range(len(seq) - LEAK_RUN + 1):
            g = tuple(seq[i:i + LEAK_RUN])
            if g in self.grams and len(set(g)) > 1:               # NOP NOP NOP NOP is no copy
                if out and i <= out[-1][1]:
                    out[-1] = (out[-1][0], i + LEAK_RUN - 1)
                else:
                    out.append((i, i + LEAK_RUN - 1))
        return out

    @staticmethod
    def plain(w):
        """a window that is no table: one value, a counting or doubling run, or printable text (the kept texts)"""
        d = {(w[k + 1] - w[k]) & 0xff for k in range(len(w) - 1)}
        r = {w[k + 1] / w[k] for k in range(len(w) - 1) if w[k]}
        return (len(set(w)) == 1 or len(d) == 1 or d <= {1, 2} or (r == {2.0} and 0 not in w)
                or all(32 <= c < 127 for c in w))

    def bytes_in_image(self, data, distinct=0, skip=None):
        """the first window of LEAK_DATA bytes that is in an image and no plain run (distinct: at least this many
        different values in it; skip: the byte offsets whose window starts a plain run of words)"""
        for i in range(len(data) - LEAK_DATA + 1):
            w = bytes(data[i:i + LEAK_DATA])
            if skip and i in skip:
                continue
            if len(set(w)) >= distinct and not self.plain(w) and w in self.keys:
                return w
        return None

    @staticmethod
    def plain_values(vals):
        """the byte offsets of the windows that are words counting or repeating (a list of test numbers, a run of
        addresses): no table. An even offset 2k holds the words k .. k+3, an odd one 2k+1 the whole words k+1 .. k+3
        (and half of the words beside them)"""
        def counts(a, b):
            return b <= len(vals) and {vals[j + 1] - vals[j] for j in range(a, b - 1)} <= {0, 1, 2}
        n = LEAK_DATA // 2
        out = set()
        for k in range(len(vals)):
            if counts(k, k + n):
                out.add(2 * k)
            if counts(k + 1, k + n):
                out.add(2 * k + 1)
        return out

    HEXRUN = re.compile(r'(?<![\w#$])((?:0x)?[0-9A-Fa-f]{2}H?)((?:(?:\s*,\s*|[ \t]+)(?:0x)?[0-9A-Fa-f]{2}H?){7,})(?![\w])')
    # 8 or more 16-bit hex words (a word table); 8 or more decimal numbers in a comma list (a table in decimal)
    HEX16RUN = re.compile(r'(?<![\w#$])(?:0x)?[0-9A-Fa-f]{4}H?(?:(?:\s*,\s*|[ \t]+)(?:0x)?[0-9A-Fa-f]{4}H?){7,}(?![\w])')
    DECRUN = re.compile(r'(?<![\w.#$-])\d{1,5}(?:\s*,\s*\d{1,5}){7,}(?![\w.])')

    @staticmethod
    def as_bytes(vals):
        """the byte strings a list of numbers can stand for: the bytes (all below 256), else the words in either
        byte order (all below 65536)"""
        if max(vals) < 256:
            return [bytes(vals)]
        if max(vals) < 65536:
            return [b''.join(v.to_bytes(2, o) for v in vals) for o in ('little', 'big')]
        return []

    def word_hits(self, no, ln):
        """the hex word runs and the decimal lists of a line found in an image (rules words, decimals)"""
        hits = []
        for rule, rx, base in (('words', self.HEX16RUN, 16), ('decimals', self.DECRUN, 10)):
            for m in rx.finditer(ln):
                toks = re.findall(r'(?:0x)?([0-9A-Fa-f]{4})H?' if base == 16 else r'\d+', m.group(0))
                vals = [int(t, base) for t in toks]
                for data in self.as_bytes(vals):
                    w = self.bytes_in_image(data, 3, self.plain_values(vals) if max(vals) > 255 else None)
                    if w:
                        hits.append(('firmware', rule, no, f'{len(vals)} numbers hold {w.hex(" ")} of an image: '
                                     + ln.strip()[:80]))
                        break
        return hits

    def scan(self, path, text):
        hits = []
        lines = text.split('\n')
        # (1) instruction runs: the code of a 78K/3 source; the quotes of every text (prose, comments)
        if path.endswith(('.asm', '.inc')):
            seq = self.asm_insns(text)
            run = []
            for no, s in seq + [(None, None)]:
                if run and (no is None or no - run[-1][0] > 3):
                    for i, j in self.copied_runs([s_ for _, s_ in run]):
                        hits.append(('firmware', 'insn-copy', run[i][0], f'lines {run[i][0]}-{run[j][0]}: '
                                     f'{j - i + 1} instructions as in the firmware\'s code: '
                                     + '; '.join(s_ for _, s_ in run[i:i + 4])))
                    run = []
                if no is not None:
                    run.append((no, s))
        starts = [0]
        for ln in lines:
            starts.append(starts[-1] + len(ln) + 1)
        ms = self.fwann.insn_mentions(text, self.mn)
        runs, cur = [], []
        for s, e in ms:
            if cur and re.fullmatch(self.fwann.RE_SEP, text[cur[-1][1]:s]):
                cur.append((s, e))
            else:
                if cur:
                    runs.append(cur)
                cur = [(s, e)]
        if cur:
            runs.append(cur)
        import bisect
        for r in runs:
            if len(r) < LEAK_RUN:
                continue
            seq = []
            for s, e in r:
                w = text[s:e].strip('`').split(None, 1)
                seq.append(norm_insn(w[0], w[1] if len(w) > 1 else ''))
            no = bisect.bisect_right(starts, r[0][0])
            what = f'{len(r)} quoted instructions: ' + '; '.join(seq[:6])
            hits.append(('firmware', 'insn-quote-copy' if self.is_copy(seq) else 'insn-run-unmatched', no, what))
        # (2) literal bytes: hex token runs, db / dw lines
        for no, ln in enumerate(lines, 1):
            for m in self.HEXRUN.finditer(ln):
                toks = re.findall(r'(?:0x)?([0-9A-Fa-f]{2})H?', m.group(0))
                if toks[0].upper() == 'F0' and len(toks) > 1 and toks[1] == '41':
                    toks = toks[8:]          # a SysEx message of manufacturer ID 41H: its header and address are the MIDI interface
                w = self.bytes_in_image(bytes(int(t, 16) for t in toks))
                if w:
                    hits.append(('firmware', 'bytes', no, f'{len(toks)} hex bytes hold {w.hex(" ")} of an image: '
                                 + ln.strip()[:80]))
            hits += self.word_hits(no, ln)
        if path.endswith(('.asm', '.inc')):
            data, start = bytearray(), None
            for no, ln in enumerate(lines + [''], 1):
                b = self.fwann.data_bytes(ln) if ln.strip() else None
                if b is not None:
                    start = start or no
                    data += b
                    continue
                if ln.strip().startswith(';') or not ln.strip():
                    continue
                if start and len(data) >= LEAK_DATA:
                    w = self.bytes_in_image(data)
                    if w:
                        hits.append(('firmware', 'db-bytes', start, f'db / dw lines from {start}: {len(data)} bytes '
                                     f'hold {w.hex(" ")} of an image'))
                data, start = bytearray(), None
        return hits

    def data_run(self, raw):
        """32 bytes in a row of an image in a file's bytes (tried at every 8th offset)"""
        for i in range(0, len(raw) - DATA_RUN + 1, LEAK_DATA):
            w = raw[i:i + LEAK_DATA]
            if len(set(w)) > 2 and w in self.keys:
                win = raw[i:i + DATA_RUN]
                if len(set(win)) > 4 and not self.plain(win) and any(win in img for img in self.images):
                    return i, win
        return None


# ---- the rest list, the report --------------------------------------------------------------------------------------
def load_rest(path):
    rest = {}
    if not os.path.exists(path):
        return rest
    for ln in open(path, encoding='utf-8'):
        s = ln.strip()
        if not s or s.startswith('#'):
            continue
        f = s.split(None, 4)
        # one (class, file, rule) may stand on several lines, one per later piece that clears its part: the counts add
        k, n, why = (f[0], f[1], f[2]), int(f[3]), f[4] if len(f) > 4 else ''
        if k in rest:
            n, why = rest[k][0] + n, rest[k][1] + '; ' + why
        rest[k] = (n, why)
    return rest


def check(args):
    images = '--images' in args
    hits_out = '--hits' in args
    classes = [a for i, a in enumerate(args) if i and args[i - 1] == '--class'] or list(CLASSES)
    nex = int(args[args.index('--examples') + 1]) if '--examples' in args else 3
    rest_path = args[args.index('--rest') + 1] if '--rest' in args else REST
    rules = splitmap.load(splitmap.MAP)
    paths = splitmap.tracked()
    got, faults, _ = splitmap.place(rules, paths)
    if faults:
        print(f'check-public-text: FAIL: the split map does not place every path ({len(faults)}; make check-split-map)')
        return 1
    public = [p for p in splitmap.side_of(got, 'public') if p not in (ME, REST_REL)]
    private = splitmap.side_of(got, 'private')
    if not public:
        print('check-public-text: FAIL: the public set is empty')
        return 1
    only = [os.path.normpath(a) for i, a in enumerate(args) if i and args[i - 1] == '--path']
    if only:
        public = [p for p in public if any(p == o or p.startswith(o + '/') for o in only)]
        if not public:
            print('check-public-text: FAIL: no public file under ' + ', '.join(only))
            return 1
    person = person_rules()
    hosts = host_rules()
    privnames = PrivateNames(private, paths, generated_names(paths))
    texts = {p: read(p) for p in public}
    rx_commit = COMPILED_BY_NAME['commit']
    known = commits(m.group(0) for raw, text in texts.values() if text for m in rx_commit.finditer(text))
    legs = legends()
    fw = None
    if images and ('firmware' in classes or 'data' in classes):
        miss = need_images()
        if miss:
            print('SKIP firmware / data content: needs ' + ', '.join(miss) + ' (the owner\'s images, not in git)')
            return 77
        fw = Firmware()
    elif 'firmware' in classes:
        print('NOT RUN firmware, data (content): they need the owner\'s images (--images, make check-public-fw)')
    allh = []
    for p in public:
        raw, text = texts[p]
        if raw is None:
            continue
        h = []
        if text is not None:
            h += scan_text(p, text, person, privnames, hosts, defined_for(got[p].side, legs), known,
                           product=got[p].side in ('cpu', 'both'))
            if fw:
                h += fw.scan(p, text)
        for c, n, rx in COMPILED_NAMES:
            if rx.search(p):
                h.append((c, n, 0, 'by name'))
        if fw and raw:
            d = fw.data_run(raw)
            if d:
                h.append(('data', 'image-bytes', 0, f'bytes {d[0]}..: {d[1][:12].hex(" ")} ... are in an image'))
        allh += [(c, n, p, no, t) for c, n, no, t in h if c in classes]
    # per (class, path, rule): the count, against the rest list
    cnt = {}
    for c, n, p, no, t in allh:
        cnt[(c, p, n)] = cnt.get((c, p, n), 0) + 1
    rest = load_rest(rest_path)
    bad = 0
    for k, v in sorted(cnt.items()):
        if k in rest and rest[k][0] == v:
            continue
        bad += 1
        if hits_out:
            continue
    for k, (v, why) in sorted(rest.items()):
        if only and not any(k[1] == o or k[1].startswith(o + '/') for o in only):
            continue
        if k[0] in classes and (fw or k[0] != 'firmware') and cnt.get(k) != v:     # firmware: with --images only
            print(f'FAIL rest list: {k[0]} {k[1]} {k[2]}: listed {v}, found {cnt.get(k, 0)}')
            bad += 1
    if hits_out:
        for c, n, p, no, t in allh:
            print(f'{c}\t{folder(p)}\t{p}:{no}\t{n}\t{t.strip()[:160]}')
    # summary: per class, the count per folder and examples of unlike rules / folders
    print(f'check-public-text: {len(public)} public files; classes ' + ', '.join(classes)
          + ('' if fw else ' (firmware and data content not run)'))
    for c in classes:
        if c == 'firmware' and not fw:
            print('firmware: not run (make check-public-fw)')
            continue
        hc = [h for h in allh if h[0] == c]
        files = {h[2] for h in hc}
        per = {}
        for h in hc:
            per[folder(h[2])] = per.get(folder(h[2]), 0) + 1
        rules_ = {}
        for h in hc:
            rules_[h[1]] = rules_.get(h[1], 0) + 1
        print(f'{c}: {len(hc)} hits in {len(files)} files; by rule: '
              + ', '.join(f'{k} {v}' for k, v in sorted(rules_.items(), key=lambda x: -x[1])))
        print('  by folder: ' + ', '.join(f'{k} {v}' for k, v in sorted(per.items(), key=lambda x: -x[1])))
        seen_r, seen_f, ex = set(), set(), []
        for h in sorted(hc, key=lambda h: (h[1], h[2])):
            if h[1] in seen_r or folder(h[2]) in seen_f:
                continue
            seen_r.add(h[1])
            seen_f.add(folder(h[2]))
            ex.append(h)
        for h in ex[:nex]:
            print(f'  e.g. {h[2]}:{h[3]} ({h[1]}): {h[4].strip()[:140]}')
    n_unlisted = sum(1 for k, v in cnt.items() if not (k in rest and rest[k][0] == v))
    print(f'check-public-text: {len(allh)} hits, {n_unlisted} (class, file, rule) groups not in the rest list; '
          + ('PASS' if not bad else 'FAIL'))
    return 1 if bad else 0


def selftest():
    fails = []
    for c, n, p, yes, no in RULES + DATA_NAMES + [('product',) + r for r in PRODUCT_RULES]:
        rx = re.compile(p)
        if not rx.search(yes):
            fails.append(f'{c}/{n} does not find {yes!r}')
        if rx.search(no):
            fails.append(f'{c}/{n} finds {no!r}')
    # the class product: a planted name in a file of the side cpu is a hit, in a file of the side clone none; the
    # README's section Origin is the one exception, a second mention in the same file below it is a hit
    if [h[1] for h in scan_text('x/a.vhd', '-- as the D-550 runs it', None, None, product=True)] != ['product-name'] \
            or scan_text('x/a.vhd', '-- as the D-550 runs it', None, None, product=False):
        fails.append('a product name in a cpu-side file is no hit, or one in another side\'s file is')
    readme = '# Core\n## Origin\nstarted for an FPGA clone of the Roland D-550 (vhla-synth)\n## Licence\nthe D-550\n'
    for f in ORIGIN[0]:
        got = [(h[1], h[2]) for h in scan_text(f, readme, None, None, product=True)]
        if got != [('product-name', 5)]:
            fails.append(f'the section Origin of {f} is not the one exception (hits {got})')
    if len(scan_text('d/x.md', readme, None, None, product=True)) != 5:
        fails.append('the section Origin is an exception outside the README')
    # the host-folder rule: a host's folder under ~ is a hit; a folder of its own name elsewhere is none
    if not scan_text('x.py', "host(f'cd ~/jobs && python3 host.py p.syx')", None, None) \
            or scan_text('x.md', 'the repository jobs/ under your own home', None, None):
        fails.append('the host\'s folder ~/jobs is no hit, or a plain jobs/ is one')
    # the need exemption, the author line, the private-file rule, the person rule
    if scan_text('Makefile', 'N_PCM = roms/pcm/a.bin', None, None):
        fails.append('a need line naming roms/ is a hit')
    if not scan_text('x.py', 'open("roms/pcm/a.bin")', None, None):
        fails.append('a plain read of roms/ is no hit')
    if scan_text('x.md', '    SKIP check-x: needs the ROM images roms/pcm/A.bin (your own dumps)', None, None) \
            or scan_text('model/tools/need.py', "    ('ext-storage', 'the big-data disk', 'ext-storage, not in git')",
                         None, None) \
            or scan_text('model/tools/splitmap.py', "    ('**/history/**', 'history/a.md', 't/a/history'),", None, None) \
            or not scan_text('x.py', "    ('ext-storage', 'the big-data disk', 'ext-storage, not in git')",
                             None, None):
        fails.append('the SKIP line or the need table is a hit, or ext-storage outside them is not')
    doc = '## Inputs outside the public tree\n| `pcm_a` | `roms/pcm/a.bin` |\n## Level 3\nread roms/pcm/a.bin\n'
    if [h[2] for h in scan_text(INPUT_DOC[0], doc, None, None) if h[1] == 'private-input'] != [4] \
            or not scan_text('x.md', doc.split('\n', 2)[1], None, None):
        fails.append('the inputs\' table of docs/checks.md is a hit, or a path below its section or on another page is not')
    # the dates of a build, a synthesis run and of logs are a measurement's; one line with two rules gives two hits
    for t in ('the build of 2026-12-14 met timing', 'the synthesis run of 2026-12-11', 'the logs of 2026-12-11 show it'):
        if scan_text('x.md', t, None, None):
            fails.append(f'a measurement\'s date is a hit: {t!r}')
    if not scan_text('x.md', 'the build since 2026-12-14', None, None):
        fails.append('a pointer date behind "build" is no hit')
    two = [h[1] for h in scan_text('x.md', 'fixed since 2026-12-03 (docs/brief-*.md)', None, None)]
    if sorted(two) != ['brief', 'date']:
        fails.append(f'one line with two rules gives {two}, not both')
    pn = PrivateNames(['roms/pcm/a.bin'], ['roms/pcm/a.bin', 'x.md'])
    if scan_text('x.md', '    SKIP check-x: needs the ROM images roms/pcm/a.bin', None, pn) \
            or not scan_text('x.md', 'the PCM ROM image roms/pcm/a.bin', None, pn):
        fails.append('a private file named in a need line is a hit, or outside one is not')
    person = re.compile(r'(?i)(?<![\w.-])(?:Erika Mustermann|Mustermann|erika@example\.org)(?![\w-])')
    if not any(h[1] == 'person' for h in scan_text('x.md', 'ask Erika Mustermann first', person, None)):
        fails.append('the name in prose is no hit')
    if any(h[1] == 'person' for h in scan_text('x.vhd', '-- Copyright 2026 Erika Mustermann', person, None)):
        fails.append('the name in a copyright line is a hit')
    hosts = re.compile(r'(?:(?<![\w.-])benchbox(?![\w-]))|(?:\bon tv\b)')
    if not any(h[1] == 'host-name' for h in scan_text('x.md', 'the run on benchbox overnight', None, None, hosts)):
        fails.append('a host name of the word list is no hit')
    if scan_text('x.cpp', 'for (int tv = 0; tv < 2; tv++)', None, None, hosts):
        fails.append('a word list pattern finds a variable')
    w = os.path.join(os.environ.get('TMPDIR', '/tmp'), 'pubscan-words-%d.txt' % os.getpid())
    try:
        open(w, 'w').write('# a comment\n\\bbenchbox\\b\n')
        hr = host_rules(w)
        if not hr or not hr.search('ssh to benchbox') or hr.search('a comment'):
            fails.append('the word list is not read as one pattern per line')
    finally:
        os.remove(w)
    # the legend: a defined tag or set name is no hit, an undefined one is, a dated tag always is
    leg = legend_keys('| Mark | Meaning |\n|---|---|\n| `[D]` | seen on the chip |\n| `[M p.N]` | the manual, page N |\n'
                      '| `qN` | a set of stored captures |\n| `[O]` |  |\n')
    if leg != {'D', 'M', 'q'}:
        fails.append(f'the legend rows are not read as defined: {sorted(leg)}')
    if scan_text('x.md', 'the flag is set [D] [M p.35], set q58', None, None, None, leg):
        fails.append('a tag or set name the legend defines is a hit')
    if not any(h[1] == 'tag' for h in scan_text('x.md', 'set [D], still open [O]', None, None, None, leg)):
        fails.append('a tag the legend does not define is no hit')
    if not any(h[1] == 'bench-set' for h in scan_text('x.md', 'the set q58', None, None, None, None)):
        fails.append('a set name without a legend is no hit')
    if not any(h[1] == 'tag-dated' for h in scan_text('x.md', 'decided [D 2026-12-05]', None, None, None, leg)):
        fails.append('a dated tag is no hit where the legend defines its letter')
    if defined_for('both', {'cpu': {'D', 'q'}, 'clone': {'D'}}) != {'D'}:
        fails.append('a file of the side both is not held to both legends')
    pn = PrivateNames(['d/plan.md', 'f/src/a.asm'], ['d/plan.md', 'f/src/a.asm', 'd/system.md', 'f/x.py'])
    if not pn.hits('d/system.md', 'see plan.md and f/src/a.asm'):
        fails.append('a private file named is no hit')
    if pn.hits('d/system.md', 'see system.md and f/x.py'):
        fails.append('a public file named is a hit')
    # a fork's path, a generated source's name and a third-party program's name are no private file; a path into
    # the private source folder and our private copy of the third-party program still are
    pn = PrivateNames(['f/src/main.asm', 'model/tools/eprom-emu.py'],
                      ['f/src/main.asm', 'fw/ann/main.asm.ann', 'model/tools/eprom-emu.py', 'ext/asl/code.c',
                       'd/x.md'], generated_names(['fw/ann/main.asm.ann']))
    if pn.hits('d/x.md', 'the reset vector in main.asm; run eprom-emu.py; see ext/asl/code.c'):
        fails.append('a generated name, a third-party program\'s name or a fork\'s path is a private file')
    if len(pn.hits('d/x.md', 'f/src/main.asm and model/tools/eprom-emu.py')) != 2:
        fails.append('a path into the private source or to the private copy is no hit')
    # the session rule's S-forms: a file's own vocabulary and a line's own names are no hit; "session N" still is
    own_s = dict(OWN_S_FILES)
    OWN_S_FILES.update({'t/judge/': 'a folder whose S-numbers are its rule classes', 't/sums.md': 'a page\'s sums'})
    if scan_text('t/judge/judge.c', 'int clean;   /* clean at this power-on (S5) */', None, None) \
            or scan_text('t/sums.md', 'the tail steps that use S1 lower, S1 upper and S2', None, None) \
            or scan_text('x.keys', '# TUNE (S3, R0) at 9.00 s and VALUE up (S2, R6)', None, None) \
            or scan_text('x.asm', 'code E:0113 2\t; R5 of S3: COMPARE', None, None) \
            or scan_text('x.py', "'FD (S1) written, FE (S0) 52 crystal cycles later'", None, None):
        fails.append('an S-number of a file\'s vocabulary or a key-matrix line is a hit')
    if not scan_text('t/boot.c', '/* clean at this power-on (S5) */', None, None) \
            or not scan_text('t/judge/judge.c', '/* found in session 3 */', None, None):
        fails.append('an S-number outside its vocabulary or "session N" in it is no hit')
    OWN_S_FILES.clear()
    OWN_S_FILES.update(own_s)
    # the question rule: a numbered question of open-questions.md named with it, or in that document, is no hit;
    # a bare "question 2" still is
    if scan_text('x.md', 'decided (`open-questions.md`, question 2); and in open question 1', None, None) \
            or scan_text('docs/upd78312/open-questions.md', 'Question 9 was partly reversed there', None, None) \
            or not scan_text('x.md', 'the 125 + 6 cases of question 2', None, None) \
            or scan_text('x.asm', "; the three port bits are the LEDs' transistors Q5, Q7, Q6 [S: PDF 13]", None, None) \
            or not scan_text('x.md', 'as Q5, the transistors stay', None, None):
        fails.append('a pointer at open-questions.md\'s numbered question is a hit, or a bare question number is not')
    # the row rule: a document's numbered table "4.1 row 15" is no hit, the plan's "row 15" is
    if scan_text('x.md', 'acts from step 00 (4.1 row 15).', None, None) \
            or not scan_text('x.md', 'the SI1 patch of row 15', None, None):
        fails.append('a table\'s row 15 is a hit or the plan\'s row 15 is not')
    # the row rule's possessive form: a bare plan row or session is a hit, a build stage is not
    if scan_text('x.md', 'the monitor as the EPROM (stage 1b\'s image); Stage 1a\'s ROM', None, None) \
            or not scan_text('x.py', '# stays with it (7b\'s rule); repeat 9b\'s runs', None, None):
        fails.append('a stage\'s possessive is a hit, or a plan row\'s possessive is not')
    # the date rule: the date of a measurement and a capture set's name are no hit, a pointer is
    for t in ('the high EQ (measured 2026-11-13; not zero)', 'Measured on this VM (2026-12-15, every line)',
              'the capture set 2026-11-12/dac', 'json: "date": "2026-11-28"', 'd/audit-2026-12.md',
              "os.path.join(ROOT, 'captures', '2026-11-27', 'fwbench')",
              'exactly once now (the run of 2026-12-06)', '(JEDEC 9D 60 17, read 2026-12-04)',
              'the times measured 2026-11-29, since then the defaults'):
        if scan_text('x.md', t, None, None):
            fails.append(f'a date of a measurement or a name is a hit: {t!r}')
    for t in ('the board model of 2026-11-29 has it', 'rerun 2026-11-29; measured 2026-11-12 before',
              '[E: 2026-11-29, the board model]', 'a slot taken [D: bench 2026-11-29]',
              'the rule of 2026-12-06 put back', 'the runs fixed 2026-12-06',
              'the emulator\'s times (measured defaults since 2026-11-29)'):
        if not scan_text('x.md', t, None, None):
            fails.append(f'a date used as a pointer is no hit: {t!r}')
    # the rest list: a (class, file, rule) split over two lines (two later pieces) is allowed at the sum of their
    # counts; a line of another file stays apart
    w = os.path.join(os.environ.get('TMPDIR', '/tmp'), 'pubscan-rest-%d.txt' % os.getpid())
    try:
        open(w, 'w').write('# a comment\nfirmware a.py insn-run-unmatched 2 ours\nfirmware a.py insn-run-unmatched 1 '
                           'the later piece\nfirmware b.py insn-run-unmatched 1 ours\n')
        r = load_rest(w)
        if r.get(('firmware', 'a.py', 'insn-run-unmatched'), (0,))[0] != 3 \
                or r.get(('firmware', 'b.py', 'insn-run-unmatched'), (0,))[0] != 1:
            fails.append('a group split over two rest lines is not allowed at the sum, or another file\'s line is added')
    finally:
        os.remove(w)
    # the commit rule: a token git resolves is a hit, a hex word it does not resolve is none
    if not any(h[1] == 'commit' for h in scan_text('x.py', '# the core document at 976f0aa, 8.16', None, None,
                                                   known_commits={'976f0aa'})):
        fails.append('a commit hash is no hit')
    if scan_text('x.py', 'SHA = "deadbeef12"  # the image\'s hash prefix', None, None, known_commits={'976f0aa'}):
        fails.append('a hex word that is no commit is a hit')
    # the firmware class's word and decimal runs
    if not Firmware.HEX16RUN.search('dw 1A2B, 3C4D, 5E6F, 7081, 92A3, B4C5, D6E7, F809') \
            or Firmware.HEX16RUN.search('F840 F841 F842 F843'):
        fails.append('the hex word run rule (8 or more words)')
    if not Firmware.DECRUN.search('values 14, 6, 16, 1, 10, 2, 16, 16 in order') \
            or Firmware.DECRUN.search('sections 4.1, 5.2, 6.3, 7, 8, 9, 10, 11') \
            or Firmware.DECRUN.search('1, 2, 3, 4, 5'):
        fails.append('the decimal list rule (8 or more numbers in a comma list)')
    if Firmware.plain_values([9, 40, 41, 42, 43]) != {1, 2, 3} or Firmware.plain_values([40, 41, 900, 43, 44]):
        fails.append('a counting run of words is a table, or a table is a counting run')
    if Firmware.as_bytes([1, 2, 300]) != [bytes([1, 0, 2, 0, 44, 1]), bytes([0, 1, 0, 2, 1, 44])] \
            or Firmware.as_bytes([1, 2]) != [b'\x01\x02']:
        fails.append('a number list is not read as bytes or as words in both byte orders')
    if norm_insn('mov', 'a, #012h') != norm_insn('MOV', 'A,#12H') or norm_insn('br', '!1234H') != 'BR !N':
        fails.append('the instruction spelling is not normalised')
    if not Firmware.HEXRUN.search('F0 41 00 14 12 00 00 00 F7') or Firmware.HEXRUN.search('F0 41 00 14 12'):
        fails.append('the hex byte run rule (8 or more tokens)')
    if not Firmware.plain(bytes(range(16, 24))) or not Firmware.plain(b'MONITOR1') \
            or not Firmware.plain(bytes([1, 2, 3, 4, 5, 6, 7, 9])) \
            or Firmware.plain(bytes([0x0e, 0x06, 0x10, 0x01, 0x0a, 0x02, 0x10, 0x10])):
        fails.append('a counting run or a text is a table, or a table is not')
    for f in fails:
        print('selftest FAIL: ' + f)
    print(f'pubscan selftest: {"FAIL" if fails else "PASS"} ({len(RULES) + len(DATA_NAMES)} rules, two lines each; '
          '52 more cases)')
    return 1 if fails else 0


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ('check', 'selftest'):
        print(__doc__)
        return 2
    if a[0] == 'selftest':
        return selftest()
    return check(a)


if __name__ == '__main__':
    sys.exit(main())
