"""Mini-linker: GCC RV32 `.s` files -> (asm text for QUADRA's parse_asm, DMEM seed).

This extends the predecessor's gcc_asm_import (leaf functions only) to whole
small programs. It does no scheduling and edits no instruction. It only
resolves what an assembler and linker would:

- **Data placement.** `.data`/`.rodata`/`.bss` contents (`.word`, `.half`,
  `.byte`, `.zero`, `.string`, `.align`, `.set`) are laid out from
  `DATA_OFF` (BASE-relative). All three cores see the same absolute data
  addresses, because BASE is 0x8000_0000 everywhere.
- **Relocations.** `%hi(sym±k)`, `%lo(sym±k)`, `la`/`lla` resolve to absolute
  data addresses. A reference to a code symbol from data or from `%hi`/`%lo`
  raises.
- **Calls.** `call f` -> `JAL ra, f`; `tail f` -> `JAL zero, f`;
  `jal f` -> `JAL ra, f`. Code addresses stay symbolic labels, which each
  core's own packer resolves.
- **Local labels.** `.L*` labels are renamed per file, so two files can both
  use `.L1`.

The remaining pseudo-instructions go through the predecessor's
`translate_gcc_asm` unchanged.
"""

import re

from gcc_asm_import import translate_gcc_asm

DATA_OFF = 0x1000
_SKIP = (".file", ".option", ".attribute", ".globl", ".global", ".type", ".size", ".ident",
         ".local", ".weak", ".p2align", ".cfi")
_LOCAL = re.compile(r"\.L[A-Za-z0-9_]+")


def _sect(name):
    if name.startswith(".text"):
        return "text"
    if name.startswith((".bss", ".sbss")):
        return "bss"
    if name.startswith((".data", ".sdata", ".rodata", ".srodata")):
        return "data"
    raise ValueError(f"c_import: unknown section {name}")


def _unescape(s):
    return bytes(s, "utf-8").decode("unicode_escape").encode("latin-1")


def link(files, base):
    """files: list of .s texts, in order. Returns (asm_text, seed{offset: word}, symbols{name: abs})."""
    # rename file-local labels
    texts = []
    for fi, t in enumerate(files):
        texts.append(_LOCAL.sub(lambda m: f".L{fi}_{m.group(0)[2:]}", t))

    # pass 1: data layout + symbol table
    sym, img = {}, {}
    cur = DATA_OFF
    for t in texts:
        sect = "text"
        for raw in t.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            tok = line.split(None, 1)
            d = tok[0]
            if d in (".text", ".data", ".bss"):
                sect = _sect(d)
                continue
            if d == ".section":
                sect = _sect(tok[1].split(",")[0].strip())
                continue
            if sect == "text":
                continue
            if line.endswith(":"):
                sym[line[:-1]] = cur
                continue
            arg = tok[1] if len(tok) > 1 else ""
            if d == ".align":
                a = 1 << int(arg.split(",")[0])
                cur = (cur + a - 1) & ~(a - 1)
            elif d == ".set":
                name, expr = [x.strip() for x in arg.split(",", 1)]
                m = re.fullmatch(r"\.\s*([+-]\s*\d+)?", expr)
                if not m:
                    raise ValueError(f"c_import: unsupported .set {arg}")
                sym[name] = cur + int((m.group(1) or "+0").replace(" ", ""))
            elif d in (".word", ".half", ".byte"):
                n = {".word": 4, ".half": 2, ".byte": 1}[d]
                for v in arg.split(","):
                    img[cur] = (n, v.strip())
                    cur += n
            elif d == ".zero":
                for k in range(int(arg)):
                    img[cur + k] = (1, "0")
                cur += int(arg)
            elif d in (".string", ".asciz"):
                for b in _unescape(arg.strip()[1:-1]) + b"\0":
                    img[cur] = (1, str(b))
                    cur += 1
            elif d.startswith(_SKIP):
                continue
            else:
                raise ValueError(f"c_import: unsupported data directive {line!r}")

    def val(expr):
        expr = expr.replace(" ", "")
        m = re.fullmatch(r"([A-Za-z_.$][\w.$]*)([+-]\d+)?", expr)
        if m:
            if m.group(1) not in sym:
                raise ValueError(f"c_import: data reference to non-data symbol {m.group(1)}")
            return (base + sym[m.group(1)] + int(m.group(2) or 0)) & 0xFFFFFFFF
        return int(expr, 0) & 0xFFFFFFFF

    # byte image -> word seed (little-endian)
    bytes_ = {}
    for a, (n, v) in img.items():
        x = val(v)
        for k in range(n):
            bytes_[a + k] = (x >> (8 * k)) & 0xFF
    seed = {}
    for a, b in bytes_.items():
        w = a & ~3
        seed[w] = seed.get(w, 0) | (b << (8 * (a - w)))

    def hi(a):
        return ((a + 0x800) >> 12) & 0xFFFFF

    def lo(a):  # sign-extended low 12 bits; (hi(a) << 12) + lo(a) == a (mod 2^32)
        x = a & 0xFFF
        return x - 4096 if x & 0x800 else x

    # pass 2: text
    out = []
    for t in texts:
        sect = "text"
        for raw in t.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            tok = line.split(None, 1)
            d = tok[0]
            if d in (".text", ".data", ".bss"):
                sect = _sect(d)
                continue
            if d == ".section":
                sect = _sect(tok[1].split(",")[0].strip())
                continue
            if sect != "text" or d.startswith(".") and not line.endswith(":"):
                continue
            if line.endswith(":"):
                out.append(line)
                continue
            line = re.sub(r"%hi\(([^)]*)\)", lambda m: str(hi(val(m.group(1)))), line)
            line = re.sub(r"%lo\(([^)]*)\)", lambda m: str(lo(val(m.group(1)))), line)
            ops = [x.strip() for x in line.split(None, 1)[1].split(",")] if len(line.split(None, 1)) > 1 else []
            m = d.lower()
            if m == "call":
                out.append(f"JAL ra, {ops[0]}")
            elif m == "tail":
                out.append(f"JAL zero, {ops[0]}")
            elif m == "jal" and len(ops) == 1:
                out.append(f"JAL ra, {ops[0]}")
            elif m in ("la", "lla"):
                a = val(ops[1])
                out.append(f"LUI {ops[0]}, {hi(a)}")
                out.append(f"ADDI {ops[0]}, {ops[0]}, {lo(a)}")
            elif m in ("bltz", "bgez", "blez", "bgtz"):
                rs, tgt = ops
                real, a, b = {"bltz": ("BLT", rs, "zero"), "bgez": ("BGE", rs, "zero"),
                              "blez": ("BGE", "zero", rs), "bgtz": ("BLT", "zero", rs)}[m]
                out.append(f"{real} {a}, {b}, {tgt}")
            elif m == "sgtz":
                out.append(f"SLT {ops[0]}, zero, {ops[1]}")
            elif m == "sltz":
                out.append(f"SLT {ops[0]}, {ops[1]}, zero")
            else:
                out.append(line)
    return translate_gcc_asm("\n".join(out) + "\n"), seed, {k: base + v for k, v in sym.items()}
