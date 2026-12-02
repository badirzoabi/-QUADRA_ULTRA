# QUADRA Ultra — Work Plan

Same 3-phase structure as QUADRA's `work PLAN.txt`, adapted for an OoO core.

## Phase 1 — Spec Agent (sequential, interactive)

- **Input:** `DESIGN.md`.
- **Output:** a frozen, versioned `SPEC.md` covering every block, port and
  signal, the timing and protocol of each interface, and all encodings.
- **Scope:** Fetch, Decode, Rename, Dispatch, Issue Queue, Execute, LSQ,
  Retire, plus the packer contract.
- **How gaps close:** through direct Q&A with the CEO (the human), tracked in
  `OPEN_QUESTIONS.md`. Nobody guesses. No RTL gets written until `SPEC.md` is
  frozen.

## Phase 2 — agents spawned together, each blind to the others

Each agent can still reach the CEO and the spec owner while working.

- **Chip Designer:** writes SystemVerilog RTL from `SPEC.md` only, and keeps it
  lint-clean on Verilator. This is much more RTL than QUADRA had: RAT, PRF,
  ROB, IQ, wakeup/select, LSQ and the flush network.
- **Verification:** writes cocotb testbenches from `SPEC.md` only and never
  reads the RTL first. Required coverage:
  - out-of-order completion
  - WAR/WAW correctness through renaming
  - misprediction flush (nothing younger survives, nothing older is touched)
  - LSQ store→load forwarding and ordering
  - free-list and physical-register reclaim
  - full-pipeline backpressure when the ROB, IQ, LSQ or free list is full
- **SW Developer (small):** `DESIGN.md`'s packer is kept (decided
  2026-12-02). It only groups instructions into NOP-padded 4-wide fetch groups,
  isolates branches and aligns branch targets. It does no dependency analysis.
  It may reuse QUADRA's packer front end with the scheduler stripped out.

## Phase 3 — Triage + benchmark

- **Triage:** sort every mismatch into real bug, spec gap, or ambiguity
  resolved two different ways.
- **Integration check:** run the packer's output through the RTL.
- **Benchmark:** vector add, dot product, FIR, matrix multiply and median,
  compared three ways:
  - QUADRA Ultra (OoO)
  - QUADRA (static VLIW)
  - `riscv-simple-sv` (scalar baseline)
- **State check:** diff full architectural state (every register and every
  touched memory address) across the cores, not just per-core outputs.
