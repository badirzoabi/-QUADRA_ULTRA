"""CLI: assemble a flat RV32I program into QUADRA group format and emit
byte-wide $readmemh files, plus a listing and the ISS retire trace.

  python scripts/build_program.py prog.s -o out/prog        # prog.imem.hex, prog.dmem.hex, prog.lst, prog.trace
  python scripts/build_program.py --directed nested_mispredict -o out/nm
  python scripts/build_program.py --kernel matmul -o out/mm
  python scripts/build_program.py --random 1234 -o out/r1234
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from qv import builder, directed, isa, iss, kernels, randgen  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--directed")
    g.add_argument("--kernel")
    g.add_argument("--random", type=int)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    if a.directed:
        prog = directed.by_name(a.directed).prog
    elif a.kernel:
        prog = kernels.KERNELS[a.kernel]().prog
    elif a.random is not None:
        asm, dm = randgen.make(a.random)
        prog = builder.assemble(asm, dm)
    else:
        prog = builder.assemble(open(a.src).read())
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    prog.write_hex(a.out + ".imem.hex", a.out + ".dmem.hex")
    with open(a.out + ".lst", "w") as f:
        f.write(prog.listing() + "\n")
    res = iss.run_program(prog)
    with open(a.out + ".trace", "w") as f:
        for i, r in enumerate(res.retires):
            f.write(f"{i:6d} {r!r}\n")
        if res.status == "halt":
            f.write(f"HALT cause={isa.EXC_NAMES[res.halt_cause]} pc={res.halt_pc:#x}\n")
        else:
            f.write(f"{res.status.upper()} spin_pc={res.spin_pc}\n")
    print(f"{len(prog.groups)} groups, {len(res.retires)} retirements, {res.status}")


if __name__ == "__main__":
    main()
