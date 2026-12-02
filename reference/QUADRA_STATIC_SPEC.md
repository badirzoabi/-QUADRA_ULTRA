# QUADRA — Implementation Specification (SPEC.md)

**Status:** Draft v1, produced from `DESIGN_STATIC.md` (as of its "Final Decision" section) plus the architectural discussion that refined it. This is the frozen artifact Phase 2 (Chip Designer, Verification, SW Developer) works from. Items that require a product decision rather than a derivation from already-fixed architecture are **not** guessed here — they are collected in [Open Questions — Deferred to CEO](#open-questions--deferred-to-ceo) at the end.

Scope: the full pipeline, IF·ID·EX·MEM·WB, RV32I base ISA. No CSRs, no exceptions/interrupts, no privilege modes — none are mentioned anywhere in `DESIGN_STATIC.md`, and none are needed for the benchmark kernels (vector add, dot product, FIR, matrix multiply) the project targets. Out of scope for this build.

**Clocking & reset:** single clock domain throughout the pipeline. Reset (`rst_n`) is **asynchronous, active-low**: every pipeline register (PC, every IF/ID·ID/EX·EX/MEM·MEM/WB latch) clears to its reset value — PC to `RESET_PC`, every latch's `valid`/control bits to 0, so any in-flight slot is forced inert — the instant `rst_n` deasserts, independent of `clk`'s edge; normal operation resumes on the first `clk` edge after `rst_n` is re-asserted high. The data-memory array itself is **not** reset (no architectural requirement to zero or restore memory contents — matches how a real memory macro behaves; only the pipeline's own control/data registers are reset).

---

## 0. Fixed Resource Bindings

Every one of the 4 bundle slots is bound **positionally** to one instance of each per-slot resource. This single rule is what makes the rest of this spec simple: there is no separate "which ALU serves which slot" decision anywhere else in the design.

| Slot | ALU | RF read ports (rs1, rs2) | RF write port | Data-Mem port |
|---|---|---|---|---|
| 0 | ALU0 | R0, R1 | W0 | M0 |
| 1 | ALU1 | R2, R3 | W1 | M1 |
| 2 | ALU2 | R4, R5 | W2 | M2 |
| 3 | ALU3 | R6, R7 | W3 | M3 |

There are **4 ALUs total, not 4 ALUs plus separate address adders.** A slot occupied by an ALU-class op uses its ALU for the actual operation; a slot occupied by a MEM-class op uses the *same* ALU to compute `base + offset` (the address), which then drives that slot's Data-Mem port directly (per the current diagram: Data-Memory taps source off each ALU's own EX-stage output line, no separate MEM0–3 units exist).

---

## 1. Bundle & Instruction Encoding

**No new ISA encoding is introduced.** Each bundle is exactly **4 unmodified, standard 32-bit RV32I instruction words**, naturally aligned to a 16-byte boundary in instruction memory. This is a deliberate choice, not a default: it keeps the toolchain simple (a normal RV32I assembler/encoder, untouched) and keeps QUADRA's ISA footprint a strict superset of nothing — it's just RV32I, scheduled into 16-byte groups by the packer. The alternative (a packed/compressed bundle format with new header bits) would buy nothing here and would break the "solid RV32I model to build the extension from" framing the supervisor asked for.

**General bundle (≤4 general-purpose slots):** all 4 words are read as independent RV32I instructions, decoded in parallel by 4 identical per-slot decoders (standard RV32I immediate/opcode decode — I/S/B/U/J-type — nothing new). Any slot not filled by a real independent instruction is **padded by the packer with a NOP** (`ADDI x0, x0, 0`, encoding `0x00000013`). NOPs are already independent of everything (no register effects), so no separate "slot valid" bit is needed anywhere — hardware always decodes and (harmlessly) executes all 4 slots.

**Lone branch/jump bundle:** the branch/jump instruction is **always placed in slot 0**; slots 1–3 are NOP. This is the one representational choice this spec makes beyond what `DESIGN_STATIC.md` states directly — fixing the branch to slot 0 lets the hardware infer the bundle type from slot 0's opcode alone, with no explicit bundle-type tag bit:

```
bundle_is_branch_alone = is_branch_or_jump_opcode(slot0.opcode)
```

**Packer invariant (hardware trusts this, does not check it):** a branch/jump opcode (`BEQ/BNE/BLT/BGE/BLTU/BGEU/JAL/JALR`) may appear **only** in slot 0, and only in a bundle where slots 1–3 are NOP. It never appears in slots 1–3, under any circumstance.

**Packer invariant (alignment):** every branch/jump target address must land on a 16-byte bundle boundary. The packer/assembler pads with NOPs before any label that is a branch target so this always holds — bundles are the atomic fetch unit; there is no such thing as entering a bundle mid-way.

**PC-relative immediates (`AUIPC`, `JAL`):** computed relative to that instruction's **own** byte address (`bundle_base + 4×slot_index`), exactly as plain RV32I defines it — not relative to the bundle's base address. This is forced by wanting AUIPC/JAL to behave exactly as standard RV32I defines them; the packer/assembler must resolve all PC-relative immediates using each instruction's *final*, post-packing address.

---

## 2. IF — Fetch

- `PC` (32-bit register): address of the current bundle (always 16-byte aligned).
- Instruction memory interface: `if_addr` (32-bit) → `if_data` (128-bit = 4×32-bit words), single-cycle combinational read (consistent with "simplify as much as possible" — no multi-cycle I-fetch in this design).
- **Sequential-fetch adder:** a dedicated, always-on `PC + 16` adder — separate from ALU3's branch-target adder, because sequential fetch cannot wait on EX. This is one of only two pieces of address-computation hardware in the design that are *not* an ALU reuse (the other is the ID-stage predictor adder, Section 8).
- **Next-`PC` mux, 3 sources, priority order:**
  1. `id_predicted_target` (from the **ID-stage predictor adder**, Section 8) — asserted the cycle immediately after a backward conditional branch is decoded; highest priority, since it's the freshest redirect.
  2. `ex_branch_target` — asserted when EX resolves an actual branch-flush correction. **Not a single ALU's output** — an EX-stage sub-mux between `ALU3`'s branch target (baseline case: a forward branch resolving taken, `JAL`/`JALR`, or a backward branch confirming its taken-prediction) and `ALU2`'s `PC_branch+16` fall-through address (used only for the rare backward-branch-mispredicted-not-taken case). See Section 8 for exactly which sub-source fires when.
  3. `PC+16` (default) — used whenever neither of the above fires.

---

## 3. ID — Decode & Register Read

- 4 parallel RV32I decoders (one per slot), each producing: opcode class, `rd`, `rs1`, `rs2`, immediate (sign-extended per I/S/B/U/J format), ALU-class vs. MEM-class vs. branch-class tag.
- **8 register-file read ports**, bound per Section 0: slot `i` uses `R(2i)` for `rs1` and `R(2i+1)` for `rs2` (or, for a MEM-class slot configured as a store, `R(2i)` = base register, `R(2i+1)` = store-data register).
- **`WB → D` bypass** (resolves the same-cycle register-file write/read collision): the register file has combinational read / synchronous write, so a write landing this cycle is *not* visible to a combinational read in the same cycle without an explicit bypass. For each of the 8 read ports, compare the requested register number against the 4 destination registers currently committing in WB (this cycle):

  ```
  for each read port p (register number reg_p):
    for each WB port w in {W0,W1,W2,W3}:
      if WB[w].valid and WB[w].rd == reg_p and reg_p != x0:
        read_value[p] = WB[w].data      // bypass
    else:
        read_value[p] = RF[reg_p]       // normal array read
  ```

  **No priority arbitration is needed across the 4 WB ports**, because the packer's within-bundle WAW check (Section 5) guarantees at most one WB port targets any given register number in a given cycle. This bypass fires specifically for a consumer **3 bundles behind** its producer (producer: ID@N → EX@N+1 → MEM@N+2 → WB@N+3; consumer reading the same register lands in ID at cycle N+3 — exactly when the producer's WB happens). Consumers 1 or 2 bundles behind use `MEM→EX`/`WB→EX` instead (Section 4); consumers 4+ bundles behind read the already-updated RF array directly, no bypass needed.
- `x0` is hardwired to zero: never forwarded, never bypassed, writes to it are no-ops.

---

## 4. EX — Execute

Each `ALU_i` (i = 0..3) takes two operands, each independently muxed from 3 sources, in strict priority order (freshest first):

```
opA_sel[i], opB_sel[i] ∈ { MEM_FWD, WB_FWD, RF }       (priority: MEM_FWD > WB_FWD > RF)
```

- **`MEM → EX` forward** (highest priority): compare the operand's register number against the 4 EX/MEM-latched destination registers (the *previous* bundle's ALU results, 1 cycle old). On a match (valid, not `x0`), forward that value instead of reading `RF`/earlier-forwarded value.
- **`WB → EX` forward**: same comparison against the 4 MEM/WB-latched destination registers (2 cycles old — ALU results passed through unchanged, or load data just produced in MEM). Used only when there's no `MEM_FWD` match.
- **`RF`**: the value read in ID (Section 3), used when neither forward matches.

These are plain tag-compare muxes with **no packer-visible control bits** — the packer's only obligation is to never schedule a dependency whose true latency exceeds what `MEM→EX`/`WB→EX` can cover (i.e., respect the Section-3-of-`DESIGN_STATIC.md` latency table: ALU/MUL/BRANCH = 1 cycle via `MEM→EX`, LOAD = 2 cycles via `WB→EX`).

**Slot-to-ALU operation, by slot content:**
- ALU-class instruction → `ALU_i` computes the actual result (add/sub/and/or/xor/sll/srl/sra/slt/sltu/mul); result → `WB` port `i` (if `rd != x0`).
- MEM-class instruction → `ALU_i` computes `base + offset`; result → Data-Mem port `i` address input (Section 5 covers MEM). A store's data operand (`R(2i+1)`, already read in ID) routes directly to Data-Mem port `i`'s write-data input — no ALU involvement for the data value itself.

**Lone branch/jump bundle (slot 0 only, slots 1–3 are NOP):**

| Instruction | `ALU1` (normally slot 1's ALU) | `ALU2` (normally slot 2's ALU) | `ALU3` (normally slot 3's ALU) | WB port used |
|---|---|---|---|---|
| `BEQ/BNE/BLT/BGE/BLTU/BGEU` | operand mux overridden to `(branch.rs1, branch.rs2)`; computes a subtract, `branch_status` (taken/not-taken) decoded from the result + `funct3` | **backward branches only** (Section 8): computes `PC + 16`, the fall-through-recovery address, held ready in case the taken-prediction resolves wrong | operand mux overridden to `(PC, branch.immediate)`; computes branch target | none (conditional branches write no register) |
| `JAL` | operand mux overridden to `(PC, +16)`; computes return address — **+16, not +4** (BUG-001): a call is always a lone-branch bundle, so `PC+4` would land on this same bundle's own NOP-padded slot 1, not the next real instruction. `PC+16` (the next bundle's base, reusing the same constant as the IF sequential-fetch adder and `ALU2`'s fall-through adder) is the correct "next instruction" address, and is 16-byte aligned by construction (Section 7 invariant 4) | idle (`JAL` is unconditionally taken, never mispredicted — no fall-through-recovery path needed) | operand mux overridden to `(PC, jal.immediate)`; computes jump target | `W1` (reused, per `DESIGN_STATIC.md` §4 — same wiring as a normal slot-1 ALU write, just gated on) |
| `JALR` | operand mux overridden to `(PC, +16)`; computes return address — same `PC+16` correction as `JAL` above, same reason | idle (same reason as `JAL`) | operand mux overridden to `(rs1, jalr.immediate)`; computes jump target | `W1` |

`ALU0` (slot 0's own ALU) is the one ALU that stays genuinely idle in every lone-branch bundle — the branch/jump instruction itself occupies slot 0, but all of its actual computation is done by the other three ALUs. `ALU2`'s role above is the one addition this spec makes beyond `DESIGN_STATIC.md` §4's original `ALU1`/`ALU3` reuse, to support the backward-branch prediction in Section 8.

A single 1-bit `branch_alone` signal (= `bundle_is_branch_alone` from Section 1) selects the overridden operand muxes on `ALU1`/`ALU2`/`ALU3`; in a general bundle this signal is 0 and all three behave exactly as any other slot's ALU.

---

## 5. MEM — Memory

- 4 generic read/write Data-Memory ports (`M0`–`M3`), one per slot, each independently configured per cycle as load or store from that slot's decoded opcode.
- Port `i` inputs: `address` (from `ALU_i`), `write_data` (from `R(2i+1)` for a store, forwarded through the same `MEM→EX`/`WB→EX` network if the store's data register is itself a recent producer's result), `read/write` control (from slot `i`'s decode).
- Load latency = 2 cycles (result available at end of this stage, i.e. ready in the MEM/WB latch); forwarded onward via `WB → EX`/`WB → D` like any other producer. The read itself is **combinational** within this stage, from the address already latched in `EX/MEM` (consistent with IF's instruction-read, Section 2) — the 2-cycle total latency comes entirely from the surrounding `EX/MEM` and `MEM/WB` pipeline latches, not from any internal multi-cycle memory access.
- **Data-Memory same-address collision** (two of the 4 ports addressing the same location in the same cycle, one or more being a write): **disallowed by packer contract.** The hardware performs no same-cycle cross-port address comparison at all — no extra comparator hardware, no read-first/write-first mux. The packer must never co-bundle two memory-class slots that could alias at runtime: any pair of memory ops whose target addresses it cannot *prove* disjoint (same base register, or pointers it can't statically disambiguate) is conservatively treated as dependent and kept out of the same bundle, exactly like any other static hazard the packer already avoids. If this contract were ever violated, hardware behavior is undefined/don't-care — consistent with the project's "hardware trusts the packer completely, zero runtime checks" philosophy (Section 7, invariant 6). (This is distinct from, and unrelated to, the register-file collision in Section 3, which is resolved differently, via `WB→D` bypass, because register *numbers* — unlike memory *addresses* — are statically visible to the packer.)

---

## 6. WB — Writeback

- 4 write ports (`W0`–`W3`), bound per Section 0.
- Port `i` writes `RF[slot_i.rd] = result_i` when slot `i`'s decode marked it as register-writing (ALU-class non-branch, or a load) **and** `slot_i.rd != x0`. All other cycles/slots: no write.
- Writes are in strict program order by construction — there is no out-of-order completion in this design, so there is never a WAW hazard *across* bundles to resolve (only *within* a bundle, which the packer already forbids — Section 7).

---

## 7. Packer-Trusted Invariants

The hardware is correct only if the packer guarantees every one of these; none is checked at runtime (by design — that is the whole point of static scheduling):

1. **Within-bundle independence:** no RAW, WAR, or WAW dependency between any two of a bundle's (up to 4) occupied slots.
2. **Resource limits:** ≤4 ALU-class + ≤4 MEM-class slots, never >4 total; all 4 ALUs support MUL (decided — no packer-visible MUL-slot constraint, unlike the MEM-class slot-count rule); exactly 1 branch/jump per bundle, and only ever in slot 0 with slots 1–3 forced to NOP.
3. **Cross-bundle latency respected:** a dependent instruction is never scheduled closer to its producer than the producer's latency (Section 3 of `DESIGN_STATIC.md`) allows the forwarding network to cover — 1 bundle for ALU/MUL/BRANCH, 2 bundles for LOAD.
4. **Bundle/branch-target alignment:** every bundle, and every branch/jump target, is 16-byte aligned (Section 1).
5. **PC-relative immediates** are computed against each instruction's final, post-packing address (Section 1).
6. **Memory non-aliasing within a bundle:** no two memory-class slots in the same bundle may access the same runtime address; the packer conservatively excludes any pair it cannot prove disjoint (Section 5).

---

## 8. Branch-Flush Protocol

**Resolved: Option (a) — decode-stage redirect for backward conditional branches.**

**New hardware this requires (the only genuinely new address-computation logic in the whole design):** a small **ID-stage predictor adder** — `id_predicted_target = PC_branch + immediate` — computed combinationally in ID, in parallel with register read, whenever the ID-stage bundle is a lone branch bundle whose slot-0 instruction is a conditional branch (`Bxx`) with a **negative** (backward-pointing) immediate. This has to be new, dedicated hardware, not an ALU reuse — ALUs don't exist until EX, one stage later than when this redirect must fire. Everything else below reuses existing hardware (`ALU1`, `ALU2`, `ALU3`, per Section 4).

**Scope:** applies only to backward `Bxx` branches. `JAL`/`JALR` never go through this — they're already unconditionally taken by their own semantics (no "wrong guess" possible), so they always use the baseline mechanism below. Forward `Bxx` branches are also never predicted (default stays "not taken"/sequential).

**Mechanism:**

- **ID, cycle N (branch in ID):** decode recognizes a backward `Bxx`. It (1) forces the bundle IF already fetched *this same cycle* (the naive sequential fall-through, fetched before ID knew better) to **NOP** as it latches into ID for cycle N+1, and (2) asserts `id_predicted_target` onto the Next-PC mux (Section 2), so IF's cycle-N+1 fetch pulls from the predicted (loop) target instead of continuing sequentially.
- **EX, cycle N+1 (branch in EX):** `ALU1` resolves the real `branch_taken`; `ALU3` computes the authoritative `branch_target` (confirming `id_predicted_target`); `ALU2` computes `PC_branch + 16` (the fall-through-recovery address), ready in case it's needed (Section 4).
  - **`branch_taken` confirms true** (common case — true every loop iteration but the last): nothing further happens. **Net squash: 1 bundle** (the one forced to NOP back in ID) — down from the 2-bundle baseline.
  - **`branch_taken` resolves false** (rare — loop exit, prediction was wrong): the bundle currently finishing IF (fetched from the wrongly-predicted target during cycle N+1) is forced to **NOP** as it latches into **ID** for cycle N+2 — not into EX; at this point it has only reached the IF/ID boundary, one stage behind where the baseline mechanism's second squash happens, precisely because this correction fires a cycle earlier than EX. IF's cycle-N+2 fetch is redirected to `ALU2`'s `PC_branch + 16`, refetching the fall-through bundle that was discarded back at cycle N. **Net squash across the whole mispredicted episode: 2 bundles** (the original fall-through bundle, squashed at cycle N when the prediction was first made, plus this one) **— identical to the never-predicted baseline, no regression** (it now happens once per loop, on exit, instead of every iteration).

**Baseline mechanism (unchanged — the only mechanism for forward branches and for `JAL`/`JALR`):**

- `branch_taken` (1 bit): for conditional branches, decoded from `ALU1`'s compare + `funct3`, available at end of EX. `JAL`/`JALR` are unconditionally "taken."
- `branch_target` (32 bits): `ALU3`'s output, available at end of EX.
- When `branch_taken = 1` at end of EX (cycle N), with no prior prediction in play, two squashes fire together:
  1. The bundle currently in **ID** (fetched 1 cycle after the branch) is forced to NOP as it latches into **EX** for cycle N+1.
  2. The bundle currently in **IF** (already fetched, 2 cycles after the branch, about to latch into ID) is *also* forced to NOP as it latches into **ID** for cycle N+1.
  3. IF's own new fetch for cycle N+1 is redirected to `branch_target` (`ALU3`'s output), replacing what would otherwise have been a 3rd sequential bundle.

  **Net squash: 2 bundles** — the literal "squashes the 2 bundles already fetched behind it."

**Net effect:** a loop-closing backward branch costs a 1-bundle squash on every iteration but the last, and a normal 2-bundle squash once, on exit — down from paying the full 2-bundle squash on *every* iteration under the pure baseline. Forward branches and `JAL`/`JALR` are unaffected (still 2-bundle baseline, or 0 if never taken).

---

## Resolved

- **MUL placement (was Open Question 1):** all 4 ALUs support MUL. Decided — no packer-visible MUL-slot constraint.
- **Packer candidate-selection priority (was Open Question 3):** strict oldest-in-program-order, hard rule (not just a working assumption). The packer never reaches past a dependent instruction to "cherry-pick" a better-fitting later one out of turn — it only ever fills slots from the next instructions in program order, oldest first, stopping at 4. This makes "which 4 win when more than 4 are available" a non-issue — there's no competition, just a linear scan.
- **Data-Memory same-address collision (was Open Question 2):** disallowed by packer contract — see Section 5 and invariant 6 above. No hardware comparator added; the packer guarantees it statically (conservatively), matching the project's zero-runtime-hazard-detection philosophy.
- **Packer lookahead window size (was Open Question 4):** start at **4 instructions ahead** (i.e., in effect, the packer looks only at the next bundle's worth of program order, no further). This is a **pure packer/software tuning parameter** — it has zero effect on hardware correctness or any interface in this spec, since from the hardware's point of view a bundle is a bundle regardless of how the packer chose its contents. **Flagged as a note for Phase 1.5:** once the cycle-approximate performance model exists, re-run the benchmark suite with larger windows (8, 16, unbounded-within-basic-block) and measure whether bundle utilization/IPC improves enough to justify the extra packer complexity. Not spec-blocking — RTL and verification can proceed with window=4 as the initial packer behavior.
- **Backward-branch-predicted-taken (was Open Question 5):** Option (a), decode-stage redirect — see Section 8 for the full resolved mechanism (new ID-stage predictor adder; 1-bundle squash on the common case, 2-bundle squash — no worse than baseline — on the rare loop-exit misprediction).
- **Reset signal (found underspecified during Phase 3 integration triage):** this spec never stated a reset signal at all, leaving the Chip Designer and Verification agents to make independent, differing assumptions (built: asynchronous active-low; assumed in verification: synchronous active-low). Resolved to match the as-built RTL — asynchronous, active-low — now stated explicitly above ("Clocking & reset").
- **Data-memory read timing (found underspecified during Phase 3 integration triage):** this spec's "2 cycles" load latency (Section 5) always logically implied a combinational in-stage read (a registered read would make it 3 cycles), but never said so outright. Now stated explicitly in Section 5.
- **Store-data forwarding path (checked during Phase 3 integration triage, no spec change needed):** Section 5 already explicitly specifies the store-data operand is forwarded through the same `MEM→EX`/`WB→EX` network as any other operand; confirmed this matches the as-built RTL exactly (`quadra_ex.sv`'s `store_data` assignment reuses the identical `fwd_mux` as any ALU source operand). Flagged defensively by Verification before the RTL existed; no action needed.

## Open Questions — Deferred to CEO

*(none remaining — all five original open questions are resolved above.)*

**`JAL` early redirect (was "Noted but not adopted," now adopted for `JAL` only):** since the ID-stage predictor adder already exists (Section 8), `JAL` reuses it — its target is fully computable at ID (`PC+imm`, no register read involved) and, unlike `Bxx`, it's *unconditionally* taken, so there is zero misprediction risk. This takes `JAL` from a 2-bundle squash down to a guaranteed 1-bundle squash, at no additional hardware cost (same `id_predicted_target` path, same `bundle_ctrl.was_predicted` wiring into EX's existing "predicted & confirmed taken → nothing further" case — see Section 8 and `quadra_id.sv`).

**`JALR` stays on the 2-bundle baseline — deliberately, not deferred.** The original idea assumed `JALR`'s target (`rs1+imm`) was equally free to compute at ID, "using the register value ID already reads." That's true only when `rs1`'s producer is exactly 3 bundles behind (ID's only forwarding path is the `WB→D` bypass, Section 3). The packer's own latency rule (Section 7 invariant 3) explicitly permits scheduling a consumer just **1 bundle** behind an ALU-class producer — a routine, legal case — and at that distance, the correct value only exists via `MEM→EX` forwarding, which lives in EX (Section 4), not ID. An ID-stage `JALR` redirect would therefore risk a silently wrong jump target in ordinary, legal code. Giving `JALR` the same treatment safely would require either duplicating `MEM→EX`/`WB→EX` forwarding hardware into ID, or a target-mismatch verify/recover path in EX — both real additions, not "free" the way `JAL`'s case is. Not implemented; `JALR` keeps the EX-stage baseline mechanism, where `rs1f[0]` is already fully forwarded.

---

## Cross-reference

The baseline comparison core (`baseline/riscv-simple-sv`, `core/pipeline`) implements its own `branch_status` compare in a structurally similar way (combinational compare feeding a 2-bit status, per its `riscv_core.sv`) — useful as a working reference for the EX-stage branch-compare wiring in Section 4, independent of the open fetch-timing question above.
