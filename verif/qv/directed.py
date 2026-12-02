"""Directed test programs for QUADRA Ultra (SPEC.md §14 required coverage).

Each Case carries:
  * asm         - flat assembly (asm.py dialect), built by the packer-lite;
  * dmem_init   - initial DMEM bytes;
  * covers      - coverage IDs (see COVERAGE) this program targets;
  * expect      - 'done' or ('halt', cause, label_or_pc) ;
  * regs / mem  - hand-computed expectations, used by pytest to self-check
                  the ISS (the RTL is checked against the ISS, not these);
  * occupancy   - occupancy events the cocotb monitor must observe on
                  real RTL (dbg_* ports), e.g. 'rob_full_alone';
  * perf        - list of PerfCheck (cycle-count assertions derived from
                  the spec; run only by test_perf.py, never on the stub).
"""

from . import builder, isa
from .builder import dmem_words

COVERAGE = {
    "C01": "intra-group RAW",
    "C02": "intra-group WAW",
    "C03": "intra-group WAR",
    "C04": "back-to-back ALU chain (1/cycle)",
    "C05": "load-use at exactly 2 cycles",
    "C06": "MUL on every pipe",
    "C07": "forwarding: none",
    "C08": "forwarding: exact",
    "C09": "forwarding: inexact-wait",
    "C10": "store drain racing a load",
    "C11": "mispredict with in-flight younger loads/stores and an older pending store",
    "C12": "nested mispredict (older resolves after younger)",
    "C13": "JAL",
    "C14": "JALR fetch-hold",
    "C15": "full ROB (alone)",
    "C16": "high IQ-occupancy watermark (v1.2 BUG-006; was: full IQ alone)",
    "C17": "full LSQ (v1.3: NLSQ == NROB, so LSQ-full implies ROB-full; see plan S-7)",
    "C18": "free-list invariant free >= 16, minimum reached (v1.2 BUG-006; was: full free list alone)",
    "C19": "ILLEGAL at head with younger work in flight",
    "C20": "MISALIGNED_ADDR at head with younger work in flight",
    "C21": "MISALIGNED_TARGET at head with younger work in flight",
    # ---- SPEC v1.3 (CHG-001) store buffer items
    "C22": "SB forwarding: exact",
    "C23": "SB forwarding: inexact-wait",
    "C24": "load overlapping an SB entry and a younger LSQ store",
    "C25": "SB-full retire stall",
    "C26": "4 drains in one cycle",
    "C27": "4 loads picked in one cycle (all lanes claimed, nothing selected)",
    "C28": "mixed drains and loads on the 4 ports",
}

DONE = """
.group
    ADDI x30, x0, 1
    SW   x30, 0x1F8(x0)
done_spin:
    BEQ  x0, x0, done_spin
"""

M32 = isa.MASK32


class PerfCheck:
    """kind:
      'gap'    - consecutive retirements of the uops at `pcs_label` (every
                 occurrence, in order, optionally sliced by `sel`) are
                 exactly `cycles` apart;
      'same'   - the listed retire indices (into the ISS stream) all retire
                 in the same cycle;
      'delta'  - retire_cycle[idx_b] - retire_cycle[idx_a] == cycles.
    Indices refer to the ISS retire stream."""

    def __init__(self, desc, kind, **kw):
        self.desc = desc
        self.kind = kind
        self.kw = kw


class Case:
    def __init__(self, name, asm, covers=(), dmem_init=None, expect="done", regs=None, mem=None,
                 occupancy=(), perf=(), window=(0, 0x200), notes=""):
        self.name = name
        self.asm = asm
        self.covers = list(covers)
        self.dmem_init = dict(dmem_init or {})
        self.expect = expect
        self.regs = regs or {}
        self.mem = mem or {}
        self.occupancy = list(occupancy)
        self.perf = list(perf)
        self.window = window
        self.notes = notes
        self._prog = None

    @property
    def prog(self):
        if self._prog is None:
            self._prog = builder.assemble(self.asm, self.dmem_init, self.name)
        return self._prog


CASES = []


def case(*a, **k):
    c = Case(*a, **k)
    CASES.append(c)
    return c


def chase_init(base=0x100, n=16, stride=16):
    """Pointer-chase list: M[base + i*stride] = base + (i+1)*stride."""
    return dmem_words(0, []) | {
        k: v for i in range(n) for k, v in dmem_words(base + i * stride, [base + (i + 1) * stride]).items()
    }


# ======================================================== C01-C03 rename ==
case("intra_raw", """
.exact ADDI x1, x0, 5 ; ADD x2, x1, x1 ; ADD x3, x2, x1 ; ADD x4, x3, x2
.exact ADDI x5, x0, 7 ; ADDI x6, x0, 1 ; ADDI x7, x0, 2 ; SUB x8, x5, x7
.exact LUI x9, 0x12345 ; ADDI x9, x9, 0x678 ; SLLI x10, x9, 4 ; XOR x11, x10, x9
.exact ADDI x12, x0, -3 ; MUL x13, x12, x12 ; MUL x14, x13, x12 ; ADD x15, x14, x13
""" + DONE, covers=["C01"],
    regs={1: 5, 2: 10, 3: 15, 4: 25, 8: 5, 9: 0x12345678, 10: 0x23456780, 11: 0x23456780 ^ 0x12345678,
          12: (-3) & M32, 13: 9, 14: (-27) & M32, 15: (-18) & M32})

case("intra_waw", """
.exact ADDI x1, x0, 1 ; ADDI x1, x0, 2 ; ADDI x2, x1, 0 ; ADDI x1, x1, 10
.exact ADDI x3, x0, 3 ; ADDI x3, x3, 3 ; ADDI x3, x3, 3 ; ADDI x3, x3, 3
.exact ADDI x4, x0, 0x40 ; ADDI x5, x0, 0x77 ; SW x5, 0(x4) ; ADDI x6, x0, 0
.exact LW x6, 0(x4) ; ADDI x6, x0, 99 ; ADD x7, x6, x0 ; NOP
.exact ADD x8, x6, x7 ; ADD x9, x3, x1 ; NOP ; NOP
.exact LW x10, 0(x4) ; LW x10, 0x10(x0) ; ADDI x11, x10, 1 ; NOP
""" + DONE, covers=["C02", "C01"], dmem_init=dmem_words(0x10, [0x1234]),
    regs={1: 12, 2: 2, 3: 12, 6: 99, 7: 99, 8: 198, 9: 24, 10: 0x1234, 11: 0x1235},
    notes="slow LW then fast ALU writing the same rd: arch value must be the younger one")

case("intra_war", """
    ADDI x1, x0, 100
    ADDI x2, x0, 200
.exact ADD x3, x1, x0 ; ADDI x1, x0, 5 ; ADD x4, x1, x0 ; ADD x1, x3, x4
.exact ADD x5, x2, x2 ; ADD x2, x5, x0 ; SUB x6, x2, x5 ; ADDI x2, x2, 1
.exact ADDI x7, x0, 0x48 ; SW x1, 0(x7) ; ADDI x1, x0, 7 ; SW x1, 4(x7)
.exact LW x8, 0x48(x0) ; LW x9, 0x4C(x0) ; ADD x8, x8, x9 ; NOP
""" + DONE, covers=["C03", "C01", "C02"],
    regs={1: 7, 3: 100, 4: 5, 5: 400, 2: 401, 6: 0, 8: 112, 9: 7},
    mem={0x48: 105, 0x4C: 7})

case("x0_handling", """
    ADDI x1, x0, 9
.exact ADD x0, x1, x1 ; ADDI x2, x0, 1 ; LUI x0, 0xABCDE ; ADD x3, x0, x1
.exact LW x0, 0x20(x0) ; ADDI x0, x0, 1 ; ADD x4, x0, x0 ; AUIPC x0, 1
    JAL x0, skip
    ADDI x5, x0, 66
skip:
    ADDI x6, x0, 0
    ADD x7, x6, x0
""" + DONE, covers=["C01"], dmem_init=dmem_words(0x20, [0xDEAD]),
    regs={1: 9, 2: 1, 3: 9, 4: 0, 5: 0, 6: 0, 7: 0},
    notes="non-canonical x0 writers (ADDI x0,x0,1 etc.) are real uops: they retire with wr=0")

case("rename_stress", """
    ADDI x1, x0, 1
.exact ADD x1, x1, x1 ; ADD x1, x1, x1 ; ADD x1, x1, x1 ; ADD x1, x1, x1
.exact ADD x1, x1, x1 ; ADD x2, x1, x1 ; ADD x1, x2, x1 ; ADD x2, x2, x2
.exact SW x1, 0x30(x0) ; LW x3, 0x30(x0) ; ADD x3, x3, x1 ; SW x3, 0x34(x0)
.exact LW x4, 0x34(x0) ; ADD x4, x4, x4 ; LW x5, 0x34(x0) ; SUB x4, x4, x5
""" + DONE, covers=["C01", "C02", "C03", "C08"],
    regs={1: 96, 2: 128, 3: 192, 4: 192, 5: 192}, mem={0x30: 96, 0x34: 192})

# ====================================================== C04 ALU chain =====
_chain = "\n".join(["    ADDI x1, x1, 1", "    XOR x1, x1, x2", "    ADD x1, x1, x1", "    SUB x1, x1, x2"] * 6)
case("alu_chain", f"""
    ADDI x2, x0, 3
    ADDI x1, x0, 0
.group
chain:
{_chain}
.group
    ADDI x3, x1, 0
""" + DONE, covers=["C04", "C01"],
    perf=[PerfCheck("24 dependent ALU ops retire exactly 1/cycle (§6 back-to-back wakeup)",
                    "chain", start_label="chain", count=24, cycles=1)])

case("mul_chain", """
    ADDI x1, x0, 3
    ADDI x2, x0, -7
.group
mulc:
    MUL x1, x1, x2
    MUL x1, x1, x2
    MUL x1, x1, x1
    MUL x1, x1, x2
    MUL x1, x1, x2
    MUL x1, x1, x2
    MUL x1, x1, x1
    MUL x1, x1, x2
""" + DONE, covers=["C04", "C06"],
    perf=[PerfCheck("8 dependent MULs retire 1/cycle (1-cycle MUL, §1)", "chain", start_label="mulc", count=8, cycles=1)])

# ====================================================== C05 load-use ======
_pc = "\n".join(["    LW x1, 0(x1)"] * 12)
case("load_use_chase", f"""
    ADDI x1, x0, 0x100
.group
chase:
{_pc}
.group
    ADDI x2, x1, 0
""" + DONE, covers=["C05"], dmem_init=chase_init(0x100, 16),
    regs={1: 0x100 + 12 * 16, 2: 0x100 + 12 * 16},
    perf=[PerfCheck("pointer-chasing loads retire exactly 2 cycles apart (§8 2-cycle load-use)",
                    "chain", start_label="chase", count=12, cycles=2)])

_lc = "\n".join(["    LW x3, 0(x1)", "    ADD x1, x3, x0"] * 8)
case("load_use_alu", f"""
    ADDI x1, x0, 0x100
.group
lalu:
{_lc}
.group
    ADDI x4, x1, 1
""" + DONE, covers=["C05", "C01"], dmem_init=chase_init(0x100, 16),
    regs={1: 0x180, 4: 0x181, 3: 0x180},
    perf=[PerfCheck("LW->ADD->LW chain: load-use 2 + ALU 1 = 3 cycles per pair",
                    "chain", start_label="lalu", count=16, cycles=None, pattern=[1, 2])])

case("load_use_sizes", """
    ADDI x1, x0, 0x60
.group
    LB  x2, 0(x1)
    ADD x3, x2, x2
    LBU x4, 0(x1)
    ADD x5, x4, x4
    LH  x6, 2(x1)
    ADD x7, x6, x6
    LHU x8, 2(x1)
    ADD x9, x8, x8
    LW  x10, 4(x1)
    ADDI x11, x10, 1
    LB  x12, 7(x1)
    LBU x13, 6(x1)
""" + DONE, covers=["C05"], dmem_init=dmem_words(0x60, [0x8001FF80, 0x7F00FFFF]),
    regs={2: (-128) & M32, 3: (-256) & M32, 4: 0x80, 5: 0x100, 6: 0xFFFF8001, 7: 0xFFFF0002,
          8: 0x8001, 9: 0x10002, 10: 0x7F00FFFF, 11: 0x7F010000, 12: 0x7F, 13: 0})

# ====================================================== C06 MUL pipes =====
case("mul_all_pipes", """
    LI x1, 0x7FFFFFFF
    LI x2, -2
    LI x3, 0x12345
    LI x4, 0x10001
    ADDI x5, x0, -1
    ADDI x6, x0, 0
    LI x7, 0x80000000
    ADDI x8, x0, 3
.exact ADDI x20, x0, 1 ; ADDI x21, x0, 2 ; ADDI x22, x0, 3 ; ADDI x23, x0, 4
.exact ADDI x24, x0, 1 ; ADDI x25, x0, 2 ; ADDI x26, x0, 3 ; ADDI x27, x0, 4
    BNE x8, x0, mulg
    ADDI x9, x0, 9
mulg:
.exact MUL x10, x1, x2 ; MUL x11, x3, x4 ; MUL x12, x5, x5 ; MUL x13, x7, x5
.exact MUL x14, x1, x1 ; MUL x15, x6, x3 ; MUL x16, x7, x7 ; MUL x17, x8, x2
.exact MUL x18, x3, x3 ; MUL x19, x2, x5 ; MUL x20, x4, x8 ; MUL x21, x1, x8
""" + DONE, covers=["C06"],
    regs={10: (0x7FFFFFFF * -2) & M32, 11: (0x12345 * 0x10001) & M32, 12: 1, 13: 0x80000000,
          14: 1, 15: 0, 16: 0, 17: (-6) & M32, 18: (0x12345 * 0x12345) & M32, 19: 2,
          20: 0x30003, 21: (0x7FFFFFFF * 3) & M32},
    perf=[PerfCheck("4 independent ready MULs of one group issue on P0..P3 together and retire in one cycle (§6 select)",
                    "group_same", start_label="mulg", groups=3)])

# =================================================== C07-C09 forwarding ===
case("fwd_none", """
    ADDI x1, x0, 0x11
    ADDI x2, x0, 0x22
.exact SW x1, 0x40(x0) ; SW x2, 0x44(x0) ; LW x3, 0x48(x0) ; LW x4, 0x4C(x0)
.exact SB x1, 0x50(x0) ; LB x5, 0x51(x0) ; SH x2, 0x54(x0) ; LH x6, 0x56(x0)
.exact LW x7, 0x58(x0) ; SW x7, 0x5C(x0) ; LW x8, 0x60(x0) ; ADD x9, x7, x8
""" + DONE, covers=["C07"], dmem_init=dmem_words(0x48, [0xA, 0xB, 0x5555AAAA, 0xC0C00000, 0xD, 0, 0xE]),
    regs={3: 0xA, 4: 0xB, 5: isa.sext(0xAA, 8) & M32,
          6: isa.sext(0xC0C0, 16) & M32, 7: 0xD, 8: 0xE, 9: 0x1B},
    notes="loads never overlap older stores -> read DMEM")

case("fwd_none_unknown_addr", """
    ADDI x1, x0, 0x100
    ADDI x9, x0, 0x5A
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    SW x9, -0x10(x1)
    LW x2, 0x20(x0)
    LW x3, 0x120(x0)
    ADD x4, x2, x3
""" + DONE, covers=["C07", "C08"], dmem_init=chase_init(0x100, 8) | dmem_words(0x20, [0x33]),
    regs={1: 0x130, 2: 0x33, 3: 0x5A, 4: 0x8D}, mem={0x120: 0x5A},
    notes="older store with late address: younger loads must wait until its addr_v is registered; "
          "the second load aliases it and must forward")

case("fwd_exact", """
    LI x1, 0x89ABCDEF
    LI x2, 0xFFFF8080
.exact SW x1, 0x40(x0) ; LW x3, 0x40(x0) ; SH x2, 0x44(x0) ; LH x4, 0x44(x0)
.exact SH x2, 0x48(x0) ; LHU x5, 0x48(x0) ; SB x2, 0x4D(x0) ; LB x6, 0x4D(x0)
.exact SB x1, 0x4F(x0) ; LBU x7, 0x4F(x0) ; SW x2, 0x50(x0) ; LW x8, 0x50(x0)
.exact SW x1, 0x54(x0) ; SW x2, 0x54(x0) ; LW x9, 0x54(x0) ; ADD x10, x9, x3
""" + DONE, covers=["C08"],
    regs={3: 0x89ABCDEF, 4: 0xFFFF8080, 5: 0x8080, 6: 0xFFFFFF80, 7: 0xEF, 8: 0xFFFF8080, 9: 0xFFFF8080,
          10: (0xFFFF8080 + 0x89ABCDEF) & M32},
    notes="last case: two older exact-match stores, youngest must be forwarded")

case("fwd_exact_dependent", """
    ADDI x1, x0, 0x100
    ADDI x5, x0, 0x77
.group
    LW x1, 0(x1)
    SW x5, 0(x1)
    LW x6, 0x110(x0)
    ADDI x7, x6, 1
""" + DONE, covers=["C08"], dmem_init=chase_init(0x100, 4),
    regs={6: 0x77, 7: 0x78}, notes="store address known late; load must wait then forward")

case("fwd_inexact_wait", """
    LI x1, 0x11223344
    LI x2, 0xAABBCCDD
.exact SW x1, 0x40(x0) ; LB x3, 0x40(x0) ; LB x4, 0x41(x0) ; LBU x5, 0x43(x0)
.exact SW x2, 0x44(x0) ; LH x6, 0x46(x0) ; LHU x7, 0x44(x0) ; LH x8, 0x44(x0)
.exact SB x2, 0x49(x0) ; LW x9, 0x48(x0) ; SH x1, 0x4E(x0) ; LW x10, 0x4C(x0)
.exact SH x2, 0x52(x0) ; LW x11, 0x50(x0) ; SB x1, 0x54(x0) ; LHU x12, 0x54(x0)
.exact SW x1, 0x58(x0) ; SB x2, 0x5A(x0) ; LW x13, 0x58(x0) ; ADD x14, x13, x9
.exact SB x2, 0x5C(x0) ; SW x1, 0x5C(x0) ; LBU x15, 0x5C(x0) ; NOP
""" + DONE, covers=["C09"], dmem_init=dmem_words(0x48, [0x01020304, 0x05060708, 0x090A0B0C, 0x0D0E0F10]),
    regs={3: 0x44, 4: 0x33, 5: 0x11, 6: 0xFFFFAABB, 7: 0xCCDD, 8: 0xFFFFCCDD,
          9: 0x0102DD04, 10: 0x33440708, 11: 0xCCDD0B0C, 12: 0x0F44,
          13: 0x11DD3344, 14: (0x11DD3344 + 0x0102DD04) & M32, 15: 0x44},
    notes="youngest overlapping store not an exact match -> load waits for drain and reads DMEM; "
          "row 5: older exact + younger inexact -> wait; row 6: older inexact + younger SW exact-size? "
          "(LBU vs SW is inexact) -> wait")

case("fwd_youngest_rule", """
    LI x1, 0x11111111
    LI x2, 0x22222222
.exact SB x1, 0x41(x0) ; SW x2, 0x40(x0) ; LW x3, 0x40(x0) ; LB x4, 0x41(x0)
.exact SW x2, 0x44(x0) ; SH x1, 0x44(x0) ; LH x5, 0x44(x0) ; LW x6, 0x44(x0)
""" + DONE, covers=["C08", "C09"],
    regs={3: 0x22222222, 4: 0x22, 5: 0x1111, 6: 0x22221111})

# ================================================= C10 drain race =========
def _drain_race(k, st="SW", ld="LW", off=0):
    filler = "\n".join([f"    ADDI x{10 + (i % 8)}, x0, {i}" for i in range(k)])
    return f"""
    LI x1, 0xCAFEF00D
    ADDI x2, x0, 0x80
.group
{filler}
    {st} x1, 0(x2)
{filler}
    {ld} x3, {off}(x2)
    ADDI x4, x3, 1
"""


for _k in range(0, 9):
    case(f"drain_race_exact_{_k}", _drain_race(_k) + DONE, covers=["C10", "C08"],
         dmem_init=dmem_words(0x80, [0x12345678]), regs={3: 0xCAFEF00D, 4: 0xCAFEF00E})
for _k in range(0, 9, 2):
    case(f"drain_race_inexact_{_k}", _drain_race(_k, "SB", "LW") + DONE, covers=["C10", "C09"],
         dmem_init=dmem_words(0x80, [0x12345678]), regs={3: 0x1234560D, 4: 0x1234560E})
    case(f"drain_race_subword_{_k}", _drain_race(_k, "SW", "LH", 2) + DONE, covers=["C10", "C09"],
         dmem_init=dmem_words(0x80, [0x12345678]), regs={3: 0xFFFFCAFE, 4: 0xFFFFCAFF})

case("drain_many_stores", """
    ADDI x1, x0, 1
    ADDI x2, x0, 2
    ADDI x3, x0, 3
    ADDI x4, x0, 4
.exact SW x1, 0x40(x0) ; SW x2, 0x44(x0) ; SW x3, 0x48(x0) ; SW x4, 0x4C(x0)
.exact SW x4, 0x50(x0) ; SW x3, 0x54(x0) ; SB x2, 0x41(x0) ; SH x1, 0x46(x0)
.exact LW x5, 0x40(x0) ; LW x6, 0x44(x0) ; LW x7, 0x48(x0) ; LW x8, 0x4C(x0)
.exact LW x9, 0x50(x0) ; LW x10, 0x54(x0) ; ADD x11, x5, x6 ; ADD x12, x9, x10
""" + DONE, covers=["C10", "C09", "C08", "C25"],
    regs={5: 0x201, 6: 0x10002, 7: 3, 8: 4, 9: 4, 10: 3, 11: 0x10203, 12: 7},
    notes="8 stores > 2 retire/drain per cycle; younger loads race the drain")

# ============================================= C11 mispredict + memory ====
case("mispredict_mem", """
    ADDI x5, x0, 0x55
    ADDI x6, x0, 1
    ADDI x7, x0, 0x77
.group
    SW x5, 0x40(x0)
    SW x5, 0x48(x0)
    BNE x6, x0, target
    SW x7, 0x40(x0)
    LW x8, 0x40(x0)
    SW x7, 0x44(x0)
    LW x9, 0x44(x0)
    ADDI x5, x0, 99
    SB x7, 0x48(x0)
    LW x10, 0x48(x0)
    JAL x0, target
target:
    LW x11, 0x40(x0)
    LW x12, 0x44(x0)
    LW x13, 0x48(x0)
    ADD x14, x11, x5
""" + DONE, covers=["C11", "C08", "C07"], dmem_init=dmem_words(0x44, [0x4444]),
    regs={5: 0x55, 8: 0, 9: 0, 10: 0, 11: 0x55, 12: 0x4444, 13: 0x55, 14: 0xAA},
    mem={0x40: 0x55, 0x44: 0x4444, 0x48: 0x55})

case("mispredict_mem_slow", """
    ADDI x1, x0, 0x100
    ADDI x5, x0, 0x55
    ADDI x7, x0, 0x77
.group
    SW x5, 0x40(x0)
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    BNE x1, x0, target
    SW x7, 0x40(x0)
    SW x7, 0x44(x0)
    LW x8, 0x40(x0)
    LW x9, 0x44(x0)
    SH x7, 0x4A(x0)
    LW x10, 0x48(x0)
    ADD x5, x8, x9
    ADD x6, x5, x10
    MUL x6, x6, x6
    SW x6, 0x4C(x0)
    JAL x0, target
target:
    LW x11, 0x40(x0)
    LW x12, 0x44(x0)
    LW x13, 0x48(x0)
    LW x14, 0x4C(x0)
    ADD x15, x11, x5
""" + DONE, covers=["C11", "C08", "C12"], dmem_init=chase_init(0x100, 4) | dmem_words(0x44, [0x4444, 0x88, 0x99]),
    regs={5: 0x55, 6: 0, 8: 0, 9: 0, 10: 0, 11: 0x55, 12: 0x4444, 13: 0x88, 14: 0x99, 15: 0xAA},
    mem={0x40: 0x55, 0x44: 0x4444, 0x48: 0x88, 0x4C: 0x99},
    notes="branch resolves late (pointer chase): wrong-path stores/loads execute, forward to each other "
          "and must all be squashed; LSQ tail restored")

case("mispredict_backward_exit", """
    ADDI x1, x0, 4
    ADDI x2, x0, 0
loop:
    SW x1, 0x40(x2)
    LW x3, 0x40(x2)
    ADD x4, x4, x3
    ADDI x2, x2, 4
    ADDI x1, x1, -1
    BNE x1, x0, loop
    LW x5, 0x40(x0)
    LW x6, 0x4C(x0)
    LW x7, 0x50(x0)
""" + DONE, covers=["C11", "C10"],
    regs={1: 0, 2: 16, 4: 10, 5: 4, 6: 1, 7: 0}, mem={0x40: 4, 0x44: 3, 0x48: 2, 0x4C: 1, 0x50: 0},
    notes="loop exit: backward branch predicted taken, falls through (mispredict); wrong path = loop "
          "body with a store to 0x50 that must not be committed")

case("mispredict_forward_not_taken_correct", """
    ADDI x1, x0, 0
.group
    BNE x1, x0, skip
    ADDI x2, x0, 5
    SW x2, 0x40(x0)
skip:
    LW x3, 0x40(x0)
    BEQ x1, x0, skip2
    ADDI x4, x0, 9
skip2:
    ADDI x5, x3, 1
""" + DONE, covers=["C11"], regs={2: 5, 3: 5, 4: 0, 5: 6})

# ================================================= C12 nested mispredict ==
case("nested_mispredict", """
    ADDI x1, x0, 0x100
    ADDI x9, x0, 1
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    BNE x1, x0, outer_t
    ADDI x2, x0, 22
    SW x2, 0x40(x0)
    BNE x9, x0, inner_t
    ADDI x3, x0, 33
inner_t:
    ADDI x4, x0, 44
    SW x4, 0x44(x0)
    JAL x0, join
outer_t:
    ADDI x5, x0, 55
    SW x5, 0x48(x0)
join:
    LW x6, 0x40(x0)
    LW x7, 0x48(x0)
""" + DONE, covers=["C12", "C11"], dmem_init=chase_init(0x100, 4),
    regs={2: 0, 3: 0, 4: 0, 5: 55, 6: 0, 7: 55}, mem={0x40: 0, 0x44: 0, 0x48: 55},
    notes="older (slow) BNE mispredicts AFTER the younger fast BNE on its wrong path mispredicted")

case("nested_older_correct", """
    ADDI x1, x0, 0x100
    ADDI x9, x0, 1
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    BEQ x1, x0, never
    BNE x9, x0, inner_t
    ADDI x3, x0, 33
    SW x3, 0x40(x0)
inner_t:
    ADDI x4, x0, 44
    SW x4, 0x44(x0)
    JAL x0, join
never:
    ADDI x5, x0, 55
join:
    LW x6, 0x44(x0)
""" + DONE, covers=["C12"], dmem_init=chase_init(0x100, 4),
    regs={3: 0, 4: 44, 5: 0, 6: 44}, mem={0x40: 0, 0x44: 44},
    notes="older slow branch correctly predicted; younger mispredict recovers while older unresolved")

case("nested_younger_correct", """
    ADDI x1, x0, 0x100
    ADDI x9, x0, 1
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    BNE x1, x0, outer_t
    BEQ x9, x0, n2
    ADDI x3, x0, 33
n2:
    SW x3, 0x40(x0)
    JAL x0, join
outer_t:
    ADDI x5, x0, 55
join:
    ADD x6, x3, x5
""" + DONE, covers=["C12"], dmem_init=chase_init(0x100, 4),
    regs={3: 0, 5: 55, 6: 55}, mem={0x40: 0})

case("nested_triple", """
    ADDI x1, x0, 0x100
    ADDI x9, x0, 1
    ADDI x8, x0, 0x100
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    BNE x1, x0, t1
    LW x8, 0(x8)
    BNE x8, x0, t2
    BNE x9, x0, t3
    ADDI x2, x0, 1
t3:
    ADDI x3, x0, 1
t2:
    ADDI x4, x0, 1
t1:
    ADDI x5, x0, 1
    ADD x6, x2, x3
    ADD x6, x6, x4
    ADD x6, x6, x5
""" + DONE, covers=["C12"], dmem_init=chase_init(0x100, 6),
    regs={2: 0, 3: 0, 4: 0, 5: 1, 6: 1})

case("mispredict_loop_many", """
    ADDI x1, x0, 0
    ADDI x2, x0, 20
    ADDI x5, x0, 0
loop:
    ANDI x3, x1, 3
    BNE x3, x0, skip
    ADDI x5, x5, 100
    SW x5, 0x40(x0)
skip:
    ADDI x5, x5, 1
    ADDI x1, x1, 1
    BLT x1, x2, loop
    LW x6, 0x40(x0)
""" + DONE, covers=["C11", "C12"], regs={1: 20, 5: 520, 6: 516}, mem={0x40: 516})

# ======================================================= C13 JAL ==========
case("jal_basic", """
    JAL x1, f1
    ADDI x10, x0, 1
    JAL x0, fwd
back:
    ADDI x12, x0, 3
    JAL x5, end
fwd:
    ADDI x11, x0, 2
    JAL x0, back
f1:
    ADDI x2, x1, 0
    JALR x0, 0(x1)
end:
    ADD x13, x10, x11
""" + DONE, covers=["C13", "C14"],
    regs={1: 16, 2: 16, 10: 1, 11: 2, 12: 3, 5: 80, 13: 3},
    notes="link = group_pc + 16; JAL x0; forward and backward JAL")

_jals = "\n".join([f"j{i}:\n    JAL x{1 + (i % 4)}, j{i + 1}" for i in range(10)])
case("jal_chain", f"""
.group
{_jals}
j10:
    ADDI x6, x1, 0
""" + DONE, covers=["C13"],
    perf=[PerfCheck("each JAL costs exactly one squashed fetch group: JALs retire 2 cycles apart (§9 ID-redirect)",
                    "chain", start_label="j0", count=10, cycles=2)])

case("backward_loop_perf", """
    ADDI x1, x0, 12
.group
bl:
    ADDI x1, x1, -1
    BNE x1, x0, bl
    ADDI x2, x0, 7
""" + DONE, covers=["C13"], regs={1: 0, 2: 7},
    perf=[PerfCheck("2-group loop with predicted-taken backward branch: 3 cycles/iteration "
                    "(2 groups + 1 squashed group, §4/§9)", "pc_gap", label="bl", offset=16,
                    first=0, last=10, cycles=3)])

case("mispredict_penalty", """
    ADDI x5, x0, 1
.group
    ADDI x1, x0, 1
br:
    BNE x1, x0, tgt
    ADDI x2, x0, 2
tgt:
    ADDI x3, x0, 3
""" + DONE, covers=["C11"], regs={2: 0, 3: 3},
    perf=[PerfCheck("forward mispredict resolved at head: branch retires e+1, first correct-path uop "
                    "retires 5 cycles later (§9 penalty: RN in e+3, select e+4, EX e+5, RT e+6)",
                    "delta_labels", label_a="br", label_b="tgt", cycles=5)])

# ====================================================== C14 JALR ==========
case("jalr_call_ret", """
    LA x5, func
    JALR x1, 0(x5)
    ADDI x10, x2, 1
    LA x6, func2
    JALR x6, 0(x6)
    ADDI x11, x0, 5
    LA x7, func3m16
    JALR x0, 16(x7)
    ADDI x12, x0, 99
after3:
    ADD x14, x10, x11
""" + DONE + """
func:
    ADDI x2, x0, 41
    JALR x0, 0(x1)
func2:
    ADDI x3, x6, 0
    JALR x0, 0(x6)
func3m16:
    ADDI x13, x0, 7
func3:
    ADDI x13, x0, 8
    J after3
""", covers=["C14", "C13"],
    regs={10: 42, 11: 5, 12: 0, 13: 8, 14: 47},
    notes="call/return via JALR, rd==rs1, non-zero offset")

case("jalr_slow_hold", """
    ADDI x1, x0, 0x100
    LA x9, tgt
    SW x9, 0x138(x0)
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x2, 8(x1)
    JALR x3, 0(x2)
    ADDI x4, x0, 1
    SW x4, 0x40(x0)
tgt:
    ADDI x5, x3, 0
    LW x6, 0x40(x0)
""" + DONE, covers=["C14"], dmem_init=chase_init(0x100, 4),
    regs={4: 0, 6: 0}, mem={0x40: 0}, occupancy=["fetch_hold"],
    notes="JALR target comes from a slow load chain: fetch must hold until P0 resolves it; the "
          "sequential path (ADDI/SW) must never execute")

_jr = "\n".join([f"    LA x{10 + i}, r{i}" for i in range(4)]) + "\n" + \
      "\n".join([f"    JALR x{20 + i}, 0(x{10 + i})\nr{i}:" for i in range(4)])
case("jalr_chain", f"""
{_jr}
    ADDI x1, x0, 1
""" + DONE, covers=["C14"])

# =========================================== C15-C18 structural fullness ==
_rob = "\n".join([f"    LW x1, 0(x1)\n    ADDI x{2 + (i % 3) * 3}, x0, {i}\n    ADDI x{3 + (i % 3) * 3}, x0, {i}\n    ADDI x{4 + (i % 3) * 3}, x0, {i}"
                  for i in range(12)])
case("rob_full", f"""
    ADDI x1, x0, 0x100
.group
{_rob}
""" + DONE, covers=["C15", "C18"], dmem_init=chase_init(0x100, 14), occupancy=["rob_full_alone"],
    notes="1 slow load per group + 3 fast ops: retire is gated by the load chain, dispatch is not "
          "(1 LSQ entry per group) -> ROB fills while LSQ/IQ do not")

_iq = "\n".join([f"    ADD x{2 + i % 20}, x1, x{2 + (i + 1) % 20}" for i in range(28)])
case("iq_pressure", f"""
    ADDI x1, x0, 0x100
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
{_iq}
""" + DONE, covers=["C16", "C15"], dmem_init=chase_init(0x100, 6), occupancy=["iq_high"],
    notes="ops waiting on a slow chain pile up in the IQ (IQ-full is bounded by ROB-full, see plan)")

_lsq = "\n".join([f"    SW x{1 + i % 4}, {0x40 + 4 * (i % 16)}(x0)" for i in range(32)])
case("lsq_full", """
    ADDI x1, x0, 1
    ADDI x2, x0, 2
    ADDI x3, x0, 3
    ADDI x4, x0, 4
.group
""" + _lsq + """
    LW x5, 0x40(x0)
    LW x6, 0x7C(x0)
""" + DONE, covers=["C17", "C10"], occupancy=["lsq_full"],
    regs={5: 1, 6: 4},
    notes="stores retire 2/cycle and drain 2/cycle while groups of 4 stores dispatch 1/cycle")

_lsql = "\n".join([f"    LW x{2 + i % 8}, 0(x1)" for i in range(24)])
case("lsq_full_loads", """
    ADDI x1, x0, 0x100
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
""" + _lsql + DONE, covers=["C17"], dmem_init=chase_init(0x100, 4), occupancy=["lsq_full"])

_fl = "\n".join([f"    ADDI x{2 + i % 28}, x0, {i}" for i in range(60)])
case("freelist_pressure", """
    ADDI x1, x0, 0x100
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    ADD x31, x1, x0
""" + _fl + DONE, covers=["C18", "C15"], dmem_init=chase_init(0x100, 4), occupancy=["free_min"],
    notes="every uop writes a register; ROB fills with writers -> free list reaches its minimum "
          "(NPREG-32-NROB = 16; free-list-full is unreachable, see plan)")

# ======================================================= C19-C21 exceptions
_younger = """
    ADDI x20, x0, 0x7A
    SW x20, 0x60(x0)
    LW x21, 0x60(x0)
    SW x21, 0x64(x0)
    MUL x22, x20, x20
    SB x22, 0x68(x0)
    BNE x0, x20, 16
    ADDI x23, x0, 1
    SW x23, 0x6C(x0)
"""
_older = """
    ADDI x1, x0, 0x11
    SW x1, 0x40(x0)
    SW x1, 0x44(x0)
    ADDI x2, x0, 0x22
"""


def _exc(name, body, cause, covers, extra_init=None, regs=None, mem=None, notes="", where="fault"):
    asm = _older + body + _younger + DONE
    case(name, asm, covers=covers, expect=("halt", cause, where), dmem_init=extra_init,
         regs=regs, mem=(mem or {0x40: 0x11, 0x44: 0x11, 0x60: 0, 0x64: 0, 0x68: 0, 0x6C: 0}),
         notes=notes)


_exc("exc_illegal_zero_word", ".exact ADDI x3, x0, 3 ; SW x2, 0x48(x0) ; ADDI x4, x0, 4 ; NOP\nfault:\n.exact .word 0x00000000 ; ADDI x5, x0, 5 ; SW x5, 0x4C(x0) ; NOP\n",
     isa.EXC_ILLEGAL, ["C19"], regs={3: 3, 4: 4, 5: 0}, mem={0x48: 0x22, 0x4C: 0, 0x60: 0})
_exc("exc_illegal_mid_group", """.exact ADDI x3, x0, 3 ; SW x2, 0x48(x0) ; NOP ; NOP
fault0:
.exact ADDI x4, x0, 4 ; SW x4, 0x4C(x0) ; .word 0x00000073 ; ADDI x5, x0, 5
""",
     isa.EXC_ILLEGAL, ["C19"], regs={3: 3, 4: 4, 5: 0}, mem={0x48: 0x22, 0x4C: 4, 0x60: 0}, where=("fault0", 8))
for _nm, _w in [("ecall", 0x00000073), ("ebreak", 0x00100073), ("csrrw", 0x30001073),
                ("mulh", isa.r_type(1, 2, 1, 0b001, 3, isa.OP)), ("div", isa.r_type(1, 2, 1, 0b100, 3, isa.OP)),
                ("bad_load_f3", isa.i_type(0, 0, 0b011, 3, isa.LOAD)),
                ("bad_store_f3", isa.s_type(0, 0, 0, 0b011, isa.STORE)),
                ("bad_branch_f3", isa.b_type(16, 0, 0, 0b010)),
                ("bad_jalr_f3", isa.i_type(0, 1, 0b001, 0, isa.JALR_OP)),
                ("bad_slli_f7", isa.i_type((0b0100000 << 5) | 3, 1, 0b001, 3, isa.OP_IMM)),
                ("bad_srai_f7", isa.i_type((0b0010000 << 5) | 3, 1, 0b101, 3, isa.OP_IMM)),
                ("bad_or_f7", isa.r_type(0b0100000, 2, 1, 0b110, 3, isa.OP)),
                ("bad_opcode", 0x0000007F), ("all_ones", 0xFFFFFFFF), ("amo", 0x0000202F)]:
    _exc(f"exc_illegal_{_nm}", f"""
.exact ADDI x3, x0, 3 ; NOP ; NOP ; NOP
fault:
    .word {_w:#010x}
""",
         isa.EXC_ILLEGAL, ["C19"], regs={3: 3})

case("exc_illegal_branch_in_slot1", _older + """
fault0:
.exact ADDI x3, x0, 3 ; BEQ x0, x0, 0 ; ADDI x4, x0, 4 ; NOP
""" + _younger + DONE, covers=["C19"], expect=("halt", isa.EXC_ILLEGAL, ("fault0", 4)), regs={3: 3, 4: 0})
case("exc_illegal_after_jal", _older + """
fault0:
.exact JAL x7, tgt ; ADDI x4, x0, 4 ; NOP ; NOP
tgt:
""" + _younger + DONE, covers=["C19", "C13"], expect=("halt", isa.EXC_ILLEGAL, ("fault0", 4)),
    regs={7: None, 4: 0}, notes="JAL retires (writes link), then non-NOP slot 1 halts")
case("exc_illegal_wrong_path_ignored", """
    ADDI x1, x0, 1
.group
    BNE x1, x0, ok
    .word 0x00000000
    LW x2, 1(x0)
    JALR x0, 4(x0)
ok:
    ADDI x3, x0, 3
""" + DONE, covers=["C19", "C11"], regs={3: 3},
    notes="ILLEGAL / misaligned load / misaligned JALR only on a mispredicted wrong path: no halt")

case("exc_load_misaligned_word", _older + """
    ADDI x3, x0, 3
fault:
    LW x4, 0x42(x0)
""" + _younger + DONE, covers=["C20"], expect=("halt", isa.EXC_MISALIGNED_ADDR, "fault"), regs={3: 3})
case("exc_load_misaligned_half", _older + """
    ADDI x3, x0, 0x101
fault:
    LHU x4, 0(x3)
""" + _younger + DONE, covers=["C20"], expect=("halt", isa.EXC_MISALIGNED_ADDR, "fault"))
case("exc_store_misaligned", _older + """
    ADDI x3, x0, 0x4E
fault:
    SW x2, 0(x3)
""" + _younger + DONE, covers=["C20"], expect=("halt", isa.EXC_MISALIGNED_ADDR, "fault"),
    mem={0x40: 0x11, 0x44: 0x11, 0x4C: 0, 0x60: 0})
case("exc_store_misaligned_half", _older + """
fault:
.exact SH x2, 0x45(x0) ; SW x2, 0x48(x0) ; ADDI x3, x0, 3 ; NOP
""" + _younger + DONE, covers=["C20"], expect=("halt", isa.EXC_MISALIGNED_ADDR, "fault"),
    regs={3: 0}, mem={0x44: 0x11, 0x48: 0})
case("exc_load_misaligned_slow", """
    ADDI x1, x0, 0x100
    SW x1, 0x40(x0)
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
fault:
    LW x2, 2(x1)
""" + _younger + DONE, covers=["C20"], expect=("halt", isa.EXC_MISALIGNED_ADDR, "fault"),
    dmem_init=chase_init(0x100, 4), mem={0x40: 0x100, 0x60: 0},
    notes="faulting load's address depends on a slow chain; younger independent work completes first")

case("exc_jalr_misaligned", _older + """
    LA x3, tgt
fault:
    JALR x4, 4(x3)
tgt:
""" + _younger + DONE, covers=["C21", "C14"], expect=("halt", isa.EXC_MISALIGNED_TARGET, "fault"),
    regs={4: 0})
case("exc_jalr_misaligned_bit0", _older + """
    LA x3, tgt
fault:
    JALR x4, 1(x3)
tgt:
    ADDI x5, x0, 5
""" + _younger + DONE, covers=["C14"], regs={5: 5},
    notes="(rs1+imm)&~1 clears bit 0: target aligned, no fault")
case("exc_branch_misaligned_fwd", _older + """
    ADDI x3, x0, 3
fault:
    BEQ x3, x3, 20
    ADDI x4, x0, 4
""" + _younger + DONE, covers=["C21", "C11"], expect=("halt", isa.EXC_MISALIGNED_TARGET, "fault"), regs={3: 3})
case("exc_branch_misaligned_back", _older + """
    ADDI x3, x0, 3
    ADDI x4, x0, 4
fault:
    BNE x3, x4, -12
""" + _younger + DONE, covers=["C21"], expect=("halt", isa.EXC_MISALIGNED_TARGET, "fault"), regs={3: 3, 4: 4},
    notes="predicted-taken backward branch to a misaligned target: ID redirects to it; must halt at the branch")
case("exc_branch_misaligned_not_taken", """
    ADDI x3, x0, 3
    BEQ x3, x0, 20
    ADDI x4, x0, 4
""" + DONE, covers=["C21"], regs={4: 4}, notes="not-taken branch with a misaligned target: no fault")
case("exc_after_mispredict_pending", """
    ADDI x1, x0, 0x100
    ADDI x2, x0, 0x22
    SW x2, 0x40(x0)
.group
    LW x1, 0(x1)
    LW x1, 0(x1)
    BNE x1, x0, tgt
    SW x2, 0x44(x0)
tgt:
    SW x2, 0x48(x0)
fault:
    LW x3, 3(x0)
""" + _younger + DONE, covers=["C20", "C11"], expect=("halt", isa.EXC_MISALIGNED_ADDR, "fault"),
    dmem_init=chase_init(0x100, 4), mem={0x40: 0x22, 0x44: 0, 0x48: 0x22, 0x60: 0})

# =================================================== extra ISA coverage ===
case("alu_all_ops", """
    LI x1, 0x80000001
    LI x2, 0x0000001F
    LI x3, -5
    ADD x4, x1, x3
    SUB x5, x3, x1
    SLL x6, x1, x2
    SLT x7, x1, x3
    SLTU x8, x1, x3
    XOR x9, x1, x3
    SRL x10, x1, x2
    SRA x11, x1, x2
    OR x12, x1, x3
    AND x13, x1, x3
    MUL x14, x1, x3
    ADDI x15, x1, -1
    SLTI x16, x3, -4
    SLTIU x17, x3, -4
    XORI x18, x1, -1
    ORI x19, x1, 0x7F0
    ANDI x20, x3, 0x0F0
    SLLI x21, x3, 31
    SRLI x22, x3, 28
    SRAI x23, x1, 4
    LUI x24, 0xFFFFF
    AUIPC x25, 0
    AUIPC x26, 0x1
    SLL x27, x3, x3
""" + DONE, covers=[],
    regs={4: 0x7FFFFFFC, 5: (-5 - 0x80000001) & M32, 6: 0x80000000, 7: 1, 8: 1, 9: 0x80000001 ^ 0xFFFFFFFB,
          10: 1, 11: 0xFFFFFFFF, 12: 0xFFFFFFFB, 13: 0x80000001, 14: (isa.sext(0x80000001, 32) * -5) & M32,
          15: 0x80000000, 16: 1, 17: 1, 18: 0x7FFFFFFE, 19: 0x800007F1, 20: 0xF0, 21: 0x80000000,
          22: 0xF, 23: 0xF8000000, 24: 0xFFFFF000, 27: 0xD8000000})

case("branch_all_conds", """
    LI x1, -1
    ADDI x2, x0, 1
    ADDI x10, x0, 0
    BEQ x1, x1, b1
    ADDI x10, x10, 1
b1: BNE x1, x2, b2
    ADDI x10, x10, 2
b2: BLT x1, x2, b3
    ADDI x10, x10, 4
b3: BGE x2, x1, b4
    ADDI x10, x10, 8
b4: BLTU x2, x1, b5
    ADDI x10, x10, 16
b5: BGEU x1, x2, b6
    ADDI x10, x10, 32
b6: BEQ x1, x2, b7
    ADDI x11, x11, 1
b7: BNE x1, x1, b8
    ADDI x11, x11, 2
b8: BLT x2, x1, b9
    ADDI x11, x11, 4
b9: BGE x1, x2, b10
    ADDI x11, x11, 8
b10: BLTU x1, x2, b11
    ADDI x11, x11, 16
b11: BGEU x2, x1, b12
    ADDI x11, x11, 32
b12: BGE x2, x2, b13
    ADDI x11, x11, 64
b13: BGEU x1, x1, b14
    ADDI x11, x11, 128
b14:
    ADDI x12, x0, 3
back:
    ADDI x12, x12, -1
    BLT x0, x12, back
    ADDI x13, x0, 2
back2:
    ADDI x13, x13, -1
    BGEU x13, x2, back2
""" + DONE, covers=["C11", "C13"], regs={10: 0, 11: 63, 12: 0, 13: 0})

case("fence_and_nops", """
    ADDI x1, x0, 1
    FENCE
    NOP
    ADDI x2, x0, 2
.exact NOP ; NOP ; NOP ; NOP
.exact FENCE ; ADDI x3, x0, 3 ; NOP ; .word 0x0000100F
.exact ADDI x0, x0, 1 ; ADDI x0, x1, 0 ; NOP ; ADDI x4, x0, 4
""" + DONE, regs={1: 1, 2: 2, 3: 3, 4: 4},
    notes="NOP/FENCE/FENCE.I-encoding dropped (never retire); non-canonical x0 writes retire")

case("dmem_init_and_sizes", """
    LW x1, 0x10(x0)
    LH x2, 0x12(x0)
    LHU x3, 0x12(x0)
    LB x4, 0x13(x0)
    LBU x5, 0x13(x0)
    SB x1, 0x20(x0)
    SH x1, 0x22(x0)
    SB x4, 0x27(x0)
    LW x6, 0x20(x0)
    LW x7, 0x24(x0)
""" + DONE, dmem_init=dmem_words(0x10, [0x8123F456]),
    regs={1: 0x8123F456, 2: 0xFFFF8123, 3: 0x8123, 4: 0xFFFFFF81, 5: 0x81, 6: 0xF4560056, 7: 0x81000000})


# ===================================== v1.2 additions (BUG-005, BUG-007) ==
case("exc_jal_misaligned", _older + """
    ADDI x3, x0, 3
fault:
    JAL x5, 20
    ADDI x4, x0, 4
""" + _younger + DONE, covers=["C21", "C13"], expect=("halt", isa.EXC_MISALIGNED_TARGET, "fault"),
    regs={3: 3, 4: 0, 5: 0}, notes="BUG-005: JAL to a misaligned target halts at the JAL; no link write")


def _alias(name, st, ld_base, ld_off, k, expect_val, notes):
    filler = "\n".join([f"    ADDI x{10 + (i % 8)}, x0, {i}" for i in range(k)])
    return case(name, f"""
    LI x1, 0x10040
    LI x2, 0xA1B2C3D4
.group
    {st} x2, 0(x1)
{filler}
    LW x3, {ld_off}({ld_base})
    ADDI x4, x3, 1
""" + DONE, covers=["C09" if "inexact" in name else "C08", "C10"],
        dmem_init=dmem_words(0x40, [0x11223344]),
        regs={3: expect_val, 4: (expect_val + 1) & M32}, mem={0x40: expect_val}, notes=notes)


for _k in (0, 3):
    _alias(f"alias_64k_inexact_{_k}", "SW", "x0", 0x40, _k, 0xA1B2C3D4,
           "BUG-007: store to 0x10040, load from 0x40: same DMEM bytes (overlap mod DMEM_BYTES) "
           "but not an exact match -> the load must wait for the drain and read the stored value")
    _alias(f"alias_64k_exact_{_k}", "SW", "x1", 0, _k, 0xA1B2C3D4,
           "BUG-007 contrast: same full 32-bit address and size -> exact match, forwarded")
_alias("alias_64k_inexact_byte", "SB", "x0", 0x40, 0, 0x112233D4,
       "BUG-007: SB to 0x10040 aliases byte 0x40 of a later LW from 0x40")


# ===================================== v1.3 store buffer (CHG-001, C22-C28) ==
# Timing facts used below (SPEC v1.3 §8/§10), with r = store retire cycle:
#   in SB at end of r, chosen in r+1, written at end of r+2 (visible at r+3);
#   drains take ports first: d chosen in c leaves NMPORT-d load ports in c;
#   the i-th picked load claims lane 3-i; retire stores <= NSB - sb_count.
# A forward-taken BNE before the measured groups mispredicts and empties the
# machine, so the following groups reach RN on consecutive cycles.

SERIALIZE = """
    ADDI x9, x0, 1
.group
    BNE x9, x0, {lab}
    ADDI x8, x0, 8
{lab}:
"""

# C22/C23: store then load, swept so the load picks while the store is in
# the LSQ, in the SB, or already in DMEM.
for _k in range(4, 17, 2):
    case(f"sb_fwd_exact_{_k}", _drain_race(_k) + DONE, covers=["C22", "C08", "C10"],
         dmem_init=dmem_words(0x80, [0x12345678]), regs={3: 0xCAFEF00D, 4: 0xCAFEF00E})
for _k in range(4, 17, 4):
    case(f"sb_fwd_inexact_{_k}", _drain_race(_k, "SB", "LW") + DONE, covers=["C23", "C09", "C10"],
         dmem_init=dmem_words(0x80, [0x12345678]), regs={3: 0x1234560D, 4: 0x1234560E})
    case(f"sb_fwd_subword_{_k}", _drain_race(_k, "SW", "LHU", 2) + DONE, covers=["C23", "C09", "C10"],
         dmem_init=dmem_words(0x80, [0x12345678]), regs={3: 0xCAFE, 4: 0xCAFF})

# C24: S1 (older, retires into the SB) and S2 (younger, held in the LSQ by a
# slow load chain) both overlap L; the youngest overlapping store decides.
_S2 = {"exact": ("SW x7, 0x40(x0)", 0x22222222, ["C24", "C08"]),
       "inexact": ("SB x7, 0x41(x0)", 0x11112211, ["C24", "C23", "C09"]),
       "disjoint": ("SW x7, 0x80(x0)", 0x11111111, ["C24", "C22"])}
for _v, (_st, _val, _cov) in _S2.items():
    for _m in range(0, 5):
        _chain = "\n".join(["    ADDI x5, x5, 0"] * _m)
        case(f"sb_plus_lsq_{_v}_{_m}", f"""
    ADDI x1, x0, 0x100
    LI x6, 0x11111111
    LI x7, 0x22222222
.group
    SW x6, 0x40(x0)
    LW x1, 0(x1)
    LW x1, 0(x1)
    LW x1, 0(x1)
    {_st}
    ADDI x5, x0, 0x40
{_chain}
    LW x3, 0(x5)
    ADDI x4, x3, 1
""" + DONE, covers=_cov, dmem_init=chase_init(0x100, 4),
             regs={3: _val, 4: (_val + 1) & M32, 1: 0x130}, mem={0x40: _val},
             notes="S1 in the SB, S2 younger in the LSQ (retire blocked by the load chain), L reads both")

# C25: 48 back-to-back stores. Each SB entry lives 2 cycles (chosen r+1,
# freed end of r+2), so with NSB=8 retire is limited to 4,4,0 stores per
# cycle: the SB-full retire stall.
_burst = "\n".join([f"    SW x{1 + i % 4}, {0x40 + 4 * i}(x0)" for i in range(48)])
case("sb_full_burst", """
    ADDI x1, x0, 1
    ADDI x2, x0, 2
    ADDI x3, x0, 3
    ADDI x4, x0, 4
""" + SERIALIZE.format(lab="burst") + _burst + """
burst_end:
    LW x5, 0x40(x0)
    LW x6, 0xFC(x0)
    LW x7, 0x80(x0)
""" + DONE, covers=["C25", "C17", "C26", "C15"], regs={5: 1, 6: 4, 7: 1},
    occupancy=["sb_full", "lsq_full"],
    perf=[PerfCheck("48 independent stores: SB-full retire stall gives exactly 4,4,0 stores retired per cycle "
                    "(§10 limit NSB - sb_count, §8 entry lives r+1..r+2)",
                    "store_pattern", label_a="burst", label_b="burst_end", pattern=[4, 4, 0])])

# C26: 4 stores retiring together (empty SB) are all chosen in r+1 and all
# written at the end of r+2: 4 drains in one cycle.
case("sb_drain4", """
    LI x1, 0x11111111
    LI x2, 0x22222222
    LI x3, 0x33333333
    LI x4, 0x44444444
""" + SERIALIZE.format(lab="d4") + """
.exact SW x1, 0x40(x0) ; SW x2, 0x44(x0) ; SW x3, 0x48(x0) ; SW x4, 0x4C(x0)
    LW x5, 0x40(x0)
    LW x6, 0x4C(x0)
""" + DONE, covers=["C26", "C22"], regs={5: 0x11111111, 6: 0x44444444},
    mem={0x40: 0x11111111, 0x44: 0x22222222, 0x48: 0x33333333, 0x4C: 0x44444444},
    perf=[PerfCheck("4 stores retired in r are all in DMEM at the end of r+2 (4 drains on M0..M3 in one cycle)",
                    "st_visible", label="d4", delta=3)])

# C27: 4 ready loads selected together are picked together (ports M0..M3,
# lanes 3..0), so in that cycle nothing is selected: the next group of
# independent ALU ops retires one cycle after the loads instead of with them.
case("four_loads_pick", SERIALIZE.format(lab="l4") + """
.exact LW x1, 0x40(x0) ; LW x2, 0x44(x0) ; LW x3, 0x48(x0) ; LW x4, 0x4C(x0)
alu4:
.exact ADDI x5, x0, 5 ; ADDI x6, x0, 6 ; ADDI x7, x0, 7 ; ADDI x10, x0, 10
    ADD x11, x1, x4
""" + DONE, covers=["C27"], dmem_init=dmem_words(0x40, [10, 20, 30, 40]),
    regs={1: 10, 2: 20, 3: 30, 4: 40, 5: 5, 10: 10, 11: 50},
    perf=[PerfCheck("4 loads picked in one cycle claim all 4 lanes: they retire together, and the "
                    "following independent ALU group retires exactly 1 cycle later (§8 lane 3-i, §6)",
                    "offsets", ref="l4", checks=[("l4", 4, 0), ("l4", 8, 0), ("l4", 12, 0),
                                                 ("alu4", 0, 1), ("alu4", 12, 1)])])

# C28: a group G_s retires in r with 0/2/4 stores; 4 loads selected in r are
# picked in r+1, where the drains chosen in r+1 (d = #stores) take ports
# first. In r+2 the draining entries are excluded from d, so all ports are free.
_GS = {0: ("ADDI x10, x0, 1 ; ADDI x11, x0, 2 ; ADDI x16, x0, 3 ; ADDI x17, x0, 4", (3, 3, 3, 3)),
       2: ("SW x1, 0x40(x0) ; SW x2, 0x44(x0) ; ADDI x10, x0, 1 ; ADDI x11, x0, 2", (3, 3, 4, 4)),
       4: ("SW x1, 0x40(x0) ; SW x2, 0x44(x0) ; SW x3, 0x48(x0) ; SW x4, 0x4C(x0)", (4, 4, 4, 4))}
for _n, (_gs, _off) in _GS.items():
    case(f"mixed_drain_load_{_n}", """
    ADDI x1, x0, 0x11
    ADDI x2, x0, 0x22
    ADDI x3, x0, 0x33
    ADDI x4, x0, 0x44
""" + SERIALIZE.format(lab="gs") + f"""
.exact {_gs}
.exact ADDI x12, x0, 3 ; ADDI x13, x0, 4 ; ADDI x14, x0, 5 ; ADDI x15, x0, 6
ld:
.exact LW x20, 0x80(x0) ; LW x21, 0x84(x0) ; LW x22, 0x88(x0) ; LW x23, 0x8C(x0)
    ADD x24, x20, x23
""" + DONE, covers=["C28"] + (["C26"] if _n == 4 else []), dmem_init=dmem_words(0x80, [1, 2, 3, 4]),
         regs={20: 1, 21: 2, 22: 3, 23: 4, 24: 5},
         perf=[PerfCheck(f"{_n} drains + loads share the 4 ports: load retire offsets {list(_off)} "
                         f"after the store group (§8 drain priority, d = {_n})",
                         "offsets", ref="gs", checks=[("ld", 4 * j, _off[j]) for j in range(4)])])


def by_name(name):
    for c in CASES:
        if c.name == name:
            return c
    raise KeyError(name)


def resolve_halt_pc(c):
    """expected halt pc for a halting case."""
    _, _, where = c.expect
    if isinstance(where, tuple):
        lab, off = where
        return c.prog.labels[lab] + off
    if isinstance(where, str):
        return c.prog.labels[where]
    return where
