"""Set C: riscv-tests compiled programs (qsort, rsort, towers, multiply).

The plan was fixed in advance: see RVTESTS_PLAN.md. The program text is the
pinned GCC output in c_src/rvtests/<bench>/out/{bench.s,mem.s}, linked by
c_import.link (data placement and relocations only).

Each kernel returns the predecessor's tuple `(instrs, expected, DONE_OFFSET,
DONE_VALUE, seed)`, so QUADRA's and the baseline's unchanged runners accept
it. The driver:
1. sets `sp` (stack top at BASE + 0xF000);
2. calls `bench()`, which calls the suite's own `main()`;
3. re-materializes BASE_REG (x31 = t6, which compiled code may use);
4. stores main's return value (0 = the suite's own verify passed) to RESULT;
5. runs the standard DONE + register-dump postamble.
"""

import os
import sys

_Q = os.environ.get("QUADRA_SRC")
assert _Q, "set QUADRA_SRC to a space-free copy of PROJECT_B"
for _p in (os.path.join(_Q, "packer"), os.path.join(_Q, "verif", "bench")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from packer.instruction import parse_asm  # noqa: E402
import kernels as qk  # noqa: E402
import c_import  # noqa: E402

BASE = qk.BASE_HI20 << 12
RESULT_OFF = 0x1F0
STACK_TOP = 0xF000
_DIR = os.path.join(_HERE, "c_src", "rvtests")


def _read(b, f):
    with open(os.path.join(_DIR, b, "out", f)) as fh:
        return fh.read()


def _sorted_ref(b):
    """Reference for the sorts: sorted() of the same input (also = the dataset's verify_data)."""
    import re
    txt = open(os.path.join(_DIR, b, "dataset1.h")).read()
    body = re.search(r"input_data\[DATA_SIZE\]\s*=\s*\{([^}]*)\}", txt).group(1)
    vals = [int(v) for v in body.split(",") if v.strip()]
    return sorted(v & 0xFFFFFFFF for v in vals) if b == "rsort" else sorted(vals)


def _make(b):
    def k():
        asm, seed, syms = c_import.link([_read(b, "bench.s"), _read(b, "mem.s")], BASE)
        B = qk.BASE_REG
        driver = f"""LUI x{B}, {qk.BASE_HI20}
LUI sp, {((BASE + STACK_TOP) >> 12) & 0xFFFFF}
JAL ra, bench
LUI x{B}, {qk.BASE_HI20}
SW a0, {RESULT_OFF}(x{B})
    ADDI x{qk.DONE_REG}, x0, {qk.DONE_VALUE}
    SW x{qk.DONE_REG}, {qk.DONE_OFFSET}(x{B})
{qk._REG_DUMP_ASM}
    SW x{qk.DONE_REG}, {qk.DUMP_DONE_OFFSET}(x{B})
halt_rv_{b}:
    BEQ x0, x0, halt_rv_{b}
"""
        instrs = parse_asm(driver + asm)
        expected = {RESULT_OFF: 0}
        if b in ("qsort", "rsort"):
            arr = syms["input_data"] - BASE
            for i, v in enumerate(_sorted_ref(b)):
                expected[arr + 4 * i] = v & 0xFFFFFFFF
        return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, seed
    k.__name__ = f"rv_{b}"
    return k


RV_KERNELS = {f"rv_{b}": _make(b) for b in ("qsort", "rsort", "towers", "multiply")}
