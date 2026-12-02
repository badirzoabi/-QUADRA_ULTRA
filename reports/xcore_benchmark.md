# Phase 3 — Three-way benchmark: QUADRA Ultra vs QUADRA vs riscv-simple-sv (SPEC v1.3)

**Summary.** Two kernel sets, run on all three cores with identical
instructions:

| Set | Ultra vs QUADRA | Ultra vs baseline |
|---|---|---|
| **Set A:** QUADRA's original 8 hand-unrolled, straight-line kernels | 0.64–0.92× (QUADRA wins) | 1.8–3.4× |
| **Set B:** the same computations as plain C loops, compiled by gcc -O1 | **1.18–1.59× (Ultra wins)** | 3.1–3.8× |
| **Set C:** 4 real programs from the riscv-tests suite (qsort, rsort, towers, multiply), chosen by a rule fixed in advance | **3 wins, 1 loss; geomean 1.15×** | geomean 2.84× |

In both sets the final architectural state is identical on all three
cores, apart from the layout-dependent return address `ra`.

The result is the static-vs-dynamic tradeoff itself:
- when the compiler can see and schedule everything, the static packer
  matches or beats OoO hardware;
- in ordinary compiled loop code, OoO hardware overlaps work across
  iterations, which QUADRA's packer cannot do.

---

## Set A: QUADRA's original 8 kernels

Run on 2026-12-02. All three cores run real RTL in Verilator 5.020. To
reproduce: `verif/scripts/run_xcore.sh` (WSL).

The v1.2 run and its root-cause analysis are kept in
`xcore_benchmark_v1.2.md`.

## Method

The method is unchanged from v1.2.

**Same programs.** All three cores run QUADRA's own 8 kernels, imported
unchanged as instruction IR from `PROJECT_B/verif/bench/kernels.py` and
`c_kernels.py`. Each core lays them out its own way:

| Core | Layout |
|---|---|
| QUADRA | its scheduling packer |
| Ultra | packer-lite: program-order chunking only, no scheduling |
| baseline | flat, 4 bytes per instruction |

**Cycles.** Clock edges from reset release until `DMEM[DONE] == 1`. This is
the same definition QUADRA's harness uses. The register-dump tail after DONE
is excluded on every core.

**Correctness on Ultra:**
- retire-by-retire check against the ISS, with end-of-run register and DMEM
  checks;
- each kernel's expected results checked;
- full-state diff (32 registers plus result addresses) across all three
  cores.

## What changed in v1.3 (CHG-001, CEO decision)

**Same memory bandwidth as QUADRA:** 4 data-memory ports (was 2).

**The LSQ bottleneck is fixed:**
- **Store buffer:** a new 8-entry store buffer. A store leaves the LSQ at
  retirement instead of after its DMEM write.
- **Retire:** the 2-stores-per-cycle cap is replaced by store-buffer space.
- **LSQ size:** 16 entries (was 8).

**Verification of v1.3:** the spec owner's own run, on the final RTL, passed:

| Check | Result |
|---|---|
| lint | clean with `-Wall` |
| pytest | 394/394 |
| directed | 135/135 |
| random | 40/40 |
| bench | 5/5 |
| perf | 14/14 |
| cross-core kernels | 8/8 |

The Designer also smoke-tested a second size configuration (NLSQ = 8,
NMPORT = 2, NSB = 4) to prove the sizes are genuinely parametric.

## Results

| Kernel | LW/SW % | Baseline | QUADRA | Ultra v1.2 | **Ultra v1.3** | v1.3 vs v1.2 | **Ultra vs base** | **Ultra vs QUADRA** | Final state, 3-way |
|---|---|---|---|---|---|---|---|---|---|
| vector_add | 60.3 | 72 | 21 | 50 | **28** | 1.79× | 2.57× | 0.75× | identical |
| dot_product | 50.0 | 48 | 16 | 28 | **19** | 1.47× | 2.53× | 0.84× | identical |
| fir4 | 43.8 | 81 | 22 | 31 | **24** | 1.29× | 3.38× | 0.92× | identical |
| matmul2x2 | 47.7 | 75 | 20 | 29 | **22** | 1.32× | 3.41× | 0.91× | identical |
| memcpy | 91.7 | 44 | 14 | 40 | **22** | 1.82× | 2.00× | 0.64× | identical |
| independent_alu | 47.2 | 40 | 13 | 28 | **17** | 1.65× | 2.35× | 0.76× | identical |
| sequential_sum | 48.6 | 65 | 19 | 32 | **24** | 1.33× | 2.71× | 0.79× | identical |
| median (compiled C) | 35.1 | 233 | 120 | 131 | **131** | 1.00× | 1.78× | 0.92× | identical except `ra`* |

\* `ra` holds a return address, so its value depends on code layout and
differs on every core. This is the expected divergence the predecessor
documented.

Stall counters, v1.3 (cycles before DONE):

| Counter | Result |
|---|---|
| LSQ-full | 0 on every kernel |
| ROB-full | 0 on every kernel |
| SB-full | 3 cycles on memcpy, 1 on median, 0 elsewhere |

## Findings

**1. The fix worked.** On the 7 memory-heavy kernels, Ultra is 1.29–1.82×
faster than in v1.2. Against the scalar baseline it is now 2.0–3.4×, up from
1.1–2.6×. Correctness is unchanged: final state is identical on all three
cores on every kernel.

**2. Ultra still trails QUADRA (0.64–0.92×), but no longer on throughput.**
The per-cycle trace of vector_add (`verif/cocotb/test_xtrace.py`) shows
Ultra retiring 4 per cycle in steady state, which is full width. The
remaining gap is fixed latency at the two ends of a very short run:
- about 4 cycles of pipeline fill before the first retirement. Ultra has
  rename and issue stages that QUADRA's 5-stage pipeline doesn't;
- about 3 cycles from the DONE store retiring to it appearing in DMEM,
  through the store-buffer drain. QUADRA writes at its MEM stage;
- one exposed load-latency bubble of about 3 cycles where a load block
  follows a store block.

These kernels finish in 13–28 cycles, so a fixed ~7-cycle overhead is
25–50% of the run. *Expectation, not measured:* on longer kernels the
overhead amortizes and the throughput figures converge.

**3. median is unchanged (131 cycles, 0.92× QUADRA).** It is branch-bound,
not memory-bound. It has 41 fetch groups, many of them a lone branch padded
with NOPs, plus a JALR fetch-hold and loop-exit mispredicts. The memory
changes don't touch any of that. It is still Ultra's closest result relative
to QUADRA.

**4. Remaining caveats.**
- These kernels favour static scheduling: fully unrolled straight-line code,
  fixed memory latency, and nothing dynamic for OoO hardware to hide.
- Both cores run packer-formatted code; only QUADRA's packer schedules
  (SPEC §2).
- Memory bandwidth is now equal: 4 ports each.

## What would test the OoO case directly (not run)

1. **Longer or looped kernels,** to amortize the fixed pipeline latency.
   QUADRA's packer doesn't overlap loop iterations, while OoO hardware does
   that naturally.
2. **Variable memory latency,** for example a modelled cache miss. That is
   the main thing OoO hardware exists to hide.


---

## Set B: compiled-C loop kernels

### Method

**Sources.** Plain C loops (`verif/xbench/c_src/*.c`) for the same four
computations: vector add, dot product, FIR and matrix multiply.

**Compile.** `riscv64-unknown-elf-gcc 13.2.0 -S -O1 -march=rv32im
-mabi=ilp32`. The output is pinned verbatim in `verif/xbench/c_loop_kernels.py`.
**No instruction was hand-edited, unrolled or scheduled.** This is the same
build path the predecessor used for `median`.

**Inputs.** Pre-seeded in DMEM, so the timed region is the computation only.
Sizes:

| Kernel | Size |
|---|---|
| vvadd | n = 32 |
| dot | n = 32 |
| fir | 16 outputs × 8 taps |
| matmul | 6 × 6 |

**Each core runs its normal flow:**

| Core | Runner |
|---|---|
| QUADRA | its own unchanged packer and `_run_kernel`, via `verif/xbench/test_quadra_loop.py`, which is copied into the build mirror only, so PROJECT_B is not edited |
| baseline | its unchanged flat runner |
| Ultra | packer-lite chunking, plus the ISS retire-by-retire check |

The cycle definition and full-state diff are the same as Set A.

To reproduce: `verif/scripts/run_xcore_loop.sh`, after running
`run_xcore.sh` once.

### Results

| Kernel | Dyn. uops (Ultra) | Baseline | QUADRA | **Ultra** | **Ultra vs QUADRA** | Ultra vs base | QUADRA vs base | Final state, 3-way |
|---|---|---|---|---|---|---|---|---|
| vvadd_loop | 304 | 576 | 241 | **152** | **1.59×** | 3.79× | 2.39× | identical except `ra` |
| dot_loop | 273 | 580 | 210 | **152** | **1.38×** | 3.82× | 2.76× | identical except `ra` |
| fir_loop | 1090 | 2436 | 900 | **697** | **1.29×** | 3.49× | 2.71× | identical except `ra` |
| matmul_loop | 1971 | 4377 | 1679 | **1419** | **1.18×** | 3.08× | 2.61× | identical except `ra` |

Stall counters on Ultra: LSQ-full 0, ROB-full 0, SB-full at most 1 cycle per
kernel.

### Why Ultra wins here (inferred from cycles per iteration; not separately traced)

**Iteration overlap.** QUADRA's packer schedules within one loop iteration
and never overlaps iterations. Each iteration's load → use → store chain
therefore runs back to back on QUADRA, and the loop branch sits alone in its
own bundle. Ultra renames registers, so the next iteration's loads can start
while the current iteration's arithmetic and stores are still in flight.
This gives about 4–5 cycles per vvadd iteration on Ultra, against about 7 on
QUADRA.

**Smallest gain on matmul.** Its inner loop carries a dependency through the
accumulator (`acc += a*b`) on every iteration, and that chain limits overlap
on both cores. It also has three nested loop levels, so there are more
lone-branch groups.

**What still limits Ultra on loops:** the front end. Every branch takes a
whole fetch group, and a predicted-taken branch costs one squashed group.
A loop body of 8 instructions spans 3 groups plus 1 bubble.


---

## Set C: riscv-tests programs (pre-registered)

### Method

**Plan fixed before any run:** program selection, input sizes, build and
reporting rules are all in `verif/xbench/RVTESTS_PLAN.md`, logged before the
first run.

**Programs.** The selection rule was "every scalar, single-core, integer
program in `riscv-tests/benchmarks` (BSD-3, commit fbf2e99) not already
used". It yields exactly qsort, rsort, towers and multiply, and **all 4 are
reported**.

**Code.**
- Each program's own `main()` and verify step, compiled unmodified by gcc
  13.2.0 `-O1 -march=rv32im`.
- The suite's own `memcpy`/`memset`.
- A mini-linker (`verif/xbench/c_import.py`) places global data at fixed
  addresses and resolves calls and relocations. **No instruction is
  hand-edited.**

**Inputs.** The suite's own datasets: multiply 100 elements, towers 7 discs.
The two sorts use the first 512 of 2048 elements, a cap fixed in advance
because of the ISS's 200k-retire limit.

**Timed region:** all of `main()`, including the program's own verify loop.

**Pass criteria:**
- `main()` returns 0 on every core;
- the sorted output array matches the reference;
- Ultra's retirements match the ISS one by one;
- full state is identical across all 3 cores.

To reproduce: `verif/scripts/run_xcore_rvtests.sh`. The only harness
adjustment: the baseline runner's cycle cap and timeout were raised,
because these programs run longer than Sets A/B.

### Results

| Program | Retired instr. (Ultra) | Baseline | QUADRA | **Ultra** | **Ultra vs QUADRA** | Ultra vs base | QUADRA vs base | Final state, 3-way |
|---|---|---|---|---|---|---|---|---|
| qsort | 28,362 | 80,355 | 40,161 | **36,258** | **1.11×** | 2.22× | 2.00× | identical except `ra` |
| rsort | 50,856 | 154,934 | 48,521 | **34,501** | **1.41×** | 4.49× | 3.19× | identical except `ra` |
| towers | 9,635 | 20,499 | 9,957 | **8,362** | **1.19×** | 2.45× | 2.06× | identical except `ra` |
| multiply | 22,043 | 56,415 | 19,923 | **21,047** | **0.95×** | 2.68× | 2.83× | identical except `ra` |
| **geomean** | | | | | **1.15×** | 2.84× | 2.47× | |

### Reading

**Ultra wins 3 of 4: rsort 1.41×, towers 1.19×, qsort 1.11×.**

**Ultra loses multiply: 0.95×.**
- multiply's inner loop branches on each bit of the multiplier
  (`if ((x & 1) == 1)`). That is a forward branch, predicted not-taken, so on
  the suite's data it is wrong often.
- An Ultra mispredict resolves later and waits for the branch to retire
  before rename resumes (Q1). It therefore costs more cycles than QUADRA's
  shorter-pipeline flush.
- *This is the likely cause, inferred from the code shape. Recovery cycles
  were not separately counted for this run.*
- A better branch predictor would address it. Neither core has one; both
  use the static backward-taken rule.

**On realistic compiled programs Ultra is ahead overall (geomean
1.15×), but not on every program.** That is the honest summary.
