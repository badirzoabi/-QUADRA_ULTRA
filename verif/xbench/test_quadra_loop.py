"""QUADRA (static) runner for Set B (compiled-C loops, XB_SET=loop) and Set C (riscv-tests, XB_SET=rvtests).

At run time this file is copied into the *mirror* of PROJECT_B's
verif/cocotb/; PROJECT_B itself is never edited. It reuses QUADRA's own,
unchanged `_run_kernel` (same packer, harness, cycle definition and MEMWRITE
dump), and only raises its cycle cap, because loop kernels run longer than
the unrolled originals.
"""

import os

import cocotb

import test_quadra_benchmarks as tqb

if os.environ.get("XB_SET", "loop") == "rvtests":
    import rvtests_kernels as _rk
    KSET = _rk.RV_KERNELS
else:
    import c_loop_kernels as _lk
    KSET = _lk.LOOP_KERNELS

tqb.MAX_CYCLES = 2000000


def _make(name):
    async def _t(dut):
        await tqb._run_kernel(dut, name, KSET[name])
    _t.__name__ = _t.__qualname__ = f"test_{name}"
    return cocotb.test()(_t)


for _n in KSET:
    globals()[f"test_{_n}"] = _make(_n)
