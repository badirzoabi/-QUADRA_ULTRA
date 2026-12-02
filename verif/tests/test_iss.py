"""Unit tests for the golden ISS, the assembler and the packer-lite builder."""

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from qv import asm, builder, isa, iss  # noqa: E402
from qv.builder import dmem_words  # noqa: E402

NOP = isa.NOP_WORD
SPIN = isa.encode("BEQ", rs1=0, rs2=0, imm=0)


def run_groups(groups, dmem=None):
    p = builder.from_groups(groups, dmem)
    return iss.run_program(p)


def run_asm(text, dmem=None):
    p = builder.assemble(text, dmem)
    return p, iss.run_program(p)


# ------------------------------------------------------------ encoder ------
def test_encode_known_words():
    assert isa.encode("ADDI", 0, 0, 0, 0) == 0x00000013
    assert isa.encode("ADD", 1, 2, 3) == 0x003100B3
    assert isa.encode("SUB", 1, 2, 3) == 0x403100B3
    assert isa.encode("MUL", 5, 6, 7) == 0x027302B3
    assert isa.encode("LW", 10, 2, 0, -4) == 0xFFC12503
    assert isa.encode("SW", 0, 2, 10, 8) == 0x00A12423
    assert isa.encode("BEQ", 0, 0, 0, 0) == 0x00000063
    assert isa.encode("JAL", 1, 0, 0, 16) == 0x010000EF
    assert isa.encode("LUI", 1, 0, 0, 0x12345) == 0x123450B7
    assert isa.encode("SRAI", 1, 2, 0, 3) == 0x40315093


@pytest.mark.parametrize("w", [0x003100B3, 0xFFC12503, 0x00A12423, 0x010000EF, 0x40315093,
                               0xFE209EE3, 0x123450B7, 0x00008067])
def test_decode_roundtrip(w):
    u = isa.decode(w)
    assert u.cls != isa.ILLEGAL
    if u.cls in (isa.BR,):
        assert isa.encode(u.op, 0, u.rs1, u.rs2, u.imm) == w
    elif u.cls == isa.STOREC:
        assert isa.encode(u.op, 0, u.rs1, u.rs2, u.imm) == w


@pytest.mark.parametrize("w,legal", [
    (0x00000013, None), (0x0000000F, None), (0x0FF0000F, None), (0x0000100F, None),
    (0x00000073, False), (0x00100073, False), (0x30001073, False),
    (isa.r_type(1, 2, 1, 0b001, 3, isa.OP), False),  # MULH
    (isa.r_type(1, 2, 1, 0b100, 3, isa.OP), False),  # DIV
    (isa.r_type(1, 2, 1, 0b000, 3, isa.OP), True),   # MUL
    (isa.r_type(0b0100000, 2, 1, 0b101, 3, isa.OP), True),   # SRA
    (isa.r_type(0b0100000, 2, 1, 0b001, 3, isa.OP), False),  # SLL with f7=0100000
    (isa.i_type(0, 1, 0b011, 3, isa.LOAD), False),
    (isa.i_type(0, 1, 0b110, 3, isa.LOAD), False),
    (isa.s_type(0, 1, 1, 0b100, isa.STORE), False),
    (isa.b_type(8, 1, 1, 0b010), False), (isa.b_type(8, 1, 1, 0b011), False),
    (isa.i_type(0, 1, 0b010, 0, isa.JALR_OP), False),
    (isa.i_type((0b0100000 << 5) | 1, 1, 0b001, 1, isa.OP_IMM), False),  # SLLI bad f7
    (isa.i_type((0b0100000 << 5) | 1, 1, 0b101, 1, isa.OP_IMM), True),   # SRAI
    (0x00000000, False), (0xFFFFFFFF, False),
])
def test_legality(w, legal):
    u = isa.decode(w)
    if legal is None:
        assert u.dropped
    else:
        assert (u.cls != isa.ILLEGAL) == legal, hex(w)


# ------------------------------------------------------------- the ISS -----
def test_nop_and_fence_not_retired_and_slot_pc():
    groups = [
        [isa.encode("ADDI", 1, 0, 0, 7), NOP, 0x0FF0000F, isa.encode("AUIPC", 2, 0, 0, 1)],
        [SPIN],
    ]
    r = run_groups(groups)
    assert r.status == "done" and r.spin_pc == 16
    assert [x.pc for x in r.retires] == [0, 12]
    assert r.regs[2] == 12 + 0x1000  # AUIPC uses its own slot PC


def test_link_is_group_pc_plus_16():
    p, r = run_asm("""
    ADDI x5, x0, 1
    JAL x1, f
    ADDI x6, x0, 2
s: BEQ x0, x0, s
f:  JALR x7, 0(x1)
""")
    assert r.regs[1] == 32  # JAL at 16 -> link 32
    jalr = [x for x in r.retires if x.op == "JALR"][0]
    assert jalr.wdata == p.labels["f"] + 16
    assert r.regs[6] == 2


def test_mul_low_bits():
    _, r = run_asm("LI x1, 0x7FFFFFFF\nLI x2, 0x7FFFFFFF\nMUL x3, x1, x2\nLI x4, -3\nMUL x5, x4, x1\ns: BEQ x0, x0, s")
    assert r.regs[3] == (0x7FFFFFFF * 0x7FFFFFFF) & 0xFFFFFFFF
    assert r.regs[5] == (-3 * 0x7FFFFFFF) & 0xFFFFFFFF


def test_store_record_and_retire_fields():
    _, r = run_asm("LI x1, 0x12345678\nSH x1, 6(x0)\nSB x1, 9(x0)\nLW x2, 4(x0)\ns: BEQ x0, x0, s")
    sts = [x for x in r.retires if x.st]
    assert [(s.st_addr, s.st_size) for s in sts] == [(6, 1), (9, 0)]
    assert sts[0].st_data == 0x12345678
    assert r.regs[2] == 0x56780000
    assert r.dmem[9] == 0x78
    assert {6, 7, 9}.issubset(r.written)


def test_x0_writers_retire_without_wr():
    _, r = run_asm("ADDI x0, x1, 5\nLW x0, 0(x0)\nLUI x0, 5\ns: BEQ x0, x0, s")
    assert len(r.retires) == 3 and not any(x.wr for x in r.retires)


def test_illegal_halts_in_order():
    groups = [[isa.encode("ADDI", 1, 0, 0, 1), isa.encode("SW", 0, 0, 1, 0x40), 0, isa.encode("ADDI", 2, 0, 0, 2)], [SPIN]]
    r = run_groups(groups)
    assert r.status == "halt" and r.halt_cause == isa.EXC_ILLEGAL and r.halt_pc == 8
    assert len(r.retires) == 2 and r.regs[2] == 0 and r.dmem[0x40] == 1


def test_branch_in_slot1_is_illegal():
    r = run_groups([[isa.encode("ADDI", 1, 0, 0, 1), isa.encode("BEQ", 0, 0, 0, 16)], [SPIN]])
    assert r.status == "halt" and r.halt_pc == 4 and r.halt_cause == isa.EXC_ILLEGAL


def test_nonnop_behind_branch_rules():
    add = isa.encode("ADDI", 3, 0, 0, 3)
    # JAL (never mispredicted): JAL retires, then slot 1 halts
    r = run_groups([[isa.encode("JAL", 1, 0, 0, 16), add], [SPIN]])
    assert r.status == "halt" and r.halt_pc == 4 and len(r.retires) == 1 and r.regs[1] == 16
    # forward taken Bxx (mispredicted -> younger slots flushed): no halt
    r = run_groups([[isa.encode("BEQ", 0, 0, 0, 16), add], [SPIN]])
    assert r.status == "done"
    # forward not-taken Bxx (correctly predicted): halt
    r = run_groups([[isa.encode("BNE", 0, 0, 0, 16), add], [SPIN]])
    assert r.status == "halt" and r.halt_pc == 4
    # FENCE behind a branch is "not NOP" -> illegal
    r = run_groups([[isa.encode("BNE", 0, 0, 0, 16), 0x0FF0000F], [SPIN]])
    assert r.status == "halt" and r.halt_pc == 4


def test_misaligned_cases():
    r = run_groups([[isa.encode("LW", 1, 0, 0, 2)], [SPIN]])
    assert (r.status, r.halt_cause, r.halt_pc) == ("halt", isa.EXC_MISALIGNED_ADDR, 0)
    r = run_groups([[isa.encode("LH", 1, 0, 0, 1)], [SPIN]])
    assert r.halt_cause == isa.EXC_MISALIGNED_ADDR
    r = run_groups([[isa.encode("LB", 1, 0, 0, 3), isa.encode("SH", 0, 0, 1, 1)], [SPIN]])
    assert r.halt_cause == isa.EXC_MISALIGNED_ADDR and r.halt_pc == 4 and len(r.retires) == 1
    r = run_groups([[isa.encode("ADDI", 1, 0, 0, 36)], [isa.encode("JALR", 2, 1, 0, 0)], [SPIN]])
    assert (r.halt_cause, r.halt_pc) == (isa.EXC_MISALIGNED_TARGET, 16) and r.regs[2] == 0
    r = run_groups([[isa.encode("ADDI", 1, 0, 0, 33)], [isa.encode("JALR", 2, 1, 0, 0)], [SPIN]])
    assert r.status == "done" and r.regs[2] == 32  # bit 0 cleared -> aligned
    r = run_groups([[isa.encode("BEQ", 0, 0, 0, 20)], [SPIN]])
    assert (r.halt_cause, r.halt_pc) == (isa.EXC_MISALIGNED_TARGET, 0)
    r = run_groups([[isa.encode("BNE", 0, 0, 0, 20)], [SPIN]])
    assert r.status == "done"
    r = run_groups([[isa.encode("JAL", 5, 0, 0, 20)], [SPIN]])   # BUG-005
    assert (r.status, r.halt_cause, r.halt_pc) == ("halt", isa.EXC_MISALIGNED_TARGET, 0)
    assert r.regs[5] == 0 and not r.retires


def test_prediction_rule_bug004():
    add = isa.encode("ADDI", 3, 0, 0, 3)
    # imm == 0 is predicted taken (BUG-004): a not-taken imm==0 branch thus
    # mispredicts and the illegal slot behind it is flushed -> no halt.
    r = run_groups([[isa.encode("BNE", 0, 0, 0, 0), add], [SPIN]])
    assert r.status == "done"
    # imm == 0 BEQ x0,x0 is the DONE spin
    r = run_groups([[SPIN]])
    assert r.status == "done" and r.spin_pc == 0


def test_dmem_index_wraps():
    _, r = run_asm("LI x1, 0x10040\nADDI x2, x0, 9\nSW x2, 0(x1)\nLW x3, 0x40(x0)\ns: BEQ x0, x0, s")
    assert r.regs[3] == 9


def test_done_detection():
    _, r = run_asm("ADDI x30, x0, 1\nSW x30, 0x1F8(x0)\ns: BEQ x0, x0, s")
    assert r.status == "done" and r.done_seen


# ------------------------------------------------------------ the builder --
def test_builder_rules():
    p = builder.assemble("""
    ADDI x1, x0, 1
    ADDI x2, x0, 2
    BNE x1, x2, t
    ADDI x3, x0, 3
    ADDI x4, x0, 4
    ADDI x5, x0, 5
    ADDI x6, x0, 6
    ADDI x7, x0, 7
t:  JAL x0, t
""")
    assert builder.check_packer_rules(p) == []
    g = p.groups
    assert g[0][2:] == [NOP, NOP]
    assert isa.decode(g[1][0]).op == "BNE" and g[1][1:] == [NOP] * 3
    assert len(g) == 5 and p.labels["t"] == 64
    assert isa.decode(g[1][0]).imm == 64 - 16
    assert isa.decode(g[4][0]).imm == 0


def test_builder_la_and_hex(tmp_path):
    p = builder.assemble("LA x1, far\n.group\nfar: ADDI x2, x0, 1", {0x10: 0xAB, 0x11: 0xCD, 0x20: 1})
    _, r = None, iss.run_program(builder.assemble("LA x1, far\n.group\nfar: ADDI x2, x0, 1\ns: BEQ x0,x0,s"))
    assert r.regs[1] == 16
    p.write_hex(tmp_path / "i.hex", tmp_path / "d.hex")
    lines = (tmp_path / "i.hex").read_text().split()
    assert len(lines) == 16 * len(p.groups) and all(len(x) == 2 for x in lines)
    assert int("".join(reversed(lines[0:4])), 16) == p.groups[0][0]
    assert (tmp_path / "d.hex").read_text().split() == ["@10", "ab", "cd", "@20", "01"]


def test_exact_group_and_word():
    p = builder.assemble(".exact ADDI x1, x0, 1 ; .word 0xdeadbeef\nADDI x2, x0, 2")
    assert p.groups[0] == [isa.encode("ADDI", 1, 0, 0, 1), 0xDEADBEEF, NOP, NOP]
    assert p.groups[1][0] == isa.encode("ADDI", 2, 0, 0, 2)


def test_pseudos():
    items = asm.parse("li a0, 0x12345fff\nmv a1, a0\nnot a2, a1\nneg a3, a1\nseqz a4, x0\nble a0, a1, x\nx: ret")
    assert [i.mnem for i in items] == ["LUI", "ADDI", "ADDI", "XORI", "SUB", "SLTIU", "BGE", "JALR"]
    _, r = run_asm("li a0, 0x12345fff\nmv a1, a0\nnot a2, a1\nneg a3, a1\nseqz a4, x0\ns: j s")
    assert r.regs[10] == 0x12345FFF and r.regs[12] == (~0x12345FFF) & 0xFFFFFFFF
    assert r.regs[13] == (-0x12345FFF) & 0xFFFFFFFF and r.regs[14] == 1
