"""Constrained-random RV32I+MUL program generator for QUADRA Ultra.

Properties (all programs terminate with the DONE store + spin):
* heavy register reuse: data ops draw rd/rs from a tiny pool (x1..x7) -> dense
  RAW/WAR/WAW chains, both inside a group and across groups;
* loads/stores of mixed sizes, naturally aligned, into a small window
  (WIN bytes at WBASE) -> constant aliasing / partial overlap, every
  forwarding case; some addresses are data-dependent (computed from pool
  registers), so older stores frequently have late addresses;
* forward branches (random conditions on pool registers) -> mispredicts and
  correctly-predicted not-taken branches; nested forward branches;
* bounded loops (dedicated counters x28/x29 that nothing else writes) ->
  backward predicted-taken branches and loop-exit mispredicts;
* calls (JAL x27) to leaf functions placed after the spin, returning with
  JALR x0, 0(x27) -> JAL + JALR fetch-hold; computed JALR jumps via LA.

* v1.3 (CHG-001) store-buffer stress: dense bursts of 4-16 stores
  (mixed sizes, aliasing the window, some through x30 with a 64 KiB alias
  offset) followed by loads of the same bytes, so stores retire 4 per cycle,
  the 8-entry SB fills, and loads forward from / wait on SB and LSQ entries.

Reserved: x27 link, x28/x29 loop counters, x30 address temp, x31 window
base.  x8..x26 are written only by straight-line code (extra rename
pressure on the free list).
"""

import random

from .directed import DONE

POOL = [1, 2, 3, 4, 5, 6, 7]
WIDE = list(range(1, 27))
WBASE = 0x100
WIN = 32

R_OPS = ["ADD", "SUB", "SLL", "SLT", "SLTU", "XOR", "SRL", "SRA", "OR", "AND", "MUL", "MUL"]
I_OPS = ["ADDI", "SLTI", "SLTIU", "XORI", "ORI", "ANDI"]
SH_OPS = ["SLLI", "SRLI", "SRAI"]
LOADS = [("LB", 0), ("LBU", 0), ("LH", 1), ("LHU", 1), ("LW", 2), ("LW", 2)]
STORES = [("SB", 0), ("SH", 1), ("SW", 2), ("SW", 2)]
BR = ["BEQ", "BNE", "BLT", "BGE", "BLTU", "BGEU"]


class Gen:
    def __init__(self, seed, length=120, win=WIN):
        self.r = random.Random(seed)
        self.seed = seed
        self.length = length
        self.win = win
        self.lab = 0
        self.funcs = []
        self.dmem_init = {}

    def label(self, p="L"):
        self.lab += 1
        return f"{p}{self.lab}"

    def reg(self, wide=False):
        r = self.r
        if wide and r.random() < 0.2:
            return r.choice(WIDE)
        return r.choice(POOL)

    def src(self):
        r = self.r
        x = r.random()
        if x < 0.06:
            return 0
        if x < 0.12:
            return r.choice(WIDE)
        return r.choice(POOL)

    def imm12(self):
        r = self.r
        return r.choice([0, 1, -1, 2047, -2048, r.randint(-2048, 2047), r.randint(-16, 16)])

    def alu(self):
        r = self.r
        k = r.random()
        rd = self.reg(wide=True)
        if k < 0.45:
            return f"{r.choice(R_OPS)} x{rd}, x{self.src()}, x{self.src()}"
        if k < 0.8:
            return f"{r.choice(I_OPS)} x{rd}, x{self.src()}, {self.imm12()}"
        if k < 0.9:
            return f"{r.choice(SH_OPS)} x{rd}, x{self.src()}, {r.randint(0, 31)}"
        if k < 0.95:
            return f"LUI x{rd}, {r.randint(0, 0xFFFFF)}"
        return f"AUIPC x{rd}, {r.randint(0, 0xFFFFF)}"

    def mem(self):
        r = self.r
        out = []
        is_load = r.random() < 0.5
        mn, sz = r.choice(LOADS if is_load else STORES)
        if r.random() < 0.25:
            # data-dependent address: x30 = WBASE + (rs & mask)
            mask = (self.win - 1) & ~((1 << sz) - 1)
            out.append(f"ANDI x30, x{r.choice(POOL)}, {mask}")
            out.append("ADD x30, x30, x31")
            base, off = 30, 0
        else:
            base, off = 31, r.randrange(0, self.win, 1 << sz)
        if is_load:
            out.append(f"{mn} x{self.reg()}, {off}(x{base})")
        else:
            out.append(f"{mn} x{self.src()}, {off}(x{base})")
        return out

    def burst(self):
        """Store/load burst for the store buffer (v1.3)."""
        r = self.r
        out = []
        n_st = r.randint(4, 16)
        for _ in range(n_st):
            mn, sz = r.choice(STORES)
            off = r.randrange(0, self.win, 1 << sz)
            if r.random() < 0.1:
                # same DMEM bytes through a +64 KiB alias (BUG-007 overlap rule)
                out.append(f"LUI x30, 0x10")
                out.append("ADD x30, x30, x31")
                out.append(f"{mn} x{self.src()}, {off}(x30)")
            else:
                out.append(f"{mn} x{self.src()}, {off}(x31)")
            if r.random() < 0.25:
                lm, lsz = r.choice(LOADS)
                out.append(f"{lm} x{self.reg()}, {r.randrange(0, self.win, 1 << lsz)}(x31)")
        for _ in range(r.randint(2, 8)):
            lm, lsz = r.choice(LOADS)
            out.append(f"{lm} x{self.reg()}, {r.randrange(0, self.win, 1 << lsz)}(x31)")
        return out

    def straight(self, n):
        out = []
        for _ in range(n):
            out += self.mem() if self.r.random() < 0.4 else [self.alu()]
        return out

    def block(self, budget, depth=0, in_func=False):
        r = self.r
        out = []
        while budget > 0:
            k = r.random()
            if k < 0.10:
                b = self.burst()
                out += b
                budget -= len(b) // 2
            elif k < 0.55 or depth > 2:
                n = r.randint(1, 6)
                out += self.straight(n)
                budget -= n
            elif k < 0.72:
                # forward branch over a small block
                lab = self.label("F")
                out.append(f"{r.choice(BR)} x{self.src()}, x{self.src()}, {lab}")
                inner = r.randint(1, 6)
                out += self.block(inner, depth + 1, in_func)
                out.append(f"{lab}:")
                budget -= inner + 1
            elif k < 0.84 and depth < 2:
                cnt = "x29" if depth == 0 else "x28"
                lab = self.label("B")
                iters = r.randint(1, 4)
                out.append(f"ADDI {cnt}, x0, {iters}")
                out.append(f"{lab}:")
                inner = r.randint(2, 8)
                out += self.block(inner, depth + 1, in_func)
                out.append(f"ADDI {cnt}, {cnt}, -1")
                out.append(f"BNE {cnt}, x0, {lab}")
                budget -= (inner + 3) * iters
            elif k < 0.92 and not in_func:
                f = self.label("FN")
                self.funcs.append(f)
                out.append(f"JAL x27, {f}")
                budget -= 4
            else:
                lab = self.label("J")
                out.append(f"LA x30, {lab}")
                out.append("JALR x0, 0(x30)" if r.random() < 0.5 else f"JALR x{self.reg()}, 0(x30)")
                out += self.straight(r.randint(0, 2))  # skipped (wrong path)
                out.append(f"{lab}:")
                budget -= 3
        return out

    def program(self):
        r = self.r
        lines = [f"LI x31, {WBASE}"]
        for reg in POOL + [r.choice(WIDE) for _ in range(4)]:
            lines.append(f"LI x{reg}, {r.choice([r.randint(-2048, 2047), r.getrandbits(32), 0x80000000, 1, -1])}")
        # seed the window
        for a in range(WBASE, WBASE + self.win):
            self.dmem_init[a] = r.getrandbits(8)
        lines += self.block(self.length)
        body = "\n".join("    " + l if not l.endswith(":") else l for l in lines)
        funcs = []
        for f in self.funcs:
            # depth=2: no loops inside functions (a caller may sit inside an
            # x28 loop), no nested calls; forward branches / JALR allowed.
            fb = self.block(r.randint(2, 8), depth=2, in_func=True)
            funcs.append(f"{f}:\n" + "\n".join("    " + l if not l.endswith(":") else l for l in fb)
                         + "\n    JALR x0, 0(x27)")
        return body + "\n" + DONE + "\n" + "\n".join(funcs) + "\n"


def make(seed, length=120, win=WIN):
    g = Gen(seed, length, win)
    asm = g.program()
    return asm, g.dmem_init
