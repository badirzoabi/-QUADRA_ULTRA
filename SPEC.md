# QUADRA Ultra — Implementation Specification (SPEC.md)

**Status:** **v1.3, FROZEN (2026-12-02).** v1.3 = v1.2 + CHG-001 (memory-bandwidth parity and the store buffer, CEO decision; see `BUGS.md`). v1.2 = v1.0 + BUG-001..008. The CEO accepted:
- the store commit/drain refinement (§8);
- every `[SPEC]` default in this document;
- the packer-comparison caveat (§2).

Any later change goes through `BUGS.md` and a new version number.

**Sources:**
- `DESIGN.md`.
- Every decision in `OPEN_QUESTIONS.md` (Q1–Q21, 2026-12-02). Where this spec
  differs from `DESIGN.md`, the `OPEN_QUESTIONS.md` decision wins, and the
  difference is noted inline as **[Δ DESIGN]**.
- Items this spec decided itself are marked **[SPEC]**.

**Scope:**
- Fetch, Decode, Rename/Dispatch, Issue Queue, Execute, LSQ/Memory, Retire,
  plus the packer contract.
- ISA: RV32I plus `MUL` (low 32 bits only).
- No CSRs, no interrupts, no privilege modes.
- The only exceptions are the halt-on-fault path in §11.

**Clocking and reset:**
- Single clock `clk`.
- `rst_n` is asynchronous and active-low, as in QUADRA.
- Every control register resets to the values in §12.
- Memory arrays are not reset.

---

## 0. Parameters

| Name | Value | Meaning |
|---|---|---|
| `XLEN` | 32 | |
| `W` | 4 | fetch/decode/dispatch/issue/retire width |
| `NPREG` | 64 | physical registers (6-bit tag `ptag`) |
| `NROB` | 16 | ROB entries (4-bit index plus 1 wrap bit where noted) |
| `NIQ` | 16 | issue-queue entries |
| `NLSQ` | 16 | load/store-queue entries **[CHG-001]** |
| `NMPORT` | 4 | data-memory ports, each generic R/W, the same as QUADRA **[CHG-001]** |
| `NSB` | 8 | store-buffer entries (retired stores waiting for DMEM) **[CHG-001]** |
| `NLANE` | 4 | completion/CDB lanes = PRF write ports |
| `IMEM_BYTES`, `DMEM_BYTES` | 65536 | as in QUADRA |
| `RESET_PC` | `0x0000_0000` | |

**[CHG-001] Parametric sizes.** RTL must derive every index and pointer width and every per-port loop bound from `NROB`, `NIQ`, `NLSQ`, `NMPORT` and `NSB`. No hard-coded widths or counts, so the sizes can be swept.

## 1. Pipeline overview

```
 in-order front end                out-of-order back end                    in-order
 IF ──► ID ──► RN ═══► IQ ──► IS ──► EX ──► (CDB lane p, PRF write port p)     RT
                │       ▲   select  4 pipes                                   ▲
                │       └── wakeup (4 lanes) ◄── load-pick (LSQ) ──► MEM ─────┤
                └──────────────────► ROB (16) ◄───── completion ports ────────┘
                └──────────────────► LSQ (16) ── retire ──► SB (8) ── drain ──► DMEM (4 ports)
```

- **IF/ID/RN** are three in-order stages with a single shared stall: when RN
  cannot dispatch, all three freeze. There is no fetch queue (Q8).
- **IS** is the select stage. **EX** executes on pipes P0–P3.
- **MEM** is the load data stage, owned by the LSQ.
- **RT** is retire, up to 4 per cycle.

**Pipes [Δ DESIGN, Q2]:** there are four identical execution pipes P0–P3. Each
has a full ALU with a 1-cycle combinational `MUL`, and each can compute a
load/store address (AGU = the same ALU's adder). P0 also has the branch
compare and target adder, and is the only pipe that executes
`Bxx`/`JAL`/`JALR` (Q2d). Pipe *p* owns completion lane *p*, PRF write port
*p* and PRF read ports 2*p* and 2*p*+1 (8R/4W).

## 2. Instruction-group encoding (packer contract)

This is QUADRA static's format unchanged (Q5); see
`reference/QUADRA_STATIC_SPEC.md` §1.

**Groups:**
- A group is 4 unmodified RV32I words at a 16-byte-aligned address
  `group_pc`.
- Slot *s* holds the instruction at byte address `group_pc + 4s`. That is its
  PC for `AUIPC`, `Bxx` and `JAL` immediates.

**Branch groups:**
- A `Bxx`, `JAL` or `JALR` may appear **only in slot 0**, with slots 1–3 equal
  to `NOP` (`0x00000013`).
- If hardware sees a branch/jump opcode in slot 1–3, it decodes it as an
  illegal instruction (§11). If slot 0 is a branch/jump and any of slots 1–3
  is not `NOP`, it also decodes that slot as illegal. **[SPEC]**

**Alignment:**
- Every taken-branch target and every `JAL`/`JALR` target must be 16-byte
  aligned.
- A misaligned resolved target raises the instruction-address-misaligned fault
  (§11).

**Link value:**
- `JAL` and `JALR` write `rd ← group_pc + 16`, not `pc + 4` (QUADRA BUG-001
  convention).

**Packer job:**
- Chop the program, in program order, into groups of up to 4 consecutive
  instructions.
- Start a new group at every branch target label and around every branch or
  jump.
- Pad with `NOP`.
- Resolve PC-relative immediates against final addresses.
- **No dependency analysis.** Dependent instructions may share a group; the
  hardware renames them (§5).

**Benchmark caveat:** QUADRA static and QUADRA Ultra both run
packer-formatted code (same group format). Only QUADRA's packer schedules,
while Ultra's packer only chunks. The comparison therefore isolates who does
the scheduling, not code format. Phase 3 reports must state this.

## 3. IF — Fetch

- `pc_q` is 32 bits and always 16-byte aligned. IMEM is read
  combinationally: `if_words[0..3] = IMEM[pc_q + 4s]`, little-endian, as in
  QUADRA.
- `fetch_hold_q` (1 bit) is set when ID dispatches a `JALR` (§4), and cleared
  when P0 resolves that `JALR` or on any EX redirect.
- **Next-PC priority:**
  1. **EX redirect.** On a `Bxx` mispredict from P0, `pc_q ← correct_target`.
     On `JALR` resolution, `pc_q ← jalr_target`.
  2. **Halted** (§11): hold.
  3. **Front-end stall** (RN cannot dispatch): hold.
  4. **ID redirect** (§4): `pc_q ← id_target`.
  5. **`fetch_hold_q` set:** hold.
  6. Otherwise `pc_q ← pc_q + 16`.
- **IF/ID register:** `{valid, group_pc, words[4]}`.
  - `valid` is cleared on an EX redirect, an ID redirect, `fetch_hold_q`, or
    `JALR` decode.
  - Under a front-end stall the register holds its value.

## 4. ID — Decode

Four parallel decoders. For each slot *s* they produce a micro-op:

| Field | Width | Meaning |
|---|---|---|
| `v` | 1 | slot valid. **0 for the canonical NOP `0x00000013` and for `FENCE` (opcode `0001111`): these are dropped here (Q6).** |
| `pc` | 32 | `group_pc + 4s` |
| `cls` | 3 | `ALU`, `LOAD`, `STORE`, `BR` (Bxx), `JAL`, `JALR`, `ILLEGAL` |
| `aluop` | 4 | ADD SUB SLL SLT SLTU XOR SRL SRA OR AND MUL PASSB (as QUADRA) |
| `rs1`, `rs2`, `rd` | 5 each | architectural |
| `use_rs1`, `use_rs2` | 1 each | source actually read (x0 counts as used, see §5) |
| `wr` | 1 | writes `rd` and `rd != 0` |
| `imm` | 32 | sign-extended per I/S/B/U/J format |
| `src_a_pc`, `src_b_imm` | 1 each | operand muxes (AUIPC, I-type, LUI uses PASSB) |
| `mem_size` | 2 | 0 = byte, 1 = half, 2 = word |
| `mem_signed` | 1 | LB/LH = 1; LBU/LHU = 0 |
| `funct3` | 3 | branch condition |
| `pred_taken` | 1 | `Bxx` only: `imm[31] \| (imm == 0)`, i.e. target ≤ pc → predicted taken **[BUG-004]** |

**Legal encodings:**
- Standard RV32I: `LUI`, `AUIPC`, `JAL`, `JALR` (funct3 000), `Bxx` (funct3 ∉
  {010, 011}), loads (funct3 ∈ {000, 001, 010, 100, 101}), stores (funct3 ∈
  {000, 001, 010}), `OP-IMM` (shift funct7 rules as in RV32I), and `OP`.
- `OP` with funct7 = 0000001 is legal only with funct3 = 000 (`MUL`).
- Everything else is `ILLEGAL`, including `ECALL`/`EBREAK`/CSR (opcode
  `1110011`) and `MULH*`/`DIV*`.

**ID control-flow actions:** these happen only when the ID group advances
into RN this cycle and there is no EX redirect.
- **`JAL`** in slot 0 → ID redirect, with `id_target = pc + imm`. The group
  IF fetched this cycle is squashed. `JAL` is never mispredicted.
- **`Bxx` with `pred_taken = 1`** → ID redirect, with `id_target = pc + imm`,
  and the IF group is squashed.
- **`Bxx` with `pred_taken = 0`** → no action; sequential fetch is the
  prediction.
- **`JALR`** → squash the IF group and set `fetch_hold_q`. Fetch resumes only
  on P0's `JALR` resolution (Q9).

**ID/RN register:** `{valid_group, uop[4]}`. It holds its value under a
front-end stall and is cleared on an EX redirect.

## 5. RN — Rename & Dispatch

**State:**
- `spec_rat[32]` and `arch_rat[32]`, 6-bit tags each. Entry 0 is hardwired to
  `p0`.
- **Free list [SPEC]:** a 64-bit vector `free_q`, 1 = free. `p0` is never
  free.
- **Ready table [SPEC]:** a 64-bit vector `rdy_q`, 1 = value present or
  wakeup already broadcast. `rdy_q[0] = 1` always.

**Dispatch condition (all-or-nothing, Q7):** `dispatch = valid_group & !stall`,
where:

```
n_rob  = #valid uops                         n_iq  = #valid uops with cls != ILLEGAL
n_lsq  = #valid LOAD/STORE uops              n_preg = #valid uops with wr
stall  = (n_rob > rob_free) | (n_iq > iq_free) | (n_lsq > lsq_free)
       | (n_preg > popcount(free_q)) | recovery_pending_q | halted_q
```

There is one more gate: the group does not dispatch in a cycle when EX raises
a redirect. That group is younger than the branch, and it is squashed.

**Per-uop rename, in slot order *s* = 0..3, skipping invalid slots:**
1. **New tag.** If `wr`, `new_ptag[s]` = the *k*-th lowest set bit of
   `free_q`, where *k* = the number of earlier slots in this group with `wr`.
   Clear those bits in `free_q` and clear `rdy_q[new_ptag]`.
2. **Source tags, with intra-group bypass (DESIGN §2).** For `rs1` and `rs2`:
   if an earlier slot *t* < *s* in this group has `wr` and `rd[t] == rs`, use
   `new_ptag` of the **nearest** such *t*. In that case the source is **not
   ready**. Otherwise use `spec_rat[rs]`. That source is ready iff
   `rdy_q[tag]`, or any of this cycle's 4 wakeup buses (§6) carries `tag`.
   `rs = x0` → `p0`, ready.
3. **Old tag (the reclaim target).** `old_ptag[s]` = the mapping `rd` had
   just before this uop. That is the `new_ptag` of the nearest earlier
   same-`rd` writer in the group, else `spec_rat[rd]`.
4. **End of cycle.** `spec_rat[rd] ← new_ptag` of the **last** writer of each
   `rd` in the group.
5. **Allocate.**
   - One ROB entry for each valid uop, at consecutive tail positions in slot
     order.
   - One IQ entry for each non-`ILLEGAL` uop, in any free IQ slot.
   - One LSQ entry for each `LOAD`/`STORE`, at consecutive LSQ tail positions.
   - `ILLEGAL` uops get only a ROB entry, written `complete = 1, exc = 1`
     (cause ILLEGAL).
   - A `BR`/`JAL`/`JALR` ROB entry records `lsq_tail_snap` = the LSQ tail
     after this group's allocation.

**Recovery stall (Q1):** while `recovery_pending_q = 1`, RN does not
dispatch. The front end may keep fetching and decoding the correct path up to
the ID/RN register.

## 6. IQ / IS — Issue Queue, Wakeup & Select

**IQ entry fields [SPEC]:**

| Field | Width | Meaning |
|---|---|---|
| `v` | 1 | entry valid |
| `rob_idx` | 4 | owning ROB entry |
| `cls`, `aluop`, `funct3`, `mem_size`, `mem_signed` | — | copied from the uop |
| `src1_tag`, `src1_rdy` | 6, 1 | first source |
| `src2_tag`, `src2_rdy` | 6, 1 | second source |
| `dst_tag`, `wr` | 6, 1 | destination |
| `imm`, `pc` | 32, 32 | |
| `src_a_pc`, `src_b_imm` | 1, 1 | operand muxes |
| `pred_taken` | 1 | `Bxx` only |
| `lsq_idx` | 4 | `LOAD`/`STORE` only |

An entry whose source is unused, or is `x0`, has that `srcN_rdy = 1`.

**Age:** `age(e) = (rob_idx − rob_head) mod 16`; smaller is older.

**Ready to issue:**
- `ALU`, `BR`, `JALR`, `LOAD`: every used source ready.
- `STORE`: both `rs1` (base) and `rs2` (data) ready. A store issues once,
  carrying both address and data.
- `JAL`: always ready, since it has no sources.

**Pipe availability in cycle c:** pipe *p* may not be given an op if lane *p*
is claimed by a load picked in cycle c (§8). Each claimed lane removes exactly
one pipe.

**Select policy (oldest-ready, deterministic) [SPEC]:**
1. **P0** takes the oldest ready entry of any class, if P0 is available.
2. **P1, P2, P3**, in that order, each take the oldest remaining ready entry
   whose class is not `BR`/`JAL`/`JALR`, if that pipe is available.

There are no other resource constraints. Every pipe has a MUL (Δ DESIGN: no
MUL-in-ALU0 rule). A selected entry leaves the IQ at the end of cycle c; there
is no replay.

**Wakeup (back-to-back, Q4):** wakeup bus *p* (`wk_v[p]`, `wk_tag[p]`) is
driven in cycle c by one of two sources:
- The op selected onto pipe *p*, if it has `wr` and is `ALU`/`JAL`/`JALR`.
- The load picked onto lane *p* (§8).

At the end of cycle c, every IQ entry whose `srcN_tag` matches any `wk_tag`
sets `srcN_rdy`, and `rdy_q[wk_tag] ← 1`. A dependent therefore can be
selected in cycle c+1. Stores and `BR` never drive wakeup.

**IS/EX register:** `{v, the selected entry}` per pipe. Entries younger than a
same-cycle EX mispredict are cleared (§9).

## 7. EX — Execute (cycle c+1 for an op selected in cycle c)

**Operand read:**
- Operands are read combinationally from the PRF at the start of EX.
- The PRF is written at the end of the cycle in which a lane completes, so a
  producer selected in cycle c writes at the end of c+1. A consumer selected
  in c+1 reads in c+2 and sees the value.
- **No bypass network is needed.** IS → EX register separation provides the
  back-to-back timing.
- `p0` reads as 0.

**Per class on pipe *p*:**

| Class | EX action | Completion this cycle on port *p* |
|---|---|---|
| `ALU` | `result = ALU(aluop, A, B)`; `A = src_a_pc ? pc : rs1`; `B = src_b_imm ? imm : rs2` | lane *p* writes `PRF[dst_tag] ← result` if `wr`; ROB `complete` |
| `JAL` (P0) | `result = pc + 16` | lane 0 link write; ROB `complete`. `(pc + imm)[3:0] ≠ 0` → `exc` (misaligned target) **[BUG-005]** |
| `JALR` (P0) | `result = pc + 16`; `target = (rs1 + imm) & ~1` | lane 0 link write; ROB `complete`; **JALR redirect** `pc ← target`, clear `fetch_hold_q`. `target[3:0] ≠ 0` → `exc` (misaligned target) |
| `BR` (P0) | `taken = cond(funct3, rs1, rs2)`; `correct = taken ? pc + imm : pc + 16`; `mispredict = taken ≠ pred_taken` | ROB `complete`. If `mispredict`: **EX redirect + flush** (§9). `taken & (pc + imm)[3:0] ≠ 0` → `exc` |
| `LOAD` | `addr = rs1 + imm`; misaligned (half: `addr[0]`, word: `addr[1:0]`) → `fault` | normally no completion: write `addr` into LSQ entry, `addr_v ← 1`. If `fault`: ROB `complete, exc`, LSQ entry `fault ← 1` |
| `STORE` | `addr = rs1 + imm`, `data = rs2`; same misalignment rule | write `addr`, `data` into LSQ entry, `addr_v ← 1`; ROB `complete` (plus `exc` if misaligned) |

**Completion port *p* to the ROB:**
- Fields: `{v, rob_idx, exc, exc_cause, mispredict}`.
- **Pipe/lane exclusivity rule.** In any cycle, port *p* is driven by pipe
  *p*'s EX op **or** by the load in MEM on lane *p*, never both. Select
  guarantees this through the lane claim.

## 8. LSQ, Store Buffer & Memory (Q2b, Q2c, Q14–Q17; rewritten in v1.3, CHG-001)

**LSQ:** 16-entry circular queue, allocated at RN in program order, with
`lsq_head`/`lsq_tail` (4 bits plus a wrap bit). It holds loads and stores
**from dispatch until retirement only**. At retirement, a store moves to the
store buffer and its LSQ entry is freed in that same cycle (§10).

**LSQ entry fields [SPEC]:**

| Field | Width | Meaning |
|---|---|---|
| `v` | 1 | entry valid |
| `is_store` | 1 | |
| `rob_idx` | 4 | owning ROB entry |
| `addr_v` | 1 | address (and, for a store, data) is known |
| `addr` | 32 | |
| `size` | 2 | |
| `signed` | 1 | loads only |
| `data` | 32 | store data |
| `fault` | 1 | misaligned access |
| `picked` | 1 | load has been sent to MEM |

**Store buffer (SB) [CHG-001]:**
- `NSB` = 8 entries, a FIFO in program order, with `sb_head`/`sb_tail`.
- Each entry is `{v, addr, size, data}`.
- Retirement writes at the tail: up to 4 stores per cycle, limited by the
  entries free at the start of the cycle (§10).
- Every SB entry is architecturally committed: it is never flushed, and it
  still drains after a halt.

**Order:** every SB entry is older than every LSQ entry. Within the SB,
"older" means closer to `sb_head`; within the LSQ, closer to `lsq_head`.

**Overlap [BUG-007]:** byte ranges `[addr mod DMEM_BYTES, + 2^size)`
intersect, so aliasing addresses count as overlapping. **Exact match:** same
full 32-bit `addr` and same `size`.

**Drain (cycle c chooses, c+1 writes):**
- In cycle c the SB chooses `d = min(NMPORT, #valid SB entries as registered
  at the start of c, excluding entries already draining in c)` **[BUG-002
  carried over]**.
- It drains the `d` oldest of them in cycle c+1 on ports M0..M(d−1). Each
  writes DMEM at the end of c+1 (byte-enabled by `size`), and its SB entry is
  freed at the end of c+1.
- **Priority:** drains take ports before loads.

**Load pick (cycle c, the lane claim):**
- **Load ports:** `NMPORT − d` ports remain for loads.
- **Eligible load L:** `v & !is_store & !picked & !fault`, and L's address is
  known. The address may be registered, or come from L's EX this same cycle
  (bypass).
- **Older-store rule:** **every older LSQ store has `addr_v` registered.**
  Among all older non-faulted stores that overlap L, in the SB *and* the
  LSQ, including SB entries draining in c+1:
  - none → **read DMEM**;
  - the youngest one is an exact match → **forward** its `data`;
  - the youngest one is not an exact match → **not eligible**. The load waits
    until that store has drained (Q15).
- **Picking:** the oldest eligible loads, up to the free load ports.
- **Ports and lanes [SPEC]:** the *i*-th picked load (*i* = 0 for the
  oldest) uses port M(d+i) and claims **lane 3−i**. With 4 picks every lane
  is claimed, and no op is selected that cycle.
- **Set `picked`** at the end of cycle c **[BUG-001]**.
- **Claim:** a picked load drives `wk_v`/`wk_tag` on its lane in cycle c, and
  that lane's pipe is unavailable to select in cycle c (§6).

**MEM (cycle c+1):**
- Read DMEM combinationally at `addr`, or take the forwarded data.
- Extract the byte/half/word and sign- or zero-extend.
- Drive the claimed lane: `PRF[dst] ← value`, ROB `complete`.

The load's `dst_tag` comes from the ROB entry (`new_ptag`) or a copy in the
LSQ; that choice is the designer's.

**Faulted stores** set `addr_v = 1, fault = 1` and are ignored by overlap
checks. They never reach the SB, because the core halts when one reaches
retire.

**DMEM:**
- Byte array `DMEM_BYTES`, little-endian, indexed by `addr % DMEM_BYTES`.
- `NMPORT` = 4 ports. Combinational read, synchronous byte-enabled write.
- **Same-cycle read/write of the same bytes cannot occur.** A load
  overlapping a draining SB entry is either forwarded or not picked.
- **Same-cycle write/write to the same bytes:** drains on lower-numbered
  ports belong to older stores, so the youngest one wins. Equivalently, apply
  drains in port order M0, M1, ….

**Timing:**
- Load selected c → AGU c+1 → picked at the earliest in c+1 → MEM c+2 → PRF
  written at the end of c+2.
- The earliest dependent select is c+2: **2-cycle load-use**, as in QUADRA
  (Q17).
- Store retired in r → in the SB at the end of r → chosen in r+1 → in DMEM at
  the end of r+2.

## 9. Branch resolution, flush & recovery (Q1, Q12, Q13)

**At resolve (P0, cycle e) with `mispredict = 1`, if the branch is not
itself being flushed:**
1. **EX redirect:** `pc_q ← correct` at the end of e. Clear IF/ID, ID/RN and
   `fetch_hold_q`. Block RN dispatch in cycle e.
2. **Flush everything younger than the branch** (`age > age(branch)`):
   - ROB: `rob_tail ← branch_idx + 1`.
   - IQ: clear entries.
   - IS/EX registers (being written this cycle): clear.
   - EX completions in cycle e and MEM completions in cycle e: ignored.
   - Loads picked in cycle e: dropped.
   - LSQ: `lsq_tail ← lsq_tail_snap` of the branch. The store buffer is never flushed, since it holds only retired stores.

   Younger ops may still write the PRF or set `rdy_q` this cycle. That is
   harmless: their tags are reclaimed by the rebuild in step 4, and `rdy_q`
   is cleared again on reallocation.
3. **Pend the recovery:** set `recovery_pending_q ← 1` and record
   `pending_rob_idx ← branch_idx`. Only P0 resolves branches, so at most one
   resolves per cycle. A mispredict is acted on only if its branch is older
   than any already-pending one. A younger one has already been flushed and
   is ignored.
4. **When the pending branch retires (cycle r):**
   - `spec_rat ← arch_rat_next`. That is `arch_rat` *including* this cycle's
     retirements, which can only be older than the branch.
   - `free_q ← ~(set of tags in arch_rat_next)`, with `p0` excluded.
   - `rdy_q ← all ones`.
   - `recovery_pending_q ← 0`.

   RN may dispatch from cycle r+1. At that point the ROB, IQ and LSQ are
   empty, and the store buffer may still hold retired stores that are
   draining.

**Penalty:** a mispredicted branch at the ROB head resolves in e, retires in
e+1, and RN is free in e+2. The refetched group reaches RN in e+3 at the
earliest, so the deferred RAT copy adds no bubble in that case. ID-predicted
redirects (`JAL`, backward `Bxx`) cost 1 squashed fetch group.

## 10. ROB & RT — Retire

**ROB:** 16-entry circular queue with `rob_head`/`rob_tail` (4 bits plus a
wrap bit).

**Entry fields [SPEC]:**

| Field | Width | Meaning |
|---|---|---|
| `v` | 1 | entry valid |
| `complete` | 1 | |
| `pc` | 32 | |
| `rd` | 5 | architectural destination |
| `wr` | 1 | |
| `new_ptag` | 6 | |
| `old_ptag` | 6 | |
| `is_store` | 1 | |
| `is_load` | 1 | |
| `lsq_idx` | 4 | |
| `is_br` | 1 | |
| `mispredict` | 1 | |
| `exc` | 1 | |
| `exc_cause` | 2 | 0 = ILLEGAL, 1 = MISALIGNED_ADDR, 2 = MISALIGNED_TARGET |
| `lsq_tail_snap` | 5 | |

**Retire (per cycle, Q10):** take the longest prefix of entries starting at
`rob_head` such that every entry is `v & complete & !exc`. Stop after:
- 4 entries;
- the store count reaching the store buffer's free entries, as registered at
  the start of the cycle (`NSB - sb_count`). A store that doesn't fit waits
  **[CHG-001]**. The old "at most 2 stores" cap is removed;
- an entry with `mispredict = 1` (it retires, and triggers §9 step 4).

For each retiring entry:
- If `wr`: `arch_rat[rd] ← new_ptag` (the last one wins within a cycle) and
  `free_q[old_ptag] ← 1`. The free is skipped in a recovery cycle, because
  the rebuild subsumes it.
- If store: copy `{addr, size, data}` from its LSQ entry into the store-buffer
  tail **[CHG-001]**.
- `lsq_head` advances by the number of retiring loads and stores. These are
  always the oldest LSQ entries, because both the LSQ and retirement are in
  program order **[CHG-001]**.

**Exception at the head (Q20):**
- If the first non-retired entry in the window is `v & complete & exc`, the
  entries before it retire normally and it does not.
- `halted_q ← 1`, `halt_cause ← exc_cause`, `halt_pc ← pc`.
- After that, nothing fetches, dispatches, issues, picks or retires.
  Store-buffer entries still drain.

## 11. Exceptions & halt

**Causes:**
- ILLEGAL (§4)
- MISALIGNED_ADDR (§7, loads and stores)
- MISALIGNED_TARGET (§7: a `JAL` [BUG-005, BUG-010], `JALR`, or taken `Bxx` target not 16-byte aligned)

A faulting instruction only flags its ROB entry. Nothing is checked until it
reaches the head (DESIGN §6). There is no trap handler: reaching the head
halts the core with `halted_error = 1`.

**Normal program end is not a hardware halt (Q19):** a kernel stores
`DONE_VALUE` to `0x1F8` and spins on `BEQ x0, x0, self`. That branch is
backward, so it is predicted taken and never mispredicts. The testbench
watches DMEM. Because of the store-buffer drain (§8), the `DONE` store is visible in DMEM 1+
cycles after it retires.

## 12. Reset state (Q21)

- `pc_q = RESET_PC`.
- All `valid` bits, `fetch_hold_q`, `recovery_pending_q` and `halted_q` are 0.
- `spec_rat[i] = arch_rat[i] = p_i` for i = 0..31.
- `free_q` = p32..p63 set.
- `rdy_q` = all ones.
- PRF all zero.
- ROB, IQ and LSQ empty, with head = tail = 0.

## 13. Top-level interface (`quadra_ultra_top`)

**Parameters:** `IMEM_BYTES`, `DMEM_BYTES`, `IMEM_INIT_FILE`,
`DMEM_INIT_FILE` (`$readmemh`, byte-wide, `""` = none).

IMEM and DMEM are arrays inside the top, named `imem` and `dmem`, so
testbenches can preload and inspect them as in QUADRA.

| Port | Dir | Width | Meaning |
|---|---|---|---|
| `clk`, `rst_n` | in | 1 | |
| `halted_error` | out | 1 | §10 |
| `halt_cause` | out | 2 | |
| `halt_pc` | out | 32 | |
| `rt_valid` | out | 4 | retire trace, slot *k* = *k*-th retirement this cycle in program order |
| `rt_pc[4]` | out | 32 | |
| `rt_wr` | out | `[3:0]` packed, bit *k* = slot *k* **[BUG-003]** | |
| `rt_rd[4]` | out | 5 | |
| `rt_wdata[4]` | out | 32 | value written to `rd` (`PRF[new_ptag]`) |
| `rt_st` | out | `[3:0]` packed, bit *k* = slot *k* **[BUG-003]** | |
| `rt_st_addr[4]` | out | 32 | |
| `rt_st_data[4]` | out | 32 | |
| `rt_st_size[4]` | out | 2 | |
| `dbg_arch_reg[32]` | out | 32 | `PRF[arch_rat[i]]`, combinational |
| `dbg_cycle`, `dbg_instret` | out | 64 | performance counters; `instret` counts retired uops (NOPs not counted) |
| `dbg_rob_count`, `dbg_iq_count`, `dbg_lsq_count`, `dbg_free_count`, `dbg_sb_count` | out | 5, 5, 5, 7, 4 | occupancy, for backpressure coverage (`dbg_sb_count` is new in **[CHG-001]**) |
| `dbg_recovery_pending`, `dbg_fetch_hold` | out | 1 | |

**Internal module partition: recommended, not binding.** The designer may
choose it: `ifu`, `idu`, `rename`, `rob`, `iq`, `exu ×4`, `lsq`, `prf`. The
binding parts are the top-level ports above and the observable behaviour this
spec defines.

## 14. Verification hooks (for the Verification agent)

**Golden model:**
- An in-order RV32I+MUL ISS that understands the group format (NOPs skipped,
  link = PC+16).
- Compare `rt_*` **retire by retire**: PC, rd/value, store address/data/size,
  in order.
- This is the main OoO correctness check: any renaming, flush or forwarding
  bug shows up as a retire-trace divergence.

**End of run:**
- Compare `dbg_arch_reg` and every touched DMEM byte against the ISS.
- Phase 3 also compares against QUADRA and `riscv-simple-sv` (handoff §5).

**Required directed coverage:**
- intra-group RAW, WAW and WAR;
- back-to-back ALU chains (1/cycle);
- load-use at exactly 2 cycles;
- MUL on every pipe;
- each forwarding case: none, exact, and inexact-wait;
- store drain racing a load;
- **[CHG-001] store buffer:**
  - forwarding from the store buffer, both exact and inexact-wait;
  - a load overlapping both a store-buffer entry and a younger LSQ store
    (the youngest one decides);
  - a store-buffer-full retire stall;
  - 4 drains in one cycle;
  - 4 loads picked in one cycle (all 4 lanes claimed, nothing selected);
  - a mix of drains and loads on the 4 ports;
- mispredict with in-flight younger loads and stores and with an older
  pending store;
- nested mispredict (older resolves after younger);
- JAL, and JALR fetch-hold;
- full ROB **[BUG-006]**, and an LSQ high-water mark: LSQ-full is no longer separately reachable, because NLSQ = NROB = 16 and every LSQ entry owns a ROB entry, so assert `lsq ≤ rob` **[BUG-009]**. IQ-full and free-list-full can never be the binding stall: every IQ entry needs a ROB entry, and the free list never drops below 64 − 32 − 16 = 16. Instead, assert a high IQ-occupancy watermark and the invariant `free ≥ 16`;
- each exception cause at the head with younger work in flight.

## 15. Changes vs. DESIGN.md (summary)

| DESIGN.md | This spec | Source |
|---|---|---|
| ALU0 (+MUL), ALU1, MEM0, MEM1 | 4 identical ALU+MUL pipes; AGU on any pipe; branches on P0 | Q2, Q2d |
| MUL only in ALU0 | MUL on all 4 pipes | Q2 |
| arch→spec RAT copy at misprediction | squash at resolve, copy at branch retire | Q1 |
| stores write at retirement | stores move to an 8-entry store buffer at retire, then drain to DMEM, up to 4 per cycle | Q10 + CHG-001 |
| 2 memory ports, LSQ 8 | 4 memory ports (as QUADRA), LSQ 16 | CHG-001 |
| free list unspecified | bit vector, rebuilt from arch RAT on recovery | Q12 |
| NOPs as instructions | dropped at decode, as is FENCE | Q6, Q18 |

## 16. Notes added in v1.2

- **[BUG-008] Non-NOP slots behind a slot-0 branch.** These are younger than
  the branch. If the branch mispredicts, they are flushed and never fault.
  Otherwise the first such slot halts the core with ILLEGAL when it reaches
  the ROB head. Whether that halt happens therefore depends on the static
  prediction, which is intended.
