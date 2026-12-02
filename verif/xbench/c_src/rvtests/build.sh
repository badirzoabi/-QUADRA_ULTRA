#!/bin/bash
# Compile Set C (see ../../RVTESTS_PLAN.md). Run in WSL from this directory.
# Output: <bench>/out/{bench.s,mem.s}, pinned in the repo.
set -e
CFLAGS="-S -O1 -march=rv32im -mabi=ilp32 -ffreestanding -msmall-data-limit=0 -fno-asynchronous-unwind-tables -Istub"
for b in qsort rsort towers multiply; do
  mkdir -p "$b/out"
  riscv64-unknown-elf-gcc $CFLAGS -I"$b" "$b/bench.c" -o "$b/out/bench.s"
  riscv64-unknown-elf-gcc $CFLAGS support/mem.c -o "$b/out/mem.s"
done
riscv64-unknown-elf-gcc --version | head -1
