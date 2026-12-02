# QUADRA Ultra: Verification Plan

**Basis:** SPEC.md v1.3, which is v1.2 plus CHG-001 (4 memory ports,
NLSQ = 16, an 8-entry store buffer). v1.2 was v1.0 plus BUG-001..008. The environment
was written **blind to `rtl/`**. The RTL was only compiled and run as a
black box at the end.

## 1. Components

| Path | What it is |
|---|---|
| `qv/isa.py` | RV32I+MUL encoder and decoder. The decoder implements the §4 legality rules. The encoder was adapted from the PROJECT_B verification `isa.py`. |
| `qv/asm.py` | Flat assembly front end. It handles ABI register names, labels, GCC pseudo-ops and `LA`, plus three directives: `.word` (raw slot), `.group` (force a new group) and `.exact a ; b ; c ; d` (an exact group with no packing rules, used for intra-group and illegal-layout tests). |
| `qv/builder.py` | Packer-lite (§2). It chunks in program order and starts a new group at every label. A branch or jump sits alone in slot 0. It pads with NOP, resolves PC-relative immediates (slot PC = `group_pc+4s`) and `LA` absolute addresses, and emits byte-wide `$readmemh` files for IMEM and DMEM. `check_packer_rules()` checks the result. |
| `qv/iss.py` | Golden in-order ISS. It produces the retire stream (`pc`, `wr/rd/wdata`, `st/addr/data/size`), the final registers, the final DMEM, the touched-byte set and the halt cause/pc. NOP/FENCE do not retire, link = `group_pc+16`, MUL returns the low 32 bits. |
| `qv/directed.py` | 135 directed programs, tagged with coverage IDs C01–C28 (C22–C28 are the v1.3 store-buffer items). Each has hand-computed register/memory expectations (these also self-check the ISS), expected occupancy events, and optional `PerfCheck`s. |
| `qv/randgen.py` | Constrained-random generator. It uses a 7-register pool (dense RAW/WAR/WAW), mixed-size aligned loads/stores into a 32-byte window (some with data-dependent addresses), forward branches, bounded and nested loops (x28/x29), JAL calls with JALR returns, and computed JALR jumps. For v1.3 it adds dense store/load bursts: 4–16 mixed-size stores, some through a +64 KiB alias, followed by loads of the same bytes. These retire 4 stores per cycle and fill the SB; random programs reach 8 stores in an 8-uop window. |
| `qv/kernels.py` | Benchmarks: vector add, dot product, FIR, 4×4 matmul (loop-based), and median (GCC-compiled from riscv-tests). Each kernel has an independent Python reference. |
| `cocotb/tb.py` | Harness. It preloads `imem`/`dmem` through VPI, checks `rt_*` against the ISS retire by retire, and checks end-of-run registers, DMEM, `dbg_instret`/`dbg_cycle`, halt behaviour and the watchdogs. On RTL it also checks occupancy invariants and coverage events. |
| `cocotb/test_directed.py`, `test_random.py`, `test_bench.py` | Functional tests. |
| `cocotb/test_perf.py` | **Performance assertions**, kept separate from the functional tests and skipped on the stub. |
| `stub/quadra_ultra_top.sv` | Stub top with the §13 ports: a trivial in-order group-at-a-time core with a one-cycle drain buffer, exposed as `dbg_sb_count` (v1.3 ports, 5-bit `dbg_lsq_count`). It also has fault-injection defines `STUB_BUG_{FWD,DRAIN,HALTPC,MUL,ARCH}`. |
| `tests/` | pytest suite: ISS/builder unit tests, all programs on the ISS, and toolchain cross-checks. |
| `scripts/build_program.py` | CLI that writes hex files, a listing and the ISS trace for any program. |

### Checks per test
1. **Retire stream.** Every retirement is checked in program order: `pc`
   and `rt_wr`; `rd` and `wdata` when `wr`; `rt_st`; and when `st`, the
   address, size and the low `8<<size` bits of the data. The test fails at
   the **first** divergence, and the message shows the DUT record, the
   field diffs and the ISS stream around that point. `rt_valid` must be a
   prefix pattern.
2. **Program end.**
   - DONE programs: after the stream ends, only retirements of the spin
     branch may appear (`wr=0, st=0`). The harness waits for DMEM[0x1F8]==1
     and then 12 more cycles for the §8 drain. On RTL,
     `dbg_recovery_pending` must stay 0 during those 12 cycles: the spin
     (imm=0) is predicted taken (v1.2 BUG-004) and must never mispredict.
   - Halting programs: `halted_error` must rise only after the whole stream
     has retired, with the ISS's `halt_cause` and `halt_pc`. Nothing may
     retire afterwards, and the harness waits 12 cycles for committed
     stores to drain.
3. **Final state.**
   - `dbg_arch_reg[0..31]` must equal the ISS registers.
   - The DMEM bytes compared against the ISS are: every byte the ISS
     touched, every preloaded byte, and a whole window (0x000–0x1FF for
     directed tests, the random window for random tests). The window is
     what catches stores that should have been squashed.
   - `dbg_instret` must match the counted retirements, and `dbg_cycle` must
     match the clock count.
4. **Watchdog.** A test fails with "DEADLOCK" after 1000 cycles without a
   retirement, and with "LIVELOCK" at the cycle budget (4000 + 40 × uops).
5. **RTL only.**
   - Invariants every cycle: rob ≤ 16, iq ≤ 16, lsq ≤ NLSQ = 16,
     lsq ≤ rob, sb ≤ NSB = 8, and 16 ≤ free ≤ 32. The free-list bound
     follows from NPREG−32−NROB = 16, which v1.3 leaves unchanged. The top
     must have `dbg_sb_count`.
   - Coverage events, per test: `rob_full_alone` (rob=16 & lsq<16),
     `lsq_full` (lsq=16, which implies rob=16; see S-7), `sb_full`
     (sb=8), `iq_high` (iq_max ≥ 12), `free_min` (min free = 16) and
     `fetch_hold`.
   - Store watch (perf tests that need it): for each retired store, the
     harness records the first cycle its bytes are visible in DMEM.

## 2. Coverage item → tests (SPEC §14)

| ID | Item | # | Tests |
|---|---|---|---|
| C01 | intra-group RAW | 7 | intra_raw, intra_waw, intra_war, x0_handling, rename_stress, alu_chain, load_use_alu |
| C02 | intra-group WAW | 3 | intra_waw (slow LW + fast ALU to the same rd), intra_war, rename_stress |
| C03 | intra-group WAR | 2 | intra_war, rename_stress |
| C04 | back-to-back ALU 1/cycle | 2 | alu_chain, mul_chain (both also have perf checks) |
| C05 | load-use exactly 2 | 3 | load_use_chase, load_use_alu (both also have perf checks), load_use_sizes |
| C06 | MUL on every pipe | 2 | mul_all_pipes (3 groups of 4 ready MULs; a perf check asserts each group retires in one cycle), mul_chain |
| C07 | fwd none | 3 | fwd_none, fwd_none_unknown_addr (older store with a late address), mispredict_mem |
| C08 | fwd exact | 31 | fwd_exact (W/H/B, sign extension, youngest of two exact), fwd_exact_dependent, fwd_youngest_rule, drain_race_exact_0..8, alias_64k_exact_{0,3} (full-address exact match, BUG-007 contrast), … |
| C09 | fwd inexact-wait | 29 | fwd_inexact_wait (6 rows, including older-exact + younger-inexact), fwd_youngest_rule, drain_race_{inexact,subword}_{0,2,4,6,8}, drain_many_stores, alias_64k_inexact_{0,3,byte} (store to X+64 KiB, load from X: overlap mod DMEM_BYTES, not exact, so the load must wait, BUG-007) |
| C10 | drain racing a load | 42 | drain_race_*, sb_fwd_*, alias_64k_* (filler distance 0–16 sweeps the LSQ → SB → DMEM window), drain_many_stores, lsq_full, mispredict_backward_exit |
| C11 | mispredict + younger LD/ST + older pending store | 11 | mispredict_mem, mispredict_mem_slow (wrong-path stores forward to wrong-path loads), mispredict_backward_exit, mispredict_loop_many, exc_illegal_wrong_path_ignored, … |
| C12 | nested mispredict | 6 | nested_mispredict, nested_older_correct, nested_younger_correct, nested_triple, mispredict_mem_slow, mispredict_loop_many |
| C13 | JAL | 7 | exc_jal_misaligned, jal_basic, jal_chain (perf), backward_loop_perf (perf), jalr_call_ret, exc_illegal_after_jal, branch_all_conds |
| C14 | JALR fetch-hold | 6 | jalr_slow_hold (target from a load chain, `fetch_hold` event), jalr_call_ret, jalr_chain, jal_basic, exc_jalr_misaligned{,_bit0} |
| C15 | full ROB alone | 4 | rob_full (event `rob_full_alone`), iq_pressure, freelist_pressure, sb_full_burst |
| C16 | high IQ-occupancy watermark (v1.2 BUG-006, replaces "full IQ alone") | 1 | iq_pressure: event `iq_high` (iq_max ≥ 12; observed 14 on RTL) |
| C17 | full LSQ ("alone" is unreachable in v1.3; see S-7) | 3 | lsq_full (stores behind the SB-full stall), lsq_full_loads (16 loads behind a load chain), sb_full_burst (event `lsq_full`, lsq = 16) |
| C18 | invariant `free ≥ 16` (v1.2 BUG-006, replaces "full free list alone") | 2 + every RTL test | The invariant 16 ≤ dbg_free_count ≤ 32 is checked every cycle in every RTL test. freelist_pressure and rob_full also require the minimum (16) to be reached (event `free_min`). |
| C19 | ILLEGAL at head | 20 | zero word, mid-group, ECALL/EBREAK/CSR/MULH/DIV/AMO, bad funct3/funct7, bad opcode, branch in slot 1, non-NOP behind JAL, plus a wrong-path illegal that must *not* halt |
| C20 | MISALIGNED_ADDR at head | 6 | LW/LHU/SW/SH misaligned, a slow-address load, and a fault after a pending mispredict |
| C21 | MISALIGNED_TARGET at head | 5 | JALR, JAL (exc_jal_misaligned, v1.2 BUG-005), forward-taken Bxx, predicted-taken backward Bxx, and not-taken Bxx (must not fault) |
| C22 | SB forwarding, exact | 13 | sb_fwd_exact_{4..16} (store→load distance sweep across the LSQ, SB and DMEM windows), sb_plus_lsq_disjoint_* (L forwards from the SB entry S1), sb_drain4 |
| C23 | SB forwarding, inexact-wait | 13 | sb_fwd_inexact_{4,8,12,16}, sb_fwd_subword_*, sb_plus_lsq_inexact_* |
| C24 | load overlaps an SB entry and a younger LSQ store | 15 | sb_plus_lsq_{exact,inexact,disjoint}_{0..4}: S1 retires into the SB while S2 is held in the LSQ by a load chain, and L's address delay sweeps across S1's SB lifetime. The youngest overlapping store decides: S2 exact forwards S2, S2 inexact waits, S2 disjoint forwards S1. |
| C25 | SB-full retire stall | 2 | sb_full_burst (perf: exactly 4,4,0 stores retired per cycle; event `sb_full`), drain_many_stores |
| C26 | 4 drains in one cycle | 3 | sb_drain4 (perf: all 4 stores of a group visible in DMEM at retire+3), mixed_drain_load_4, sb_full_burst |
| C27 | 4 loads picked in one cycle | 1 | four_loads_pick (perf: the 4 loads retire together, and the next independent ALU group retires exactly 1 cycle later because every lane is claimed) |
| C28 | mixed drains and loads on the ports | 3 | mixed_drain_load_{0,2,4} (perf: load retire offsets 3333 / 3344 / 4444 after a group retiring 0 / 2 / 4 stores) |

Each exception test has older stores, which must drain, and younger loads,
stores, MUL work and branches, whose stores must not reach DMEM.

There are also extra ISA tests (alu_all_ops, branch_all_conds,
fence_and_nops, dmem_init_and_sizes), constrained-random tests (default 40
seeds, run with 300), and 5 benchmark kernels.

**Performance assertions** (`test_perf.py`, 14 tests). All values are
derived from the spec:

| Test | Assertion |
|---|---|
| alu_chain | 24 dependent ops retire 1 cycle apart |
| mul_chain | 1 cycle apart |
| load_use_chase | pointer-chase loads retire 2 cycles apart |
| load_use_alu | LW→ADD→LW pattern of 1, 2 |
| jal_chain | JALs retire 2 cycles apart (1 squashed group) |
| backward_loop_perf | 3 cycles per 2-group loop iteration |
| mispredict_penalty | 5 cycles from branch retire to first correct-path retire (§9: RN e+3, IS e+4, EX e+5, RT e+6) |
| mul_all_pipes | each MUL group retires in a single cycle |
| sb_full_burst | SB-full stall gives stores retired per cycle of exactly 4,4,0,…: §10 caps retire at NSB − sb_count, and each SB entry is counted at the start of r+1 and r+2 (§8). The pattern was checked with a small model under both ROB-free timings. |
| sb_drain4 | a store retired in cycle r is visible in DMEM at sample r+3 (end of r+2), all 4 in the same cycle |
| four_loads_pick | the 4 loads retire together, then the ALU group retires 1 cycle later |
| mixed_drain_load_{0,2,4} | loads selected in the store group's retire cycle r are picked in r+1 with 4−d ports, then in r+2 with all ports free (draining entries are excluded from d), so they retire at r+3 or r+4 |

None of the earlier perf expectations depended on the 2-port / 2-store
timing: load-use is still 2, and §9 and the ID-redirect timing are
unchanged. They were re-derived and kept as they were.

## 3. How to run

```bash
# Windows paths contain " - ", which breaks Make: mirror first (WSL)
wsl -e bash -lc "mkdir -p ~/qultra_build && rm -rf ~/qultra_build/verif && cp -r '/mnt/c/Users/Bader/OneDrive - Technion/Desktop/Technion/PROJECT_B_ULTRA/verif' ~/qultra_build/"
source ~/cocotb_venv/bin/activate
cd ~/qultra_build/verif

python -m pytest -q tests          # ISS/builder/programs (+ GNU as / gcc cross-check if toolchain on PATH)

cd cocotb                          # stub (no RTL needed)
make sim MODULE=test_directed
make sim MODULE=test_random RAND_SEEDS=200
make sim MODULE=test_bench

# real RTL, black box (copy rtl/ to a space-free path first)
cp -r '/mnt/c/.../PROJECT_B_ULTRA/rtl' ~/qultra_build/
make regress RTL_DIR=$HOME/qultra_build/rtl        # directed, random, bench, perf
make sim MODULE=test_perf RTL_DIR=$HOME/qultra_build/rtl
make sim MODULE=test_directed TESTCASE=t_nested_mispredict RTL_DIR=... VERILATOR_TRACE=1   # rm -rf sim_build when toggling trace
make sim MODULE=test_random RAND_BASE=1234 RAND_SEEDS=1 RTL_DIR=...                         # reproduce a seed

# fault-injection self-test of the harness (each must FAIL)
for b in FWD DRAIN HALTPC MUL ARCH; do rm -rf sim_build; make sim MODULE=test_directed EXTRA_ARGS="+define+STUB_BUG_$b -Wno-fatal -Wno-WIDTH -Wno-UNUSED"; done
python ../scripts/build_program.py --directed nested_mispredict -o /tmp/nm   # hex + listing + ISS trace
```

The `RTL_DIR` sources are gathered as `$(RTL_DIR)/*.sv`, with every
`*pkg*.sv` file compiled first. No RTL file names are hardcoded.

## 4. Validation status (2026-12-02, SPEC v1.3)

| What | Result |
|---|---|
| `python -m pytest -q tests` (WSL) | 394 pass: ISA/ISS/builder unit tests, 135 directed cases and 5 kernels on the ISS, 200 random seeds terminate, and the toolchain checks (GNU as encoder comparison, gcc-compiled C kernels on the ISS). |
| Stub, `make regress` | test_directed 135/135, test_random 40/40, test_bench 5/5, test_perf 14 skipped (the stub's timing is not the spec's) |
| Real RTL, v1.3, `make regress RTL_DIR=$HOME/qultra_build/rtl` (black box) | test_directed 135/135, test_random 40/40, test_bench 5/5, test_perf 14/14. A separate 300-seed random run: 300/300. All occupancy events were hit (sb_full, lsq=16, rob_full_alone, iq_max 14, free_min 16), and no invariant was violated. A first attempt had hit Verilator syntax errors in the RTL while it was being updated; a later copy compiled cleanly. |

## 5. Spec questions / interpretations

- **I-1 (§2, §4, §9; confirmed by v1.2 §16 / BUG-008): non-NOP slots
  behind a slot-0 branch or jump.** They decode as ILLEGAL and are younger
  than the branch.
  - If the branch mispredicts (statically: a Bxx whose `taken !=
    pred_taken`), they are flushed and never halt the core.
  - Otherwise (a correctly predicted Bxx, a JAL or a JALR), the branch
    retires (and writes its link) and then the first such slot halts the
    core with ILLEGAL at `group_pc+4s`.

  The ISS models exactly this. The directed tests use the deterministic
  JAL case, and the ISS unit tests cover both outcomes.
- **I-2 (§2): FENCE behind a branch counts as "not NOP".** §2 says "any of
  slots 1–3 is not `NOP`", so a FENCE there is ILLEGAL, even though FENCE is
  dropped elsewhere.
- **I-3 (§4): "canonical NOP" means exactly `0x00000013`.** Other x0
  writers, such as `ADDI x0,x0,1`, are real uops: they retire with
  `rt_wr=0` and count in `instret`. FENCE is dropped for any encoding with
  opcode `0001111`, FENCE.I included.
- **I-4 (§13): port shapes.** `rt_st_data` is compared only in its low
  `8<<size` bits. `rt_wr`/`rt_st` are packed `[3:0]` vectors (v1.1
  BUG-003). The harness also accepts packed forms of the multi-bit ports.
- **I-5 (§13): `imem`/`dmem` element width.** They may be byte-wide,
  word-wide or group-wide. The harness detects which from the array length.
- **I-6 (§11, §8): end-of-run handling for DONE programs.** After the DONE
  store becomes visible, the harness waits 12 cycles before checking DMEM.
  On RTL, `dbg_recovery_pending` must stay 0 in that window, since only the
  correctly predicted spin is left (BUG-004). The spin's retirements are not
  part of the ISS stream.
- **I-7 (§10): what the harness requires around a halt.**
  - After `halted_error`, no further retirements are allowed.
  - The older committed stores must reach DMEM within 12 cycles.
  - `halt_cause`/`halt_pc` must already be valid in the cycle
    `halted_error` rises.
- **I-8 (§8, BUG-007): address width and DMEM aliasing.**
  - The ISS indexes DMEM as `addr % DMEM_BYTES` everywhere.
  - `rt_st_addr` is compared as a full 32-bit value.
  - The alias_64k_* tests exercise overlap modulo DMEM_BYTES, against the
    full-address exact match.
- **I-9 (§9 penalty): the 5-cycle mispredict check needs a specific
  setup.** The branch must be at the ROB head when it resolves, which
  `mispredict_penalty` arranges. The test then asserts that the first
  correct-path uop retires exactly 5 cycles after the branch.
- **I-10 (§6): what `mul_all_pipes` proves.** "MUL on every pipe" is shown
  indirectly: after a recovery empties the machine, 4 ready MULs of one
  group must all retire in one cycle, which means they issued on P0..P3
  together.
- **I-12 (§8, v1.3): what the store-buffer perf checks assume.**
  - "Free entries as registered at the start of the cycle" (§10) is read
    as `NSB − dbg_sb_count` at the start of the cycle.
  - An SB entry counts from the cycle after it retires through the cycle it
    is written.
  - The 4,4,0 pattern holds whether or not RN may reuse ROB entries freed
    by retirement in the same cycle.
- **I-13 (§8): what the four_loads_pick check proves.** "Nothing selected
  in that cycle" is observed indirectly: a ready ALU group dispatched right
  after the loads retires one cycle after them, not in the same cycle.
- **I-11 (§4, BUG-004): static prediction.** `pred_taken = imm[31] |
  (imm == 0)`. No perf expectation depended on the old rule. The
  self-loop-only check is now the end-of-run "no recovery during the spin"
  check (I-6).

## 6. SPEC BUG CANDIDATES and their resolution

| ID | Candidate | Outcome |
|---|---|---|
| S-1 | The DONE spin (imm = 0) was predicted not-taken and mispredicted forever (§4 vs §11). | **BUG-004**, fixed in v1.2 (`imm == 0` is predicted taken). The ISS and stub were updated, and a harness check was added. On RTL, recovery cycles during the spin are now 0. |
| S-2 | JAL to a misaligned target was undefined (§2 vs §7/§11). | **BUG-005**: it raises MISALIGNED_TARGET. The ISS now models it (previously `UnsupportedProgram`), and a test was added: `exc_jal_misaligned`. |
| S-3 | "Full IQ alone" (C16) was unreachable: each IQ entry needs a ROB entry, NIQ = NROB, and the ROB head is always selectable. | **BUG-006**: replaced by a high IQ-occupancy watermark (C16 above). |
| S-4 | "Full free list" (C18) was unreachable: free ≥ 64 − 32 − NROB = 16. | **BUG-006**: replaced by the invariant `free ≥ 16` (C18 above). |
| S-5 | DMEM aliasing: overlap was compared on full addresses while DMEM wraps at 64 KiB. | **BUG-007**: overlap is now computed modulo DMEM_BYTES, exact match uses the full address. Tests added: alias_64k_*. |
| S-6 | Illegal-slot behaviour depends on the static prediction. | **BUG-008**: clarification only (SPEC §16). It matches I-1, so no change was needed. |

### Against v1.3 (open)

- **S-7 (§14 vs §0): "full LSQ alone" is unreachable.** v1.3 sets
  NLSQ = NROB = 16, every LSQ entry owns a ROB entry, and LSQ entries are
  now freed at retire. So `lsq_used ≤ rob_used` and `n_lsq ≤ n_rob`, which
  means an LSQ-full stall always comes with a ROB-full stall. This is the
  same argument as BUG-006 for the IQ.
  - The test asserts `lsq_full` (lsq = 16, which implies rob = 16) and the
    invariant `lsq ≤ rob` instead.
  - Suggested fix: reword it as an LSQ high-water mark.
- **S-8 (§11 vs §7): §11 misses JAL.** §11 still lists MISALIGNED_TARGET
  as "§7: `JALR`, or a taken `Bxx`" and does not include JAL, which BUG-005
  added to the §7 JAL row. This is a text inconsistency only; the ISS and
  tests follow §7.
