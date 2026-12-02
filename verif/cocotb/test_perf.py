"""PERFORMANCE assertions (separate from functional checks).

Each test runs a small directed program (functionally checked as usual)
and then asserts cycle counts that SPEC.md defines exactly, measured from
the retire-cycle of each uop:
  * back-to-back dependent ALU / MUL ops: 1 per cycle (§6, §7);
  * load-use: 2 cycles (§8 Timing, Q17);  LW->ADD->LW: 1 + 2;
  * ID redirect (JAL, predicted-taken backward Bxx): 1 squashed group (§4, §9);
  * forward mispredict at the ROB head: 5 cycles branch-retire -> first
    correct-path retire (§9 Penalty);
  * 4 ready independent MULs of one group issue together on P0..P3 (§6);
  * v1.3 store buffer (§8/§10): SB-full retire pattern 4,4,0; 4 drains in
    one cycle (store retired r visible in DMEM at r+3); 4 loads picked in
    one cycle block selection for that cycle; drains take ports before
    loads (0/2/4 stores -> load retire offsets 3333/3344/4444).
Skipped on the stub (QV_STUB=1), whose timing is not the spec's.
"""

import cocotb

from tb import STUB, QuadraTB, run_perf_checks
from qv import directed


def _make(case):
    async def _t(dut):
        watch = any(pc.kind == "st_visible" for pc in case.perf)
        tb = QuadraTB(dut, case.prog, case.name, window=case.window, watch_stores=watch)
        rr = await tb.run()
        fails = run_perf_checks(case, tb, rr)
        for pc in case.perf:
            dut._log.info(f"PERF [{case.name}] {pc.desc}")
        assert not fails, f"PERF [{case.name}] " + " | ".join(fails)
    _t.__name__ = _t.__qualname__ = f"perf_{case.name}"
    return cocotb.test(skip=STUB)(_t)


for _c in directed.CASES:
    if _c.perf:
        globals()[f"perf_{_c.name}"] = _make(_c)
