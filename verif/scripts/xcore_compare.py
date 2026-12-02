"""Three-way benchmark + full-state diff: QUADRA Ultra vs QUADRA vs baseline.

Usage (inside the WSL mirror, after run_xcore.sh has produced both logs):
    python3 xcore_compare.py <ultra.log> <quadra.log> [--md out.md]

The baseline side is run here, through QUADRA's own run_baseline_kernel.
QUADRA_SRC must point at the PROJECT_B mirror (with packer/ and verif/bench/).

For every kernel, the 32-register dump plus every expected-result address is
diffed across all three cores. x1 (ra) is reported as an expected divergence
for kernels that call a function (layout-dependent on every core): its
4-byte flat layout gives a different return address. QUADRA and Ultra share
the 16-byte group size, but QUADRA's packer *reorders* instructions into
bundles, so the call site's address (and hence ra) differs there too.
"""

import argparse
import os
import re
import sys

Q = os.environ["QUADRA_SRC"]
sys.path[:0] = [os.path.join(Q, "packer"), os.path.join(Q, "verif", "bench")]
import kernels  # noqa: E402
import c_kernels  # noqa: E402
import run_baseline_kernel  # noqa: E402

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from xbench import c_loop_kernels  # noqa: E402

ALL = {**kernels.KERNELS, **c_kernels.C_KERNELS, **c_loop_kernels.LOOP_KERNELS}
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "xbench")))
from xbench import rvtests_kernels  # noqa: E402

ALL.update(rvtests_kernels.RV_KERNELS)
run_baseline_kernel.ALL_KERNELS.update(c_loop_kernels.LOOP_KERNELS)
run_baseline_kernel.ALL_KERNELS.update(rvtests_kernels.RV_KERNELS)

# The baseline runner hardcodes +max_cycles=20000 and a 120 s timeout, enough for
# Sets A/B but not Set C. Raise both, changing nothing else about the call.
_orig_run = run_baseline_kernel.subprocess.run


def _run_long(args, **kw):
    kw["timeout"] = 3600
    return _orig_run([("+max_cycles=5000000" if str(a).startswith("+max_cycles=") else a) for a in args], **kw)


run_baseline_kernel.subprocess.run = _run_long
MW = re.compile(r"MEMWRITE: addr=0x([0-9a-fA-F]+) data=0x([0-9a-fA-F]+)")
BENCH = re.compile(r"BENCH: core=(\w+) kernel=(\S+) cycles=(\d+)(.*)")


def parse_log(path):
    """{kernel: (cycles, {addr: data}, extra)}; MEMWRITE lines precede their BENCH line."""
    out, buf = {}, {}
    with open(path) as f:
        for line in f:
            m = MW.search(line)
            if m:
                buf[int(m.group(1), 16)] = int(m.group(2), 16)
                continue
            m = BENCH.search(line)
            if m:
                out[m.group(2)] = (int(m.group(3)), buf, m.group(4).strip())
                buf = {}
    return out


def calls_fn(instrs):
    return any(i.mnemonic in ("JAL", "JALR") and i.rd not in (None, 0) for i in instrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ultra_log")
    ap.add_argument("quadra_log")
    ap.add_argument("--md")
    a = ap.parse_args()
    U, Qd = parse_log(a.ultra_log), parse_log(a.quadra_log)

    rows, ok = [], True
    for name in [k for k in ALL if k in U]:
        instrs, expected, *_ = ALL[name]()
        if name not in U or name not in Qd:
            print(f"{name}: MISSING ({'ultra' if name not in U else 'quadra'} log)")
            ok = False
            continue
        b = run_baseline_kernel.run_kernel(name)
        base = b["base"]
        addrs = [(f"x{i}", (base + kernels.REG_DUMP_OFFSET + 4 * i) & 0xFFFFFFFF) for i in range(32)]
        addrs += [(f"mem+0x{o:x}", (base + o) & 0xFFFFFFFF) for o in expected]
        mism, expdiv = [], []
        for label, ad in addrs:
            u, q, bb = U[name][1].get(ad), Qd[name][1].get(ad), b["mem"].get(ad)
            if u == q == bb:
                continue
            if label == "x1" and calls_fn(instrs):
                expdiv.append((label, u, q, bb))
            else:
                mism.append((label, u, q, bb))
        if mism:
            ok = False
        uc, qc, bc = U[name][0], Qd[name][0], b["cycles"]
        rows.append((name, len(instrs), bc, qc, uc, len(addrs), mism, expdiv))
        status = "IDENTICAL" if not mism else f"MISMATCH ({len(mism)})"
        print(f"{name:16s} baseline={bc:4d} quadra={qc:4d} ultra={uc:4d}  "
              f"ultra/base={bc/uc:5.2f}x ultra/quadra={qc/uc:5.2f}x  state: {status} "
              f"({len(addrs) - len(mism) - len(expdiv)}/{len(addrs)} equal on all 3"
              f"{', ra layout-dependent (expected)' if expdiv else ''})")
        for label, u, q, bb in mism:
            f = lambda v: "MISSING" if v is None else f"0x{v:08x}"  # noqa: E731
            print(f"    {label}: ultra={f(u)} quadra={f(q)} baseline={f(bb)}")

    if a.md:
        with open(a.md, "w") as f:
            f.write("| Kernel | Instr | Baseline cyc | QUADRA cyc | Ultra cyc | Ultra vs base | Ultra vs QUADRA | QUADRA vs base | State (3-way) |\n")
            f.write("|---|---|---|---|---|---|---|---|---|\n")
            for name, n, bc, qc, uc, na, mism, expdiv in rows:
                st = "identical" if not mism else f"**{len(mism)} differ**"
                if expdiv and not mism:
                    st += " (except ra: layout-dependent return address, expected)"
                f.write(f"| {name} | {n} | {bc} | {qc} | {uc} | {bc/uc:.2f}× | {qc/uc:.2f}× | {bc/qc:.2f}× | {st} |\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
