#!/bin/bash
# Phase 3, second set: compiled-C loop kernels on all three cores.
# Run from WSL. It reuses the mirrors and the baseline binary built by run_xcore.sh. Run that once first.
set -e
WIN='/mnt/c/Users/Bader/OneDrive - Technion/Desktop/Technion'
U=~/qultra_build; Q=~/qproj_build
source ~/cocotb_venv/bin/activate
export QUADRA_SRC="$Q"
rm -rf "$U/verif" "$U/rtl"; cp -r "$WIN/PROJECT_B_ULTRA/verif" "$WIN/PROJECT_B_ULTRA/rtl" "$U/"

# QUADRA: copy the runner + kernel module into the *mirror* (PROJECT_B is not touched)
cp "$U/verif/xbench/test_quadra_loop.py" "$U/verif/xbench/c_loop_kernels.py" "$Q/verif/cocotb/"
( cd "$Q/verif/cocotb" && rm -rf sim_build && \
  SRC="$Q/rtl"; AD="$Q/verif/adapter"; \
  make MODULE=test_quadra_loop TOPLEVEL=quadra_top_adapter \
    VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_wb.sv $AD/quadra_top_adapter.sv" \
    sim ) > "$U/quadra_loop.log" 2>&1 || true

# Ultra
( cd "$U/verif/cocotb" && rm -rf sim_build && XCORE_SET=loop make MODULE=test_xcore RTL_DIR="$U/rtl" sim ) > "$U/ultra_loop.log" 2>&1 || true

grep -oE "TESTS=[0-9]+ PASS=[0-9]+ FAIL=[0-9]+" "$U/quadra_loop.log" "$U/ultra_loop.log"
cd "$U/verif/scripts" && python3 xcore_compare.py "$U/ultra_loop.log" "$U/quadra_loop.log" --md "$U/xcore_loop_results.md"
