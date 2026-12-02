"""Import riscv64-unknown-elf-gcc `.s` output (leaf functions, -march=rv32im
-mabi=ilp32) into the asm.py dialect.

Adapted from PROJECT_B/verif/bench/gcc_asm_import.py.  asm.py already
understands GCC's register names and the common pseudo-ops (li, mv, j, jr,
ret, ble/bgt/bleu/bgtu, beqz/bnez, neg/not/seqz/snez), so this only strips
assembler directives and rejects constructs that need symbol relocation.
"""

_SKIP_PREFIXES = (
    ".file", ".option", ".attribute", ".text", ".align", ".globl", ".type",
    ".size", ".ident", ".section", ".p2align", ".string", ".zero", ".comm",
    ".local", ".weak", ".cfi", ".loc", ".balign",
)
_UNSUPPORTED = ("la", "call", "tail", "lla", "%hi", "%lo", "%pcrel")


def translate_gcc_asm(text):
    out = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith(_SKIP_PREFIXES):
            continue
        low = line.lower()
        first = low.split()[0]
        if first in _UNSUPPORTED or any(u in low for u in ("%hi", "%lo", "%pcrel")):
            raise ValueError(f"gcc_import: unsupported construct {line!r} (leaf functions only)")
        out.append(line.replace("\t", " "))
    return "\n".join(out) + "\n"
