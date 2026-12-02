// QUADRA Ultra - top level (SPEC.md §13)
// 4-wide out-of-order RV32I+MUL core. Holds IMEM/DMEM and the cross-unit glue:
// EX redirect / flush decision, wakeup-bus merge, completion-lane muxing,
// retire trace and debug ports.
module quadra_ultra_top
  import quadra_ultra_pkg::*;
#(
  parameter int    IMEM_BYTES     = 65536,
  parameter int    DMEM_BYTES     = 65536,
  parameter string IMEM_INIT_FILE = "",
  parameter string DMEM_INIT_FILE = ""
)(
  input  logic        clk,
  input  logic        rst_n,

  output logic        halted_error,
  output logic [1:0]  halt_cause,
  output logic [31:0] halt_pc,

  output logic [W-1:0] rt_valid,
  output logic [31:0] rt_pc      [W],
  output logic [W-1:0] rt_wr,          // bit k = slot k (packed, like rt_valid)
  output logic [4:0]  rt_rd      [W],
  output logic [31:0] rt_wdata   [W],
  output logic [W-1:0] rt_st,          // bit k = slot k (packed, like rt_valid)
  output logic [31:0] rt_st_addr [W],
  output logic [31:0] rt_st_data [W],
  output logic [1:0]  rt_st_size [W],

  output logic [31:0] dbg_arch_reg [32],
  output logic [63:0] dbg_cycle,
  output logic [63:0] dbg_instret,
  // occupancy widths derive from the sizes (defaults: 5, 5, 5, 7, 4)
  output logic [ROBW:0]  dbg_rob_count,
  output logic [IQW:0]   dbg_iq_count,
  output logic [LSQW:0]  dbg_lsq_count,
  output logic [FCW-1:0] dbg_free_count,
  output logic [SBW:0]   dbg_sb_count,
  output logic        dbg_recovery_pending,
  output logic        dbg_fetch_hold
);

  localparam int IAW = $clog2(IMEM_BYTES);
  localparam int DAW = $clog2(DMEM_BYTES);

  // ================================================================ memories
  logic [7:0] imem [0:IMEM_BYTES-1];
  logic [7:0] dmem [0:DMEM_BYTES-1];

  initial begin
    if (IMEM_INIT_FILE != "") $readmemh(IMEM_INIT_FILE, imem);
    if (DMEM_INIT_FILE != "") $readmemh(DMEM_INIT_FILE, dmem);
  end

  // ================================================================ wires
  // front end
  /* verilator lint_off UNUSEDSIGNAL */ // IMEM is indexed pc % IMEM_BYTES
  logic [31:0] pc_q;
  /* verilator lint_on UNUSEDSIGNAL */
  logic [31:0] if_words [W];
  logic        idrn_valid;
  uop_t        idrn_uop [W];
  logic        fetch_hold_q;

  // control
  logic        ex_redirect;
  logic [31:0] ex_target;
  logic        flush_act;
  robidx_t     flush_rob_idx;
  logic        halted_q;

  // rename
  logic        rn_block, dispatch;
  ptag_t       new_ptag [W], old_ptag [W], src1_tag [W], src2_tag [W];
  logic        src1_rdy [W], src2_rdy [W];
  robidx_t     d_rob_idx [W];
  lsqidx_t     d_lsq_idx [W];
  lsqptr_t     d_lsq_tail_snap;
  wcnt_t       n_rob, n_lsq;
  ptag_t       arch_rat [32];
  logic        recovery_pending_q;
  robidx_t     pending_rob_idx_q;
  logic [FCW-1:0] free_count;

  // ROB
  /* verilator lint_off UNUSEDSIGNAL */ // head wrap bit is only needed inside the ROB
  robptr_t     rob_head, rob_tail;
  /* verilator lint_on UNUSEDSIGNAL */
  robptr_t     rob_count;
  lsqptr_t     snap_lsq_tail;
  ret_t        ret [W];
  logic        ret_recover;
  wcnt_t       n_ret;
  cause_t      halt_cause_q;
  logic [31:0] halt_pc_q;
  cmp_t        cmp [NLANE];

  // IQ
  logic        sel_wk_v [NLANE];
  ptag_t       sel_wk_tag [NLANE];
  logic        isex_v [NLANE];
  iq_entry_t   isex_e [NLANE];
  iqcnt_t      iq_count;

  // wakeup
  logic        wk_v [NLANE];
  ptag_t       wk_tag [NLANE];

  // EX
  prfw_t       ex_prf [NLANE];
  cmp_t        ex_cmp [NLANE];
  lsqw_t       ex_lsq [NLANE];
  logic        br_resolve [NLANE], br_mispredict [NLANE], jalr_resolve [NLANE];
  logic [31:0] br_correct [NLANE], jalr_target [NLANE];

  // LSQ
  logic        lane_claim [NLANE];
  logic        ld_wk_v [NLANE];
  ptag_t       ld_wk_tag [NLANE];
  cmp_t        mem_cmp [NLANE];
  prfw_t       mem_prf [NLANE];
  logic [31:0] dmem_raddr [NPICK], dmem_rdata [NPICK];
  logic        dmem_we [NMPORT];
  logic [31:0] dmem_waddr [NMPORT], dmem_wdata [NMPORT];
  logic [1:0]  dmem_wsize [NMPORT];
  lsqptr_t     lsq_tail;
  lsqptr_t     lsq_count;
  sbptr_t      sb_count, sb_free;
  logic [31:0] st_addr [NLSQ], st_data [NLSQ];
  logic [1:0]  st_size [NLSQ];

  // PRF
  prfw_t       prf_wp [NLANE];
  logic [31:0] prf [NPREG];

  // ================================================================ IF: IMEM read
  always_comb begin
    logic [IAW-1:0] a;
    for (int s = 0; s < W; s++) begin
      a = IAW'(pc_q) + IAW'(4 * s);
      if_words[s] = {imem[a + IAW'(3)], imem[a + IAW'(2)], imem[a + IAW'(1)], imem[a]};
    end
  end

  quadra_ultra_frontend u_fe (
    .clk, .rst_n,
    .pc_q, .if_words,
    .ex_redirect, .ex_target,
    .halted       (halted_q),
    .rn_block,
    .idrn_valid, .idrn_uop,
    .fetch_hold_q
  );

  // ================================================================ RN
  quadra_ultra_rename u_rn (
    .clk, .rst_n,
    .idrn_valid,
    .uop          (idrn_uop),
    .rob_count, .iq_count, .lsq_count,
    .rob_tail, .lsq_tail,
    .ex_redirect,
    .halted       (halted_q),
    .wk_v, .wk_tag,
    .ret, .ret_recover,
    .flush_act, .flush_rob_idx,
    .rn_block, .dispatch,
    .new_ptag, .old_ptag, .src1_tag, .src1_rdy, .src2_tag, .src2_rdy,
    .d_rob_idx, .d_lsq_idx, .d_lsq_tail_snap,
    .n_rob_o      (n_rob),
    .n_lsq_o      (n_lsq),
    .arch_rat_o   (arch_rat),
    .recovery_pending_q, .pending_rob_idx_q,
    .free_count
  );

  // allocation records
  logic       rob_d_v [W], iq_d_v [W], lsq_d_v [W];
  rob_alloc_t rob_d   [W];
  iq_entry_t  iq_d    [W];
  lsq_alloc_t lsq_d   [W];

  always_comb begin
    for (int s = 0; s < W; s++) begin
      /* verilator lint_off UNUSEDSIGNAL */ // rs1/rs2/use_* already consumed by rename
      uop_t u;
      /* verilator lint_on UNUSEDSIGNAL */
      u = idrn_uop[s];
      rob_d_v[s] = u.v;
      iq_d_v[s]  = u.v && (u.cls != CLS_ILLEGAL);
      lsq_d_v[s] = u.v && (u.cls == CLS_LOAD || u.cls == CLS_STORE);

      rob_d[s].pc            = u.pc;
      rob_d[s].rd            = u.rd;
      rob_d[s].wr            = u.wr;
      rob_d[s].new_ptag      = new_ptag[s];
      rob_d[s].old_ptag      = old_ptag[s];
      rob_d[s].is_store      = (u.cls == CLS_STORE);
      rob_d[s].is_load       = (u.cls == CLS_LOAD);
      rob_d[s].lsq_idx       = d_lsq_idx[s];
      rob_d[s].is_br         = (u.cls == CLS_BR) || (u.cls == CLS_JAL) || (u.cls == CLS_JALR);
      rob_d[s].illegal       = (u.cls == CLS_ILLEGAL);
      rob_d[s].lsq_tail_snap = d_lsq_tail_snap;

      iq_d[s].rob_idx    = d_rob_idx[s];
      iq_d[s].cls        = u.cls;
      iq_d[s].aluop      = u.aluop;
      iq_d[s].funct3     = u.funct3;
      iq_d[s].mem_size   = u.mem_size;
      iq_d[s].mem_signed = u.mem_signed;
      iq_d[s].src1_tag   = src1_tag[s];
      iq_d[s].src1_rdy   = src1_rdy[s];
      iq_d[s].src2_tag   = src2_tag[s];
      iq_d[s].src2_rdy   = src2_rdy[s];
      iq_d[s].dst_tag    = new_ptag[s];
      iq_d[s].wr         = u.wr;
      iq_d[s].imm        = u.imm;
      iq_d[s].pc         = u.pc;
      iq_d[s].src_a_pc   = u.src_a_pc;
      iq_d[s].src_b_imm  = u.src_b_imm;
      iq_d[s].pred_taken = u.pred_taken;
      iq_d[s].lsq_idx    = d_lsq_idx[s];

      lsq_d[s].is_store = (u.cls == CLS_STORE);
      lsq_d[s].rob_idx  = d_rob_idx[s];
      lsq_d[s].size     = u.mem_size;
      lsq_d[s].sgn      = u.mem_signed;
      lsq_d[s].dst_tag  = new_ptag[s];
      lsq_d[s].wr       = u.wr;
    end
  end

  // ================================================================ ROB / RT
  quadra_ultra_rob u_rob (
    .clk, .rst_n,
    .dispatch,
    .d_v          (rob_d_v),
    .d_entry      (rob_d),
    .n_rob,
    .cmp,
    .flush_act, .flush_rob_idx,
    .head_q       (rob_head),
    .tail_q       (rob_tail),
    .count        (rob_count),
    .sb_free,
    .snap_idx     (isex_e[0].rob_idx),
    .snap_lsq_tail,
    .ret, .ret_recover, .n_ret,
    .halted_q, .halt_cause_q, .halt_pc_q
  );

  // ================================================================ IQ / IS
  quadra_ultra_iq u_iq (
    .clk, .rst_n,
    .dispatch,
    .d_v          (iq_d_v),
    .d_entry      (iq_d),
    .rob_head     (rob_head[ROBW-1:0]),
    .halted       (halted_q),
    .lane_claim,
    .wk_v, .wk_tag,
    .flush_act, .flush_rob_idx,
    .sel_wk_v, .sel_wk_tag,
    .isex_v, .isex_e,
    .count        (iq_count)
  );

  // wakeup buses: select-driven or load-pick-driven (exclusive by the lane claim)
  always_comb begin
    for (int p = 0; p < NLANE; p++) begin
      wk_v[p]   = sel_wk_v[p] || ld_wk_v[p];
      wk_tag[p] = ld_wk_v[p] ? ld_wk_tag[p] : sel_wk_tag[p];
    end
  end

  // ================================================================ EX (4 pipes)
  for (genvar p = 0; p < NLANE; p++) begin : g_exu
    quadra_ultra_exu #(.HAS_BRANCH(p == 0)) u_exu (
      .v             (isex_v[p]),
      .e             (isex_e[p]),
      .rs1_val       (prf[isex_e[p].src1_tag]),
      .rs2_val       (prf[isex_e[p].src2_tag]),
      .prf_w         (ex_prf[p]),
      .cmp           (ex_cmp[p]),
      .lsq_w         (ex_lsq[p]),
      .br_resolve    (br_resolve[p]),
      .br_mispredict (br_mispredict[p]),
      .br_correct    (br_correct[p]),
      .jalr_resolve  (jalr_resolve[p]),
      .jalr_target   (jalr_target[p])
    );
  end

  // ================================================================ resolve / flush (§9)
  robidx_t br_age, pend_age;
  logic    jalr_act;
  assign br_age   = isex_e[0].rob_idx - rob_head[ROBW-1:0];
  assign pend_age = pending_rob_idx_q - rob_head[ROBW-1:0];

  assign flush_act     = !halted_q && br_mispredict[0] &&
                         (!recovery_pending_q || (br_age < pend_age));
  assign flush_rob_idx = isex_e[0].rob_idx;
  assign jalr_act      = !halted_q && jalr_resolve[0];
  assign ex_redirect   = flush_act || jalr_act;
  assign ex_target     = flush_act ? br_correct[0] : jalr_target[0];

  // ================================================================ LSQ / MEM
  quadra_ultra_lsq #(.DMEM_BYTES(DMEM_BYTES)) u_lsq (
    .clk, .rst_n,
    .dispatch,
    .d_v          (lsq_d_v),
    .d_entry      (lsq_d),
    .n_lsq,
    .ex_w         (ex_lsq),
    .ret,
    .flush_act,
    .flush_snap   (snap_lsq_tail),
    .halted       (halted_q),
    .lane_claim, .ld_wk_v, .ld_wk_tag,
    .mem_cmp, .mem_prf,
    .dmem_raddr, .dmem_rdata, .dmem_we, .dmem_waddr, .dmem_wdata, .dmem_wsize,
    .tail_q       (lsq_tail),
    .count        (lsq_count),
    .sb_count,
    .st_addr, .st_data, .st_size
  );

  assign sb_free = sbptr_t'(NSB) - sb_count;

  // DMEM: combinational read (4 bytes from raddr), synchronous byte-enabled write.
  always_comb begin
    logic [DAW-1:0] a;
    for (int q = 0; q < NPICK; q++) begin
      a = dmem_raddr[q][DAW-1:0];
      dmem_rdata[q] = {dmem[a + DAW'(3)], dmem[a + DAW'(2)], dmem[a + DAW'(1)], dmem[a]};
    end
  end

  always_ff @(posedge clk) begin
    // Lower-numbered ports drain older stores; applying M0, M1, ... in order makes the
    // youngest win on overlap (§8).
    for (int q = 0; q < NMPORT; q++) begin
      if (dmem_we[q]) begin
        dmem[dmem_waddr[q][DAW-1:0]] <= dmem_wdata[q][7:0];
        if (dmem_wsize[q] != 2'd0)
          dmem[dmem_waddr[q][DAW-1:0] + DAW'(1)] <= dmem_wdata[q][15:8];
        if (dmem_wsize[q] == 2'd2) begin
          dmem[dmem_waddr[q][DAW-1:0] + DAW'(2)] <= dmem_wdata[q][23:16];
          dmem[dmem_waddr[q][DAW-1:0] + DAW'(3)] <= dmem_wdata[q][31:24];
        end
      end
    end
  end

  // ================================================================ completion lanes / PRF
  always_comb begin
    for (int p = 0; p < NLANE; p++) begin
      cmp[p]    = mem_cmp[p].v ? mem_cmp[p] : ex_cmp[p];
      prf_wp[p] = mem_cmp[p].v ? mem_prf[p] : ex_prf[p];
    end
  end

  quadra_ultra_prf u_prf (
    .clk, .rst_n,
    .wp   (prf_wp),
    .regs (prf)
  );

  // ================================================================ retire trace / debug
  always_comb begin
    for (int k = 0; k < W; k++) begin
      rt_valid[k]   = ret[k].v;
      rt_pc[k]      = ret[k].pc;
      rt_wr[k]      = ret[k].v && ret[k].wr;
      rt_rd[k]      = ret[k].rd;
      rt_wdata[k]   = (ret[k].v && ret[k].wr) ? prf[ret[k].new_ptag] : 32'd0;
      rt_st[k]      = ret[k].v && ret[k].is_store;
      rt_st_addr[k] = rt_st[k] ? st_addr[ret[k].lsq_idx] : 32'd0;
      rt_st_data[k] = rt_st[k] ? st_data[ret[k].lsq_idx] : 32'd0;
      rt_st_size[k] = rt_st[k] ? st_size[ret[k].lsq_idx] : 2'd0;
    end
    for (int i = 0; i < 32; i++) dbg_arch_reg[i] = prf[arch_rat[i]];
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      dbg_cycle   <= '0;
      dbg_instret <= '0;
    end else begin
      dbg_cycle   <= dbg_cycle + 64'd1;
      dbg_instret <= dbg_instret + 64'(n_ret);
    end
  end

  assign halted_error         = halted_q;
  assign halt_cause           = halt_cause_q;
  assign halt_pc              = halt_pc_q;
  assign dbg_rob_count        = rob_count;
  assign dbg_iq_count         = iq_count;
  assign dbg_lsq_count        = lsq_count;
  assign dbg_free_count       = free_count;
  assign dbg_sb_count         = sb_count;
  assign dbg_recovery_pending = recovery_pending_q;
  assign dbg_fetch_hold       = fetch_hold_q;

  // control-flow outputs of P1..P3 (no branch unit) and P0's informational br_resolve
  /* verilator lint_off UNUSEDSIGNAL */ // only P0 resolves branches/JALR
  logic unused_ok;
  always_comb begin
    unused_ok = br_resolve[0];
    for (int p = 1; p < NLANE; p++)
      unused_ok = unused_ok ^ br_resolve[p] ^ br_mispredict[p] ^ jalr_resolve[p] ^
                  (^br_correct[p]) ^ (^jalr_target[p]);
  end
  /* verilator lint_on UNUSEDSIGNAL */

endmodule
