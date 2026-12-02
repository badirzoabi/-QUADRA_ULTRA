"""Cross-check the encoder and the ISS against the riscv64-unknown-elf toolchain.

* encoder: thousands of random instructions are assembled by both our
  encoder and GNU as (-march=rv32im); the words must be identical;
* decoder: every GNU-assembled word decodes to the same fields;
* ISS: C kernels compiled by gcc -O1 (rv32im/ilp32, leaf functions) are
  imported, packed and run on the ISS; results must match a Python
  reference of the same C.

Skipped automatically when the toolchain is not on PATH (run in WSL).
"""

import os
import random
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from qv import builder, isa, iss, kernels  # noqa: E402
from qv.builder import dmem_words  # noqa: E402
from qv.directed import DONE  # noqa: E402
from qv.gcc_import import translate_gcc_asm  # noqa: E402

AS = shutil.which("riscv64-unknown-elf-as")
GCC = shutil.which("riscv64-unknown-elf-gcc")
OBJCOPY = shutil.which("riscv64-unknown-elf-objcopy")
pytestmark = pytest.mark.skipif(not (AS and GCC and OBJCOPY), reason="riscv64-unknown-elf toolchain not found")


def _rand_instrs(n, seed):
    r = random.Random(seed)
    out = []
    reg = lambda: r.randint(0, 31)  # noqa: E731
    for _ in range(n):
        k = r.random()
        if k < 0.3:
            m = r.choice(list(isa.R_OPS))
            out.append((f"{m.lower()} x{reg()}, x{reg()}, x{reg()}", None))
        elif k < 0.45:
            m = r.choice(list(isa.I_ALU_OPS))
            out.append((f"{m.lower()} x{reg()}, x{reg()}, {r.randint(-2048, 2047)}", None))
        elif k < 0.55:
            m = r.choice(list(isa.SHIFT_IMM_OPS))
            out.append((f"{m.lower()} x{reg()}, x{reg()}, {r.randint(0, 31)}", None))
        elif k < 0.65:
            m = r.choice(list(isa.LOAD_OPS))
            out.append((f"{m.lower()} x{reg()}, {r.randint(-2048, 2047)}(x{reg()})", None))
        elif k < 0.75:
            m = r.choice(list(isa.STORE_OPS))
            out.append((f"{m.lower()} x{reg()}, {r.randint(-2048, 2047)}(x{reg()})", None))
        elif k < 0.85:
            m = r.choice(list(isa.BRANCH_OPS))
            out.append((f"{m.lower()} x{reg()}, x{reg()}, .{r.randrange(-4096, 4096, 2):+d}", "br"))
        elif k < 0.9:
            out.append((f"jal x{reg()}, .{r.randrange(-(1 << 20), 1 << 20, 2):+d}", "jal"))
        elif k < 0.95:
            out.append((f"jalr x{reg()}, {r.randint(-2048, 2047)}(x{reg()})", None))
        else:
            m = r.choice(["lui", "auipc"])
            out.append((f"{m} x{reg()}, {r.randint(0, 0xFFFFF)}", None))
    return out


def _gnu_words(lines, tmp_path):
    src = tmp_path / "t.s"
    src.write_text(".option norvc\n.text\n" + "\n".join(lines) + "\n")
    obj = tmp_path / "t.o"
    binf = tmp_path / "t.bin"
    subprocess.run([AS, "-march=rv32im", "-mabi=ilp32", "-o", str(obj), str(src)], check=True)
    subprocess.run([OBJCOPY, "-O", "binary", "-j", ".text", str(obj), str(binf)], check=True)
    data = binf.read_bytes()
    return [int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data), 4)]


def _ours(text, kind):
    # our assembler takes numeric branch offsets directly
    t = text.replace(".", "", 1) if kind else text
    from qv import asm
    ins = asm.parse_line_instrs(t)
    assert len(ins) == 1
    i = ins[0]
    return isa.encode(i.mnem, i.rd, i.rs1, i.rs2, i.imm)


@pytest.mark.parametrize("seed", range(4))
def test_encoder_matches_gnu_as(seed, tmp_path):
    instrs = _rand_instrs(1000, seed)
    gnu = _gnu_words([t for t, _ in instrs], tmp_path)
    assert len(gnu) == len(instrs)
    for (t, kind), w in zip(instrs, gnu):
        ours = _ours(t, kind)
        assert ours == w, f"{t}: ours {ours:#010x} gnu {w:#010x}"
        u = isa.decode(w)
        assert u.cls != isa.ILLEGAL, t
        if u.cls not in (isa.JAL, isa.BR) and u.op not in ("LUI", "AUIPC"):
            # re-encode from decoded fields
            if u.cls == isa.STOREC:
                assert isa.encode(u.op, 0, u.rs1, u.rs2, u.imm) == w
            elif u.op in isa.R_OPS:
                assert isa.encode(u.op, u.rd, u.rs1, u.rs2) == w
            else:
                assert isa.encode(u.op, u.rd, u.rs1, 0, u.imm) == w, t
        elif u.cls in (isa.JAL, isa.BR):
            assert isa.encode(u.op, u.rd, u.rs1, u.rs2, u.imm) == w


def _gcc_s(csrc, tmp_path, name):
    c = tmp_path / f"{name}.c"
    c.write_text(csrc)
    s = tmp_path / f"{name}.s"
    subprocess.run([GCC, "-S", "-O1", "-march=rv32im", "-mabi=ilp32", "-fno-asynchronous-unwind-tables",
                    "-o", str(s), str(c)], check=True)
    return s.read_text()


def test_gcc_median_on_iss(tmp_path):
    text = _gcc_s(kernels.MEDIAN_C, tmp_path, "median")
    k = kernels.median(n=31, gcc_asm=text)
    res = iss.run_program(k.prog)
    assert res.status == "done"
    for a, v in k.expected.items():
        assert int.from_bytes(res.dmem[a:a + 4], "little") == v


C_KERNELS = r"""
int sat_mac(int n, const int *a, const int *b) {
  int acc = 0;
  for (int i = 0; i < n; i++) {
    int p = a[i] * b[i];
    acc += (p > 1000) ? 1000 : (p < -1000 ? -1000 : p);
  }
  return acc;
}
"""


def _sat_mac_ref(a, b):
    acc = 0
    for x, y in zip(a, b):
        p = x * y
        acc += 1000 if p > 1000 else (-1000 if p < -1000 else p)
    return acc & 0xFFFFFFFF


def test_gcc_c_kernel_on_iss(tmp_path):
    text = _gcc_s(C_KERNELS, tmp_path, "satmac")
    r = random.Random(5)
    a = [r.randint(-200, 200) for _ in range(20)]
    b = [r.randint(-200, 200) for _ in range(20)]
    d = dmem_words(0, [x & 0xFFFFFFFF for x in a]) | dmem_words(0x80, [x & 0xFFFFFFFF for x in b])
    prog = builder.assemble(f"""
    ADDI a0, x0, 20
    ADDI a1, x0, 0
    ADDI a2, x0, 0x80
    JAL ra, sat_mac
    SW a0, 0x1F0(x0)
""" + DONE + translate_gcc_asm(text), d)
    res = iss.run_program(prog)
    assert res.status == "done"
    assert int.from_bytes(res.dmem[0x1F0:0x1F4], "little") == _sat_mac_ref(a, b)
