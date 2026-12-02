# QUADRA Ultra

A 4-wide, **dynamically-scheduled (out-of-order)** RV32I processor. It follows
on from QUADRA (`../PROJECT_B`), the 4-wide static VLIW core.

**Status: provisional.** We're building this alongside the graded project, and
the supervisor reviews it for approval once it exists (see `LOG.md`,
2026-12-02).

## Layout

| Path | What it is |
|---|---|
| `QUADRA_ULTRA_HANDOFF.md` | Starting context carried over from QUADRA |
| `DESIGN.md` | Architectural design: a verbatim copy of QUADRA's original OoO design, which was never built |
| `OPEN_QUESTIONS.md` | Phase 1 tracker: gaps in `DESIGN.md` that must close before `SPEC.md` freezes |
| `SPEC.md` | Implementation-ready spec (Phase 1 output, not written yet) |
| `PLAN.md` | The 3-phase workflow, adapted from QUADRA's `work PLAN.txt` |
| `LOG.md` | Append-only process log |
| `reference/` | Read-only reference material: QUADRA's static `SPEC.md` (for the fetch-group format we reuse) and the course OoO tutorial |

## Build note

This folder's path contains `" - "`, which breaks the Make command line that
Verilator generates. Mirror it to a space-free path (for example
`~/qultra_build/`) before running any `make` or Verilator step. QUADRA's
`measure_flow.md` §0 shows how.
