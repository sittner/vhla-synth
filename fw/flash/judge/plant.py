#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""plant.py: a judge that cannot fail is not a judge (docs/checks.md rule 3). Each plant is one fault put into a
copy of the program (one text replaced, exactly once); the copy's judge runs the plant's scenario and must fail with
the plant's statement, by name. Run once when the judge is written (`make flash-fw-plants`), not a gate; the table
of results goes into fw/flash/README.md "The plants".

    plant.py [--build DIR] [NAME ...]      run the named plants (all without names); prints one line per plant
"""
import os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FW = os.path.dirname(HERE)

# (name, statement that must catch it, [(file, old text, new text), ...], judge arguments)
PLANTS = [
    ("no-drop-on-copy-store", "S1 MIX",
     [("save.c", "    if (c0 != c1)\n        return FL_FAIL;                  /* dropped",
       "    if (0)\n        return FL_FAIL;                  /* dropped")],
     ["--scenario", "race-copy", "--no-cuts"]),
    ("c1-before-last-read", "S1 MIX",
     [("save.c", "        hr_copy(HR_HARBOR, hr_work(idx), IMAGE_SIZE);\n        c1 = cnt(w);",
       "        hr_copy(HR_HARBOR, hr_work(idx), IMAGE_SIZE - 4);\n        c1 = cnt(w);\n"
       "        hr_copy(HR_HARBOR + IMAGE_SIZE - 4, hr_work(idx) + IMAGE_SIZE - 4, 4);")],
     ["--scenario", "race-c1", "--no-cuts"]),
    ("selection-before-old-card", "S1 LOST",
     [("cmd.c", "    if (selection != NO_CARD)\n        save_now(1);                     /* the old card at once (no quiet time: no store can come any more) */\n    int r = select_entry(n);",
       "    uint8_t was = selection;\n    int r = select_entry(n);\n    if (was != NO_CARD) {\n        uint8_t now = selection;\n"
       "        selection = was;\n        save_now(1);\n        selection = now;\n    }")],
     ["--scenario", "switch-pending"]),
    ("header-before-data", "S2 R-COMMIT",
     [("store.c", "    for (i = 0; i < IMAGE_SIZE; i += 256) {\n        fill_page(src, i);",
       "    for (i = 0; i < IMAGE_SIZE - 256; i += 256) {\n        fill_page(src, i);"),
      ("store.c", "    put32(pg + 0x2C, crc_buf(pg, 0x2C));\n    return fl_program(a, pg, HDR_SIZE);",
       "    put32(pg + 0x2C, crc_buf(pg, 0x2C));\n    r = fl_program(a, pg, HDR_SIZE);\n    if (r != FL_OK)\n        return r;\n"
       "    fill_page(src, IMAGE_SIZE - 256);\n    return fl_program(a + 0x8000 + IMAGE_SIZE - 256, pg, 256);")],
     ["--scenario", "w6-patch-write"]),
    ("selection-entries-not-loaded", "S3 LOADED",
     [("store.c", "    if (entry_valid(e, idx, crc))\n        apply_entry(e, idx);",
       "    if (entry_valid(e, idx, crc) && e[0] != 2)\n        apply_entry(e, idx);")],
     ["--scenario", "switch-pending", "--no-cuts"]),
    ("repair-rewrites-all", "S4 FORMAT",
     [("store.c", "        if (img[idx].slot != 0xFF)\n            continue;\n        progress(idx == IDX_TONE ? 0xC1 : 0x80 + idx);",
       "        if (img[idx].slot != 0xFF && idx != 5)\n            continue;\n        progress(idx == IDX_TONE ? 0xC1 : 0x80 + idx);")],
     ["--scenario", "fault-crc-none", "--no-cuts"]),
    ("save-without-compare", "S5 WRITES",
     [("save.c", "    if (n == 0)\n        return FL_OK;", "    if (n == 0 && 0)\n        return FL_OK;")],
     ["--scenario", "w1-poweron-same", "--no-cuts"]),
    ("erase-before-commit", "S6 ERASE-COUNTED",
     [("store.c", "        r = program_record(s, idx, next_seq++, src);",
       "        if (img[idx].slot != 0xFF)\n            fl_erase(slot_addr(img[idx].slot));\n"
       "        r = program_record(s, idx, next_seq++, src);")],
     ["--scenario", "w6-patch-write", "--no-cuts"]),
    ("fourth-slot", "S7 TRIES",
     [("store.c", "    for (int tries = 0; tries < 3; tries++) {", "    for (int tries = 0; tries < 4; tries++) {")],
     ["--scenario", "fault-three-slots", "--no-cuts"]),
    ("no-failure-state", "S7 FAILSTATE",
     [("store.c", "    failure = 1;\n    set_status(ST_FAILURE, 0);", "    failure = 1;")],
     ["--scenario", "fault-three-slots", "--no-cuts"]),
    ("loader-in-boot-mode", "S8 CHANNEL",
     [("cmd.c", "    case 0x20:\n        if (boot)\n            return R_MODE;\n", "    case 0x20:\n")],
     ["--scenario", "cmd-modes", "--no-cuts"]),
    ("loader-reset-before-save", "S1 LOST",
     [("cmd.c", "        flush();\n        set_status(ST_LOADER, 0);\n        main_restart();",
       "        set_status(ST_LOADER, 0);\n        main_restart();\n        flush();")],
     ["--scenario", "loader-request", "--no-cuts"]),
    ("queue-both-windows", "S8 QUEUE",
     [("save.c", "            return;                      /* one window's save is one job (R-queue): a command goes before the next */\n",
       "")],
     ["--scenario", "queue-two-windows", "--no-cuts"]),
    ("fixed-crc-ignored", "S9 FIXED",
     [("boot.c", "    if (k != crc)\n        return 7;", "    if (k != crc && 0)\n        return 7;"),
      ("boot.c", "    return hw_rd32(R_CRC) == crc ? 0 : 8;", "    return 0;")],   # both: the read back's check too
     ["--scenario", "loader-store-fixed", "--cut", "100", "--res", "0"]),
    ("deadline-before-ready-wait", "S8 PF-DEADLINE",
     [("flash.c", """    if (fl_ready())
        return FL_FAIL;
    if (pf_block())                      /* after the ready wait: the deadline is judged where the operation starts */
        return FL_ABORT;""", """    if (pf_block())
        return FL_ABORT;
    if (fl_ready())
        return FL_FAIL;""")],
     ["--scenario", "pf-during-erase", "--no-cuts"]),
    ("boot-writes-while-low", "S8 PF-BOOT",
     [("save.c", "        while (pf_check(), pf_state) {", "        while (pf_check(), 0) {")],
     ["--scenario", "pf-low-repair", "--no-cuts"]),
    ("pf-record-without-time", "S8 PF-RECORD",
     [("save.c", "    if (pf_state != 2)\n        return 1;", "    if (1)\n        return 1;")],
     ["--scenario", "pf-large-change", "--no-cuts"]),
    # [D] the clean-erase signature: each part of the flow taken away once
    ("boot-trusts-unsigned", "S4 CLEANUP", # a blank header taken as clean without the signature (a cut erase reading FFH)
     [("store.c", "        return memcmp(h + SIG_OFF, sig, SIG_LEN) ? SL_GARBAGE : SL_CLEAN;", "        return SL_CLEAN;")],
     ["--scenario", "old-erase-open", "--no-cuts"]),
    ("no-cancel", "S6 CANCEL",             # the record's pages without the signature cancelled first
     [("store.c", "    slots[s].state = SL_GARBAGE;\n    memset(pg, 0, SIG_LEN);\n    if ((r = fl_program(a + SIG_OFF, pg, SIG_LEN)) != FL_OK)\n        return r;\n    hw_wr32(R_CRC, 0);",
       "    slots[s].state = SL_GARBAGE;\n    hw_wr32(R_CRC, 0);")],
     ["--scenario", "w6-patch-write", "--no-cuts"]),
    ("sign-without-erase", "S6 TWICE",     # signing a slot whose erase did not complete: one that reads FFH signed as is
     [("store.c", "                progress(0x20 + q);\n            erase_sign(s, 0);",
       "                progress(0x20 + q);\n"
       "            fl_read(slot_addr(s), pg, 256);\n"
       "            if (all_ff(pg, 256)) {\n                memcpy(pg, sig, SIG_LEN);\n"
       "                if (fl_program(slot_addr(s) + SIG_OFF, pg, SIG_LEN) == FL_OK)\n                    slots[s].state = SL_CLEAN;\n"
       "            } else\n                erase_sign(s, 0);")],
     ["--scenario", "old-erase-open", "--no-cuts"]),
    ("save-without-sig-check", "S6 REUSE", # the save trusts the boot's reading of the signature
     [("store.c", "                if (header_class(pg) == SL_CLEAN)\n                    return s;", "                return s;")],
     ["--scenario", "weak-signature", "--no-cuts"]),
    ("erase-without-cancel", "S6 ERASE-CANCEL",   # the boot's repair erase over a signature that was not cancelled
     [("store.c", "    if (!cancelled) {", "    if (!cancelled && 0) {")],
     ["--scenario", "old-erase-open", "--no-cuts"]),
    # [D] the log entry's taken mark
    ("entry-without-mark", "S6 TWICE",      # the entry in one program, no mark before its body
     [("store.c", "    int r = fl_program(at + ENTRY_MARK, pg + ENTRY_MARK, 1);", "    int r = FL_OK;"),
      ("store.c", "        body[ENTRY_MARK] = 0xFF;\n", "")],
     ["--scenario", "log-full-select", "--cut", "1", "--res", "0"]),
    ("writer-reuses-marked", "S6 TWICE",    # a marked place whose entry is not valid taken as the end of the log
     [("store.c", "        if (e[ENTRY_MARK] == 0xFF)\n            break;",
       "        if (e[ENTRY_MARK] == 0xFF || !entry_valid(e, idx, crc))\n            break;")],
     ["--scenario", "log-full-select", "--cut", "2", "--res", "1"]),
    # the accepted case's other side and the model's idle rule
    ("pf-card-lost", "S1 LOST",            # the power-fail save skips the card's window: a real loss on the ISSI part
     [("save.c", "    for (int w = 0; w < 2; w++)          /* 2:", "    for (int w = 0; w < 1; w++)          /* 2:")],
     ["--scenario", "pf-gone-entry", "--no-cuts"]),
    ("pf-save-keeps-hold", "S8 PF-HELD",   # the power-fail save never lets the main CPU go (the input high again)
     [("save.c", "    main_restart();                      /* 4:", "    /* 4:")],
     ["--scenario", "pf-pulse-erase", "--no-cuts"]),
    # the power-fail save's state not cleared at the restart (its deadline stays passed, so no flash operation starts
    # behind a dip); seen only by the firmware's events behind the restart, which the judge holds (README "The hold of
    # a dip"): a judge that drops them up to the next board event passes it
    ("pf-state-kept-after-restart", "S1 LOST",
     [("save.c", "stays pending (the counters run on) */\n    pf_state = 0;",
       "stays pending (the counters run on) */\n    pf_state = 2;")],
     ["--scenario", "pf-back", "--no-cuts"]),
    # a restart of the main CPU with the last command's RESULT; RELOAD's code not kept (README "The restart of the main
    # CPU and RESULT")
    ("restart-last-result", "S9 RESTART",  # RESULT not renewed at a restart (the loader's side)
     [("main.c", "    hw_wr32(R_CH_RESULT, boot_code);\n", "")],
     ["--scenario", "loader-dip-nodir", "--no-cuts"]),
    ("restart-last-result-run", "S9 RESTART",   # the same fault, run mode: a dip after a refused command
     [("main.c", "    hw_wr32(R_CH_RESULT, boot_code);\n", "")],
     ["--scenario", "pf-after-failed-cmd", "--no-cuts"]),
    ("reload-code-not-kept", "S9 RESTART",  # RELOAD does not become the boot's code (a dip after it: the boot's 3)
     [("cmd.c", "        boot_code = load_fixed();", "        return load_fixed();")],
     ["--scenario", "loader-dip-nodir", "--no-cuts"]),
    ("boot-hold-not-followed", "S8 PF-HELD",
     [("fcpu.h", "static inline void look(void) { save_sample(); }", "static inline void look(void) { }")],
     ["--scenario", "plain-poweron", "--no-cuts"]),
    ("boot-low-not-held", "S8 PF-BOOT",
     [("fcpu.h", "static inline void look(void) { save_sample(); }",
       "static inline void look(void) { if (!(hw_rd8(R_PFAIL) & 1)) save_sample(); }")],   # releases, never holds
     ["--scenario", "pf-low-during-load", "--no-cuts"]),
    ("save-loops-without-look", "S8 POLL",   # the program before the RTL's finding: snapshot and compare unlooked
     [("save.c", "            look();                      /* the look every 4 KiB (the whole compare",
       "            (void)0;                     /* the look every 4 KiB (the whole compare"),
      ("store.c", "            look();                      /* the look every 4 KiB (a 32 KiB copy",
       "            (void)0;                     /* the look every 4 KiB (a 32 KiB copy")],
     ["--scenario", "flush", "--no-cuts"]),
    ("loaded-never-set", "S0 STALL",
     [("boot.c", "    set_status(ST_LOADED | (r ? ST_ERROR : 0), 0);", "    set_status(r ? ST_ERROR : 0, 0);")],
     ["--scenario", "plain-poweron", "--no-cuts"]),
]


def apply(src, plant):
    name, stmt, edits, args = plant
    for f, old, new in edits:
        path = os.path.join(src, f)
        text = open(path).read()
        if text.count(old) != 1:    # the program changed under the plant: reported, the other plants still run
            return f"the text to replace occurs {text.count(old)} times in {f}"
        open(path, "w").write(text.replace(old, new))
    return None


def run(plant, build):
    name, stmt, edits, args = plant
    src = os.path.join(build, name, "src")
    shutil.rmtree(os.path.join(build, name), ignore_errors=True)
    shutil.copytree(FW, src, ignore=shutil.ignore_patterns("history", "bench", "*.md"))
    err = apply(src, plant)
    if err:
        return f"{name:28s} PLANT TEXT MISSING: {err}"
    b = os.path.join(build, name, "b")
    r = subprocess.run(["make", "-s", "-C", src, f"B={b}", f"{b}/host/fcpu-judge"], capture_output=True, text=True)
    if r.returncode:
        return f"{name:28s} BUILD FAILED: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ''}"
    r = subprocess.run([f"{b}/host/fcpu-judge"] + args, capture_output=True, text=True, timeout=3000)
    out = r.stdout + r.stderr
    fails = [l.strip() for l in out.splitlines() if l.strip().startswith("FAIL ")]
    cases = re.search(r"(\d+) cases, (\d+) failed", out)
    caught = [l for l in fails if stmt in l]
    first = caught[0] if caught else (fails[0] if fails else "no failure")
    verdict = "caught" if caught else "NOT CAUGHT"
    n = f"{cases.group(2)} / {cases.group(1)}" if cases else "?"
    return f"{name:28s} {verdict:10s} {stmt:12s} {' '.join(args):40s} failed {n:9s} {first}"


def main():
    args = sys.argv[1:]
    build = os.path.join(FW, "..", "..", "build", "flash", "plants")
    if args[:1] == ["--build"]:
        build, args = args[1], args[2:]
    unknown = [a for a in args if a not in [p[0] for p in PLANTS]]
    if unknown:                          # a name that matches no plant ran nothing and passed before
        print("plant.py: no plant named " + ", ".join(unknown), file=sys.stderr)
        return 2
    sel = [p for p in PLANTS if not args or p[0] in args]
    bad = 0
    for p in sel:
        line = run(p, os.path.abspath(build))
        print(line, flush=True)
        bad += "NOT CAUGHT" in line or "BUILD FAILED" in line or "PLANT TEXT MISSING" in line
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
