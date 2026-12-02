"""Constrained-random tests (qv.randgen), checked retire-by-retire vs the ISS.

RAND_SEEDS=<n> (default 40) and RAND_BASE=<first seed> (default 1000) select
the seeds; RAND_LEN=<budget> sets program length (default 120).  A failing
seed is reproduced with RAND_BASE=<seed> RAND_SEEDS=1.
"""

import os

import cocotb

from tb import QuadraTB, build
from qv import randgen

N = int(os.environ.get("RAND_SEEDS", "40"))
BASE = int(os.environ.get("RAND_BASE", "1000"))
LEN = int(os.environ.get("RAND_LEN", "120"))


def _make(seed):
    async def _t(dut):
        asm, dm = randgen.make(seed, LEN)
        prog = build(asm, dm, f"rand{seed}")
        tb = QuadraTB(dut, prog, f"rand{seed}", window=(randgen.WBASE, randgen.WBASE + randgen.WIN))
        await tb.run()
    _t.__name__ = _t.__qualname__ = f"rand_{seed}"
    return cocotb.test()(_t)


for _s in range(BASE, BASE + N):
    globals()[f"rand_{_s}"] = _make(_s)
