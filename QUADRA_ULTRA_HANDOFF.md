# QUADRA Ultra — Handoff / Starting Context

**Paste this whole file as the first message in the new chat/repo.** It's the
bridge from the finished QUADRA project (static VLIW) to the next one
(QUADRA Ultra — dynamically-scheduled, out-of-order).

---

## 1. Who you're talking to

Student: Badir Zoabi. This is a university course project (semester-scoped),
same supervisor/course as the predecessor project below. Treat this as a
from-scratch RTL design project, not a toy exercise — it has to be fully
specified, implemented, and verified like the prior one was.

## 2. What already exists: QUADRA (the finished predecessor)

QUADRA is a **4-wide, statically-scheduled (VLIW-style) RV32I processor**:
all scheduling/hazard resolution happens at compile time in a Python packer;
the hardware never stalls or reorders anything — it just trusts the packer's
bundle and executes it. Fully built and verified:

- **RTL** (`rtl/`): 5-stage IF·ID·EX·MEM·WB pipeline, SystemVerilog, lint-clean
  on Verilator. 4 ALUs, 8-read/4-write monolithic register file, static
  `MEM→EX`/`WB→EX`/`WB→D` forwarding, no dynamic hazard unit.
- **Packer** (`packer/`): greedy independence-based list scheduling — checks
  RAW/WAR/WAW + resource limits, packs up to 4 mutually-independent
  instructions per bundle, forces every branch/jump alone into its own bundle.
- **Verification**: cocotb testbenches written blind from the spec (not from
  the RTL), plus a baseline comparison core
  ([`tilk/riscv-simple-sv`](https://github.com/tilk/riscv-simple-sv), a
  standard 5-stage scalar RV32I pipeline, submoduled in as `baseline/`,
  validated 37/37 on its own RV32I ISA test suite).
- **Benchmark result**: 8 kernels (7 hand-written + 1 real compiled C,
  `median`), speedups from **1.94× to 3.75×** over the baseline core, and a
  direct full-register-file + full-memory diff between QUADRA and the
  baseline confirming byte-for-byte identical final architectural state on
  7/8 kernels (the 8th differs only in `ra`, for a fully-explained,
  verified-correct reason — a layout-dependent return address, not a bug).
  Full writeup: `reports/benchmark_report.html` and `measure_flow.md`.

**The process that built it** (this is the template to reuse, see §4):
`work PLAN.txt` — a 3-phase agentic workflow (Spec Agent → three blind
agents: Chip Designer / Verification / SW Developer → triage + benchmark).
It worked well and should be reused structurally for QUADRA Ultra.

QUADRA's full architecture is in `SPEC.md` (implementation-ready: encodings,
port lists, timing, forwarding protocol) and `DESIGN_STATIC.md` (the
architectural-decision narrative). Don't port these into the new project —
QUADRA Ultra is a **dynamically-scheduled** design and almost none of the
static-scheduling machinery (the packer's dependency checking, static
forwarding-only hardware) carries over. What *does* carry over conceptually:
the RV32I base ISA, the 4-wide width target, and the benchmark kernels used
for comparison (vector add, dot product, FIR, matrix multiply, median).

## 3. What QUADRA Ultra is: the OoO design already on paper

**There is already a complete architectural design for this — `DESIGN.md`
in the QUADRA repo.** It was written *before* the supervisor redirected the
project toward the static VLIW design (full OoO was judged too much
hardware-design/verification work to fit one semester — see
`DESIGN_STATIC.md` line 3). It was never implemented in RTL. That design is
the starting point for QUADRA Ultra — copy `DESIGN.md` into the new repo
verbatim as its initial design doc, then run it through a Spec-Agent pass
(§4) to close gaps before any RTL gets written, exactly like
`DESIGN_STATIC.md` → `SPEC.md` did for QUADRA.

**Important first step in the new chat/repo: confirm with the supervisor
that going full-OoO is now approved**, given it was explicitly turned down
once already for scope reasons. This project only makes sense if that
decision has actually changed (e.g. this being a separate/follow-on project
rather than a replacement for the graded one) — don't assume it silently.

### DESIGN.md's frozen decisions (summarized — full text has the reasoning)

- **ISA / width:** RISC-V RV32I base, dynamically-scheduled, out-of-order.
  Fetch/dispatch: 4 general-purpose instructions/cycle, or exactly 1
  branch/jump alone. Fixed-width padded 4-instruction fetch groups (uniform
  PC stride, no shift/alignment hardware).
- **Rename / physical register file:** 8 read / 4 write ports, monolithic,
  64 physical registers (32 arch + 16 ROB-sized + slack), renamed via a
  Register Alias Table (RAT). **Dual RAT** (speculative, updated at
  dispatch; architectural, updated at retire) — misprediction recovery is a
  single bulk copy, architectural → speculative. Intra-bundle dependency
  check handles same-cycle producer→consumer pairs within one dispatch
  group (can't just use a stale per-instruction RAT lookup there).
  Physical-register reclaim happens at the *replaced* register's own ROB
  entry retirement, not at a consumer's retirement.
- **ROB / Issue Queue / scheduling:** ROB = 16 entries, Issue Queue = 16
  entries, issue width 4. Selection policy: oldest-ready,
  resource-compatible. Broadcast: **4 parallel CDB lanes** (not 1 shared
  bus) — matches the 4 write ports. MUL lives in ALU0 only (resource
  constraint the scheduler enforces, never scheduler-replicated).
- **Branches:** every branch/jump dispatched alone. Full speculation,
  backward branches predicted taken (static, zero-hardware). Misprediction
  recovery: flush every ROB/IQ entry younger than the branch, dual-RAT bulk
  copy, return flushed entries' physical registers to the free list. JAL's
  return-address write rides an existing write port.
- **Memory / LSQ:** 2 generic read/write memory ports. LSQ = 8 entries
  (deliberately smaller than ROB/IQ — address-comparator cost scales
  roughly quadratically with LSQ size). **Conservative, no speculative load
  execution** — a load stalls until every older unresolved store's address
  is known; matching address + ready data forwards directly. **Stores
  commit to Data Memory only at retirement.**
- **Exceptions:** reuses the misprediction-recovery path (flag at execute,
  check/flush at retirement, since retirement is already strictly in-order).
  Specified but not exercised by the target OS-free numeric-kernel
  workloads — defined for completeness, not load-bearing/tested.
- **Workload stats used to justify port counts** (instruction mix: load
  ≈26%, store ≈9%, branch ≈17%, other ≈48%) and memory-port coverage
  analysis (2 generic R/W ports ≈87% coverage of random 4-instruction
  groups) are in `DESIGN.md` §7, sourced from:
  - [WUSTL CSE560M Problem Set 1](https://classes.engineering.wustl.edu/cse560m/560M.f24/ProbSet1.pdf) — instruction-mix data.
  - [Penn CIS 501 (Martin), "Superscalar Memory Access," slide 20](https://acg.cis.upenn.edu/milom/cis501-Fall10/lectures/07_superscalar.pdf) — real-core precedent for load/store port asymmetry (Core i7, Alpha 21164).
  - [Penn CIS 501 (Martin), "Superscalar Register Read/Write," slide 23](https://acg.cis.upenn.edu/milom/cis501-Fall10/lectures/07_superscalar.pdf) — register-file port-sizing precedent (stores/branches don't write).

**What DESIGN.md explicitly leaves open** (flag these for the Spec-Agent
phase, same role `SPEC.md` played for the static design): exact
bundle/dispatch-group bit layout; detailed ROB/IQ entry field layout; exact
wakeup/select timing (same-cycle wakeup-select-issue vs. a pipelined
wakeup→issue split); exact LSQ entry fields and store→load forwarding
timing/matching protocol; whether MUL's 1-cycle (or multi-cycle?) latency
was ever pinned down for OoO specifically (QUADRA's static design assumed a
1-cycle combinational multiplier — re-verify that assumption still holds
once this is a scheduled/broadcast design, since a multi-cycle MUL changes
CDB/wakeup timing); recovery-path cycle count (is the RAT bulk-copy +
flush modeled as free/1-cycle, or does it cost a pipeline bubble?).

## 4. Work plan to follow (same shape as QUADRA's, adapted for OoO)

Reuse `work PLAN.txt`'s structure directly — it's proven to work for this
exact kind of project:

**Phase 1 — Spec Agent (sequential, interactive).** Takes `DESIGN.md` as
its starting point (this repo's equivalent of `DESIGN_STATIC.md` last time)
and produces an implementation-ready `SPEC.md`: every block, every port,
every signal, timing/protocol per interface, encodings. Must close the
specific open gaps listed in §3 above (and whatever else surfaces) through
direct Q&A with the CEO (the human) before anyone writes code against it.
Scopes the build: Fetch, Decode, **Rename, Dispatch, Issue Queue, Execute,
LSQ, Retire** — the full OoO pipeline this time, not front-end-only.

**Phase 2 — three agents, spawned together once `SPEC.md` is frozen, each
blind to the other two:**
- **Chip Designer** — implements the SystemVerilog, spec in hand only.
  Expect this phase to be meaningfully harder than QUADRA's: a RAT +
  physical register file + ROB + issue queue + wakeup/select logic + LSQ +
  misprediction-recovery flush network is a lot more RTL than a static
  5-stage pipeline with no dynamic hazard unit. Budget accordingly.
- **Verification** — writes testbenches straight from `SPEC.md` alone,
  never looking at the RTL first. This is also harder than last time: OoO
  correctness needs coverage of out-of-order completion, WAR/WAW-via-
  renaming correctness, misprediction flush correctness (nothing younger
  survives, nothing older is touched), and store-forwarding correctness in
  the LSQ — a much bigger state space than a static pipeline's.
- **SW side this time is much smaller or may not exist as a separate
  agent**: there's no packer to build — OoO hardware takes ordinary
  sequential RV32I directly, no software scheduling step. (This is in fact
  the whole point of the architectural tradeoff QUADRA's own README
  describes.) Phase 2 may just be two agents, not three, for this project.

**Phase 3 — Triage + benchmark.** Same role as before: reconcile real bugs
vs. spec gaps vs. ambiguity resolved two ways; run the SW/compiled test
programs through the actual RTL as an integration check; then benchmark —
same kernels as QUADRA (vector add, dot product, FIR, matrix multiply,
median) — for a **three-way comparison**: QUADRA Ultra (OoO) vs. QUADRA
(static VLIW) vs. the `riscv-simple-sv` scalar baseline. That three-way
comparison is the actual point of building this at all — it's what makes
the "software decides vs. hardware decides" tradeoff concrete with real
numbers instead of just architecture-on-paper.

## 5. Practical setup notes carried over from QUADRA

- Verilator path gotcha: a OneDrive path containing `" - "` breaks GNU
  Make's generated Verilator command line. If the new repo also lives under
  a path with spaces/dashes, mirror it to a space-free path (e.g.
  `~/qproj_build/`) before running any `make`/Verilator step — see
  `measure_flow.md` §0 in the QUADRA repo for the exact pattern used there.
- cocotb + Verilator waveform dumping: use `VERILATOR_TRACE=1` (not
  `WAVES=1`) for this installed cocotb version, `rm -rf sim_build` first if
  switching a build from non-traced to traced, output lands as
  `dump.vcd` in cocotb's own working directory (not inside `sim_build/`).
- Keep the same strong-verification habit QUADRA ended up adopting: don't
  just check each core's output against a hand-computed reference
  independently — directly diff full architectural state (every register +
  every touched memory address) between cores being compared. It caught
  nothing wrong in QUADRA's case, but it's a meaningfully stronger claim
  than per-core output checking and is cheap to build in from the start
  here rather than retrofitting it later.

## 6. Email/attribution (unchanged conventions)

- User's email (private — never share externally without explicit
  approval): badir.zoabi1@gmail.com.
- Git commits end with `Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>`.
- PRs end with the standard Claude Code attribution line.
- Only commit/push when explicitly asked.
