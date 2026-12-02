# Private smoke test. Run from a space-free mirror (see IMPLEMENTATION_NOTES.md).
SIM ?= verilator
TOPLEVEL_LANG = verilog
RTL = ..
VERILOG_SOURCES = $(RTL)/quadra_ultra_pkg.sv $(RTL)/quadra_ultra_decode.sv $(RTL)/quadra_ultra_frontend.sv \
  $(RTL)/quadra_ultra_rename.sv $(RTL)/quadra_ultra_rob.sv $(RTL)/quadra_ultra_iq.sv $(RTL)/quadra_ultra_exu.sv \
  $(RTL)/quadra_ultra_lsq.sv $(RTL)/quadra_ultra_prf.sv $(RTL)/quadra_ultra_top.sv
TOPLEVEL = quadra_ultra_top
MODULE = test_smoke
EXTRA_ARGS += --public-flat-rw -Wno-fatal
ifeq ($(VERILATOR_TRACE),1)
EXTRA_ARGS += --trace --trace-structs
endif
include $(shell cocotb-config --makefiles)/Makefile.sim
