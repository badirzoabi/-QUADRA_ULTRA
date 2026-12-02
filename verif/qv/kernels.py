"""Benchmark kernels for QUADRA Ultra (vector add, dot product, FIR, matrix
multiply, median).

Written for this core: loop-based (exercising the static backward-taken
predictor, loop-exit mispredicts and the LSQ), inputs pre-seeded in DMEM via
DMEM_INIT, results checked by the ISS *and* by an independent Python
reference.  Same DONE convention as the predecessor kernels
(PROJECT_B/verif/bench/kernels.py): store DONE_VALUE=1 to 0x1F8, then spin
on `BEQ x0,x0,self`.

Data layout (all < 0x1F0, word aligned, x0-relative addressing):
  input A  @ 0x000, input B @ 0x080, output @ 0x100, scalar result @ 0x1F0.

median() calls the real GCC-compiled median() from riscv-tests (BSD-3),
pinned below (same text as PROJECT_B/verif/bench/c_kernels.py).
"""

from . import builder, isa
from .builder import dmem_words
from .directed import DONE
from .gcc_import import translate_gcc_asm

M32 = isa.MASK32
A, B, OUT, RES = 0x000, 0x080, 0x100, 0x1F0


def _vals(n, seed, lo=-50, hi=50):
    x = seed
    out = []
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(lo + x % (hi - lo + 1))
    return out


def _words(d, base, vals):
    d.update(dmem_words(base, [v & M32 for v in vals]))


class Kernel:
    def __init__(self, name, asm, dmem_init, expected):
        self.name = name
        self.asm = asm
        self.dmem_init = dmem_init
        self.expected = expected   # word addr -> value
        self._prog = None

    @property
    def prog(self):
        if self._prog is None:
            self._prog = builder.assemble(self.asm, self.dmem_init, self.name)
        return self._prog


def vector_add(n=16):
    a, b = _vals(n, 1), _vals(n, 2)
    d = {}
    _words(d, A, a)
    _words(d, B, b)
    asm = f"""
    ADDI x10, x0, 0
    ADDI x11, x0, {4 * n}
loop:
    LW  x1, {A}(x10)
    LW  x2, {B}(x10)
    ADD x3, x1, x2
    SW  x3, {OUT}(x10)
    ADDI x10, x10, 4
    BNE x10, x11, loop
""" + DONE
    exp = {OUT + 4 * i: (a[i] + b[i]) & M32 for i in range(n)}
    return Kernel("vector_add", asm, d, exp)


def dot_product(n=16):
    a, b = _vals(n, 3, -1000, 1000), _vals(n, 4, -1000, 1000)
    d = {}
    _words(d, A, a)
    _words(d, B, b)
    asm = f"""
    ADDI x10, x0, 0
    ADDI x11, x0, {4 * n}
    ADDI x5, x0, 0
    ADDI x6, x0, 0
loop:
    LW  x1, {A}(x10)
    LW  x2, {B}(x10)
    LW  x3, {A + 4}(x10)
    LW  x4, {B + 4}(x10)
    MUL x1, x1, x2
    MUL x3, x3, x4
    ADD x5, x5, x1
    ADD x6, x6, x3
    ADDI x10, x10, 8
    BLT x10, x11, loop
    ADD x5, x5, x6
    SW x5, {RES}(x0)
""" + DONE
    exp = {RES: sum(x * y for x, y in zip(a, b)) & M32}
    return Kernel("dot_product", asm, d, exp)


def fir(n_out=12, taps=4):
    h = _vals(taps, 5, -8, 8)
    x = _vals(n_out + taps - 1, 6, -100, 100)
    d = {}
    _words(d, A, h)
    _words(d, B, x)
    # y[k] = sum_j h[j] * x[k + taps-1 - j], k = 0..n_out-1
    asm = f"""
    ADDI x10, x0, 0              # k*4
    ADDI x11, x0, {4 * n_out}
outer:
    ADDI x5, x0, 0               # acc
    ADDI x12, x0, 0              # j*4
    ADDI x13, x10, {4 * (taps - 1)}   # (k + taps-1)*4
inner:
    LW  x1, {A}(x12)
    LW  x2, {B}(x13)
    MUL x3, x1, x2
    ADD x5, x5, x3
    ADDI x12, x12, 4
    ADDI x13, x13, -4
    ADDI x14, x0, {4 * taps}
    BNE x12, x14, inner
    SW  x5, {OUT}(x10)
    ADDI x10, x10, 4
    BNE x10, x11, outer
""" + DONE
    exp = {}
    for k in range(n_out):
        exp[OUT + 4 * k] = sum(h[j] * x[k + taps - 1 - j] for j in range(taps)) & M32
    return Kernel("fir", asm, d, exp)


def matmul(n=4):
    a, b = _vals(n * n, 7, -20, 20), _vals(n * n, 8, -20, 20)
    d = {}
    _words(d, A, a)
    _words(d, B, b)
    asm = f"""
    ADDI x20, x0, 0          # i*4n (row offset)
    ADDI x23, x0, {4 * n * n}
    ADDI x24, x0, {4 * n}
iloop:
    ADDI x21, x0, 0          # j*4
jloop:
    ADDI x5, x0, 0           # acc
    ADDI x22, x0, 0          # k*4
    ADD  x15, x20, x0        # &A[i][0]
    ADD  x16, x21, x0        # &B[0][j]
kloop:
    LW  x1, {A}(x15)
    LW  x2, {B}(x16)
    MUL x3, x1, x2
    ADD x5, x5, x3
    ADDI x15, x15, 4
    ADDI x16, x16, {4 * n}
    ADDI x22, x22, 4
    BNE x22, x24, kloop
    ADD x17, x20, x21
    SW  x5, {OUT}(x17)
    ADDI x21, x21, 4
    BNE x21, x24, jloop
    ADDI x20, x20, {4 * n}
    BNE x20, x23, iloop
""" + DONE
    exp = {}
    for i in range(n):
        for j in range(n):
            exp[OUT + 4 * (i * n + j)] = sum(a[i * n + k] * b[k * n + j] for k in range(n)) & M32
    return Kernel("matmul", asm, d, exp)


MEDIAN_GCC_ASM = """
median:
	sw	zero,0(a2)
	slli	a4,a0,2
	addi	a4,a4,-4
	add	a5,a2,a4
	sw	zero,0(a5)
	li	a5,2
	ble	a0,a5,.L1
	addi	a5,a2,4
	add	a2,a2,a4
	j	.L9
.L4:
	ble	a3,a0,.L6
	sw	a3,0(a5)
	j	.L5
.L6:
	sw	a0,0(a5)
	j	.L5
.L3:
	bge	a3,a0,.L7
	sw	a3,0(a5)
.L5:
	addi	a1,a1,4
	addi	a5,a5,4
	beq	a5,a2,.L1
.L9:
	lw	a3,0(a1)
	lw	a4,4(a1)
	lw	a0,8(a1)
	bge	a3,a4,.L3
	bge	a4,a0,.L4
	sw	a4,0(a5)
	j	.L5
.L7:
	ble	a4,a0,.L8
	sw	a4,0(a5)
	j	.L5
.L8:
	sw	a0,0(a5)
	j	.L5
.L1:
	ret
"""

MEDIAN_C = r"""
void median( int n, int input[], int results[] )
{
  int A, B, C, i;
  results[0]   = 0;
  results[n-1] = 0;
  for ( i = 1; i < (n-1); i++ ) {
    A = input[i-1];
    B = input[i];
    C = input[i+1];
    if ( A < B ) {
      if ( B < C ) results[i] = B;
      else if ( C < A ) results[i] = A;
      else results[i] = C;
    } else {
      if ( A < C ) results[i] = A;
      else if ( C < B ) results[i] = B;
      else results[i] = C;
    }
  }
}
"""


def median_ref(v):
    n = len(v)
    r = [0] * n
    for i in range(1, n - 1):
        a, b, c = v[i - 1], v[i], v[i + 1]
        if a < b:
            r[i] = b if b < c else (a if c < a else c)
        else:
            r[i] = a if a < c else (b if c < b else c)
    return r


def median(n=24, gcc_asm=None):
    v = _vals(n, 9, -100, 100)
    d = {}
    _words(d, A, v)
    body = translate_gcc_asm(gcc_asm or MEDIAN_GCC_ASM)
    asm = f"""
    ADDI a0, x0, {n}
    ADDI a1, x0, {A}
    ADDI a2, x0, {OUT}
    JAL ra, median
""" + DONE + body
    exp = {OUT + 4 * i: x & M32 for i, x in enumerate(median_ref(v))}
    return Kernel("median", asm, d, exp)


KERNELS = {
    "vector_add": vector_add,
    "dot_product": dot_product,
    "fir": fir,
    "matmul": matmul,
    "median": median,
}
