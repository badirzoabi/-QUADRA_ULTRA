#!/bin/bash
# Phase 3 three-way benchmark: QUADRA Ultra vs QUADRA (static VLIW) vs riscv-simple-sv.
# Run from WSL. It mirrors both repos to space-free paths, so the OneDrive " - " path never reaches Make.
set -e
WIN='/mnt/c/Users/Bader/OneDrive - Technion/Desktop/Technion'
U=~/qultra_build; Q=~/qproj_build
source ~/cocotb_venv/bin/activate

# --- fresh mirrors
rm -rf "$U/verif" "$U/rtl"; mkdir -p "$U"; cp -r "$WIN/PROJECT_B_ULTRA/verif" "$WIN/PROJECT_B_ULTRA/rtl" "$U/"
for d in rtl verif packer; do rm -rf "$Q/$d"; cp -r "$WIN/PROJECT_B/$d" "$Q/"; done
mkdir -p "$Q/baseline"; rm -rf "$Q/baseline/riscv-simple-sv"; cp -r "$WIN/PROJECT_B/baseline/riscv-simple-sv" "$Q/baseline/"
export QUADRA_SRC="$Q"

# --- baseline binary (QUADRA's build script)
bash "$Q/verif/bench/build_baseline.sh" > "$U/baseline_build.log" 2>&1

# --- QUADRA (static) on its own RTL
( cd "$Q/verif/cocotb" && rm -rf sim_build && \
  SRC="$Q/rtl"; AD="$Q/verif/adapter"; \
  make MODULE=test_quadra_benchmarks TOPLEVEL=quadra_top_adapter \
    VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_wb.sv $AD/quadra_top_adapter.sv" \
    sim ) > "$U/quadra_bench.log" 2>&1

# --- QUADRA Ultra on its RTL
( cd "$U/verif/cocotb" && rm -rf sim_build && make MODULE=test_xcore RTL_DIR="$U/rtl" sim ) > "$U/ultra_bench.log" 2>&1

grep -E "TESTS=" "$U/quadra_bench.log" "$U/ultra_bench.log"
cd "$U/verif/scripts" && python3 xcore_compare.py "$U/ultra_bench.log" "$U/quadra_bench.log" --md "$U/xcore_results.md"
