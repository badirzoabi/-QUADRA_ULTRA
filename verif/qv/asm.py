"""Tiny RV32I+MUL assembly front end for the QUADRA Ultra packer-lite.

Dialect (one statement per line, `#` starts a comment):

  label:                      label (may share a line with an instruction)
  ADD x1, x2, x3              any RV32I/MUL instruction, ABI names allowed
  LW x1, 8(x2) / SW x2, 8(x1) loads/stores, standard GNU operand order
  BEQ x1, x2, label|imm       branch to a label or a numeric byte offset
  JAL [rd,] label|imm         rd defaults to ra
  JALR rd, off(rs1) | JALR rd, rs1, off | JALR rs1
  .word 0xNNNNNNNN            raw word occupying one slot (e.g. illegal encodings)
  .group                      force the next instruction to start a new group
  .exact A ; B ; C ; D        one group with exactly these slot contents (no
                              packing rules applied; missing slots = NOP)

Pseudo-instructions: NOP LI LA MV J JR RET CALL NEG NOT SEQZ SNEZ BEQZ BNEZ
BLEZ BGEZ BLTZ BGTZ BLE BGT BLEU BGTU.

LA rd, label always expands to LUI+ADDI with the label's absolute final
address (IMEM is at address 0, SPEC §0 RESET_PC).
"""

import re

from . import isa


class Instr:
    """One slot-sized item. Real instruction (mnem in isa.ALL_MNEMONICS),
    'WORD' (raw word) or 'NOP'."""

    def __init__(self, mnem, rd=0, rs1=0, rs2=0, imm=0, target=None, reloc=None, word=None, src=""):
        self.mnem = mnem
        self.rd, self.rs1, self.rs2, self.imm = rd, rs1, rs2, imm
        self.target = target      # label name or None
        self.reloc = reloc        # 'pcrel' | 'hi' | 'lo' | None
        self.word = word          # for .word
        self.labels = []          # labels that point at this instruction
        self.new_group = False    # .group directive before it
        self.src = src

    @property
    def is_ctrl(self):
        if self.mnem == "WORD":
            return isa.is_branch_or_jump_opcode(self.word)
        return self.mnem in isa.BRANCH_OPS or self.mnem in ("JAL", "JALR")

    def __repr__(self):
        return f"Instr({self.src or self.mnem})"


class ExactGroup:
    def __init__(self, slots, src=""):
        assert len(slots) <= 4
        self.slots = slots + [Instr("NOP", src="NOP") for _ in range(4 - len(slots))]
        self.labels = []
        self.src = src


def _num(tok):
    return int(tok.strip().replace("_", ""), 0)


def _is_num(tok):
    try:
        _num(tok)
        return True
    except ValueError:
        return False


_MEM_RE = re.compile(r"^\s*(-?[0-9a-fA-Fx]*)\s*\(\s*(\w+)\s*\)\s*$")


def _mem(tok):
    m = _MEM_RE.match(tok)
    if not m:
        raise ValueError(f"bad memory operand {tok!r}")
    off = _num(m.group(1)) if m.group(1) else 0
    return off, isa.reg_num(m.group(2))


def _target(tok):
    tok = tok.strip()
    if _is_num(tok):
        return _num(tok), None
    return 0, tok


def _split_operands(s):
    return [t.strip() for t in s.split(",")] if s.strip() else []


def parse_line_instrs(text):
    """Parse one instruction/pseudo statement, returning a list of Instr."""
    text = text.strip()
    parts = text.split(None, 1)
    m = parts[0].upper()
    ops = _split_operands(parts[1]) if len(parts) > 1 else []
    R = isa.reg_num
    I = lambda *a, **k: Instr(*a, src=text, **k)  # noqa: E731

    if m == "NOP":
        return [I("NOP")]
    if m == ".WORD":
        return [I("WORD", word=_num(ops[0]) & isa.MASK32)]
    if m in isa.R_OPS:
        return [I(m, rd=R(ops[0]), rs1=R(ops[1]), rs2=R(ops[2]))]
    if m in isa.I_ALU_OPS or m in isa.SHIFT_IMM_OPS:
        return [I(m, rd=R(ops[0]), rs1=R(ops[1]), imm=_num(ops[2]))]
    if m in isa.LOAD_OPS:
        off, base = _mem(ops[1])
        return [I(m, rd=R(ops[0]), rs1=base, imm=off)]
    if m in isa.STORE_OPS:
        off, base = _mem(ops[1])
        return [I(m, rs2=R(ops[0]), rs1=base, imm=off)]
    if m in isa.BRANCH_OPS:
        imm, tgt = _target(ops[2])
        return [I(m, rs1=R(ops[0]), rs2=R(ops[1]), imm=imm, target=tgt, reloc="pcrel" if tgt else None)]
    if m == "JAL":
        rd, t = (R(ops[0]), ops[1]) if len(ops) == 2 else (1, ops[0])
        imm, tgt = _target(t)
        return [I("JAL", rd=rd, imm=imm, target=tgt, reloc="pcrel" if tgt else None)]
    if m == "JALR":
        if len(ops) == 1:
            return [I("JALR", rd=1, rs1=R(ops[0]), imm=0)]
        if len(ops) == 2:
            off, base = _mem(ops[1])
            return [I("JALR", rd=R(ops[0]), rs1=base, imm=off)]
        return [I("JALR", rd=R(ops[0]), rs1=R(ops[1]), imm=_num(ops[2]))]
    if m in ("LUI", "AUIPC"):
        return [I(m, rd=R(ops[0]), imm=_num(ops[1]) & 0xFFFFF)]
    if m == "FENCE":
        return [I("FENCE")]
    # ---- pseudos
    if m == "LI":
        rd, v = R(ops[0]), _num(ops[1]) & isa.MASK32
        sv = isa.sext(v, 32)
        if -2048 <= sv <= 2047:
            return [I("ADDI", rd=rd, rs1=0, imm=sv)]
        lo = isa.sext(v & 0xFFF, 12)
        hi = ((v - lo) >> 12) & 0xFFFFF
        out = [I("LUI", rd=rd, imm=hi)]
        if lo:
            out.append(I("ADDI", rd=rd, rs1=rd, imm=lo))
        return out
    if m == "LA":
        rd = R(ops[0])
        return [I("LUI", rd=rd, target=ops[1], reloc="hi"), I("ADDI", rd=rd, rs1=rd, target=ops[1], reloc="lo")]
    if m == "MV":
        return [I("ADDI", rd=R(ops[0]), rs1=R(ops[1]), imm=0)]
    if m == "J":
        imm, tgt = _target(ops[0])
        return [I("JAL", rd=0, imm=imm, target=tgt, reloc="pcrel" if tgt else None)]
    if m == "CALL":
        return [I("JAL", rd=1, target=ops[0], reloc="pcrel")]
    if m == "JR":
        return [I("JALR", rd=0, rs1=R(ops[0]), imm=0)]
    if m == "RET":
        return [I("JALR", rd=0, rs1=1, imm=0)]
    if m == "NEG":
        return [I("SUB", rd=R(ops[0]), rs1=0, rs2=R(ops[1]))]
    if m == "NOT":
        return [I("XORI", rd=R(ops[0]), rs1=R(ops[1]), imm=-1)]
    if m == "SEQZ":
        return [I("SLTIU", rd=R(ops[0]), rs1=R(ops[1]), imm=1)]
    if m == "SNEZ":
        return [I("SLTU", rd=R(ops[0]), rs1=0, rs2=R(ops[1]))]
    zb = {"BEQZ": ("BEQ", False), "BNEZ": ("BNE", False), "BGEZ": ("BGE", False), "BLTZ": ("BLT", False),
          "BLEZ": ("BGE", True), "BGTZ": ("BLT", True)}
    if m in zb:
        real, swap = zb[m]
        rs = R(ops[0])
        imm, tgt = _target(ops[1])
        a, b = (0, rs) if swap else (rs, 0)
        return [I(real, rs1=a, rs2=b, imm=imm, target=tgt, reloc="pcrel" if tgt else None)]
    sw = {"BLE": "BGE", "BGT": "BLT", "BLEU": "BGEU", "BGTU": "BLTU"}
    if m in sw:
        imm, tgt = _target(ops[2])
        return [I(sw[m], rs1=R(ops[1]), rs2=R(ops[0]), imm=imm, target=tgt, reloc="pcrel" if tgt else None)]
    raise ValueError(f"unknown instruction {text!r}")


def parse(text):
    """Parse program text into a list of Instr / ExactGroup items."""
    items = []
    pending_labels = []
    pending_group = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        while line:
            m = re.match(r"^([A-Za-z_.$][\w.$]*)\s*:(.*)$", line)
            if m and not line.lower().startswith(".exact"):
                pending_labels.append(m.group(1))
                line = m.group(2).strip()
                continue
            break
        if not line:
            continue
        try:
            low = line.lower()
            if low == ".group":
                pending_group = True
                continue
            if low.startswith(".exact"):
                body = line[len(".exact"):]
                slots = []
                for stmt in body.split(";"):
                    stmt = stmt.strip()
                    if not stmt:
                        continue
                    got = parse_line_instrs(stmt)
                    if len(got) != 1:
                        raise ValueError(f".exact slot {stmt!r} expands to {len(got)} instructions")
                    slots.append(got[0])
                g = ExactGroup(slots, src=line)
                g.labels = pending_labels
                pending_labels = []
                pending_group = False
                items.append(g)
                continue
            new = parse_line_instrs(line)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"line {lineno}: {raw.strip()!r}: {e}") from e
        new[0].labels = pending_labels
        new[0].new_group = pending_group
        pending_labels = []
        pending_group = False
        items.extend(new)
    if pending_labels:
        # trailing label: attach to a NOP so it resolves
        n = Instr("NOP", src="NOP")
        n.labels = pending_labels
        n.new_group = True
        items.append(n)
    return items
