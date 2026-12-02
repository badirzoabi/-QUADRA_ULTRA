"""Golden in-order ISS for QUADRA Ultra (SPEC.md v1.2).

Runs a group-formatted program image in program order and produces the
architectural retire stream the OoO core must reproduce (SPEC §14):

* one record per retired uop: pc, wr/rd/wdata, store addr/data/size;
* NOP (0x00000013) and FENCE are dropped at decode and never retire (§4);
* JAL/JALR link = group_pc + 16 (§2);  MUL = low 32 bits (§0);
* slot PC = group_pc + 4*s for AUIPC/Bxx/JAL (§2);
* illegal-placement rules of §2 (branch/jump in slot 1..3, or a non-NOP
  slot behind a slot-0 branch/jump) -> ILLEGAL;
* exceptions halt in program order (§10, §11): all older uops retire, the
  faulting one does not; halt_cause/halt_pc are recorded.

Interpretations (see VERIFICATION_PLAN.md, "Spec questions"):
* A non-NOP slot behind a slot-0 branch is in program order *after* the
  branch (SPEC §16, BUG-008).  If the branch is mispredicted (statically:
  Bxx with taken != pred_taken) the hardware flushes those slots (§9), so
  they never reach the ROB head; otherwise (correctly-predicted Bxx, JAL,
  JALR) the first such slot halts the core with ILLEGAL after the branch
  retires.
* Static prediction (§4, BUG-004): pred_taken = imm[31] | (imm == 0), i.e.
  predicted taken iff target <= pc.  The DONE spin is therefore predicted
  taken and never mispredicts.
* JAL to a misaligned target halts with MISALIGNED_TARGET at the JAL
  (§7, BUG-005); it does not retire.
* DMEM is indexed addr % DMEM_BYTES everywhere (§8, BUG-007).

Normal end of program (§11, Q19): a taken branch / JAL x0 whose target is
its own PC (`BEQ x0,x0,self`) is the spin loop.  The ISS stops there; the
spin branch's retirements are NOT part of the stream (the testbench allows
any number of them afterwards).
"""

from . import isa

DMEM_BYTES = 65536
IMEM_BYTES = 65536
DONE_ADDR = 0x1F8
DONE_VALUE = 1


class UnsupportedProgram(Exception):
    pass


class Retire:
    __slots__ = ("pc", "op", "cls", "wr", "rd", "wdata", "st", "st_addr", "st_data", "st_size", "word")

    def __init__(self, pc, u):
        self.pc = pc
        self.op = u.op
        self.cls = u.cls
        self.word = u.word
        self.wr = False
        self.rd = u.rd
        self.wdata = 0
        self.st = False
        self.st_addr = 0
        self.st_data = 0
        self.st_size = 0

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    def __repr__(self):
        s = f"pc={self.pc:#06x} {self.op:<6}"
        if self.wr:
            s += f" x{self.rd}<={self.wdata:#010x}"
        if self.st:
            s += f" M[{self.st_addr:#x}]<={self.st_data:#010x}/sz{self.st_size}"
        return s


class Result:
    def __init__(self):
        self.retires = []
        self.regs = [0] * 32
        self.dmem = None
        self.dmem_init = None
        self.touched = set()      # every DMEM byte index read or written
        self.written = set()      # every DMEM byte index written
        self.status = None        # 'done' | 'halt' | 'timeout'
        self.halt_cause = None
        self.halt_pc = None
        self.spin_pc = None
        self.done_seen = False
        self.groups_executed = 0

    @property
    def instret(self):
        return len(self.retires)


class ISS:
    def __init__(self, imem_bytes, dmem_init=None, imem_size=IMEM_BYTES, dmem_size=DMEM_BYTES):
        self.imem = bytearray(imem_size)
        self.imem[: len(imem_bytes)] = imem_bytes
        self.dmem_size = dmem_size
        self.dmem = bytearray(dmem_size)
        for a, b in (dmem_init or {}).items():
            self.dmem[a % dmem_size] = b & 0xFF
        self.init_dmem = bytes(self.dmem)
        self.regs = [0] * 32

    # ----------------------------------------------------------- helpers --
    def word_at(self, addr):
        a = addr % len(self.imem)
        return int.from_bytes(bytes(self.imem[(a + i) % len(self.imem)] for i in range(4)), "little")

    def rr(self, r):
        return 0 if r == 0 else self.regs[r]

    def wreg(self, r, v):
        if r:
            self.regs[r] = v & isa.MASK32

    def _load(self, res, addr, size, signed):
        n = 1 << size
        v = 0
        for i in range(n):
            idx = (addr + i) % self.dmem_size
            res.touched.add(idx)
            v |= self.dmem[idx] << (8 * i)
        if signed:
            v = isa.sext(v, 8 * n) & isa.MASK32
        return v

    def _store(self, res, addr, size, data):
        for i in range(1 << size):
            idx = (addr + i) % self.dmem_size
            res.touched.add(idx)
            res.written.add(idx)
            self.dmem[idx] = (data >> (8 * i)) & 0xFF

    @staticmethod
    def _misaligned(addr, size):
        return (size == 1 and addr & 1) or (size == 2 and addr & 3)

    # --------------------------------------------------------------- run --
    def run(self, max_retires=200000, max_groups=400000):
        res = Result()
        pc = 0

        def halt(cause, at):
            res.status = "halt"
            res.halt_cause = cause
            res.halt_pc = at & isa.MASK32

        while True:
            if len(res.retires) > max_retires or res.groups_executed > max_groups:
                res.status = "timeout"
                break
            res.groups_executed += 1
            words = [self.word_at(pc + 4 * s) for s in range(4)]
            uops = [isa.decode(w) for w in words]
            ctrl = [(not u.dropped) and u.cls in (isa.BR, isa.JAL, isa.JALR) for u in uops]
            for s in (1, 2, 3):
                if ctrl[s]:
                    uops[s].cls = isa.ILLEGAL
            if ctrl[0]:
                for s in (1, 2, 3):
                    if words[s] != isa.NOP_WORD:
                        uops[s].cls = isa.ILLEGAL
                        uops[s].dropped = False

            if not ctrl[0]:
                stop = False
                for s, u in enumerate(uops):
                    spc = (pc + 4 * s) & isa.MASK32
                    if u.dropped:
                        continue
                    if u.cls == isa.ILLEGAL:
                        halt(isa.EXC_ILLEGAL, spc)
                        stop = True
                        break
                    if not self._exec_simple(res, u, spc):
                        stop = True
                        break
                if stop:
                    break
                pc = (pc + 16) & isa.MASK32
                continue

            # ---- branch group: slot 0 is Bxx/JAL/JALR
            u = uops[0]
            r = Retire(pc, u)
            mispredict = False
            if u.cls == isa.BR:
                taken = isa.branch_taken(u.f3, self.rr(u.rs1), self.rr(u.rs2))
                target = (pc + u.imm) & isa.MASK32
                if taken and target & 0xF:
                    halt(isa.EXC_MISALIGNED_TARGET, pc)
                    break
                pred = u.imm <= 0          # imm[31] | (imm == 0), BUG-004
                mispredict = taken != pred
                nxt = target if taken else (pc + 16) & isa.MASK32
                if taken and target == pc:
                    res.spin_pc = pc
                    res.status = "done"
                    break
            elif u.cls == isa.JAL:
                target = (pc + u.imm) & isa.MASK32
                if target & 0xF:            # BUG-005
                    halt(isa.EXC_MISALIGNED_TARGET, pc)
                    break
                if target == pc and u.rd == 0:
                    res.spin_pc = pc
                    res.status = "done"
                    break
                if u.wr:
                    r.wr, r.wdata = True, (pc + 16) & isa.MASK32
                    self.wreg(u.rd, r.wdata)
                nxt = target
            else:  # JALR
                target = (self.rr(u.rs1) + u.imm) & isa.MASK32 & ~1
                if target & 0xF:
                    halt(isa.EXC_MISALIGNED_TARGET, pc)
                    break
                if u.wr:
                    r.wr, r.wdata = True, (pc + 16) & isa.MASK32
                    self.wreg(u.rd, r.wdata)
                nxt = target
            res.retires.append(r)
            if not mispredict:
                bad = [s for s in (1, 2, 3) if uops[s].cls == isa.ILLEGAL and not uops[s].dropped]
                if bad:
                    halt(isa.EXC_ILLEGAL, pc + 4 * bad[0])
                    break
            pc = nxt

        res.regs = list(self.regs)
        res.dmem = bytes(self.dmem)
        res.dmem_init = self.init_dmem
        res.done_seen = all(
            res.dmem[DONE_ADDR + i] == ((DONE_VALUE >> (8 * i)) & 0xFF) for i in range(4)
        ) and any((DONE_ADDR + i) in res.written for i in range(4))
        return res

    def _exec_simple(self, res, u, pc):
        """Execute a non-control uop. Returns False if it halted."""
        r = Retire(pc, u)
        if u.cls == isa.ALU:
            if u.op == "LUI":
                v = u.imm
            elif u.op == "AUIPC":
                v = (pc + u.imm) & isa.MASK32
            elif u.op in isa.R_OPS:
                v = isa.alu(u.op, self.rr(u.rs1), self.rr(u.rs2))
            else:
                v = isa.alu(u.op, self.rr(u.rs1), u.imm & isa.MASK32)
            if u.wr:
                r.wr, r.wdata = True, v
                self.wreg(u.rd, v)
        elif u.cls == isa.LOADC:
            addr = (self.rr(u.rs1) + u.imm) & isa.MASK32
            if self._misaligned(addr, u.size):
                res.status, res.halt_cause, res.halt_pc = "halt", isa.EXC_MISALIGNED_ADDR, pc
                return False
            v = self._load(res, addr, u.size, u.signed)
            if u.wr:
                r.wr, r.wdata = True, v
                self.wreg(u.rd, v)
        elif u.cls == isa.STOREC:
            addr = (self.rr(u.rs1) + u.imm) & isa.MASK32
            if self._misaligned(addr, u.size):
                res.status, res.halt_cause, res.halt_pc = "halt", isa.EXC_MISALIGNED_ADDR, pc
                return False
            data = self.rr(u.rs2)
            r.st, r.st_addr, r.st_data, r.st_size = True, addr, data, u.size
            self._store(res, addr, u.size, data)
        else:
            raise AssertionError(u)
        res.retires.append(r)
        return True


def run_program(prog, max_retires=200000):
    """Convenience: run a builder.Program."""
    iss = ISS(prog.imem_bytes(), prog.dmem_init)
    return iss.run(max_retires=max_retires)
