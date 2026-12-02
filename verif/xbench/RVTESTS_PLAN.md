# Set C — riscv-tests compiled C programs: plan, fixed before any run (2026-12-02)

This file was written and logged **before** any Set C result existed. It
must not be changed after results come in. Any deviation gets recorded as a
dated addendum at the bottom.

## Selection rule (CEO request: "C compiled code, kind of large, 3–4 tests")

**Source:** `riscv-software-src/riscv-tests`, `benchmarks/` (BSD-3-Clause;
the same suite `median` came from), commit
`fbf2e99730936310d54ed356467d2178d05d3328`.

**Rule:** take every scalar, single-core, integer benchmark not already in
Sets A/B. Excluded, with reason:

| Benchmark | Reason for exclusion |
|---|---|
| `mm`, `spmv` | floating point; neither core has FP |
| `vec-*` | vector ISA |
| `mt-*` | multi-core |
| `pmp` | privilege-mode test |
| `dhrystone` | needs libc (string functions, printf) and DIV; neither core has DIV |
| `memcpy` | libc routine |
| `median`, `vvadd` | already in Sets A/B |

**Result: exactly 4 programs**, and all 4 are reported whatever the outcome:
`qsort`, `rsort`, `towers`, `multiply`.

## Inputs (fixed)

| Program | Input |
|---|---|
| multiply | the suite's dataset, all 100 elements (default) |
| towers | 7 discs (the suite's `NUM_DISCS` default) |
| qsort | the first 512 of the suite's 2048-element dataset |
| rsort | the first 512 of the suite's 2048-element dataset |

**Reason for the 512 cap:** the Ultra ISS reference has a 200,000-retirement
limit (`iss.run_program`). The full 2048-element sort would exceed it on
qsort. The reference output for the truncated input is `sorted()` of the
same 512 values.

## Build (fixed)

- Each benchmark's own `main()` and verify step are compiled unmodified,
  except that `main` is renamed so a driver can call it.
- A minimal `util.h` stub supplies `setStats` (no-op) and `verify`, with the
  suite's return semantics (0 = pass).
- `memcpy`/`memset` are copied verbatim from the suite's
  `common/syscalls.c`; rsort references `memcpy`.
- **Compiler:** `riscv64-unknown-elf-gcc 13.2.0 -S -O1 -march=rv32im
  -mabi=ilp32 -ffreestanding -msmall-data-limit=0`.
- The generated assembly is pinned. A mini-linker places global data at
  fixed DMEM addresses, identical on all 3 cores, and resolves
  `%hi`/`%lo`/`la`/`call`/`tail`. **No instruction is hand-edited, reordered
  or unrolled.**

## Measurement (fixed, same as Sets A/B)

- **Cycles:** reset release until `DMEM[DONE] == 1`. The timed region is the
  whole of `main()`, including its verify loop.
- **Pass criteria:**
  - `main()` returns 0, and that value is stored to `RESULT`;
  - the sorted output array matches the reference (sorts);
  - Ultra's retires match the ISS one by one;
  - the full-state diff across all 3 cores (32 registers plus result
    addresses) is identical, except the layout-dependent `ra`.
- **Reporting:** all 4 programs, all 3 cores, Ultra/QUADRA and
  Ultra/baseline ratios, and the geometric mean of Ultra/QUADRA across the 4.
  Losses are reported the same way as wins.

## Addenda
(none yet)
