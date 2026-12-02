# Phase 3 — Three-way benchmark, SPEC v1.2 (HISTORICAL; superseded by xcore_benchmark.md, v1.3)

Run on 2026-12-02 against SPEC.md v1.2 RTL. All three cores run real RTL in
Verilator 5.020. To reproduce: `verif/scripts/run_xcore.sh` (WSL).

## Method

**Same programs.** All three cores run QUADRA's own 8 kernels, imported
unchanged as instruction IR from `PROJECT_B/verif/bench/kernels.py` and
`c_kernels.py`. Each core lays them out its own way:

| Core | Layout |
|---|---|
| QUADRA | its scheduling packer |
| Ultra | packer-lite: program-order chunking only, no scheduling (SPEC §2) |
| baseline | flat, 4 bytes per instruction |

**Cycles.** Clock edges from reset release until `DMEM[DONE] == 1` is
observed. This is the same definition as QUADRA's harness. The
register-dump tail that follows DONE is excluded on every core.

**Correctness on Ultra:**
- every run is checked retire-by-retire against the ISS, with end-of-run
  register and DMEM checks;
- each kernel's own expected results are checked.

**Cross-core state:** all 32 architectural registers plus every result
address are diffed across all three cores.

**Reproduction:** the QUADRA and baseline numbers reproduce the predecessor's
published `benchmark_report.html` exactly.

## Results

| Kernel | LW/SW % | Baseline | QUADRA | **Ultra** | Ultra vs base | Ultra vs QUADRA | QUADRA vs base | Final state, 3-way |
|---|---|---|---|---|---|---|---|---|
| vector_add | 60.3 | 72 | 21 | **50** | 1.44× | 0.42× | 3.43× | identical |
| dot_product | 50.0 | 48 | 16 | **28** | 1.71× | 0.57× | 3.00× | identical |
| fir4 | 43.8 | 81 | 22 | **31** | 2.61× | 0.71× | 3.68× | identical |
| matmul2x2 | 47.7 | 75 | 20 | **29** | 2.59× | 0.69× | 3.75× | identical |
| memcpy | 91.7 | 44 | 14 | **40** | 1.10× | 0.35× | 3.14× | identical |
| independent_alu | 47.2 | 40 | 13 | **28** | 1.43× | 0.46× | 3.08× | identical |
| sequential_sum | 48.6 | 65 | 19 | **32** | 2.03× | 0.59× | 3.42× | identical |
| median (compiled C) | 35.1 | 233 | 120 | **131** | 1.78× | 0.92× | 1.94× | identical except `ra`* |

\* `ra` holds a return address, so its value depends on code layout. It
differs on every core: flat layout on the baseline, scheduled bundles on
QUADRA, chunked groups on Ultra. This is the same expected divergence the
predecessor documented.

## Findings

**1. Correctness: Ultra is correct on all 8 kernels.**
- Its final architectural state is byte-identical to both other cores.
- Every one of its retirements matches the ISS.

**2. Performance: Ultra beats the scalar baseline (1.10–2.61×), but loses to
QUADRA on every kernel (0.35–0.92×).** The gap is largest on memory-heavy
kernels (memcpy 0.35×, vector_add 0.42×). It is smallest on the
branchy compiled-C kernel (median 0.92×).

**3. Root cause: LSQ store lifetime, not ALU width.** This was measured with
a per-cycle trace of vector_add (`verif/cocotb/test_xtrace.py`) and
per-kernel occupancy counters:
- **Long store lifetime.** A store holds one of the 8 LSQ entries from
  dispatch through issue, address, in-order retire (at most 2 stores per
  cycle, Q10), drain, and release. That is about 6–7 cycles.
- **All-or-nothing dispatch (Q7).** A group with k memory ops waits for k
  free LSQ entries.
- **Result:** the trace shows the LSQ full (`lsq=8`) for 4–13 cycles per
  kernel, and the ROB draining to empty while the front end waits for LSQ
  space. Effective memory throughput is about 1.2–2 ops per cycle.
- **QUADRA's advantage:** 4 memory ports and no queue. Its stores write at
  the MEM stage.

**4. These kernels favour static scheduling.**
- **No dynamic latency to hide.** The kernels are fully unrolled and
  straight-line, with no cache misses or variable-latency ops. QUADRA's
  packer already finds the ILP, so OoO hardware has nothing extra to exploit.
- **Branchy code narrows the gap.** On median, the one kernel with real
  data-dependent branches, Ultra comes within 8% of QUADRA.

**5. The comparison is not iso-resource on memory.** By design decision
Q2b, QUADRA has 4 data-memory ports and Ultra has 2. Both cores run
packer-formatted code; only QUADRA's packer schedules (SPEC §2 caveat).

## Withdrawn experiment

An attempted what-if (16-entry LSQ, 4 memory ports) was **invalid** and is
not reported. The RTL hardcodes a 3-bit LSQ index (`lsqidx_t`) and 2
pick/drain slots in `quadra_ultra_lsq.sv`, so changing `NLSQ`/`NMPORT` in the
package does not resize the structures. The spec fixes these sizes (Q2b, LSQ
= 8), so the hardcoding is not an RTL bug. It does mean a size sweep needs
the RTL generalized first.

## Open decision (CEO)

Should Ultra be revised to remove the LSQ bottleneck (SPEC v1.3), for
example by moving committed stores out of the LSQ into a separate store
buffer, enlarging the LSQ, or matching QUADRA's 4 ports? Or does the
comparison stand as built, with the analysis above as the result?
