"""Diagnostic only: per-cycle pipeline trace of one QUADRA kernel on Ultra (XTRACE_KERNEL env, default vector_add)."""
import os
import cocotb
from cocotb.triggers import ReadOnly, RisingEdge
import test_xcore as X
from tb import QuadraTB, build


async def _trace(dut, out):
    while int(dut.rst_n.value) != 0:
        await RisingEdge(dut.clk)
    while int(dut.rst_n.value) == 0:
        await RisingEdge(dut.clk)
    c = 0
    while c < 70:
        await ReadOnly()
        v = int(dut.rt_valid.value)
        n = bin(v).count("1")
        st = int(dut.rt_st.value) & v
        pcs = [hex(int(dut.rt_pc[k].value)) for k in range(n)]
        out.append(f"c{c:3d} ret={n} st={bin(st).count('1')} rob={int(dut.dbg_rob_count.value):2d} "
                   f"iq={int(dut.dbg_iq_count.value):2d} lsq={int(dut.dbg_lsq_count.value)} "
                   f"rec={int(dut.dbg_recovery_pending.value)} hold={int(dut.dbg_fetch_hold.value)} {' '.join(pcs)}")
        await RisingEdge(dut.clk)
        c += 1


@cocotb.test()
async def xtrace(dut):
    name = os.environ.get("XTRACE_KERNEL", "vector_add")
    instrs, expected, *_ = X.ALL[name]()
    prog = build(X.ir_to_asm(instrs), {}, name)
    dut._log.info("LISTING\n" + prog.listing())
    out = []
    cocotb.start_soon(_trace(dut, out))
    await QuadraTB(dut, prog, name).run()
    dut._log.info("TRACE\n" + "\n".join(out))
