"""Packer-lite / program builder (SPEC.md §2).

Takes a flat RV32I(+MUL) assembly program (see asm.py for the dialect) and
lays it out as QUADRA instruction groups:

* chunk in program order into groups of up to 4 consecutive instructions;
* a new group starts at every label (every possible branch target, so every
  target is 16-byte aligned) and after a `.group` directive;
* a branch/jump (Bxx/JAL/JALR) sits alone in slot 0, slots 1..3 = NOP;
* pad with NOP (0x00000013);
* resolve PC-relative immediates against each instruction's final address
  (slot PC = group_pc + 4*s) and LA's absolute address.

No dependency analysis (SPEC §2: the hardware renames).

Emits `$readmemh` byte-wide hex for IMEM and DMEM.
"""

from . import asm, isa


class Program:
    def __init__(self, groups, labels, dmem_init=None, name="prog"):
        self.groups = groups            # list of [w0,w1,w2,w3]
        self.labels = labels            # label -> address
        self.dmem_init = dict(dmem_init or {})  # byte addr -> byte
        self.name = name
        self.group_src = []             # per group: list of 4 source strings

    @property
    def words(self):
        return [w for g in self.groups for w in g]

    def imem_bytes(self):
        out = bytearray()
        for w in self.words:
            out += (w & isa.MASK32).to_bytes(4, "little")
        return bytes(out)

    def imem_hex(self):
        return "".join(f"{b:02x}\n" for b in self.imem_bytes())

    def dmem_hex(self):
        lines = []
        prev = None
        for a in sorted(self.dmem_init):
            if prev is None or a != prev + 1:
                lines.append(f"@{a:x}")
            lines.append(f"{self.dmem_init[a] & 0xFF:02x}")
            prev = a
        return "\n".join(lines) + ("\n" if lines else "")

    def write_hex(self, imem_path, dmem_path=None):
        with open(imem_path, "w") as f:
            f.write(self.imem_hex())
        if dmem_path is not None:
            with open(dmem_path, "w") as f:
                f.write(self.dmem_hex())

    def listing(self):
        out = []
        for gi, g in enumerate(self.groups):
            pc = 16 * gi
            labs = [k for k, v in self.labels.items() if v == pc]
            if labs:
                out.append(f"{', '.join(labs)}:")
            srcs = self.group_src[gi] if gi < len(self.group_src) else [""] * 4
            for s, w in enumerate(g):
                out.append(f"  {pc + 4*s:06x}: {w:08x}  {srcs[s]}")
        return "\n".join(out)


def dmem_words(base, values):
    """Helper: little-endian word list -> {byte_addr: byte}."""
    d = {}
    for i, v in enumerate(values):
        for b in range(4):
            d[base + 4 * i + b] = (v >> (8 * b)) & 0xFF
    return d


def layout(items):
    """Return list of groups, each a list of 4 Instr."""
    groups = []
    cur = []

    def close():
        nonlocal cur
        if cur:
            groups.append(cur + [asm.Instr("NOP", src="NOP") for _ in range(4 - len(cur))])
            cur = []

    for it in items:
        if isinstance(it, asm.ExactGroup):
            close()
            groups.append(list(it.slots))
            groups[-1][0].labels = list(it.labels) + list(groups[-1][0].labels)
            continue
        if it.labels or it.new_group:
            close()
        if it.is_ctrl:
            close()
            cur = [it]
            close()
            continue
        cur.append(it)
        if len(cur) == 4:
            close()
    close()
    return groups


def assemble(text, dmem_init=None, name="prog", base=0):
    items = asm.parse(text)
    groups = layout(items)
    labels = {}
    for gi, g in enumerate(groups):
        for s, ins in enumerate(g):
            for lab in ins.labels:
                if lab in labels:
                    raise ValueError(f"duplicate label {lab}")
                labels[lab] = base + 16 * gi + 4 * s
    out = []
    srcs = []
    for gi, g in enumerate(groups):
        words = []
        for s, ins in enumerate(g):
            pc = base + 16 * gi + 4 * s
            words.append(_encode(ins, pc, labels))
        out.append(words)
        srcs.append([ins.src or ins.mnem for ins in g])
    p = Program(out, labels, dmem_init, name)
    p.group_src = srcs
    return p


def _encode(ins, pc, labels):
    if ins.mnem == "NOP":
        return isa.NOP_WORD
    if ins.mnem == "WORD":
        return ins.word
    imm = ins.imm
    if ins.target is not None:
        if ins.target not in labels:
            raise ValueError(f"undefined label {ins.target!r} in {ins.src!r}")
        addr = labels[ins.target]
        if ins.reloc == "pcrel":
            imm = addr - pc
        elif ins.reloc == "lo":
            imm = isa.sext(addr & 0xFFF, 12)
        elif ins.reloc == "hi":
            lo = isa.sext(addr & 0xFFF, 12)
            imm = ((addr - lo) >> 12) & 0xFFFFF
    return isa.encode(ins.mnem, ins.rd, ins.rs1, ins.rs2, imm)


def from_groups(groups, dmem_init=None, name="raw"):
    """Build a Program directly from a list of 4-word groups (for tests that
    need exact, possibly rule-violating, layouts)."""
    gs = [list(g) + [isa.NOP_WORD] * (4 - len(g)) for g in groups]
    return Program(gs, {}, dmem_init, name)


def check_packer_rules(prog):
    """Return list of violations of the §2 packer contract (for self-checks)."""
    errs = []
    for gi, g in enumerate(prog.groups):
        for s in range(1, 4):
            if isa.is_branch_or_jump_opcode(g[s]):
                errs.append(f"group {gi}: branch in slot {s}")
        if isa.is_branch_or_jump_opcode(g[0]) and any(w != isa.NOP_WORD for w in g[1:]):
            errs.append(f"group {gi}: branch group has non-NOP slot")
    return errs
