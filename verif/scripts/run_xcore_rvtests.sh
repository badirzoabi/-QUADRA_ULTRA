#!/bin/bash
# Phase 3, Set C (pre-registered in verif/xbench/RVTESTS_PLAN.md): riscv-tests qsort/rsort/towers/multiply
# on baseline, QUADRA and Ultra. Run from WSL, after run_xcore.sh has built the mirrors and the baseline binary once.
set -e
WIN='/mnt/c/Users/Bader/OneDrive - Technion/Desktop/Technion'
U=~/qultra_build; Q=~/qproj_build
source ~/cocotb_venv/bin/activate
export QUADRA_SRC="$Q"
rm -rf "$U/verif" "$U/rtl"; cp -r "$WIN/PROJECT_B_ULTRA/verif" "$WIN/PROJECT_B_ULTRA/rtl" "$U/"

# QUADRA: the runner goes into the *mirror* only; kernel modules come from Ultra's xbench via PYTHONPATH
cp "$U/verif/xbench/test_quadra_loop.py" "$Q/verif/cocotb/"
( cd "$Q/verif/cocotb" && rm -rf sim_build && export XB_SET=rvtests PYTHONPATH="$U/verif/xbench:$PYTHONPATH" && \
  SRC="$Q/rtl"; AD="$Q/verif/adapter"; \
  make MODULE=test_quadra_loop TOPLEVEL=quadra_top_adapter \
    VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_wb.sv $AD/quadra_top_adapter.sv" \
    sim ) > "$U/quadra_rv.log" 2>&1 || true

# Ultra
( cd "$U/verif/cocotb" && rm -rf sim_build && XCORE_SET=rvtests make MODULE=test_xcore RTL_DIR="$U/rtl" sim ) > "$U/ultra_rv.log" 2>&1 || true

grep -oE "TESTS=[0-9]+ PASS=[0-9]+ FAIL=[0-9]+" "$U/quadra_rv.log" "$U/ultra_rv.log"
grep -E "FAIL|Error|assert" "$U/quadra_rv.log" "$U/ultra_rv.log" | head -10 || true
cd "$U/verif/scripts" && python3 xcore_compare.py "$U/ultra_rv.log" "$U/quadra_rv.log" --md "$U/xcore_rv_results.md"
