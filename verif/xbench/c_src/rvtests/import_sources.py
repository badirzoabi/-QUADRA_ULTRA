"""One-time import of the Set C sources from a riscv-tests checkout (commit fbf2e99).

    python3 import_sources.py ~/ext/riscv-tests

Copies the benchmark sources verbatim. For qsort/rsort it writes a dataset1.h
holding the FIRST 512 values of the suite's own input_data, with
verify_data = sorted(those 512) (see RVTESTS_PLAN.md). It also writes the
small stubs. Nothing in the benchmark code itself is altered.
"""

import os
import re
import shutil
import sys

SRC = os.path.join(sys.argv[1], "benchmarks")
HERE = os.path.dirname(os.path.abspath(__file__))
N_SORT = 512

shutil.copy(os.path.join(sys.argv[1], "LICENSE"), os.path.join(HERE, "LICENSE.riscv-tests"))
for d, files in {"qsort": ["qsort_main.c"], "rsort": ["rsort.c"],
                 "towers": ["towers_main.c"],
                 "multiply": ["multiply.c", "multiply_main.c", "multiply.h", "dataset1.h"]}.items():
    os.makedirs(os.path.join(HERE, d), exist_ok=True)
    for f in files:
        shutil.copy(os.path.join(SRC, d, f), os.path.join(HERE, d, f))

for d, typ in (("qsort", "type"), ("rsort", "type")):
    txt = open(os.path.join(SRC, d, "dataset1.h")).read()
    body = re.search(r"input_data\s*\[DATA_SIZE\]\s*=\s*\{([^}]*)\}", txt).group(1)
    vals = [int(v) for v in body.replace("\n", " ").split(",") if v.strip()][:N_SORT]
    ref = sorted(vals)
    with open(os.path.join(HERE, d, "dataset1.h"), "w") as f:
        f.write(f"// First {N_SORT} values of riscv-tests {d}/dataset1.h input_data "
                f"(commit fbf2e99); verify_data = sorted(those values). See RVTESTS_PLAN.md.\n")
        f.write(f"#define DATA_SIZE {N_SORT}\n")
        f.write(f"{typ} input_data[DATA_SIZE] = {{{', '.join(map(str, vals))}}};\n")
        f.write(f"{typ} verify_data[DATA_SIZE] = {{{', '.join(map(str, ref))}}};\n")

os.makedirs(os.path.join(HERE, "stub"), exist_ok=True)
with open(os.path.join(HERE, "stub", "util.h"), "w") as f:
    f.write('''// Minimal stand-in for riscv-tests common/util.h (no CSRs, no printf).
// verify() is copied verbatim from common/util.h (fbf2e99).
#ifndef QU_UTIL_H
#define QU_UTIL_H
#include <stddef.h>
#include <stdint.h>
#define static_assert(cond) switch(0) { case 0: case !!(long)(cond): ; }
static inline void setStats(int enable) { (void)enable; }
static int verify(int n, const volatile int* test, const int* verify)
{
  int i;
  // Unrolled for faster verification
  for (i = 0; i < n/2*2; i+=2)
  {
    int t0 = test[i], t1 = test[i+1];
    int v0 = verify[i], v1 = verify[i+1];
    if (t0 != v0) return i+1;
    if (t1 != v1) return i+2;
  }
  if (n % 2 != 0 && test[n-1] != verify[n-1])
    return n;
  return 0;
}
#endif
''')

# freestanding stand-ins for the two libc headers the sources include
with open(os.path.join(HERE, "stub", "string.h"), "w") as f:
    f.write('''// declarations only; implementations: support/mem.c
#include <stddef.h>
void* memcpy(void* dest, const void* src, size_t len);
void* memset(void* dest, int byte, size_t len);
''')
with open(os.path.join(HERE, "stub", "assert.h"), "w") as f:
    f.write('''// not used by the benchmarked code paths
#define assert(x) ((void)0)
''')

# memcpy/memset verbatim from common/syscalls.c
sc = open(os.path.join(SRC, "common", "syscalls.c")).read()
def fn(name):
    m = re.search(r"void\* " + name + r"\(.*?\n\}\n", sc, re.S)
    return m.group(0)
os.makedirs(os.path.join(HERE, "support"), exist_ok=True)
with open(os.path.join(HERE, "support", "mem.c"), "w") as f:
    f.write("// memcpy/memset copied verbatim from riscv-tests common/syscalls.c (fbf2e99).\n"
            "#include <stddef.h>\n#include <stdint.h>\n\n" + fn("memcpy") + "\n" + fn("memset"))

# drivers: rename main() and expose bench()
for d, main_file in (("qsort", "qsort_main.c"), ("rsort", "rsort.c"),
                     ("towers", "towers_main.c"), ("multiply", "multiply_main.c")):
    extra = '#include "multiply.c"\n' if d == "multiply" else ""
    with open(os.path.join(HERE, d, "bench.c"), "w") as f:
        f.write(f"// Driver: the suite's own main(), renamed, called by the benchmark harness.\n"
                f"#define main bench_main\n{extra}#include \"{main_file}\"\n#undef main\n"
                f"int bench(void) {{ return bench_main(0, 0); }}\n")
print("imported")
