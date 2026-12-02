# Private designer smoke test for QUADRA Ultra (NOT the verification suite).
# Tiny assembler + in-order group-format ISS; compares the retire trace.
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly, Timer

NOP = 0x00000013
M32 = 0xFFFFFFFF

# ------------------------------------------------------------------ assembler
def r(f7, rs2, rs1, f3, rd, op): return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op
def i(imm, rs1, f3, rd, op): return ((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op
def s(imm, rs2, rs1, f3):
    imm &= 0xFFF
    return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 31) << 7) | 0x23
def b(off, rs2, rs1, f3):
    o = off & 0x1FFF
    return (((o >> 12) & 1) << 31) | (((o >> 5) & 0x3F) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | \
           (((o >> 1) & 0xF) << 8) | (((o >> 11) & 1) << 7) | 0x63
def jal(rd, off):
    o = off & 0x1FFFFF
    return (((o >> 20) & 1) << 31) | (((o >> 1) & 0x3FF) << 21) | (((o >> 11) & 1) << 20) | \
           (((o >> 12) & 0xFF) << 12) | (rd << 7) | 0x6F
def addi(rd, rs1, imm): return i(imm, rs1, 0, rd, 0x13)
def add(rd, a, c): return r(0, c, a, 0, rd, 0x33)
def sub(rd, a, c): return r(0x20, c, a, 0, rd, 0x33)
def mul(rd, a, c): return r(1, c, a, 0, rd, 0x33)
def lui(rd, imm20): return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | 0x37
def lw(rd, rs1, imm): return i(imm, rs1, 2, rd, 0x03)
def lb(rd, rs1, imm): return i(imm, rs1, 0, rd, 0x03)
def lbu(rd, rs1, imm): return i(imm, rs1, 4, rd, 0x03)
def lh(rd, rs1, imm): return i(imm, rs1, 1, rd, 0x03)
def sw(rs2, rs1, imm): return s(imm, rs2, rs1, 2)
def sh(rs2, rs1, imm): return s(imm, rs2, rs1, 1)
def sb(rs2, rs1, imm): return s(imm, rs2, rs1, 0)
def bne(a, c, off): return b(off, c, a, 1)
def beq(a, c, off): return b(off, c, a, 0)
def blt(a, c, off): return b(off, c, a, 4)
def jalr(rd, rs1, imm): return i(imm, rs1, 0, rd, 0x67)

def groups(gs):
    """list of groups (list of <=4 words) -> {addr: word}"""
    mem = {}
    for g, ws in enumerate(gs):
        ws = list(ws) + [NOP] * (4 - len(ws))
        for k, w in enumerate(ws):
            mem[16 * g + 4 * k] = w
    return mem

# ------------------------------------------------------------------ ISS
def sx(v, bits): v &= (1 << bits) - 1; return v - (1 << bits) if v >> (bits - 1) else v

def iss(imem, dmem, max_ret=5000):
    x = [0] * 32
    dm = dict(dmem)
    trace = []
    gpc = 0
    while len(trace) < max_ret:
        nxt = gpc + 16
        for k in range(4):
            pc = gpc + 4 * k
            w = imem.get(pc, 0)
            if w == NOP or (w & 0x7F) == 0x0F:
                continue
            op = w & 0x7F; rd = (w >> 7) & 31; f3 = (w >> 12) & 7; a = x[(w >> 15) & 31]; c = x[(w >> 20) & 31]
            f7 = w >> 25; ii = sx(w >> 20, 12)
            res = None; st = None; brk = False
            if op == 0x37: res = w & 0xFFFFF000
            elif op == 0x17: res = (pc + (w & 0xFFFFF000)) & M32
            elif op == 0x13:
                sh_ = ii & 31
                res = {0: a + ii, 2: int(sx(a, 32) < ii), 3: int(a < (ii & M32)), 4: a ^ (ii & M32),
                       6: a | (ii & M32), 7: a & (ii & M32), 1: a << sh_,
                       5: (sx(a, 32) >> sh_) if f7 == 0x20 else (a >> sh_)}[f3] & M32
            elif op == 0x33:
                sh_ = c & 31
                if f7 == 1: res = (a * c) & M32
                elif f7 == 0x20: res = ((a - c) if f3 == 0 else (sx(a, 32) >> sh_)) & M32
                else:
                    res = {0: a + c, 1: a << sh_, 2: int(sx(a, 32) < sx(c, 32)), 3: int(a < c), 4: a ^ c,
                           5: a >> sh_, 6: a | c, 7: a & c}[f3] & M32
            elif op == 0x03:
                ad = (a + ii) & M32; n = [1, 2, 4][f3 & 3]
                v = sum(dm.get((ad + j) & 0xFFFF, 0) << (8 * j) for j in range(n))
                res = (sx(v, 8 * n) & M32) if f3 < 4 else v
            elif op == 0x23:
                ad = (a + sx(((w >> 25) << 5) | ((w >> 7) & 31), 12)) & M32; n = [1, 2, 4][f3]
                for j in range(n): dm[(ad + j) & 0xFFFF] = (c >> (8 * j)) & 0xFF
                st = (ad, c & ((1 << (8 * n)) - 1) if n < 4 else c, f3)
            elif op == 0x63:
                o = sx((((w >> 31) & 1) << 12) | (((w >> 7) & 1) << 11) | (((w >> 25) & 0x3F) << 5) | (((w >> 8) & 0xF) << 1), 13)
                t = {0: a == c, 1: a != c, 4: sx(a, 32) < sx(c, 32), 5: sx(a, 32) >= sx(c, 32), 6: a < c, 7: a >= c}[f3]
                if t: nxt = (pc + o) & M32
                brk = True
            elif op == 0x6F:
                o = sx((((w >> 31) & 1) << 20) | (((w >> 12) & 0xFF) << 12) | (((w >> 20) & 1) << 11) | (((w >> 21) & 0x3FF) << 1), 21)
                res = gpc + 16; nxt = (pc + o) & M32; brk = True
            elif op == 0x67:
                res = gpc + 16; nxt = (a + ii) & M32 & ~1; brk = True
            if res is not None and rd != 0: x[rd] = res
            trace.append((pc, rd if (res is not None and rd != 0) else None,
                          res if (res is not None and rd != 0) else None, st))
            if brk: break
        if nxt == gpc and imem.get(gpc, 0) & 0x7F == 0x63:   # spin-on-self: done
            return trace, x, dm
        gpc = nxt
    return trace, x, dm

# ------------------------------------------------------------------ DUT helpers
_clk_task = None
def ensure_clock(dut):
    global _clk_task
    if _clk_task is None or _clk_task.done():
        _clk_task = cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
async def run_prog(dut, imem, dmem=None, max_cycles=3000):
    dmem = dmem or {}
    await Timer(1, "ns")
    dut.rst_n.value = 0
    for a in range(0, 0x400):
        dut.imem[a].value = (imem.get(a & ~3, NOP) >> (8 * (a & 3))) & 0xFF
    for a in range(0, 0x400):
        dut.dmem[a].value = dmem.get(a, 0)
    exp, xreg, dm = iss(imem, dmem)
    assert len(exp) < 5000, "ISS did not terminate (test-program bug)"
    ensure_clock(dut)
    for _ in range(3): await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    got = []
    for cyc in range(max_cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.halted_error.value) == 0, f"unexpected halt pc={int(dut.halt_pc.value):#x}"
        rv = int(dut.rt_valid.value)
        for k in range(4):
            if (rv >> k) & 1:
                wr_ = (int(dut.rt_wr.value) >> k) & 1
                st = None
                if (int(dut.rt_st.value) >> k) & 1:
                    st = (int(dut.rt_st_addr[k].value), int(dut.rt_st_data[k].value), int(dut.rt_st_size[k].value))
                got.append((int(dut.rt_pc[k].value), int(dut.rt_rd[k].value) if wr_ else None,
                            int(dut.rt_wdata[k].value) if wr_ else None, st))
        if len(got) >= len(exp) + 8:
            break
    n = len(exp)
    for idx in range(n):
        assert idx < len(got), f"only {len(got)} retirements of {n}"
        e, g = exp[idx], got[idx]
        if e[3] is not None and g[3] is not None:
            # store data compared on size
            msk = (1 << (8 * [1, 2, 4][e[3][2]])) - 1
            e = (e[0], e[1], e[2], (e[3][0], e[3][1] & msk, e[3][2]))
            g = (g[0], g[1], g[2], (g[3][0], g[3][1] & msk, g[3][2]))
        assert e == g, f"retire #{idx}: exp {e} got {g}"
    for k in range(1, 32):
        assert int(dut.dbg_arch_reg[k].value) == xreg[k], f"x{k}: exp {xreg[k]:#x} got {int(dut.dbg_arch_reg[k].value):#x}"
    for _ in range(5): await RisingEdge(dut.clk)
    await ReadOnly()
    for a, v in dm.items():
        if a < 0x400:
            assert int(dut.dmem[a].value) == v, f"dmem[{a:#x}] exp {v:#x} got {int(dut.dmem[a].value):#x}"
    dut._log.info(f"OK: {n} retirements, cycles={int(dut.dbg_cycle.value)}, instret={int(dut.dbg_instret.value)}")
    return int(dut.dbg_cycle.value)


@cocotb.test()
async def loop_sum(dut):
    """Counted loop with intra-group RAW/WAW, stores, final load + MUL, DONE store."""
    p = groups([
        [addi(1, 0, 10), addi(2, 0, 0), addi(3, 0, 0x100), addi(2, 2, 0)],
        [add(2, 2, 1), addi(1, 1, -1), sw(2, 3, 0), addi(3, 3, 4)],       # 0x10 loop
        [bne(1, 0, -0x10)],                                                # 0x20
        [lw(4, 3, -4), mul(5, 4, 4), addi(6, 0, 0x1F8), mul(7, 5, 5)],      # 0x30
        [sw(5, 6, 0), add(8, 7, 5), sub(9, 8, 7)],                          # 0x40
        [beq(0, 0, 0)],                                                    # 0x50 spin
    ])
    await run_prog(dut, p)


@cocotb.test()
async def call_ret_fwd(dut):
    """JAL / JALR fetch-hold, store->load forwarding (exact), inexact wait, byte/half, fwd mispredict."""
    p = groups([
        [addi(10, 0, 5), addi(11, 0, 7), lui(20, 0x12345), addi(21, 0, 0x80)],   # 0x00
        [jal(1, 0x90 - 0x10)],                                                  # 0x10 -> func, link 0x20
        [add(12, 10, 11), sw(12, 21, 0), lw(14, 21, 0), lb(13, 21, 0)],          # 0x20 exact fwd / inexact wait
        [sh(20, 21, 4), lh(15, 21, 4), lbu(16, 21, 5), sb(11, 21, 9)],           # 0x30
        [blt(10, 11, 0x60 - 0x40)],                                             # 0x40 not taken, predicted NT
        [blt(11, 10, 0x70 - 0x50)],                                             # 0x50 taken -> mispredict
        [addi(23, 0, 99), sw(23, 21, 12)],                                      # 0x60 wrong path
        [lw(17, 21, 8), sw(17, 0, 0x1F8), addi(24, 0, 1)],                      # 0x70
        [beq(0, 0, 0)],                                                         # 0x80 spin
        [mul(10, 10, 11), addi(22, 0, 3)],                                      # 0x90 func
        [jalr(0, 1, 0)],                                                        # 0xA0 return
    ])
    await run_prog(dut, p, max_cycles=1500)


@cocotb.test()
async def nested_and_pressure(dut):
    """Long dependent MUL chains + many loads/stores (ROB/IQ/LSQ pressure), nested branches."""
    p = groups([
        [addi(1, 0, 3), addi(2, 0, 1), addi(5, 0, 0x200), addi(6, 0, 0)],         # 0x00
        [mul(2, 2, 1), mul(2, 2, 1), mul(2, 2, 1), addi(1, 1, 1)],                 # 0x10 outer
        [sw(2, 5, 0), sw(1, 5, 4), lw(3, 5, 0), lw(4, 5, 4)],                      # 0x20
        [add(6, 6, 3), add(6, 6, 4), addi(5, 5, 8), addi(7, 1, -9)],               # 0x30
        [blt(7, 0, -0x30)],                                                        # 0x40 back to 0x10 while x1<9
        [lw(8, 5, -8), lb(9, 5, -7), sb(6, 5, 1), lbu(10, 5, 1)],                  # 0x50
        [sw(6, 0, 0x1F8)],                                                         # 0x60
        [beq(0, 0, 0)],                                                            # 0x70
    ])
    await run_prog(dut, p, max_cycles=3000)


# ------------------------------------------------------------------ random stress (ISS compared)
import random

def rand_prog(seed, ngroups=14, iters=6):
    rng = random.Random(seed)
    span = [31, 3, 1, 7][seed % 4]
    R = lambda: rng.randint(1, 15)
    S = lambda: rng.randint(0, 15)
    def alu():
        k = rng.randint(0, 13)
        d, a, c = R(), S(), S()
        return [add(d, a, c), sub(d, a, c), mul(d, a, c), addi(d, a, rng.randint(-2048, 2047)),
                r(0, c, a, 4, d, 0x33), r(0, c, a, 6, d, 0x33), r(0, c, a, 7, d, 0x33),
                r(0, c, a, 1, d, 0x33), r(0, c, a, 5, d, 0x33), r(0x20, c, a, 5, d, 0x33),
                r(0, c, a, 2, d, 0x33), r(0, c, a, 3, d, 0x33), lui(d, rng.randint(0, 0xFFFFF)),
                mul(d, a, a)][k]
    def mem():
        k = rng.randint(0, 7)
        d, c = R(), S()
        sz = [2, 1, 1, 0, 0, 2, 1, 0][k]
        off = rng.randint(0, span) * 4 + (rng.randint(0, 3) & ~((1 << sz) - 1))
        return [lw(d, 31, off), lh(d, 31, off), i(off, 31, 5, d, 3), lb(d, 31, off), lbu(d, 31, off),
                sw(c, 31, off), sh(c, 31, off), sb(c, 31, off)][k]
    gs = [[addi(31, 0, 0x100), addi(30, 0, iters), addi(1, 0, 1), addi(2, 0, -3)]]
    body0 = len(gs)
    for gi in range(ngroups):
        if rng.random() < 0.15 and gi < ngroups - 1:
            f3 = rng.choice([0, 1, 4, 5, 6, 7])
            gs.append([b(32, S(), S(), f3)])            # forward: skip next group
            continue
        gs.append([alu() if rng.random() < 0.6 else mem() for _ in range(4)])
    gs.append([addi(30, 30, -1)])
    gs.append([bne(30, 0, (body0 - len(gs)) * 16)])
    gs.append([sw(1, 0, 0x1F8)])
    gs.append([beq(0, 0, 0)])
    return groups(gs)

@cocotb.test()
async def random_stress(dut):
    """Random ALU/MUL/LD/ST groups with forward branches inside a counted loop."""
    seeds = list(range(1, int(__import__("os").environ.get("NSEEDS", "40")) + 1))
    dut._log.info(f"seeds {seeds[0]}..{seeds[-1]}")
    total = 0
    for sd in seeds:
        p = rand_prog(sd)
        dut._log.info(f"seed {sd}")
        total += await run_prog(dut, p, max_cycles=4000)
    dut._log.info(f"random total cycles {total}")


# ------------------------------------------------------------------ halt-on-exception
async def run_halt(dut, imem, exp_cause, exp_pc, dmem=None):
    dmem = dmem or {}
    for a in range(0, 0x200):
        dut.imem[a].value = (imem.get(a & ~3, NOP) >> (8 * (a & 3))) & 0xFF
    for a in range(0, 0x400):
        dut.dmem[a].value = dmem.get(a, 0)
    ensure_clock(dut)
    dut.rst_n.value = 0
    for _ in range(3): await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    pcs = []
    for _ in range(300):
        await RisingEdge(dut.clk)
        await ReadOnly()
        rv = int(dut.rt_valid.value)
        for k in range(4):
            if (rv >> k) & 1: pcs.append(int(dut.rt_pc[k].value))
        if int(dut.halted_error.value): break
    assert int(dut.halted_error.value) == 1, "did not halt"
    assert int(dut.halt_cause.value) == exp_cause, f"cause {int(dut.halt_cause.value)}"
    assert int(dut.halt_pc.value) == exp_pc, f"halt_pc {int(dut.halt_pc.value):#x}"
    n = len(pcs)
    for _ in range(20):
        await RisingEdge(dut.clk); await ReadOnly()
        assert int(dut.rt_valid.value) == 0
    dut._log.info(f"halt ok cause={exp_cause} pc={exp_pc:#x} after {n} retirements; dmem[0x40]={int(dut.dmem[0x40].value)}")
    return pcs

@cocotb.test()
async def halt_illegal(dut):
    p = groups([[addi(1, 0, 7), sw(1, 0, 0x40), addi(2, 1, 1), 0xFFFFFFFF], [addi(3, 0, 1)], [beq(0, 0, 0)]])
    pcs = await run_halt(dut, p, 0, 0x0C)
    assert pcs == [0x0, 0x4, 0x8]
    assert int(dut.dmem[0x40].value) == 7   # committed store drained after halt

@cocotb.test()
async def halt_misaligned_load(dut):
    p = groups([[addi(1, 0, 0x41), addi(2, 0, 5)], [mul(3, 2, 2), lw(4, 1, 0), addi(5, 0, 9)], [beq(0, 0, 0)]])
    await run_halt(dut, p, 1, 0x14)

@cocotb.test()
async def halt_misaligned_jalr(dut):
    p = groups([[addi(1, 0, 0x24)], [jalr(5, 1, 0)], [addi(3, 0, 1)], [beq(0, 0, 0)]])
    await run_halt(dut, p, 2, 0x10)


# ------------------------------------------------------------------ timing sanity
async def retire_cycles(dut, imem, ncyc=200):
    await Timer(1, "ns")
    dut.rst_n.value = 0
    for a in range(0, 0x400):
        dut.imem[a].value = (imem.get(a & ~3, NOP) >> (8 * (a & 3))) & 0xFF
    ensure_clock(dut)
    for _ in range(3): await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    out = {}
    for _ in range(ncyc):
        await RisingEdge(dut.clk); await ReadOnly()
        rv = int(dut.rt_valid.value)
        for k in range(4):
            if (rv >> k) & 1: out.setdefault(int(dut.rt_pc[k].value), int(dut.dbg_cycle.value))
    return out

@cocotb.test()
async def timing_b2b(dut):
    """16 dependent ADDIs: retire 1/cycle (back-to-back wakeup). Dependent MUL chain likewise."""
    p = groups([[addi(1, 1, 1)] * 4 for _ in range(4)] + [[mul(2, 1, 1), mul(2, 2, 2), mul(2, 2, 1), mul(2, 2, 1)]] + [[beq(0, 0, 0)]])
    t = await retire_cycles(dut, p)
    seq = [t[a] for a in range(0, 0x50, 4)]
    d = [b_ - a_ for a_, b_ in zip(seq, seq[1:])]
    dut._log.info(f"retire cycle deltas {d}")
    assert all(x == 1 for x in d[1:]), d

@cocotb.test()
async def timing_load_use(dut):
    """lw -> dependent add: dependent selected exactly 2 cycles after the load (load-use = 2)."""
    p = groups([[addi(1, 0, 0x80)], [lw(2, 1, 0), addi(3, 2, 1), addi(4, 3, 1), addi(5, 4, 1)], [beq(0, 0, 0)]])
    t = await retire_cycles(dut, p)
    dut._log.info(f"retire cycles: lw {t[0x10]} add {t[0x14]} add {t[0x18]} add {t[0x1c]}")
    # load: sel c, AGU c+1, pick c+1, MEM c+2 (complete) -> retire c+3; dependent sel c+2, EX c+3 -> retire c+4
    assert t[0x14] - t[0x10] == 1 and t[0x18] - t[0x14] == 1, t


# ------------------------------------------------------------------ store buffer (v1.3 CHG-001)
import os

class Cov:
    """Per-cycle coverage monitor (internal signals, smoke-test only)."""
    def __init__(self, dut):
        self.dut = dut; self.sb_fwd = 0; self.sb_wait = 0; self.sb_max = 0
        self.full_lanes = 0; self.drain_max = 0; self.mix = 0; self.run = True
    async def mon(self):
        d = self.dut
        while self.run:
            await RisingEdge(d.clk); await ReadOnly()
            self.sb_fwd += int(d.u_lsq.cov_sb_fwd.value)
            self.sb_wait += int(d.u_lsq.cov_sb_wait.value)
            self.sb_max = max(self.sb_max, int(d.dbg_sb_count.value))
            lc = int(d.u_lsq.cov_lane_claim.value); claims = [(lc >> l) & 1 for l in range(4)]
            if all(claims): self.full_lanes += 1
            we = int(d.u_lsq.sb_drn_q.value)
            self.drain_max = max(self.drain_max, we)
            if we and any(claims): self.mix += 1

def nsb(dut): return 1 << (len(dut.dbg_sb_count) - 1)
NMPORT_ENV = int(os.environ.get("QU_NMPORT", "4"))

@cocotb.test()
async def sb_forward_sweep(dut):
    """Store, then a dependent delay chain of length g, then loads: the loads slide across
    LSQ-forward / SB-forward / SB-inexact-wait / post-drain windows."""
    cov = Cov(dut)
    for g in range(0, 28):
        chain = [addi(6, 6, 0)] * g
        gs = [[addi(1, 0, 0x100), lui(2, 0xABCDE), addi(5, 0, 0x5A5), addi(6, 0, 0x100)],
              [addi(2, 2, 0x123), sh(5, 1, 8), sb(5, 1, 13), sw(5, 1, 20)],
              [sw(2, 1, 0), sw(5, 1, 24)]]
        gs += [chain[i:i + 4] for i in range(0, len(chain), 4)]
        gs += [[lw(10, 6, 0), lh(11, 6, 8), lbu(12, 6, 13), lb(13, 6, 1)],     # exact, exact, exact, inexact
               [lw(14, 6, 20), i(24, 6, 5, 15, 3), add(16, 10, 13)],
               [sw(16, 0, 0x1F8)], [beq(0, 0, 0)]]
        cocotb.start_soon(cov.mon()) if g == 0 else None
        await run_prog(dut, groups(gs), max_cycles=400)
    cov.run = False
    dut._log.info(f"sb cov: fwd-from-SB cycles={cov.sb_fwd} SB-inexact-wait cycles={cov.sb_wait}")
    assert cov.sb_fwd > 0 and cov.sb_wait > 0, "SB forwarding / inexact-wait not exercised"

@cocotb.test()
async def sb_full_and_wide_ports(dut):
    """Bursts of 4 stores/group fill the SB (retire stall); 4-load groups claim every lane;
    drains and loads share the ports."""
    cov = Cov(dut)
    cocotb.start_soon(cov.mon())
    gs = [[addi(1, 0, 0x100), addi(2, 0, 7), addi(3, 0, 0x200), addi(4, 0, 9)],
          [lw(22, 3, 32), lw(23, 3, 36), lbu(24, 3, 40), lh(25, 3, 44)]]   # 4 picks, SB empty
    for k in range(8):
        gs.append([sw(2, 1, 16 * k + 0), sw(4, 1, 16 * k + 4), sh(2, 1, 16 * k + 8), sb(4, 1, 16 * k + 12)])
    gs.append([lw(10, 3, 0), lw(11, 3, 4), lw(12, 3, 8), lw(13, 3, 12)])       # 4 independent loads
    gs.append([lw(14, 1, 0), lw(15, 1, 20), lh(16, 1, 40), lbu(17, 1, 60)])    # loads vs draining SB
    for k in range(4):
        gs.append([sw(10, 3, 64 + 8 * k), lw(18, 3, 16 * k), lw(19, 3, 4 + 16 * k), lw(20, 3, 8 + 16 * k)])
    gs.append([add(21, 14, 15), add(21, 21, 16), add(21, 21, 17)])
    gs.append([sw(21, 0, 0x1F8)])
    gs.append([beq(0, 0, 0)])
    dm = {0x200 + j: (j * 37) & 0xFF for j in range(64)}
    await run_prog(dut, groups(gs), dm, max_cycles=600)
    cov.run = False
    dut._log.info(f"sb cov: sb_max={cov.sb_max} (NSB={nsb(dut)}), cycles with all lanes claimed="
                  f"{cov.full_lanes}, max drains/cycle={cov.drain_max}, drain+load cycles={cov.mix}")
    assert cov.sb_max == nsb(dut), "SB never full"
    assert cov.drain_max == min(NMPORT_ENV, nsb(dut)), "never drained on every port"
    if NMPORT_ENV >= 4:
        assert cov.full_lanes > 0, "never picked 4 loads in one cycle"
    assert cov.mix > 0, "drains and loads never shared the ports"
