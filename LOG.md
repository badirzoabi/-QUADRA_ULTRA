# QUADRA Ultra — Project Log

An append-only, chronological log. Each entry is tagged `[CHANGE]`,
`[DECISION]` or `[ISSUE]`, and issues are marked `(resolved)` or `(open)`.

---

## 2026-12-02

- **[DECISION]** **Approval status: provisional.** Full OoO was turned down
  once for scope (QUADRA `DESIGN_STATIC.md` line 3). QUADRA Ultra is built in a
  separate folder, alongside the graded static project. The supervisor reviews
  it for approval once it exists. It does not replace QUADRA.
- **[CHANGE]** Created this folder as a sibling of `PROJECT_B`. It's a fresh
  git repo; the `" - "` in the path means builds must be mirrored, as in
  QUADRA. Copied in:
  - `DESIGN.md` (verbatim)
  - `QUADRA_ULTRA_HANDOFF.md`
  - QUADRA's static `SPEC.md`, as `reference/QUADRA_STATIC_SPEC.md`
    (reference only)
  - `tirgul7OOO.pdf`
- **[DECISION]** **The packer is kept, as `DESIGN.md` §1 specifies.** The
  hardware consumes NOP-padded 4-wide fetch groups, with each branch or jump
  alone in its group. This overrides handoff §4, which assumed plain
  sequential RV32I with no packer. The packer does grouping, padding and
  branch isolation only, with no dependency analysis. One consequence: the
  OoO-vs-VLIW comparison runs both cores on packer-formatted code, but only
  QUADRA's packer schedules.
- **[CHANGE]** Phase 1 (Spec Agent) started. Gaps are tracked in
  `OPEN_QUESTIONS.md`.
- **[DECISION]** Phase 1, round 1 (Q1–Q4), full text in `OPEN_QUESTIONS.md`:
  - **Q1 (recovery):** squash and redirect at resolve; RAT bulk copy at
    branch retire, with rename stalled in between. Fixes a correctness gap in
    DESIGN.md: the arch RAT is only a safe restore point once the branch has
    retired.
  - **Q2 (execution units):** 4 identical ALU+MUL units, as in QUADRA static.
    Overrides DESIGN.md's 2 ALU + 2 MEM split and MUL-in-ALU0-only.
  - **Q3 (MUL latency):** 1 cycle.
  - **Q4 (wakeup/select):** back-to-back issue of dependent ops.
- **[DECISION]** Phase 1, round 2:
  - **Q2b (memory ports):** 2 generic memory ports (as DESIGN.md).
  - **Q2c (load lanes):** the LSQ claims CDB lanes one cycle ahead; the core
    stays at 4W.
  - **Q5 (fetch format):** QUADRA static's fetch-group format, including the
    PC+16 link.
  - **Q6 (NOPs):** NOPs are dropped at decode.
  - **Q9 (partial):** JALR stalls fetch until it resolves.
  - **Q2d (spec-agent default):** branches execute on P0, which has a
    dedicated target adder.
- **[DECISION]** Phase 1, round 3:
  - **Q7 (dispatch):** dispatch is all-or-nothing.
  - **Q8 (front end):** IF→ID→RN, with stall and no fetch queue.
  - **Q9 (prediction):** JAL redirects at ID; backward Bxx is predicted
    taken, forward Bxx not-taken.
  - **Q10 (retire):** up to 4 retirements per cycle, at most 2 stores.
  - **Q12/Q13 (free list, recovery cost):** follow from Q1. At mispredict
    recovery the ROB/IQ/LSQ are empty, so the free list is rebuilt from the
    architectural RAT.
- **[DECISION]** Phase 1, round 4:
  - **Q15 (forwarding):** exact-match store→load forwarding only.
  - **Q17 (memory):** QUADRA's memory model, giving a 2-cycle load.
  - **Q18 (ISA):** RV32I plus MUL.
  - **Q20 (exceptions):** halt with an error status on a faulting retire.
  - **Q19/Q21 (halt, reset):** QUADRA's DONE/spin convention and reset
    conventions.
  - **Q11/Q14:** entry layouts delegated to the SPEC.md draft.
  - All open questions are closed, and SPEC.md drafting has started.
- **[CHANGE]** Wrote SPEC.md Draft v0.1, covering every block, entry layout,
  timing, the flush/recovery protocol, the top-level ports, and a retire-trace
  interface for ISS-based verification. Awaiting CEO freeze.
- **[ISSUE] (resolved)** Q10 vs. Q2c conflict. A store taking a
  memory port in its own retire cycle can't be known one cycle ahead, which
  the load-lane claim requires. The spec resolves it with committed-store
  drain starting the cycle after retire (SPEC.md §8). Architecturally
  equivalent; needs a CEO OK at the freeze.
- **[DECISION]** **SPEC.md v1.0 frozen.** The CEO accepted all three
  freeze items:
  1. the store drain refinement;
  2. every `[SPEC]` default;
  3. the packer caveat, now stated in SPEC.md §2.
- **[CHANGE]** Phase 2 started. Toolchain (WSL): Verilator 5.020, cocotb
  1.9.2 in `~/cocotb_venv`, and `riscv64-unknown-elf-gcc`. Builds run from a
  space-free mirror at `~/qultra_build/`.
- **[CHANGE]** The Chip Designer delivered `rtl/`:
  - lint-clean under `-Wall`;
  - `--cc --build` OK;
  - 9 smoke tests passing, including 400 random programs and the timing
    checks.

  It reported 18 interpretations (see `rtl/IMPLEMENTATION_NOTES.md`) and 2
  spec bug candidates. Both were confirmed and fixed in **SPEC.md v1.1**,
  together with the `rt_wr`/`rt_st` port shape (BUG-001..003). The
  Verification agent was told about v1.1 through the spec owner only; it
  received no RTL details.
- **[CHANGE]** Verification delivered `verif/`:
  - golden ISS, packer-lite builder and cocotb harness;
  - 93 directed tests, the random generator, 5 kernels and 8 perf checks;
  - fault-injection self-test.

  The spec owner reran it independently against the real RTL. All passed:
  pytest 351/351, directed 93/93, random 40/40 batches, bench 5/5, perf 8/8.
- **[CHANGE]** Phase 3 triage of Verification's 6 SPEC BUG CANDIDATES,
  producing **SPEC.md v1.2** (BUG-004..008):
  - BUG-004 (real bug): the DONE spin always mispredicted. Prediction is now
    taken when target ≤ pc, with a one-line RTL fix. Lint is still clean.
  - BUG-005: JAL-misaligned clarified to match the RTL.
  - BUG-006: infeasible §14 coverage items replaced.
  - BUG-007: DMEM aliasing clarified to match the RTL.
  - BUG-008: documented as intended.

  The Verification agent was resumed to update the ISS and tests for v1.2 and
  rerun the suite.
- **[CHANGE]** Verification's v1.2 update was confirmed by the spec owner's
  rerun: pytest 358, directed 99, random 40, bench 5, perf 8, all passing.
- **[CHANGE]** Phase 3 three-way benchmark (`verif/cocotb/test_xcore.py`,
  `verif/scripts/run_xcore.sh` and `xcore_compare.py`). QUADRA's own 8
  kernels run on all three cores. Results are in
  `reports/xcore_benchmark.md`:
  - Ultra is correct on all 8, with final state identical on all three cores
    except the layout-dependent `ra` in median.
  - Ultra vs. baseline: 1.10–2.61×.
  - Ultra vs. QUADRA: 0.35–0.92×.
- **[ISSUE] (resolved)** The first Ultra benchmark run read 0 cycles on
  later tests: the counter saw the previous test's DONE flag before reset.
  Fixed by waiting for a full reset pulse.
- **[ISSUE] (resolved, withdrawn)** The what-if sweep (NLSQ=16, NMPORT=4)
  was invalid: the RTL hardcodes the LSQ index width and 2 pick/drain slots.
  Results discarded and not reported.
- **[ISSUE] (open, CEO decision)** Ultra is LSQ-bound: stores hold LSQ
  entries until drained, about 6–7 cycles. Revise (v1.3) or report as
  built?
- **[DECISION]** CEO: give Ultra QUADRA's memory bandwidth, fix the LSQ
  bottleneck, and rerun the same benchmarks. Issued as **SPEC.md v1.3**
  (CHG-001):
  - 4 memory ports;
  - an 8-entry store buffer, so stores free their LSQ entry at retire;
  - LSQ 16;
  - retire limited by store-buffer space instead of 2 stores per cycle;
  - parametric sizes.

  The Chip Designer and Verification agents were resumed in parallel, each
  still blind to the other. The v1.3 status-line fix also corrects a stale
  "v1.1" header left by the v1.2 edit.
- **[CHANGE]** v1.3 delivered:
  - **RTL:** store buffer, 4 ports, LSQ 16, fully parametric sizes; lint
    clean and smoke-tested at 2 size configurations.
  - **Verification:** 36 new directed tests and 6 new perf assertions.
  - **Spec text fixes:** BUG-009 (LSQ-full unreachable) and BUG-010 (§11
    JAL).
- **[CHANGE]** The spec owner's rerun on the final v1.3 RTL passed:

  | Check | Result |
  |---|---|
  | lint | clean |
  | pytest | 394 |
  | directed | 135 |
  | random | 40 |
  | bench | 5 |
  | perf | 14 |
  | xcore | 8/8 |
- **[CHANGE]** v1.3 three-way benchmark, in `reports/xcore_benchmark.md`
  (v1.2 archived as `xcore_benchmark_v1.2.md`):
  - Ultra vs. baseline: 2.0–3.4×.
  - Ultra vs. QUADRA: 0.64–0.92×.
  - Gain over v1.2: 1.29–1.82× on the memory-heavy kernels; median
    unchanged.

  The trace shows a steady state of 4 retires per cycle. The remaining gap
  is fixed pipeline latency on short kernels: fill plus store-buffer drain,
  about 7 cycles.
- **[ISSUE] (resolved)** Closed: the v1.2 LSQ bottleneck. Still open as
  wording notes from the Designer: §6 "mod 16" and §0 "6-bit tag" should
  read in terms of NROB and NPREG for sweeps. Cosmetic.
- **[CHANGE]** CEO approved a second benchmark set: **compiled-C loop
  kernels**, added alongside the original 8 (which are unchanged).
  - **Build:** plain C, `gcc -O1`, output pinned verbatim, no hand edits
    (`verif/xbench/`).
  - **Runners:** QUADRA's unchanged `_run_kernel` runs from the build
    mirror; PROJECT_B is untouched.
  - **Results:** **Ultra beats QUADRA 1.18–1.59×** (vvadd 1.59, dot 1.38,
    fir 1.29, matmul 1.18), and the baseline 3.1–3.8×.
  - **Correctness:** all 4 pass on all three cores, with identical final
    state except the layout-dependent `ra`.
  - **Report:** `reports/xcore_benchmark.md`, which now has a summary of
    both sets.
- **[DECISION]** CEO asked for larger compiled-C programs (3–4) on all three
  cores. **Set C** is pre-registered in `verif/xbench/RVTESTS_PLAN.md`
  *before any run*:
  - **Rule:** every scalar, single-core, integer benchmark in riscv-tests
    (commit fbf2e99) not already used.
  - **Result of the rule:** qsort, rsort, towers, multiply.
  - **Inputs:** fixed in advance.
  - **Reporting:** all results will be reported.
- **[CHANGE]** Set C run exactly as pre-registered; **all 4 results
  reported**:

  | Program | Ultra vs QUADRA |
  |---|---|
  | qsort | 1.11× |
  | rsort | 1.41× |
  | towers | 1.19× |
  | multiply | **0.95× (loss)** |
  | **geomean** | **1.15×** |

  - Ultra vs. baseline: 2.2–4.5×.
  - All pass on all 3 cores (`main()` = 0); final state identical except
    `ra`.
  - Report updated. No deviations from the plan; harness note: the baseline
    runner's cycle cap and timeout were raised.
