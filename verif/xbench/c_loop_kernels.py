"""Compiled-C *loop* kernels for the three-way benchmark (Phase 3, second set).

The 8 original kernels (PROJECT_B/verif/bench) are hand-written and fully
unrolled straight-line code, the best case for a static scheduler. This set
is the same computations (vector add, dot product, FIR, matrix multiply),
written as plain C loops and compiled by
`riscv64-unknown-elf-gcc 13.2.0 -S -O1 -march=rv32im -mabi=ilp32`
(see `c_src/` and `c_src/build.sh`). The output is pinned below verbatim. No
instruction was hand-edited, scheduled or unrolled.

Each kernel uses exactly the predecessor's convention, so the unchanged
QUADRA and baseline runners accept it:
- it is QUADRA Instruction IR, via `packer.instruction.parse_asm` and
  `gcc_asm_import.translate_gcc_asm`, which is how `median` is built;
- it returns `(instrs, expected, DONE_OFFSET, DONE_VALUE, seed)`;
- inputs are **pre-seeded in DMEM** (`seed`, at offsets >= 0x200, clear of
  every reserved address), so the timed region is the computation only;
- the driver sets `sp` (needed by matmul, which saves `s0`) and the argument
  registers, calls the function with `JAL ra`, then re-materializes
  `BASE_REG` (x31 = t6, which fir/matmul use as a temporary) before the
  standard DONE + register-dump postamble.

Needs QUADRA_SRC=<PROJECT_B copy> with packer/ and verif/bench/.
"""

import os
import sys

_Q = os.environ.get("QUADRA_SRC")
assert _Q, "set QUADRA_SRC to a space-free copy of PROJECT_B"
for _p in (os.path.join(_Q, "packer"), os.path.join(_Q, "verif", "bench")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from packer.instruction import parse_asm  # noqa: E402
from gcc_asm_import import translate_gcc_asm  # noqa: E402
import kernels as qk  # noqa: E402

M32 = 0xFFFFFFFF
STACK_OFF = 0x7F0          # sp = BASE + 0x7F0; matmul uses 16 bytes below it
RESULT_OFF = 0x1F0         # scalar result (dot), same slot the predecessor uses

_GCC = {
    "vvadd": """
vvadd:
	ble	a0,zero,.L1
	mv	a5,a1
	slli	a0,a0,2
	add	a1,a1,a0
.L3:
	lw	a4,0(a5)
	lw	a0,0(a2)
	add	a4,a4,a0
	sw	a4,0(a3)
	addi	a5,a5,4
	addi	a2,a2,4
	addi	a3,a3,4
	bne	a5,a1,.L3
.L1:
	ret
""",
    "dot": """
dot:
	ble	a0,zero,.L4
	mv	a5,a1
	slli	a0,a0,2
	add	a1,a1,a0
	li	a0,0
.L3:
	lw	a4,0(a5)
	lw	a3,0(a2)
	mul	a4,a4,a3
	add	a0,a0,a4
	addi	a5,a5,4
	addi	a2,a2,4
	bne	a5,a1,.L3
	ret
.L4:
	li	a0,0
	ret
""",
    "fir": """
fir:
	ble	a0,zero,.L1
	slli	t4,a1,2
	add	t4,a2,t4
	li	t5,0
	j	.L3
.L4:
	lw	a6,0(a5)
	lw	t3,0(a7)
	mul	a6,a6,t3
	add	t1,t1,a6
	addi	a5,a5,4
	addi	a7,a7,4
	bne	a5,t4,.L4
.L5:
	sw	t1,0(a4)
	addi	t5,t5,1
	addi	a4,a4,4
	addi	a3,a3,4
	beq	a0,t5,.L1
.L3:
	mv	a7,a3
	mv	a5,a2
	li	t1,0
	bgt	a1,zero,.L4
	j	.L5
.L1:
	ret
""",
    "matmul": """
matmul:
	ble	a0,zero,.L9
	addi	sp,sp,-16
	sw	s0,12(sp)
	mv	t5,a0
	mv	t2,a2
	mv	t6,a3
	slli	a0,a0,2
	mv	t4,a1
	add	a6,a1,a0
	li	t0,0
	li	s0,0
	j	.L3
.L5:
	addi	a5,t0,1
	add	t4,t4,a0
	add	a6,a6,a0
	add	t6,t6,a0
	beq	t0,t3,.L1
	mv	t0,a5
.L3:
	mv	t1,t2
	mv	a7,t6
	mv	t3,s0
.L6:
	mv	a3,t1
	mv	a5,t4
	li	a2,0
.L4:
	lw	a4,0(a5)
	lw	a1,0(a3)
	mul	a4,a4,a1
	add	a2,a2,a4
	addi	a5,a5,4
	add	a3,a3,a0
	bne	a5,a6,.L4
	sw	a2,0(a7)
	addi	a5,t3,1
	addi	a7,a7,4
	addi	t1,t1,4
	beq	t5,a5,.L5
	mv	t3,a5
	j	.L6
.L1:
	lw	s0,12(sp)
	addi	sp,sp,16
	jr	ra
.L9:
	ret
""",
}


def _vals(n, seed, lo=-50, hi=50):
    x, out = seed, []
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(lo + x % (hi - lo + 1))
    return out


def _seed(d, off, vals):
    for i, v in enumerate(vals):
        d[off + 4 * i] = v & M32


def _build(fn, args, store_a0_at=None):
    """args: list of (reg, kind, value), with kind 'imm' or 'ptr' (BASE-relative offset)."""
    B = qk.BASE_REG
    lines = [f"ADDI sp, x{B}, {STACK_OFF}"]
    for reg, kind, v in args:
        lines.append(f"ADDI {reg}, x{B}, {v}" if kind == "ptr" else f"ADDI {reg}, zero, {v}")
    lines.append(f"JAL ra, {fn}")
    lines.append(f"LUI x{B}, {qk.BASE_HI20}")          # t6 may have been clobbered
    if store_a0_at is not None:
        lines.append(f"SW a0, {store_a0_at}(x{B})")
    driver = "\n".join(lines) + "\n"
    post = f"""
    ADDI x{qk.DONE_REG}, x0, {qk.DONE_VALUE}
    SW x{qk.DONE_REG}, {qk.DONE_OFFSET}(x{B})
{qk._REG_DUMP_ASM}
    SW x{qk.DONE_REG}, {qk.DUMP_DONE_OFFSET}(x{B})
halt_{fn}:
    BEQ x0, x0, halt_{fn}
"""
    pre = f"LUI x{B}, {qk.BASE_HI20}\n"
    return parse_asm(pre + driver + post + translate_gcc_asm(_GCC[fn]))


def vvadd_loop(n=32):
    A, Bo, C = 0x200, 0x280, 0x300
    a, b = _vals(n, 1), _vals(n, 2)
    seed = {}
    _seed(seed, A, a)
    _seed(seed, Bo, b)
    exp = {C + 4 * i: (a[i] + b[i]) & M32 for i in range(n)}
    instrs = _build("vvadd", [("a0", "imm", n), ("a1", "ptr", A), ("a2", "ptr", Bo), ("a3", "ptr", C)])
    return instrs, exp, qk.DONE_OFFSET, qk.DONE_VALUE, seed


def dot_loop(n=32):
    A, Bo = 0x200, 0x280
    a, b = _vals(n, 3), _vals(n, 4)
    seed = {}
    _seed(seed, A, a)
    _seed(seed, Bo, b)
    exp = {RESULT_OFF: sum(x * y for x, y in zip(a, b)) & M32}
    instrs = _build("dot", [("a0", "imm", n), ("a1", "ptr", A), ("a2", "ptr", Bo)], store_a0_at=RESULT_OFF)
    return instrs, exp, qk.DONE_OFFSET, qk.DONE_VALUE, seed


def fir_loop(n_out=16, taps=8):
    H, X, Y = 0x200, 0x240, 0x300
    h, x = _vals(taps, 5, -8, 8), _vals(n_out + taps - 1, 6)
    seed = {}
    _seed(seed, H, h)
    _seed(seed, X, x)
    exp = {Y + 4 * k: sum(h[j] * x[k + j] for j in range(taps)) & M32 for k in range(n_out)}
    instrs = _build("fir", [("a0", "imm", n_out), ("a1", "imm", taps), ("a2", "ptr", H),
                            ("a3", "ptr", X), ("a4", "ptr", Y)])
    return instrs, exp, qk.DONE_OFFSET, qk.DONE_VALUE, seed


def matmul_loop(n=6):
    A, Bo, C = 0x200, 0x300, 0x400
    a, b = _vals(n * n, 7), _vals(n * n, 8)
    seed = {}
    _seed(seed, A, a)
    _seed(seed, Bo, b)
    exp = {C + 4 * (i * n + j): sum(a[i * n + k] * b[k * n + j] for k in range(n)) & M32
           for i in range(n) for j in range(n)}
    instrs = _build("matmul", [("a0", "imm", n), ("a1", "ptr", A), ("a2", "ptr", Bo), ("a3", "ptr", C)])
    return instrs, exp, qk.DONE_OFFSET, qk.DONE_VALUE, seed


LOOP_KERNELS = {
    "vvadd_loop": vvadd_loop,
    "dot_loop": dot_loop,
    "fir_loop": fir_loop,
    "matmul_loop": matmul_loop,
}
