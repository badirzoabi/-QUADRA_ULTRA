"""RV32I + MUL encoder / decoder for QUADRA Ultra verification.

Written from SPEC.md v1.0 §4 (legal encodings) and the RV32I base spec.
Encoder core adapted from PROJECT_B/verif/cocotb/isa.py (predecessor
verification utilities); the decoder and legality rules are new and follow
SPEC.md §4 exactly.
"""

MASK32 = 0xFFFFFFFF
NOP_WORD = 0x00000013

# opcodes
OP = 0b0110011
OP_IMM = 0b0010011
LOAD = 0b0000011
STORE = 0b0100011
BRANCH = 0b1100011
JAL_OP = 0b1101111
JALR_OP = 0b1100111
AUIPC_OP = 0b0010111
LUI_OP = 0b0110111
FENCE_OP = 0b0001111
SYSTEM_OP = 0b1110011

# uop classes (SPEC §4)
ALU, LOADC, STOREC, BR, JAL, JALR, ILLEGAL = "ALU", "LOAD", "STORE", "BR", "JAL", "JALR", "ILLEGAL"

# exception causes (SPEC §10)
EXC_ILLEGAL = 0
EXC_MISALIGNED_ADDR = 1
EXC_MISALIGNED_TARGET = 2
EXC_NAMES = {0: "ILLEGAL", 1: "MISALIGNED_ADDR", 2: "MISALIGNED_TARGET"}

REG_ALIASES = {
    "zero": 0, "ra": 1, "sp": 2, "gp": 3, "tp": 4, "t0": 5, "t1": 6, "t2": 7,
    "s0": 8, "fp": 8, "s1": 9, "a0": 10, "a1": 11, "a2": 12, "a3": 13, "a4": 14,
    "a5": 15, "a6": 16, "a7": 17, "s2": 18, "s3": 19, "s4": 20, "s5": 21,
    "s6": 22, "s7": 23, "s8": 24, "s9": 25, "s10": 26, "s11": 27, "t3": 28,
    "t4": 29, "t5": 30, "t6": 31,
}


def reg_num(tok):
    t = tok.strip().lower()
    if t in REG_ALIASES:
        return REG_ALIASES[t]
    if t.startswith("x") and t[1:].isdigit():
        n = int(t[1:])
        if 0 <= n < 32:
            return n
    raise ValueError(f"bad register {tok!r}")


def sext(value, bits):
    value &= (1 << bits) - 1
    if value & (1 << (bits - 1)):
        value -= 1 << bits
    return value


def _u(v, bits):
    return v & ((1 << bits) - 1)


# ------------------------------------------------------------------ table --
# mnemonic -> (format, opcode, funct3, funct7)
R_OPS = {
    "ADD": (0b000, 0b0000000), "SUB": (0b000, 0b0100000), "SLL": (0b001, 0),
    "SLT": (0b010, 0), "SLTU": (0b011, 0), "XOR": (0b100, 0),
    "SRL": (0b101, 0), "SRA": (0b101, 0b0100000), "OR": (0b110, 0),
    "AND": (0b111, 0), "MUL": (0b000, 0b0000001),
}
I_ALU_OPS = {"ADDI": 0b000, "SLTI": 0b010, "SLTIU": 0b011, "XORI": 0b100, "ORI": 0b110, "ANDI": 0b111}
SHIFT_IMM_OPS = {"SLLI": (0b001, 0), "SRLI": (0b101, 0), "SRAI": (0b101, 0b0100000)}
LOAD_OPS = {"LB": 0b000, "LH": 0b001, "LW": 0b010, "LBU": 0b100, "LHU": 0b101}
STORE_OPS = {"SB": 0b000, "SH": 0b001, "SW": 0b010}
BRANCH_OPS = {"BEQ": 0b000, "BNE": 0b001, "BLT": 0b100, "BGE": 0b101, "BLTU": 0b110, "BGEU": 0b111}

ALL_MNEMONICS = (set(R_OPS) | set(I_ALU_OPS) | set(SHIFT_IMM_OPS) | set(LOAD_OPS)
                 | set(STORE_OPS) | set(BRANCH_OPS) | {"JAL", "JALR", "LUI", "AUIPC", "FENCE"})


def r_type(f7, rs2, rs1, f3, rd, opc):
    return (_u(f7, 7) << 25) | (_u(rs2, 5) << 20) | (_u(rs1, 5) << 15) | (_u(f3, 3) << 12) | (_u(rd, 5) << 7) | _u(opc, 7)


def i_type(imm, rs1, f3, rd, opc):
    return (_u(imm, 12) << 20) | (_u(rs1, 5) << 15) | (_u(f3, 3) << 12) | (_u(rd, 5) << 7) | _u(opc, 7)


def s_type(imm, rs2, rs1, f3, opc):
    imm = _u(imm, 12)
    return ((imm >> 5) << 25) | (_u(rs2, 5) << 20) | (_u(rs1, 5) << 15) | (_u(f3, 3) << 12) | ((imm & 0x1F) << 7) | _u(opc, 7)


def b_type(imm, rs2, rs1, f3, opc=BRANCH):
    if imm % 2:
        raise ValueError(f"branch offset {imm} not even")
    if not -4096 <= imm <= 4094:
        raise ValueError(f"branch offset {imm} out of range")
    imm = _u(imm, 13)
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3F) << 25) | (_u(rs2, 5) << 20) | (_u(rs1, 5) << 15) \
        | (_u(f3, 3) << 12) | (((imm >> 1) & 0xF) << 8) | (((imm >> 11) & 1) << 7) | _u(opc, 7)


def u_type(imm20, rd, opc):
    return (_u(imm20, 20) << 12) | (_u(rd, 5) << 7) | _u(opc, 7)


def j_type(imm, rd, opc=JAL_OP):
    if imm % 2:
        raise ValueError(f"jal offset {imm} not even")
    if not -(1 << 20) <= imm < (1 << 20):
        raise ValueError(f"jal offset {imm} out of range")
    imm = _u(imm, 21)
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3FF) << 21) | (((imm >> 11) & 1) << 20) \
        | (((imm >> 12) & 0xFF) << 12) | (_u(rd, 5) << 7) | _u(opc, 7)


def encode(mnem, rd=0, rs1=0, rs2=0, imm=0):
    """Encode one real (non-pseudo) instruction. Operand meaning is the
    standard RV32I one: stores use rs1=base, rs2=data."""
    m = mnem.upper()
    if m in R_OPS:
        f3, f7 = R_OPS[m]
        return r_type(f7, rs2, rs1, f3, rd, OP)
    if m in I_ALU_OPS:
        _chk_imm12(imm, m)
        return i_type(imm, rs1, I_ALU_OPS[m], rd, OP_IMM)
    if m in SHIFT_IMM_OPS:
        f3, f7 = SHIFT_IMM_OPS[m]
        if not 0 <= imm < 32:
            raise ValueError(f"{m} shamt {imm} out of range")
        return i_type((f7 << 5) | imm, rs1, f3, rd, OP_IMM)
    if m in LOAD_OPS:
        _chk_imm12(imm, m)
        return i_type(imm, rs1, LOAD_OPS[m], rd, LOAD)
    if m in STORE_OPS:
        _chk_imm12(imm, m)
        return s_type(imm, rs2, rs1, STORE_OPS[m], STORE)
    if m in BRANCH_OPS:
        return b_type(imm, rs2, rs1, BRANCH_OPS[m])
    if m == "JAL":
        return j_type(imm, rd)
    if m == "JALR":
        _chk_imm12(imm, m)
        return i_type(imm, rs1, 0, rd, JALR_OP)
    if m == "LUI":
        return u_type(imm, rd, LUI_OP)
    if m == "AUIPC":
        return u_type(imm, rd, AUIPC_OP)
    if m == "FENCE":
        return 0x0FF0000F
    raise ValueError(f"cannot encode {mnem}")


def _chk_imm12(imm, m):
    if not -2048 <= imm <= 2047:
        raise ValueError(f"{m} immediate {imm} out of 12-bit range")


# ----------------------------------------------------------------- decode --
class Uop:
    """Decoded micro-op per SPEC §4 (only the fields the ISS needs)."""
    __slots__ = ("word", "cls", "op", "rd", "rs1", "rs2", "imm", "f3", "wr",
                 "size", "signed", "dropped")

    def __repr__(self):
        return f"Uop({self.op} cls={self.cls} rd={self.rd} rs1={self.rs1} rs2={self.rs2} imm={self.imm})"


def is_branch_or_jump_opcode(word):
    return (word & 0x7F) in (BRANCH, JAL_OP, JALR_OP)


def decode(word):
    """Decode a 32-bit word per SPEC §4. Returns a Uop. NOP 0x00000013 and
    FENCE (opcode 0001111) have dropped=True (not uops). Illegal encodings
    get cls=ILLEGAL."""
    u = Uop()
    u.word = word & MASK32
    opc = word & 0x7F
    u.rd = (word >> 7) & 0x1F
    u.f3 = (word >> 12) & 7
    u.rs1 = (word >> 15) & 0x1F
    u.rs2 = (word >> 20) & 0x1F
    f7 = (word >> 25) & 0x7F
    u.imm = 0
    u.wr = False
    u.size = 0
    u.signed = False
    u.dropped = False
    u.op = "?"
    u.cls = ILLEGAL

    if word == NOP_WORD or opc == FENCE_OP:
        u.dropped = True
        u.cls = ALU
        u.op = "NOP" if word == NOP_WORD else "FENCE"
        return u

    if opc == LUI_OP:
        u.cls, u.op, u.imm = ALU, "LUI", word & 0xFFFFF000
    elif opc == AUIPC_OP:
        u.cls, u.op, u.imm = ALU, "AUIPC", word & 0xFFFFF000
    elif opc == JAL_OP:
        imm = (((word >> 31) & 1) << 20) | (((word >> 12) & 0xFF) << 12) | (((word >> 20) & 1) << 11) | (((word >> 21) & 0x3FF) << 1)
        u.cls, u.op, u.imm = JAL, "JAL", sext(imm, 21)
    elif opc == JALR_OP:
        if u.f3 == 0:
            u.cls, u.op, u.imm = JALR, "JALR", sext(word >> 20, 12)
    elif opc == BRANCH:
        if u.f3 not in (0b010, 0b011):
            imm = (((word >> 31) & 1) << 12) | (((word >> 7) & 1) << 11) | (((word >> 25) & 0x3F) << 5) | (((word >> 8) & 0xF) << 1)
            u.cls, u.imm = BR, sext(imm, 13)
            u.op = {v: k for k, v in BRANCH_OPS.items()}[u.f3]
    elif opc == LOAD:
        if u.f3 in (0, 1, 2, 4, 5):
            u.cls, u.imm = LOADC, sext(word >> 20, 12)
            u.op = {v: k for k, v in LOAD_OPS.items()}[u.f3]
            u.size = u.f3 & 3
            u.signed = u.f3 < 4
    elif opc == STORE:
        if u.f3 in (0, 1, 2):
            u.cls = STOREC
            u.imm = sext(((word >> 25) << 5) | ((word >> 7) & 0x1F), 12)
            u.op = {v: k for k, v in STORE_OPS.items()}[u.f3]
            u.size = u.f3
    elif opc == OP_IMM:
        imm = sext(word >> 20, 12)
        if u.f3 == 0b001:
            if f7 == 0:
                u.cls, u.op, u.imm = ALU, "SLLI", imm & 0x1F
        elif u.f3 == 0b101:
            if f7 == 0:
                u.cls, u.op, u.imm = ALU, "SRLI", imm & 0x1F
            elif f7 == 0b0100000:
                u.cls, u.op, u.imm = ALU, "SRAI", imm & 0x1F
        else:
            u.cls, u.imm = ALU, imm
            u.op = {v: k for k, v in I_ALU_OPS.items()}[u.f3]
    elif opc == OP:
        for name, (f3, ff7) in R_OPS.items():
            if f3 == u.f3 and ff7 == f7:
                u.cls, u.op = ALU, name
                break

    if u.cls == ILLEGAL:
        u.op = "ILLEGAL"
        u.wr = False
        return u
    if u.cls in (ALU, LOADC, JAL, JALR):
        u.wr = u.rd != 0
    return u


def alu(op, a, b):
    """32-bit ALU semantic for an ALU-class op; a, b unsigned 32-bit."""
    a &= MASK32
    b &= MASK32
    sa, sb = sext(a, 32), sext(b, 32)
    if op in ("ADD", "ADDI"):
        r = a + b
    elif op == "SUB":
        r = a - b
    elif op in ("SLL", "SLLI"):
        r = a << (b & 31)
    elif op in ("SLT", "SLTI"):
        r = int(sa < sb)
    elif op in ("SLTU", "SLTIU"):
        r = int(a < b)
    elif op in ("XOR", "XORI"):
        r = a ^ b
    elif op in ("SRL", "SRLI"):
        r = a >> (b & 31)
    elif op in ("SRA", "SRAI"):
        r = sa >> (b & 31)
    elif op in ("OR", "ORI"):
        r = a | b
    elif op in ("AND", "ANDI"):
        r = a & b
    elif op == "MUL":
        r = sa * sb
    else:
        raise ValueError(op)
    return r & MASK32


def branch_taken(f3, a, b):
    sa, sb = sext(a, 32), sext(b, 32)
    return {
        0b000: a == b, 0b001: a != b, 0b100: sa < sb, 0b101: sa >= sb,
        0b110: (a & MASK32) < (b & MASK32), 0b111: (a & MASK32) >= (b & MASK32),
    }[f3]
