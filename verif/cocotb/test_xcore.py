"""Cross-core benchmark (Phase 3): QUADRA's *own* 8 benchmark kernels on QUADRA Ultra.

The kernels are imported from the predecessor repo (PROJECT_B/verif/bench/
kernels.py + c_kernels.py), in the exact Instruction IR that QUADRA's packer
and the baseline's flat assembler consume. They are converted to plain asm
text and laid out by this repo's packer-lite (qv.builder: program-order
chunking only, no scheduling), so all three cores run the same instruction
stream.

For each kernel:
  * the run is checked retire-by-retire against the ISS, with an
    end-of-run register/DMEM check (QuadraTB);
  * the kernel's own expected values are checked;
  * cycles = clock edges from reset release until DMEM[DONE] == DONE_VALUE.
    This is the same definition QUADRA's test_quadra_benchmarks.py uses
    (polling DMEM each cycle);
  * the same MEMWRITE: lines as QUADRA (32-register dump + expected
    addresses) are printed, followed by a `BENCH: core=ultra ...` line, for
    xcore_compare.py.

Needs QUADRA_SRC=<dir containing packer/ and verif/bench/ of PROJECT_B>.
"""

import os
import sys

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

from tb import QuadraTB, build

_Q = os.environ.get("QUADRA_SRC")
assert _Q, "set QUADRA_SRC to a space-free copy of PROJECT_B (needs packer/ and verif/bench/)"
for p in (os.path.join(_Q, "packer"), os.path.join(_Q, "verif", "bench")):
    if p not in sys.path:
        sys.path.insert(0, p)

import kernels as qk  # noqa: E402  (QUADRA's kernels)
import c_kernels as qck  # noqa: E402

_SET = os.environ.get("XCORE_SET", "orig")   # orig = QUADRA's 8 kernels; loop = compiled-C loop set
if _SET == "rvtests":
    from xbench import rvtests_kernels as _rk  # noqa: E402
    ALL = dict(_rk.RV_KERNELS)
elif _SET == "loop":
    from xbench import c_loop_kernels as _lk  # noqa: E402
    ALL = dict(_lk.LOOP_KERNELS)
else:
    ALL = {**qk.KERNELS, **qck.C_KERNELS}
BASE = qk.BASE_HI20 << 12
DMEM_MASK = 0xFFFF


def ir_to_asm(instrs):
    """QUADRA Instruction IR -> this repo's asm dialect (one line each)."""
    out = []
    for i in instrs:
        for lab in sorted(i.labels):
            out.append(f"{lab}:")
        m = i.mnemonic
        r = lambda n: f"x{n}"  # noqa: E731
        tgt = i.target_label
        if m == "NOP":
            out.append("NOP")
        elif m in ("LUI", "AUIPC"):
            assert tgt is None, f"{m} with label not supported"
            out.append(f"{m} {r(i.rd)}, {i.imm & 0xFFFFF}")
        elif m in ("LB", "LH", "LW", "LBU", "LHU"):
            out.append(f"{m} {r(i.rd)}, {i.imm}({r(i.rs1)})")
        elif m in ("SB", "SH", "SW"):
            out.append(f"{m} {r(i.rs2)}, {i.imm}({r(i.rs1)})")
        elif m in ("BEQ", "BNE", "BLT", "BGE", "BLTU", "BGEU"):
            out.append(f"{m} {r(i.rs1)}, {r(i.rs2)}, {tgt if tgt else i.imm}")
        elif m == "JAL":
            out.append(f"JAL {r(i.rd)}, {tgt if tgt else i.imm}")
        elif m == "JALR":
            out.append(f"JALR {r(i.rd)}, {r(i.rs1)}, {i.imm or 0}")
        elif i.rs2 is not None:  # R-type (incl. MUL)
            out.append(f"{m} {r(i.rd)}, {r(i.rs1)}, {r(i.rs2)}")
        else:  # I-type ALU / shifts
            out.append(f"{m} {r(i.rd)}, {r(i.rs1)}, {i.imm}")
    return "\n".join(out) + "\n"


async def _count_to_done(dut, done_off, done_val, box):
    """Edges from reset release until DMEM word at done_off == done_val."""
    # wait for a full reset pulse of *this* test: DMEM still holds the previous
    # test's DONE flag until the TB re-preloads it during reset
    while int(dut.rst_n.value) != 0:
        await RisingEdge(dut.clk)
    while int(dut.rst_n.value) == 0:
        await RisingEdge(dut.clk)
    cycles = 0
    occ = box.setdefault("occ", {"lsq_full": 0, "sb_full": 0, "rob_full": 0, "iq_ge12": 0, "retired_0": 0})
    while True:
        await ReadOnly()
        occ["lsq_full"] += int(dut.dbg_lsq_count.value) == 16
        occ["sb_full"] += int(dut.dbg_sb_count.value) == 8
        occ["rob_full"] += int(dut.dbg_rob_count.value) == 16
        occ["iq_ge12"] += int(dut.dbg_iq_count.value) >= 12
        occ["retired_0"] += int(dut.rt_valid.value) == 0
        dm = dut.dmem
        a = done_off & DMEM_MASK
        w = sum(int(dm[a + k].value) << (8 * k) for k in range(4))
        if w == done_val:
            box["cycles"] = cycles
            return
        await RisingEdge(dut.clk)
        cycles += 1


def _make(name):
    async def _t(dut):
        instrs, expected, done_off, done_val, seed = ALL[name]()
        dinit = {}
        for off, val in seed.items():
            for k in range(4):
                dinit[((BASE + off) & DMEM_MASK) + k] = (val >> (8 * k)) & 0xFF
        prog = build(ir_to_asm(instrs), dinit, name)
        tb = QuadraTB(dut, prog, name, window=(0, 0x200))
        box = {}
        cocotb.start_soon(_count_to_done(dut, done_off, done_val, box))
        rr = await tb.run()
        assert "cycles" in box, f"{name}: DONE never observed by the cycle counter"

        bad = []
        for off, exp in expected.items():
            got = tb.dmem.read_word((BASE + off) & DMEM_MASK)
            if got != exp & 0xFFFFFFFF:
                bad.append((hex(off), hex(got), hex(exp)))
        assert not bad, f"{name}: result mismatch {bad}"

        for i in range(32):
            off = qk.REG_DUMP_OFFSET + 4 * i
            dut._log.info(f"MEMWRITE: addr=0x{(BASE + off) & 0xFFFFFFFF:08x} "
                          f"data=0x{tb.dmem.read_word(off & DMEM_MASK):08x}")
        for off in expected:
            dut._log.info(f"MEMWRITE: addr=0x{(BASE + off) & 0xFFFFFFFF:08x} "
                          f"data=0x{tb.dmem.read_word((BASE + off) & DMEM_MASK):08x}")
        n_groups = len(prog.groups) if hasattr(prog, "groups") else -1
        dut._log.info(f"BENCH: core=ultra kernel={name} cycles={box['cycles']} "
                      f"instructions={len(instrs)} uops={len(tb.exp)} groups={n_groups} "
                      f"total_cycles={rr.cycles} "
                      + " ".join(f"{k}={v}" for k, v in box["occ"].items()))
    _t.__name__ = _t.__qualname__ = f"xcore_{name}"
    return cocotb.test()(_t)


for _n in ALL:
    globals()[f"xcore_{_n}"] = _make(_n)
