# QUADRA Ultra — SPEC.md bugs

This file tracks every confirmed SPEC.md content bug or change after the v1.0
freeze (2026-12-02).

## BUG-001: §8, a load could be picked twice

- **Type:** spec bug (timing contradiction).
- **Found by:** Chip Designer, Phase 2.
- **Problem:** v1.0 set `picked` in MEM (cycle c+1). During c+1 the load was
  still eligible, so it could be picked a second time.
- **Fix (v1.1):** `picked` is set at the end of the pick cycle c.

## BUG-002: §8, a store could drain twice

- **Type:** spec bug.
- **Found by:** Chip Designer, Phase 2.
- **Problem:** v1.0's drain count `d` counted committed and not-yet-drained
  stores "at the start of c." That includes stores already draining in c, so
  they would drain twice and take load ports.
- **Fix (v1.1):** stores already draining in c are excluded from `d`.

## BUG-003: §13, shape of the `rt_wr`/`rt_st` ports

- **Type:** interface ambiguity.
- **Found by:** Chip Designer, Phase 2.
- **Problem:** v1.0 listed these as `[4]` arrays of 1 bit. Verilator's VPI
  flattens 1-bit unpacked arrays into a vector that cocotb can't index.
- **Fix (v1.1):** `rt_wr` and `rt_st` are packed `[3:0]` vectors, with bit k
  = slot k, the same as `rt_valid`. The multi-bit `rt_*[4]` ports stay
  unpacked and are indexed as `dut.rt_pc[k]`.

## BUG-004: §4/§11, the DONE spin branch always mispredicts

- **Type:** spec bug.
- **Found by:** Verification, Phase 2.
- **Problem:** `BEQ x0,x0,self` has imm = 0. Under v1.1's `pred_taken =
  imm[31]` it is predicted not-taken, so it mispredicts every iteration,
  contradicting §11.
- **Fix (v1.2):** `pred_taken = imm[31] | (imm == 0)`, i.e. predict taken
  when target ≤ pc, which is DESIGN.md's "compare target to branch address".
  RTL: one line in `quadra_ultra_decode.sv`.

## BUG-005: §7, JAL with a misaligned target was undefined

- **Type:** spec gap.
- **Found by:** Verification.
- **Problem:** §2 implied a fault; §7/§11 omitted it.
- **Fix (v1.2):** `JAL` raises MISALIGNED_TARGET. This matches the existing
  RTL.

## BUG-006: §14, infeasible coverage items

- **Type:** spec bug in the verification hooks.
- **Found by:** Verification.
- **Problem:** "Full IQ alone" and "full free list" can never be the binding
  stall: each IQ entry needs a ROB entry, and the free list never drops below
  16.
- **Fix (v1.2):** replaced with a high IQ-occupancy watermark and the
  invariant `free ≥ 16`.

## BUG-007: §8, DMEM aliasing in the overlap check

- **Type:** spec ambiguity.
- **Found by:** Verification.
- **Problem:** DMEM is indexed `addr % DMEM_BYTES`, but v1.1 compared overlap
  on full addresses.
- **Fix (v1.2):** overlap is computed modulo DMEM_BYTES; exact match uses the
  full address. This matches the existing RTL.

## BUG-008: §2/§9, halt depends on the static prediction

- **Type:** clarification, not a bug.
- **Found by:** Verification.
- **Clarification:** illegal slots behind a branch are younger than it. They
  are flushed on a mispredict and halt only if the prediction was correct.
  This is intended, and is documented in SPEC §16.

## CHG-001: memory-bandwidth parity with QUADRA, and the store buffer (v1.3)

- **Type:** CEO design change, not a bug.
- **Date:** 2026-12-02.
- **Motivation:** the v1.2 benchmark (`reports/xcore_benchmark.md`) showed
  Ultra LSQ-bound. Stores held LSQ entries until drained (about 6–7 cycles),
  and Ultra had half of QUADRA's memory ports.
- **Changes:**
  1. `NMPORT` 2 → 4, the same as QUADRA.
  2. A new 8-entry store buffer. A store leaves the LSQ at retire, and its
     LSQ entry is freed in that cycle.
  3. Retire's 2-stores-per-cycle cap is replaced by the store buffer's free
     entries.
  4. `NLSQ` 8 → 16.
  5. Loads check overlap against the store buffer as well as the LSQ.
  6. Load ports and lanes are given per pick rank.
  7. New port `dbg_sb_count`.
  8. All structure sizes must be parametric in the RTL.
- **Affected sections:** §0, §1, §8 (rewritten), §9, §10, §11, §13, §14,
  §15.

## BUG-009: §14, "full LSQ alone" is unreachable in v1.3

- **Type:** spec bug in the verification hooks.
- **Found by:** Verification.
- **Problem:** NLSQ = NROB = 16, and every LSQ entry owns a ROB entry, so the
  LSQ can't fill on its own.
- **Fix (v1.3, text only):** replaced with an LSQ high-water mark and the
  invariant `lsq ≤ rob`.

## BUG-010: §11 left out the JAL misaligned-target case

- **Type:** text inconsistency.
- **Found by:** Verification.
- **Problem:** §11 did not list the JAL case that BUG-005 added to §7.
- **Fix:** §11 now lists it. No behaviour change.
