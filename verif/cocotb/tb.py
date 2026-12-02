"""cocotb harness for quadra_ultra_top (SPEC.md v1.3 §13/§14), RTL-blind.

Per test:
  1. build the program (packer-lite) and run the golden ISS;
  2. preload IMEM/DMEM through the top-level `imem`/`dmem` arrays (VPI),
     clearing whatever the previous test in the same simulation left;
  3. reset, then every cycle sample rt_* in program order and compare each
     retirement against the ISS stream (fail at the first divergence);
  4. end of run:
       DONE programs  - after the stream, only retirements of the spin
                        branch are allowed; wait until DMEM[0x1F8] == DONE,
                        then DRAIN_CYCLES more (§8 drain, §11), during
                        which dbg_recovery_pending must stay 0 (the spin is
                        predicted taken, v1.2 BUG-004; RTL only);
       halting programs - halted_error must rise with the expected
                        halt_cause/halt_pc and nothing may retire after;
                        wait DRAIN_CYCLES for committed stores to drain;
     then compare dbg_arch_reg[0..31] and every touched / windowed DMEM
     byte against the ISS, and dbg_instret / dbg_cycle against the counts;
  5. watchdog: no-retire timeout (deadlock) and total-cycle limit (livelock).

Port shapes: rt_valid/rt_wr/rt_st are packed [3:0] (v1.1 BUG-003); the
multi-bit rt_* are unpacked [4]; dbg_arch_reg is [32].  Accessors accept
either packed or unpacked forms so a shape slip shows up as a clear error,
not a crash.

v1.3 (CHG-001): occupancy invariants are rob<=16, iq<=16, lsq<=NLSQ=16,
sb<=NSB=8, 16<=free<=32; `dbg_sb_count` is required.  With
watch_stores=True the harness also records, per retired store, the first
cycle its bytes are visible in DMEM (for the §8 drain-timing assertions).

QV_STUB=1 (set by the Makefile when RTL_DIR is empty) disables the checks
that only make sense on the real core: occupancy invariants / events and
performance assertions.
"""

import os
import sys

import cocotb
import cocotb.handle
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, "..")))

from qv import builder, isa, iss  # noqa: E402

STUB = os.environ.get("QV_STUB", "0") == "1"
NROB, NIQ, NLSQ, NSB = 16, 16, 16, 8          # SPEC v1.3 §0
FREE_MIN, FREE_MAX = 64 - 32 - NROB, 64 - 32  # NPREG-32-NROB .. NPREG-32
DRAIN_CYCLES = 12
STALL_LIMIT = int(os.environ.get("QV_STALL_LIMIT", "1000"))
DONE_ADDR, DONE_VALUE = 0x1F8, 1
IMEM_BYTES = DMEM_BYTES = 65536

_prev = {"imem_end": 0, "dmem": set()}


class DivergenceError(AssertionError):
    pass


# ------------------------------------------------------------ accessors ---
class Lanes:
    """Reads lane k of a port that may be packed [N-1:0][W-1:0] or unpacked [N]."""

    def __init__(self, handle, width, name):
        self.h = handle
        self.w = width
        self.name = name
        # packed vectors are plain value handles; unpacked arrays are indexable
        self.unpacked = getattr(handle, "_type", "") == "GPI_ARRAY"

    def get(self, k):
        if self.unpacked:
            return int(self.h[k].value)
        return (int(self.h.value) >> (k * self.w)) & ((1 << self.w) - 1)


class Mem:
    """Byte view of a top-level memory array (byte-, word- or group-wide)."""

    def __init__(self, handle, nbytes, name):
        self.h = handle
        self.name = name
        n = len(handle)
        if nbytes % n:
            raise AssertionError(f"{name}: {n} elements does not divide {nbytes} bytes")
        self.ew = nbytes // n  # bytes per element
        self.nbytes = nbytes

    def write_bytes(self, items):
        """items: dict byte_addr -> byte."""
        if self.ew == 1:
            for a, b in items.items():
                self.h[a].value = b & 0xFF
            return
        elems = {}
        for a in items:
            elems.setdefault(a // self.ew, None)
        for e in elems:
            cur = int(self.h[e].value)
            for i in range(self.ew):
                a = e * self.ew + i
                if a in items:
                    cur = (cur & ~(0xFF << (8 * i))) | ((items[a] & 0xFF) << (8 * i))
            self.h[e].value = cur

    def read_byte(self, a):
        a %= self.nbytes
        if self.ew == 1:
            return int(self.h[a].value)
        return (int(self.h[a // self.ew].value) >> (8 * (a % self.ew))) & 0xFF

    def read_word(self, a):
        return sum(self.read_byte(a + i) << (8 * i) for i in range(4))


def _mem_handle(dut, name):
    try:
        return getattr(dut, name)
    except AttributeError as e:
        raise AssertionError(f"quadra_ultra_top must contain a memory array named `{name}` (SPEC §13)") from e


# --------------------------------------------------------------- result ---
class RunResult:
    def __init__(self):
        self.retire_cycle = []     # per ISS stream index: cycle it retired
        self.cycles = 0
        self.dut_retires = 0
        self.occ = {"rob_max": 0, "iq_max": 0, "lsq_max": 0, "sb_max": 0, "free_min": 999,
                    "rob_full_alone": 0, "lsq_full": 0, "sb_full": 0, "iq_full": 0,
                    "recovery_cycles": 0, "fetch_hold_cycles": 0}
        self.store_visible = {}    # ISS stream index of a store -> first cycle its bytes are in DMEM
        self.done_cycle = None     # cycle the DONE store retired
        self.halt_cycle = None


# ------------------------------------------------------------------ TB ----
class QuadraTB:
    def __init__(self, dut, prog, name="prog", window=(0, 0x200), max_cycles=None, watch_stores=False):
        self.dut = dut
        self.watch_stores = watch_stores
        self.prog = prog
        self.name = name
        self.window = window
        self.res = iss.run_program(prog)
        if self.res.status == "timeout":
            raise AssertionError(f"{name}: ISS did not terminate")
        self.exp = self.res.retires
        n = len(self.exp)
        self.max_cycles = max_cycles or (4000 + 40 * n)
        self.log = dut._log

    # -------------------------------------------------------------- setup --
    def _bind(self):
        d = self.dut
        self.rt_valid = d.rt_valid
        self.rt_wr = Lanes(d.rt_wr, 1, "rt_wr")
        self.rt_st = Lanes(d.rt_st, 1, "rt_st")
        self.rt_pc = Lanes(d.rt_pc, 32, "rt_pc")
        self.rt_rd = Lanes(d.rt_rd, 5, "rt_rd")
        self.rt_wdata = Lanes(d.rt_wdata, 32, "rt_wdata")
        self.rt_st_addr = Lanes(d.rt_st_addr, 32, "rt_st_addr")
        self.rt_st_data = Lanes(d.rt_st_data, 32, "rt_st_data")
        self.rt_st_size = Lanes(d.rt_st_size, 2, "rt_st_size")
        self.arch = Lanes(d.dbg_arch_reg, 32, "dbg_arch_reg")
        self.imem = Mem(_mem_handle(d, "imem"), IMEM_BYTES, "imem")
        self.dmem = Mem(_mem_handle(d, "dmem"), DMEM_BYTES, "dmem")
        if not STUB and not hasattr(d, "dbg_sb_count"):
            raise AssertionError("quadra_ultra_top has no dbg_sb_count port: not a SPEC v1.3 top (§13, CHG-001)")

    def _dmem_check_set(self):
        s = set(self.res.touched) | set(self.prog.dmem_init)
        s |= set(range(self.window[0], self.window[1]))
        return s

    def _preload(self):
        img = self.prog.imem_bytes()
        end = max(len(img), _prev["imem_end"])
        items = {a: 0 for a in range(len(img), end)}
        items.update({a: b for a, b in enumerate(img)})
        # one zero group past the end so sequential over-fetch sees ILLEGAL, not stale code
        for a in range(len(img), len(img) + 64):
            items.setdefault(a, 0)
        self.imem.write_bytes(items)
        _prev["imem_end"] = len(img) + 64

        dm = {a: 0 for a in _prev["dmem"]}
        for a in self._dmem_check_set():
            dm[a] = self.res.dmem_init[a]
        for a, b in self.prog.dmem_init.items():
            dm[a] = b
        self.dmem.write_bytes(dm)
        _prev["dmem"] = set(dm)

    async def _reset(self):
        d = self.dut
        cocotb.start_soon(Clock(d.clk, 10, units="ns").start())
        d.rst_n.value = 0
        await Timer(1, units="ns")
        for _ in range(3):
            await RisingEdge(d.clk)
        self._preload()
        await RisingEdge(d.clk)
        await FallingEdge(d.clk)
        d.rst_n.value = 1

    # ---------------------------------------------------------- messages --
    def _ctx(self, i):
        lo, hi = max(0, i - 4), min(len(self.exp), i + 3)
        lines = []
        for j in range(lo, hi):
            mark = "->" if j == i else "  "
            lines.append(f"   {mark} ISS #{j}: {self.exp[j]!r}  [{self._src(self.exp[j].pc)}]")
        return "\n".join(lines)

    def _src(self, pc):
        g, s = divmod(pc, 16)
        try:
            return self.prog.group_src[g][s // 4]
        except (IndexError, AttributeError):
            return f"{self.prog.groups[g][s // 4]:#010x}" if g < len(self.prog.groups) else "?"

    def _dut_rec(self, k):
        r = {"pc": self.rt_pc.get(k), "wr": self.rt_wr.get(k), "st": self.rt_st.get(k)}
        if r["wr"]:
            r["rd"], r["wdata"] = self.rt_rd.get(k), self.rt_wdata.get(k)
        if r["st"]:
            r["st_addr"], r["st_data"], r["st_size"] = self.rt_st_addr.get(k), self.rt_st_data.get(k), self.rt_st_size.get(k)
        return r

    @staticmethod
    def _fmt(r):
        s = f"pc={r['pc']:#06x} wr={r['wr']}"
        if r["wr"]:
            s += f" x{r['rd']}<={r['wdata']:#010x}"
        s += f" st={r['st']}"
        if r["st"]:
            s += f" M[{r['st_addr']:#x}]<={r['st_data']:#010x}/sz{r['st_size']}"
        return s

    def _fail(self, msg):
        self.log.error(msg)
        raise DivergenceError(msg)

    # ------------------------------------------------------------ compare --
    def _compare(self, i, k, cyc):
        e = self.exp[i]
        r = self._dut_rec(k)
        errs = []
        if r["pc"] != e.pc:
            errs.append(f"pc: DUT {r['pc']:#x} != ISS {e.pc:#x}")
        if bool(r["wr"]) != e.wr:
            errs.append(f"rt_wr: DUT {r['wr']} != ISS {int(e.wr)}")
        elif e.wr:
            if r["rd"] != e.rd:
                errs.append(f"rt_rd: DUT x{r['rd']} != ISS x{e.rd}")
            if r["wdata"] != e.wdata:
                errs.append(f"rt_wdata: DUT {r['wdata']:#010x} != ISS {e.wdata:#010x}")
        if bool(r["st"]) != e.st:
            errs.append(f"rt_st: DUT {r['st']} != ISS {int(e.st)}")
        elif e.st:
            mask = (1 << (8 << e.st_size)) - 1
            if r["st_addr"] != e.st_addr:
                errs.append(f"rt_st_addr: DUT {r['st_addr']:#x} != ISS {e.st_addr:#x}")
            if r["st_size"] != e.st_size:
                errs.append(f"rt_st_size: DUT {r['st_size']} != ISS {e.st_size}")
            if (r["st_data"] & mask) != (e.st_data & mask):
                errs.append(f"rt_st_data (low {8 << e.st_size} bits): DUT {r['st_data']:#010x} != ISS {e.st_data:#010x}")
        if errs:
            self._fail(f"[{self.name}] RETIRE DIVERGENCE at retirement #{i} (cycle {cyc}, rt lane {k}):\n  "
                       + "\n  ".join(errs) + f"\n  DUT: {self._fmt(r)}\n  ISS stream around it:\n{self._ctx(i)}")

    # ---------------------------------------------------------- occupancy --
    def _sample_occ(self, rr):
        d = self.dut
        rob, iq, lsq = int(d.dbg_rob_count.value), int(d.dbg_iq_count.value), int(d.dbg_lsq_count.value)
        free = int(d.dbg_free_count.value)
        sb = int(d.dbg_sb_count.value)
        o = rr.occ
        o["rob_max"] = max(o["rob_max"], rob)
        o["iq_max"] = max(o["iq_max"], iq)
        o["lsq_max"] = max(o["lsq_max"], lsq)
        o["sb_max"] = max(o["sb_max"], sb)
        o["free_min"] = min(o["free_min"], free)
        if rob == NROB and lsq < NLSQ:
            o["rob_full_alone"] += 1
        if lsq == NLSQ:
            o["lsq_full"] += 1      # implies rob full: NLSQ == NROB (see plan S-7)
        if sb == NSB:
            o["sb_full"] += 1
        if iq == NIQ:
            o["iq_full"] += 1
        o["recovery_cycles"] += int(d.dbg_recovery_pending.value)
        o["fetch_hold_cycles"] += int(d.dbg_fetch_hold.value)
        bad = []
        if rob > NROB:
            bad.append(f"dbg_rob_count={rob} > NROB={NROB}")
        if iq > NIQ:
            bad.append(f"dbg_iq_count={iq} > NIQ={NIQ}")
        if lsq > NLSQ:
            bad.append(f"dbg_lsq_count={lsq} > NLSQ={NLSQ}")
        if lsq > rob:
            bad.append(f"dbg_lsq_count={lsq} > dbg_rob_count={rob} (every LSQ entry owns a ROB entry)")
        if sb > NSB:
            bad.append(f"dbg_sb_count={sb} > NSB={NSB}")
        if not FREE_MIN <= free <= FREE_MAX:
            bad.append(f"dbg_free_count={free} outside [NPREG-32-NROB, NPREG-32] = [{FREE_MIN}, {FREE_MAX}]")
        if bad:
            self._fail(f"[{self.name}] OCCUPANCY INVARIANT violated at cycle {rr.cycles}: " + "; ".join(bad))

    # ---------------------------------------------------------------- run --
    async def run(self):
        self._bind()
        await self._reset()
        d = self.dut
        rr = RunResult()
        n = len(self.exp)
        i = 0                     # next expected ISS retirement
        last_progress = 0
        halted_seen_at = None
        done_seen_at = None
        cyc0 = None
        res = self.res
        is_halt = res.status == "halt"

        first = True
        pending_st = []
        while True:
            # sample every cycle once, in its ReadOnly phase; the first sample is
            # the cycle that starts when rst_n is released
            if not first:
                await RisingEdge(d.clk)
            first = False
            await ReadOnly()
            rr.cycles += 1
            cyc = rr.cycles
            if cyc0 is None:
                cyc0 = int(d.dbg_cycle.value)
            if not STUB:
                self._sample_occ(rr)

            if pending_st:
                still = []
                for j in pending_st:
                    e = self.exp[j]
                    if all(self.dmem.read_byte(e.st_addr + b) == (e.st_data >> (8 * b)) & 0xFF
                           for b in range(1 << e.st_size)):
                        rr.store_visible[j] = cyc
                    else:
                        still.append(j)
                pending_st = still

            v = int(d.rt_valid.value)
            if v:
                if v & (v + 1):
                    self._fail(f"[{self.name}] rt_valid={v:04b} at cycle {cyc} is not a prefix (slot k = k-th retirement)")
                for k in range(4):
                    if not (v >> k) & 1:
                        break
                    rr.dut_retires += 1
                    if halted_seen_at is not None:
                        self._fail(f"[{self.name}] retirement at cycle {cyc} after halted_error rose (cycle {halted_seen_at}): "
                                   f"{self._fmt(self._dut_rec(k))}")
                    if i < n:
                        self._compare(i, k, cyc)
                        rr.retire_cycle.append(cyc)
                        if self.watch_stores and self.exp[i].st:
                            pending_st.append(i)
                        if self.exp[i].st and self.exp[i].st_addr == DONE_ADDR:
                            rr.done_cycle = cyc
                        i += 1
                        last_progress = cyc
                    else:
                        r = self._dut_rec(k)
                        if is_halt or r["pc"] != res.spin_pc or r["wr"] or r["st"]:
                            exp = (f"halt with cause {isa.EXC_NAMES[res.halt_cause]} at pc {res.halt_pc:#x}"
                                   if is_halt else f"only the DONE spin branch at pc {res.spin_pc:#x}")
                            self._fail(f"[{self.name}] EXTRA retirement after the ISS stream ended (cycle {cyc}, lane {k}): "
                                       f"{self._fmt(r)}; expected {exp}")

            h = int(d.halted_error.value)
            if h and halted_seen_at is None:
                halted_seen_at = cyc
                rr.halt_cycle = cyc
                if not is_halt or i < n:
                    nxt = f"next expected retirement #{i}:\n{self._ctx(i)}" if i < n else "program should end in DONE spin"
                    self._fail(f"[{self.name}] UNEXPECTED HALT at cycle {cyc}: halted_error=1 halt_cause="
                               f"{int(d.halt_cause.value)} halt_pc={int(d.halt_pc.value):#x}; {nxt}")
                hc, hp = int(d.halt_cause.value), int(d.halt_pc.value)
                if hc != res.halt_cause or hp != res.halt_pc:
                    self._fail(f"[{self.name}] HALT MISMATCH: DUT cause={hc} ({isa.EXC_NAMES.get(hc, '?')}) pc={hp:#x}, "
                               f"ISS cause={res.halt_cause} ({isa.EXC_NAMES[res.halt_cause]}) pc={res.halt_pc:#x}")

            if i >= n:
                if is_halt:
                    if halted_seen_at is not None and cyc - halted_seen_at >= DRAIN_CYCLES:
                        break
                    if halted_seen_at is None and cyc - last_progress > 200:
                        self._fail(f"[{self.name}] all {n} retirements matched but halted_error never rose "
                                   f"(expected {isa.EXC_NAMES[res.halt_cause]} at {res.halt_pc:#x})")
                else:
                    if done_seen_at is None and self.dmem.read_word(DONE_ADDR) == DONE_VALUE:
                        done_seen_at = cyc
                    if done_seen_at is not None and not STUB and int(d.dbg_recovery_pending.value):
                        # everything older than the DONE store has retired; the only
                        # branch left is the spin, predicted taken (imm == 0, v1.2
                        # BUG-004), so no recovery may be pending any more
                        self._fail(f"[{self.name}] DONE SPIN MISPREDICTS: dbg_recovery_pending=1 at cycle {cyc}, "
                                   f"{cyc - done_seen_at} cycles after DONE reached DMEM (SPEC v1.2 §4: "
                                   f"pred_taken = imm[31] | (imm == 0))")
                    if done_seen_at is not None and cyc - done_seen_at >= DRAIN_CYCLES:
                        break
                    if done_seen_at is None and cyc - last_progress > 200:
                        self._fail(f"[{self.name}] all {n} retirements matched but DMEM[0x1F8] never became DONE "
                                   f"(store drain lost?)")
            elif cyc - last_progress > STALL_LIMIT:
                self._fail(f"[{self.name}] DEADLOCK: no retirement for {STALL_LIMIT} cycles at cycle {cyc}; "
                           f"{i}/{n} matched; next expected:\n{self._ctx(i)}\n{self._occ_str()}")
            if cyc > self.max_cycles:
                self._fail(f"[{self.name}] LIVELOCK/TIMEOUT: {cyc} cycles, {i}/{n} retirements matched\n{self._occ_str()}")

        # ---- end-of-run state (still in this cycle's ReadOnly phase)
        errs = []
        for r in range(32):
            got = self.arch.get(r)
            if got != res.regs[r]:
                errs.append(f"dbg_arch_reg[x{r}] = {got:#010x}, ISS {res.regs[r]:#010x}")
        bad_mem = []
        for a in sorted(self._dmem_check_set()):
            got = self.dmem.read_byte(a)
            if got != res.dmem[a]:
                bad_mem.append(f"DMEM[{a:#06x}] = {got:#04x}, ISS {res.dmem[a]:#04x}")
        if bad_mem:
            errs.append(f"{len(bad_mem)} DMEM byte mismatches: " + "; ".join(bad_mem[:16]))
        instret = int(d.dbg_instret.value)
        this_cycle = bin(int(d.rt_valid.value)).count("1")
        if not (rr.dut_retires - this_cycle <= instret <= rr.dut_retires):
            errs.append(f"dbg_instret = {instret}, but the testbench counted {rr.dut_retires} retirements "
                        f"({this_cycle} in the current cycle)")
        dc = int(d.dbg_cycle.value) - cyc0
        if dc != rr.cycles - 1:
            errs.append(f"dbg_cycle advanced by {dc} over {rr.cycles - 1} clock cycles")
        if errs:
            self._fail(f"[{self.name}] END-OF-RUN STATE MISMATCH:\n  " + "\n  ".join(errs))
        self.log.info(f"[{self.name}] PASS: {n} retirements matched, {rr.cycles} cycles"
                      + ("" if STUB else f", occupancy {rr.occ}"))
        self.rr = rr
        return rr

    def _occ_str(self):
        d = self.dut
        try:
            return (f"  dbg: rob={int(d.dbg_rob_count.value)} iq={int(d.dbg_iq_count.value)} "
                    f"lsq={int(d.dbg_lsq_count.value)} sb={int(d.dbg_sb_count.value)} free={int(d.dbg_free_count.value)} "
                    f"recovery={int(d.dbg_recovery_pending.value)} fetch_hold={int(d.dbg_fetch_hold.value)}")
        except Exception:  # noqa: BLE001
            return ""


# ------------------------------------------------------ helpers for tests --
OCC_EVENTS = {
    "rob_full_alone": lambda o: o["rob_full_alone"] > 0,
    "lsq_full": lambda o: o["lsq_full"] > 0,
    "sb_full": lambda o: o["sb_full"] > 0,
    "iq_high": lambda o: o["iq_max"] >= 12,
    "free_min": lambda o: o["free_min"] == 16,
    "fetch_hold": lambda o: o["fetch_hold_cycles"] > 0,
}


def check_occupancy(name, events, rr):
    if STUB:
        return
    missing = [e for e in events if not OCC_EVENTS[e](rr.occ)]
    if missing:
        raise AssertionError(f"[{name}] COVERAGE NOT HIT: {missing}; observed {rr.occ}")


def run_perf_checks(case, tb, rr):
    """Evaluate a directed case's PerfCheck list. Returns list of failure strings."""
    prog, exp, cyc = tb.prog, tb.exp, rr.retire_cycle
    fails = []
    for pc_ in case.perf:
        kw = pc_.kw
        try:
            if pc_.kind == "chain":
                start = prog.labels[kw["start_label"]]
                i0 = next(i for i, e in enumerate(exp) if e.pc == start)
                idx = list(range(i0, i0 + kw["count"]))
                diffs = [cyc[b] - cyc[a] for a, b in zip(idx, idx[1:])]
                want = [kw["cycles"]] * len(diffs) if kw.get("cycles") else \
                    [kw["pattern"][j % len(kw["pattern"])] for j in range(len(diffs))]
            elif pc_.kind == "group_same":
                start = prog.labels[kw["start_label"]]
                diffs, want = [], []
                for g in range(kw["groups"]):
                    lo = start + 16 * g
                    idx = [i for i, e in enumerate(exp) if lo <= e.pc < lo + 16]
                    diffs.append(sorted({cyc[i] for i in idx}))
                    want.append([cyc[idx[0]]])
            elif pc_.kind == "pc_gap":
                pc = prog.labels[kw["label"]] + kw.get("offset", 0)
                occ = [cyc[i] for i, e in enumerate(exp) if e.pc == pc][kw["first"]:kw["last"] + 1]
                diffs = [b - a for a, b in zip(occ, occ[1:])]
                want = [kw["cycles"]] * len(diffs)
            elif pc_.kind == "offsets":
                # first retirement at ref label = 0; each (label, byte_off) -> expected delta
                ref = prog.labels[kw["ref"]]
                i0 = next(i for i, e in enumerate(exp) if e.pc == ref)
                diffs, want = [], []
                for lab, off, dlt in kw["checks"]:
                    pc = prog.labels[lab] + off
                    ii = next(i for i, e in enumerate(exp) if e.pc == pc and i > i0)
                    diffs.append(cyc[ii] - cyc[i0])
                    want.append(dlt)
            elif pc_.kind == "st_visible":
                # stores of the group at label: retire r -> visible in DMEM at sample r+delta
                lo = prog.labels[kw["label"]]
                idx = [i for i, e in enumerate(exp) if e.st and lo <= e.pc < lo + 16]
                diffs = [rr.store_visible.get(i, -1) - cyc[i] for i in idx]
                want = [kw["delta"]] * len(idx)
            elif pc_.kind == "store_pattern":
                # stores retiring per cycle over a burst [label_a, label_b)
                lo, hi = prog.labels[kw["label_a"]], prog.labels[kw["label_b"]]
                cs = [cyc[i] for i, e in enumerate(exp) if e.st and lo <= e.pc < hi]
                diffs = [cs.count(c) for c in range(cs[0], cs[-1] + 1)]
                want = [kw["pattern"][j % len(kw["pattern"])] for j in range(len(diffs))]
            elif pc_.kind == "delta_labels":
                a = prog.labels[kw["label_a"]]
                b = prog.labels[kw["label_b"]]
                ia = next(i for i, e in enumerate(exp) if e.pc == a)
                ib = next(i for i, e in enumerate(exp) if e.pc == b and i > ia)
                diffs, want = [cyc[ib] - cyc[ia]], [kw["cycles"]]
            else:
                raise ValueError(pc_.kind)
        except (StopIteration, KeyError, IndexError) as e:
            fails.append(f"{pc_.desc}: could not evaluate ({e!r})")
            continue
        if diffs != want:
            fails.append(f"{pc_.desc}: observed {diffs}, spec-derived {want}")
    return fails


def build(asm_text, dmem_init=None, name="prog"):
    return builder.assemble(asm_text, dmem_init, name)
