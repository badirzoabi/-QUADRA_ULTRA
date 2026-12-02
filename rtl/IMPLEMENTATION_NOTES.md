# QUADRA Ultra RTL: Implementation Notes

The design input is `SPEC.md` **v1.3** (v1.0, plus BUG-001..008, plus CHG-001). `reference/QUADRA_STATIC_SPEC.md` §1 was read only for the group format.

**What changed for v1.3 (CHG-001):**
- `NLSQ` = 16, `NMPORT` = 4, and there is a new store buffer (`NSB` = 8).
- LSQ entries are freed at retirement. The `committed`, `drained` and `retired` flags are gone.
- The retire store cap is now SB free space.
- Loads are checked against both the SB and the LSQ.
- The i-th picked load uses lane 3−i, so up to 4 picks per cycle.
- New port `dbg_sb_count`.
- Every size is parametric.

The BUG-004 decode fix (`pred_taken = imm[31] | (imm == 0)`, applied by the spec owner) is kept.

## 1. Files and compile order

The compile order is also listed in `files.f`:

1. `quadra_ultra_pkg.sv`: the sizes `W`, `NPREG`, `NROB`, `NIQ`, `NLSQ`, `NMPORT`, `NSB` and `NLANE`.
   - It also holds **all derived widths** (`PTW`, `ROBW`, `IQW`, `LSQW`, `SBW`, `WCW`, `MPW`, `FCW`, `NPICK = min(NMPORT, NLANE)`).
   - It also holds the index/pointer/count types, the encodings and the structs.
2. `quadra_ultra_decode.sv`: the decoder for one slot (§4).
3. `quadra_ultra_frontend.sv`: IF and ID. It holds `pc_q`, `fetch_hold_q`, IF/ID and ID/RN (§3, §4).
4. `quadra_ultra_rename.sv`: RN (§5). It holds the RATs, `free_q`, `rdy_q` and the recovery state (§9).
5. `quadra_ultra_rob.sv`: the ROB and retire window, including the SB-free store limit. It also holds the halt state (§10, §11).
6. `quadra_ultra_iq.sv`: the IQ, wakeup, oldest-ready select and the IS/EX registers (§6).
7. `quadra_ultra_exu.sv`: one pipe (ALU, MUL, AGU). `HAS_BRANCH=1` (P0 only) adds Bxx, JAL and JALR (§7).
8. `quadra_ultra_lsq.sv`: the LSQ **and the store buffer** (§8). It covers SB drain, load pick and lane claim, forwarding from the youngest older overlapping store (SB or LSQ), the MEM stage, and retirement bookkeeping.
9. `quadra_ultra_prf.sv`: the `NPREG`x32 PRF with 4 write lanes.
10. `quadra_ultra_top.sv`: `imem`/`dmem` and `$readmemh`, redirect and flush, wakeup merge, lane muxing, and the trace and debug ports.

**Parametric sizes (§0, CHG-001):**
- Every index and pointer width, and every per-port and per-entry loop bound, derives from the package sizes.
- The only literal widths left are ISA-fixed: 5-bit register numbers, 32 architectural registers, byte lanes, and shift amounts.
- Top-level occupancy ports are sized from the parameters too. At the default sizes they are exactly the §13 widths: rob 5, iq 5, lsq 5, free 7, sb 4.

**Lint, clean at both size configurations:**
```
verilator --lint-only -Wall --top-module quadra_ultra_top -f files.f
```
- Run once at the defaults (NLSQ=16, NMPORT=4, NSB=8).
- Run once on a copy whose package says NLSQ=8, NMPORT=2, NSB=4.

The waivers are all `UNUSEDSIGNAL`, each justified inline:
- address high bits (memories are indexed modulo their size);
- the low 4 bits of redirect targets;
- pointer wrap bits;
- uop and IQ fields consumed elsewhere;
- the control-flow outputs of P1..P3;
- three **observability-only** LSQ wires read by the private smoke test: `cov_sb_fwd`, `cov_sb_wait`, `cov_lane_claim`. No logic depends on them.

**Build:** `verilator --cc --build -Wall --top-module quadra_ultra_top -f files.f` passes with no warnings.

## 2. Hierarchy

```
quadra_ultra_top
 ├─ u_fe   quadra_ultra_frontend
 │    └─ g_dec[0..W-1].u_dec  quadra_ultra_decode
 ├─ u_rn   quadra_ultra_rename
 ├─ u_rob  quadra_ultra_rob
 ├─ u_iq   quadra_ultra_iq                  (IS/EX registers)
 ├─ g_exu[0..NLANE-1].u_exu  quadra_ultra_exu  (#HAS_BRANCH = (p==0))
 ├─ u_lsq  quadra_ultra_lsq                 (LSQ, store buffer, MEM-stage registers)
 └─ u_prf  quadra_ultra_prf
```

**Combinational paths in one cycle:**
- IS/EX regs → AGU → LSQ pick (address bypass) → lane claim → IQ select → wakeup → RN readiness.
- P0 → flush and redirect → every block's next state.

There is no combinational loop.

## 3. Spec questions / interpretations

**Store buffer and memory (§8, §10, v1.3):**

1. **§8, store-buffer drain bookkeeping.**
   - Draining entries are always the oldest. The SB therefore keeps a single registered count `sb_drn_q`: entries `sb_head .. sb_head+sb_drn_q-1` drain this cycle on M0.. and are freed at the end of it.
   - `d = min(NMPORT, sb_count − sb_drn_q)` is chosen for the next cycle. This is exactly the BUG-002 rule.
2. **§8, port numbering for loads.**
   - The i-th pick is held in MEM slot i and claims lane `NLANE−1−i`.
   - Its DMEM *read* is done through read port i of the top. Reads are combinational array reads, so the port number has no effect.
   - The spec's "port M(d+i)" is honoured as a *budget*: picks ≤ `NMPORT − d`. Write ports M0..M(d−1) are the drains, applied in port order so the youngest store wins.
3. **§8, more ports than lanes.** Picks per cycle are also capped at `NLANE` (`NPICK = min(NMPORT, NLANE)`), because each pick needs a lane. This is not binding at the default sizes.
4. **§8, which SB entries are checked for overlap.** A load picked in c is checked against **every valid SB entry at the start of c**. That includes entries draining in c, which are freed at the end of c and whose data reaches DMEM before the load's MEM read in c+1.
   - This is a superset of the spec's "including entries draining in c+1".
   - An exact match forwards the same data DMEM would return. An inexact match waits one extra cycle, which is conservative.
5. **§8, the youngest store decides.**
   - Any older LSQ store is younger than every SB entry. If an older LSQ store overlaps, the youngest such LSQ store decides. Otherwise the youngest overlapping SB entry decides.
   - An older LSQ store without a registered `addr_v` blocks the load. SB entries always have known addresses.
6. **§10, SB-limited retire.**
   - A store that does not fit (`#stores already in window ≥ NSB − sb_count`, registered) ends the retire prefix. Later entries, stores or not, wait too ("longest prefix").
   - An excepting entry at that position still halts (the exception check comes first).
7. **§10/§8, LSQ release at retire.**
   - Retiring loads and stores clear `v` at their `lsq_idx`, and `lsq_head += #retiring memory ops` in the retire cycle.
   - The store's `{addr,size,data}` is read from the LSQ entry in that cycle, both for the SB copy and for the `rt_st_*` trace.
8. **§12.** The SB is reset empty (§12 lists only ROB/IQ/LSQ; "all valid bits" covers it).

**Carried over from v1.0 (still applicable):**

9. **§13, port shapes.**
   - `rt_wr` and `rt_st` are packed `[W-1:0]`, as §13 now states (BUG-003).
   - The other per-slot ports are unpacked arrays: `rt_pc[W]` etc. and `dbg_arch_reg[32]`.
   - Trace data reads 0 when the slot is not writing or not storing.
10. **§8, overlap.** Overlap uses addresses modulo `DMEM_BYTES` (BUG-007); exact match uses the full address plus size. `DMEM_BYTES`, `IMEM_BYTES` and all queue sizes must be powers of two.
11. **§3, redirect alignment.** Every redirect loads `{target[31:4],4'b0}` into `pc_q`. A misaligned target has already flagged its exception: JAL (BUG-005), JALR and taken Bxx.
12. **§3/§4, JALR decode cycle.** `pc_q ← pc_q+16` (priority 6), and the fetched group is squashed. This has no observable effect.
13. **§2, branch-slot rule.** "Branch/jump" is decided by opcode. A non-NOP slot behind a slot-0 branch/jump is ILLEGAL, including FENCE.
14. **§4, `valid_group`.** `valid_group` = IF/ID `valid`. An all-NOP group passes through RN, dispatching nothing.
15. **§3, front-end stall.** The stall is `halted_q | (ID/RN valid & RN cannot dispatch)`.
16. **§9, halt gating.** EX redirect and flush are gated by `!halted_q`.
17. **§9, nested mispredict.** A mispredict is acted on iff `!recovery_pending_q | age(br) < age(pending)`.
18. **§5, resource counts.** Resource checks use start-of-cycle registered counts.
19. **§8, load destination.** The load's `dst_tag` and `wr` are copied into the LSQ. A load with `rd = x0` drives no wakeup or PRF write.
20. **§6, age modulus.** Age is computed `mod NROB` (the spec text says `mod 16`, which is the default `NROB`).

## 4. SPEC BUG CANDIDATES

- The two v1.0 candidates were adopted by the spec as BUG-001 (`picked` set at the end of the pick cycle) and BUG-002 (exclude in-flight drains).
- **None new in v1.3.** No deadlock was found: SB drains never depend on the LSQ, and a load waiting on an inexact SB overlap is released by the drain.
- One minor wording note: §6 "mod 16" and §0 "6-bit tag" should read `mod NROB` and `log2(NPREG)` for the size sweep.

## 5. Known limitations

- **Read ports.** PRF reads are plain combinational muxes: 8 EX, 4 trace and 32 debug.
- **Overlap logic.** The LSQ×(LSQ+SB) overlap matrix is fully combinational (16×(16+8) at the default sizes). Timing and area were not considered.
- **Combinational path.** The long pick → claim → select → wakeup path is inherent to §6/§8.
- **Size constraints.** Sizes must be powers of two, and `NLANE` = 4 = `W` is fixed by the pipe structure.

## 6. Private smoke test (`smoke/`, not the verification suite)

`smoke/test_smoke.py` contains a tiny assembler and an in-order group-format ISS. Each test compares the retire trace retire by retire, then `dbg_arch_reg`, then DMEM. The tests are:
- loop sum; call/return with JAL and JALR fetch-hold; LSQ forwarding (exact and inexact); a forward mispredict; nested loops with MUL chains;
- 400 random ALU/MUL/LD/ST programs (`NSEEDS`);
- 3 halt causes;
- back-to-back and load-use timing;
- **`sb_forward_sweep`** (v1.3): a store, then a delay chain of length 0..27, then exact and inexact loads. The loads slide across the LSQ-forward, SB-forward, SB-inexact-wait and drained windows. The test asserts that SB forwarding and SB inexact-wait were both hit.
- **`sb_full_and_wide_ports`** (v1.3): asserts that all of these occurred:
  - the SB reached `NSB` (retire stall);
  - drains ran on `min(NMPORT, NSB)` ports in one cycle;
  - all 4 lanes were claimed by 4 picks in one cycle (when `NMPORT ≥ 4`);
  - drains and loads shared the ports.

**Results:** all 11 tests pass at the defaults and at NLSQ=8, NMPORT=2, NSB=4. Run from a space-free mirror:

```
source ~/cocotb_venv/bin/activate && cd <mirror>/rtl/smoke && make NSEEDS=400 [QU_NMPORT=2]
```
