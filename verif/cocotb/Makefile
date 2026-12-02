# QUADRA Ultra cocotb Makefile (Verilator 5.020, cocotb 1.9.2).
#
#   make                         # MODULE=test_directed against the stub
#   make RTL_DIR=/path/to/rtl    # against real RTL: compiles $(RTL_DIR)/*.sv,
#                                # every *pkg*.sv first, no file names hardcoded
#   make MODULE=test_random RAND_SEEDS=200
#   make MODULE=test_perf RTL_DIR=...      # cycle-count assertions (skipped on stub)
#   make regress RTL_DIR=...     # test_directed, test_random, test_bench, test_perf
#   make ... TESTCASE=t_nested_mispredict  # single test
#   make ... VERILATOR_TRACE=1   # FST/VCD waves (rm -rf sim_build when toggling)
#
# The repo path contains " - ", which breaks Make: mirror verif/ (and rtl/)
# to a space-free directory first (see VERIFICATION_PLAN.md).

TOPLEVEL_LANG ?= verilog
SIM           ?= verilator
TOPLEVEL      := quadra_ultra_top
MODULE        ?= test_directed
RTL_DIR       ?=

ifeq ($(strip $(RTL_DIR)),)
  VERILOG_SOURCES := $(abspath ../stub/quadra_ultra_top.sv)
  export QV_STUB := 1
else
  RTL_PKG   := $(sort $(wildcard $(RTL_DIR)/*pkg*.sv))
  RTL_OTHER := $(filter-out $(RTL_PKG),$(sort $(wildcard $(RTL_DIR)/*.sv)))
  VERILOG_SOURCES := $(RTL_PKG) $(RTL_OTHER)
  export QV_STUB := 0
endif

EXTRA_ARGS += -Wno-fatal -Wno-WIDTH -Wno-UNUSED -Wno-UNOPTFLAT -Wno-DECLFILENAME
ifeq ($(VERILATOR_TRACE),1)
  EXTRA_ARGS += --trace-fst --trace-structs
endif

export PYTHONPATH := $(CURDIR):$(abspath ..):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

REGRESS_MODULES = test_directed test_random test_bench test_perf

.PHONY: regress
regress:
	@rc=0; for m in $(REGRESS_MODULES); do \
		echo "=== $$m ==="; \
		$(MAKE) --no-print-directory MODULE=$$m sim || rc=1; \
		cp -f results.xml results_$$m.xml 2>/dev/null || true; \
	done; exit $$rc
