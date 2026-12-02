# Phase 1 — Open Questions (DESIGN.md → SPEC.md)

Every gap must be closed by a CEO decision before `SPEC.md` freezes.
Status: `OPEN` or `DECIDED (date): <answer>`.

## A. Core microarchitecture (round 1)

**Q1. When is a misprediction recovered?** `DECIDED (2026-12-02): Squash at resolve, copy at retire. When a mispredict resolves, younger ROB/IQ/LSQ entries are flushed and fetch is redirected right away. Rename/dispatch of the correct path stalls until the branch retires; then the architectural RAT is bulk-copied into the speculative RAT. This corrects the claim in DESIGN.md §2 and §4.`

`DESIGN.md` §2 says the architectural RAT is "always a safe restore point."
That's only true once the branch itself has retired. When the branch
*resolves* in Execute, older un-retired instructions may already have renamed.
Their mappings are in the speculative RAT but not yet in the architectural RAT,
so restoring arch→spec at resolve time would lose them. This is a correctness
bug in the design as written. The options are:

- recover at retire;
- per-branch RAT checkpoints;
- squash and redirect at resolve, then hold rename until the branch retires
  and do the bulk copy then.

**Q2. Execution-unit mix.** `DECIDED (2026-12-02): Same EX as QUADRA static (DESIGN_STATIC.md §1/§3): 4 identical ALUs, each with a 1-cycle MUL. Overrides DESIGN.md's ALU0/ALU1/MEM0/MEM1 split and its MUL-in-ALU0-only constraint. There is no MUL resource constraint in select. Memory-port count and branch placement are follow-ups (Q2b, Q2c).`

`DESIGN.md` implies 4 units: ALU0 (+MUL), ALU1, MEM0 and MEM1. Two questions
follow:

- Where do branches and JAL/JALR execute?
- Is 2 ALUs enough, when QUADRA static had 4?

**Q3. MUL latency.** `DECIDED (2026-12-02): 1 cycle, combinational, same as QUADRA.`

QUADRA assumed a 1-cycle combinational MUL. A multi-cycle MUL changes CDB and
wakeup timing.

**Q4. Wakeup/select timing.** `DECIDED (2026-12-02): Back-to-back. A tag is broadcast when its producer is selected, so a dependent 1-cycle op issues on the next cycle via the bypass network.`

The choice is between back-to-back issue of dependent single-cycle ops and a
1-cycle bubble between them.

**Q2b. Data-memory ports.** `DECIDED (2026-12-02): 2 generic R/W ports, as DESIGN.md §5. All 4 pipes can compute addresses; the LSQ sends at most 2 memory accesses per cycle.`

**Q2c. Write/CDB lane sharing with loads.** `DECIDED (2026-12-02): The LSQ claims lanes first. It announces next cycle's load completions one cycle ahead, and select leaves those lanes free. The core stays at 4 write ports and 4 CDB lanes.`

**Q2d. Where branches/jumps execute.** `DEFAULT (spec agent, override if wanted): a branch/jump is always alone in its group, so it issues on pipe P0, which has a dedicated target adder. P0's ALU does the compare or the link computation.`

## B. Front end / dispatch (round 2)

**Q5. Fetch-group format.** `DECIDED (2026-12-02): Reuse QUADRA static's group format. Groups are 16-byte aligned. A branch/jump sits in slot 0 with slots 1–3 NOP. Branch targets are 16-byte aligned. The JAL/JALR link value is PC+16. See reference/QUADRA_STATIC_SPEC.md.`

Reuse QUADRA static's group format?

- 16-byte aligned groups
- branch in slot 0, slots 1–3 NOP
- branch targets 16-byte aligned
- JAL/JALR link = PC+16

**Q6. NOP padding.** `DECIDED (2026-12-02): The canonical NOP (0x00000013) is dropped at decode. It takes no ROB/IQ/LSQ entry and no physical register.`

Are NOP padding slots dropped at decode, so they take no ROB/IQ entries?

**Q7. Dispatch stall policy.** `DECIDED (2026-12-02): All-or-nothing. A decoded group dispatches only when the ROB, IQ, LSQ and free list all have room for every instruction in it; otherwise it waits.`

Is a group dispatched all-or-nothing when the ROB, IQ, LSQ or free list
lacks room for the whole group?

**Q8. Front-end pipeline depth and buffering.** `DECIDED (2026-12-02): IF → ID → RN, in order, with no fetch queue. ID drops NOPs; RN does rename and dispatch. A dispatch stall freezes all three stages. The backend is IS (wakeup/select) → EX → CDB, then in-order RT.`

How many stages are there between Fetch and Dispatch, and is there a fetch
queue?

**Q9. Branch prediction details.** `DECIDED (2026-12-02): JAL redirects fetch from ID (always taken, never mispredicted). Backward Bxx is predicted taken at ID; forward Bxx is predicted not-taken. JALR stalls fetch until it resolves in EX. Only Bxx can mispredict.`

- JAL: redirect at decode (always taken)?
- JALR: target unknown at decode, so stall fetch or predict fall-through?
- Forward branches: predicted not-taken?

## C. Backend details (round 3)

**Q10. ROB entry fields.** `DECIDED (2026-12-02): Up to 4 in-order retirements per cycle, at most 2 of them stores. Retirement stops at an incomplete entry or a 3rd store. A retiring store takes priority on the memory ports over load execution. SPEC refinement (2026-12-02): a retiring store is marked committed in the LSQ and drains to DMEM from the next cycle on, with priority over loads. Same-cycle port claims at retire would conflict with Q2c's one-cycle-ahead lane claim. CEO accepted at the freeze (2026-12-02).`

Also: retire width (up to 4 per cycle?).

**Q11. IQ entry fields.** `DELEGATED to SPEC.md (spec agent). Fields follow from Q1–Q10.`

Also: how the age order is kept (collapsing queue vs. age matrix).

**Q12. Free list.** `DERIVED from Q1 (2026-12-02): recovery happens when the mispredicted branch retires. At that point every younger entry is flushed and every older entry has retired, so the ROB, IQ and LSQ are empty. The free list is rebuilt as all physical registers not mapped by the architectural RAT. SPEC.md makes it a 64-bit bit-vector, allocated lowest-free-first at RN and freed at retire. SPEC.md §9 notes that the LSQ may still hold committed, not-yet-drained stores at recovery.`

- What structure does it use?
- Is it rebuilt from the architectural RAT on recovery, or are flushed tags
  walked back?

**Q13. Recovery-path cycle cost.** `DERIVED from Q1 (2026-12-02): flush and redirect take 1 cycle at resolve. RN stalls until the branch retires. On the retire cycle the RAT copy and free-list rebuild happen; RN resumes the next cycle. Exact cycle diagram is in SPEC.md.`

Is the flush plus RAT copy modelled as 1 cycle? How many bubbles does it add?

## D. Memory / LSQ (round 4)

**Q14. LSQ entry fields and allocation.** `DELEGATED to SPEC.md (spec agent). Allocated at RN in program order, freed at retire. Fields follow from Q15–Q17.`

Is the LSQ allocated at dispatch, in program order?

**Q15. Store→load forwarding match rule.** `DECIDED (2026-12-02): Exact match only. Forward when address and size match exactly and the store data is ready. Any other overlap with an older in-flight store makes the load wait until that store retires.`

How are size mismatches and partial overlaps (SB/SH vs. LW) handled? Forward
only on an exact address+size match and stall otherwise?

**Q16. Memory-port arbitration.** `DECIDED via Q10 (2026-12-02): stores retiring this cycle take ports first (at most 2); loads use whatever ports remain.`

Load execution and store commit-at-retire both use the 2 generic ports. Who
wins when they collide? What is the maximum number of stores retired per
cycle?

**Q17. Data-memory timing, sizes and alignment.** `DECIDED (2026-12-02): Reuse QUADRA's memory model: Harvard memories, combinational read, synchronous write, QUADRA's sizes. Load: AGU in EX, then LSQ check plus memory read the next cycle, so the result is ready 2 cycles after issue.`

Reuse QUADRA's combinational read and Harvard memories? Is misaligned access
an exception or undefined?

## E. Misc (round 5)

**Q18. ISA scope.** `DECIDED (2026-12-02): RV32I plus MUL, as in QUADRA. No CSRs; no ECALL/EBREAK semantics; FENCE decodes as a NOP.`

RV32I plus MUL only (as in QUADRA)? What about FENCE, ECALL, EBREAK and CSRs?

**Q19. Halt / end-of-program convention.** `DECIDED (2026-12-02): QUADRA's convention: store DONE to 0x1F8, then spin on BEQ x0,x0,self.`

What tells the testbench the program has finished?

**Q20. Exception set.** `DECIDED (2026-12-02): Illegal opcodes and misaligned accesses flag the ROB entry. When a flagged entry reaches retire, the core stops and raises an error status for the testbench. There is no trap handler.`

Which exceptions are specified (illegal instruction, misaligned access)? What
happens on retirement of a faulting instruction, given there's no trap
handler?

**Q21. Reset state.** `DECIDED (2026-12-02): PC=0; RAT identity (x_i→p_i) in both speculative and architectural RATs; free list = p32–p63; PRF zeroed; all queues empty.`

- Initial RAT identity mapping (arch r_i → phys p_i)?
- Free list = p32..p63?
- PC = 0?
