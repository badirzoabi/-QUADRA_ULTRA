#!/bin/bash
# Reproduces the pinned GCC output in ../c_loop_kernels.py (run in WSL from this directory).
set -e
for f in vvadd dot fir matmul; do
  riscv64-unknown-elf-gcc -S -O1 -march=rv32im -mabi=ilp32 -fno-asynchronous-unwind-tables "$f.c" -o "$f.s"
done
