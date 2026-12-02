"""Self-check every directed program, kernel and random program on the ISS.

Directed cases carry hand-computed register/memory expectations; kernels
carry an independent Python reference.  These validate the ISS (and the
programs) before any RTL exists.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from qv import builder, directed, iss, kernels, randgen  # noqa: E402

RAW_LAYOUT_CASES = {"exc_illegal_branch_in_slot1", "exc_illegal_after_jal"}


def word(res, a):
    return int.from_bytes(res.dmem[a:a + 4], "little")


@pytest.mark.parametrize("c", directed.CASES, ids=lambda c: c.name)
def test_directed_on_iss(c):
    res = iss.run_program(c.prog)
    if c.expect == "done":
        assert res.status == "done", (res.status, res.halt_cause, res.halt_pc)
        assert res.done_seen
    else:
        _, cause, _ = c.expect
        assert res.status == "halt"
        assert res.halt_cause == cause
        assert res.halt_pc == directed.resolve_halt_pc(c)
    for r, v in c.regs.items():
        if v is not None:
            assert res.regs[r] == v, f"x{r} = {res.regs[r]:#x}, expected {v:#x}"
    for a, v in c.mem.items():
        assert word(res, a) == v, f"M[{a:#x}] = {word(res, a):#x}, expected {v:#x}"
    if c.name not in RAW_LAYOUT_CASES:
        errs = builder.check_packer_rules(c.prog)
        assert not errs or c.name.startswith("exc_"), errs
    assert all(cid in directed.COVERAGE for cid in c.covers)


def test_every_coverage_item_has_tests():
    cov = {k: 0 for k in directed.COVERAGE}
    for c in directed.CASES:
        for k in c.covers:
            cov[k] += 1
    missing = [k for k, n in cov.items() if n == 0]
    assert not missing, missing


@pytest.mark.parametrize("name", list(kernels.KERNELS))
def test_kernel_on_iss(name):
    k = kernels.KERNELS[name]()
    res = iss.run_program(k.prog)
    assert res.status == "done" and res.done_seen
    for a, v in k.expected.items():
        assert word(res, a) == v, f"{name}: M[{a:#x}] = {word(res, a):#x}, expected {v:#x}"
    assert builder.check_packer_rules(k.prog) == []


@pytest.mark.parametrize("seed", range(200))
def test_random_programs_terminate(seed):
    asm, dm = randgen.make(seed)
    p = builder.assemble(asm, dm, f"rand{seed}")
    assert builder.check_packer_rules(p) == []
    res = iss.run_program(p, max_retires=20000)
    assert res.status == "done", res.status
    assert res.done_seen
    assert len(res.retires) > 50
