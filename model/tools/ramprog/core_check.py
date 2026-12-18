# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Dumps the captures and program tables for core_check.cpp (checks model/emu/mb87126_core.h against the hardware)."""
import json, sys, numpy as np, arith
SETS={'flat':('t5_program.json','fs_*.pkl'),'boost':('t5eqb_program.json','fq_eqb_*.pkl'),'cut':('t5eqc_program.json','fq_eqc_*.pkl'),
      'gate15':('t5type15_program.json','fr_type15_*.pkl'),'delay11':('t5type11_program.json','fr_type11_*.pkl')}
with open(sys.argv[1],'w') as f:
    for name,(tf,pat) in SETS.items():
        T={int(k,16):v for k,v in json.load(open(tf)).items()}
        f.write('P '+' '.join(f'{T[s][0]&0x3fff:x} {T[s][1]&0x3fff:x}' for s in range(128))+'\n')
        for a in arith.load(pat).values():
            a=np.where(np.isnan(a),99999999,a).astype(np.int64)
            f.write(f'C {len(a)}\n'+'\n'.join(' '.join(map(str,r)) for r in a)+'\n')
