"""Directed functional tests: one cocotb test per qv.directed case (SPEC §14).

Functional checks only (retire stream, final state, halt); occupancy
coverage events are asserted on real RTL.  Cycle-count assertions live in
test_perf.py.  Filter with TESTCASE=t_<name>.
"""

import cocotb

from tb import QuadraTB, check_occupancy
from qv import directed


def _make(case):
    async def _t(dut):
        tb = QuadraTB(dut, case.prog, case.name, window=case.window)
        rr = await tb.run()
        check_occupancy(case.name, case.occupancy, rr)
    _t.__name__ = _t.__qualname__ = f"t_{case.name}"
    _t.__doc__ = f"{case.name}: covers {', '.join(case.covers) or '-'}. {case.notes}"
    return cocotb.test()(_t)


for _c in directed.CASES:
    globals()[f"t_{_c.name}"] = _make(_c)
