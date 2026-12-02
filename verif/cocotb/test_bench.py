"""Benchmark kernels (vector add, dot product, FIR, matmul, median).

Functional: retire-by-retire vs the ISS, plus the kernel's independent
Python reference result in DMEM.  Also logs cycles-to-DONE and IPC
(informational; no pass/fail threshold).
"""

import cocotb

from tb import QuadraTB
from qv import kernels


def _make(name):
    async def _t(dut):
        k = kernels.KERNELS[name]()
        tb = QuadraTB(dut, k.prog, name, window=(0, 0x200))
        rr = await tb.run()
        for a, v in k.expected.items():
            got = tb.dmem.read_word(a)
            assert got == v, f"{name}: M[{a:#x}] = {got:#x}, reference {v:#x}"
        n = len(tb.exp)
        dc = rr.done_cycle or rr.cycles
        dut._log.info(f"BENCH {name}: {n} uops, DONE store retired at cycle {dc}, IPC {n / dc:.3f}")
    _t.__name__ = _t.__qualname__ = f"bench_{name}"
    return cocotb.test()(_t)


for _n in kernels.KERNELS:
    globals()[f"bench_{_n}"] = _make(_n)
