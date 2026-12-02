// QUADRA Ultra - RN: rename & dispatch control (SPEC.md §5, §9 step 3/4, §10 RAT update)
// Owns spec_rat, arch_rat, free_q, rdy_q, recovery_pending_q and pending_rob_idx.
module quadra_ultra_rename
  import quadra_ultra_pkg::*;
(
  input  logic        clk,
  input  logic        rst_n,

  // ID/RN register
  input  logic        idrn_valid,
  input  uop_t        uop [W],

  // resource occupancy (registered, start of cycle)
  input  robptr_t     rob_count,
  input  iqcnt_t      iq_count,
  input  lsqptr_t     lsq_count,
  /* verilator lint_off UNUSEDSIGNAL */ // ROB wrap bit not needed to form ROB indices
  input  robptr_t     rob_tail,
  /* verilator lint_on UNUSEDSIGNAL */
  input  lsqptr_t     lsq_tail,

  input  logic        ex_redirect,
  input  logic        halted,

  // wakeup buses of this cycle (§6)
  input  logic        wk_v   [NLANE],
  input  ptag_t       wk_tag [NLANE],

  // retire (§10)
  input  ret_t        ret [W],
  input  logic        ret_recover,     // pending mispredicted branch retires this cycle

  // flush at resolve (§9 step 3)
  input  logic        flush_act,
  input  robidx_t     flush_rob_idx,

  // outputs
  output logic        rn_block,        // group cannot dispatch (resources/recovery/halt)
  output logic        dispatch,        // group dispatches this cycle
  output ptag_t       new_ptag  [W],
  output ptag_t       old_ptag  [W],
  output ptag_t       src1_tag  [W],
  output logic        src1_rdy  [W],
  output ptag_t       src2_tag  [W],
  output logic        src2_rdy  [W],
  output robidx_t     d_rob_idx [W],
  output lsqidx_t     d_lsq_idx [W],
  output lsqptr_t     d_lsq_tail_snap,
  output wcnt_t       n_rob_o,
  output wcnt_t       n_lsq_o,

  output ptag_t       arch_rat_o [32],
  output logic        recovery_pending_q,
  output robidx_t     pending_rob_idx_q,
  output logic [FCW-1:0] free_count
);

  ptag_t             spec_rat [32];
  ptag_t             arch_rat [32];
  logic [NPREG-1:0]  free_q;
  logic [NPREG-1:0]  rdy_q;

  localparam logic [NPREG-1:0] ONE_P0 = NPREG'(1);

  assign arch_rat_o = arch_rat;

  // ---------------------------------------------------------------- free count
  always_comb begin
    free_count = '0;
    for (int i = 0; i < NPREG; i++) free_count = free_count + FCW'(free_q[i]);
  end

  // ---------------------------------------------------------------- group counts
  wcnt_t n_rob, n_iq, n_lsq, n_preg;
  always_comb begin
    n_rob = '0; n_iq = '0; n_lsq = '0; n_preg = '0;
    for (int s = 0; s < W; s++) begin
      if (uop[s].v) begin
        n_rob = n_rob + wcnt_t'(1);
        if (uop[s].cls != CLS_ILLEGAL) n_iq = n_iq + wcnt_t'(1);
        if (uop[s].cls == CLS_LOAD || uop[s].cls == CLS_STORE) n_lsq = n_lsq + wcnt_t'(1);
        if (uop[s].wr) n_preg = n_preg + wcnt_t'(1);
      end
    end
  end
  assign n_rob_o = n_rob;
  assign n_lsq_o = n_lsq;

  // free space compared as 32-bit ints (no width assumptions)
  logic stall;
  always_comb begin
    stall = (int'(n_rob)  > (NROB - int'(rob_count)))
         || (int'(n_iq)   > (NIQ  - int'(iq_count)))
         || (int'(n_lsq)  > (NLSQ - int'(lsq_count)))
         || (int'(n_preg) > int'(free_count))
         || recovery_pending_q
         || halted;
  end
  assign rn_block = stall;
  assign dispatch = idrn_valid && !stall && !ex_redirect;

  // ---------------------------------------------------------------- k-th lowest free tags
  ptag_t free_pick [W];
  always_comb begin
    logic [NPREG-1:0] m;
    m = free_q;
    for (int k = 0; k < W; k++) begin
      free_pick[k] = '0;
      for (int i = NPREG - 1; i >= 0; i--) begin
        if (m[i]) free_pick[k] = ptag_t'(i);
      end
      m[free_pick[k]] = 1'b0;
    end
  end

  // ---------------------------------------------------------------- per-uop rename (§5 steps 1-3)
  function automatic logic on_wk(input ptag_t t, input logic v [NLANE], input ptag_t tg [NLANE]);
    logic r;
    r = 1'b0;
    for (int p = 0; p < NLANE; p++) if (v[p] && tg[p] == t) r = 1'b1;
    return r;
  endfunction

  always_comb begin
    int kw, kr, km;
    kw = 0; kr = 0; km = 0;
    for (int s = 0; s < W; s++) begin
      new_ptag[s]  = '0;
      old_ptag[s]  = '0;
      src1_tag[s]  = '0;
      src1_rdy[s]  = 1'b1;
      src2_tag[s]  = '0;
      src2_rdy[s]  = 1'b1;
      d_rob_idx[s] = rob_tail[ROBW-1:0] + robidx_t'(kr);
      d_lsq_idx[s] = lsq_tail[LSQW-1:0] + lsqidx_t'(km);

      // 1. new tag
      if (uop[s].v && uop[s].wr) new_ptag[s] = free_pick[kw];

      // 2. sources with intra-group bypass (nearest earlier writer wins)
      if (uop[s].v && uop[s].use_rs1 && uop[s].rs1 != 5'd0) begin
        src1_tag[s] = spec_rat[uop[s].rs1];
        src1_rdy[s] = rdy_q[spec_rat[uop[s].rs1]] || on_wk(spec_rat[uop[s].rs1], wk_v, wk_tag);
        for (int t = 0; t < s; t++) begin
          if (uop[t].v && uop[t].wr && uop[t].rd == uop[s].rs1) begin
            src1_tag[s] = new_ptag[t];
            src1_rdy[s] = 1'b0;
          end
        end
      end
      if (uop[s].v && uop[s].use_rs2 && uop[s].rs2 != 5'd0) begin
        src2_tag[s] = spec_rat[uop[s].rs2];
        src2_rdy[s] = rdy_q[spec_rat[uop[s].rs2]] || on_wk(spec_rat[uop[s].rs2], wk_v, wk_tag);
        for (int t = 0; t < s; t++) begin
          if (uop[t].v && uop[t].wr && uop[t].rd == uop[s].rs2) begin
            src2_tag[s] = new_ptag[t];
            src2_rdy[s] = 1'b0;
          end
        end
      end

      // 3. old tag (reclaim target)
      if (uop[s].v && uop[s].wr) begin
        old_ptag[s] = spec_rat[uop[s].rd];
        for (int t = 0; t < s; t++) begin
          if (uop[t].v && uop[t].wr && uop[t].rd == uop[s].rd) old_ptag[s] = new_ptag[t];
        end
      end

      if (uop[s].v) kr = kr + 1;
      if (uop[s].v && uop[s].wr) kw = kw + 1;
      if (uop[s].v && (uop[s].cls == CLS_LOAD || uop[s].cls == CLS_STORE)) km = km + 1;
    end
  end

  assign d_lsq_tail_snap = lsq_tail + lsqptr_t'(n_lsq);

  // ---------------------------------------------------------------- retire: arch_rat_next, frees
  ptag_t             arch_rat_next [32];
  logic [NPREG-1:0]  ret_free_mask;
  always_comb begin
    arch_rat_next = arch_rat;
    ret_free_mask = '0;
    for (int k = 0; k < W; k++) begin
      if (ret[k].v && ret[k].wr) begin
        arch_rat_next[ret[k].rd] = ret[k].new_ptag;
        ret_free_mask[ret[k].old_ptag] = 1'b1;
      end
    end
    arch_rat_next[0] = '0;
  end

  logic [NPREG-1:0] arch_used;
  always_comb begin
    arch_used = '0;
    for (int i = 0; i < 32; i++) arch_used[arch_rat_next[i]] = 1'b1;
  end

  logic [NPREG-1:0] alloc_mask;
  logic [NPREG-1:0] wk_mask;
  always_comb begin
    alloc_mask = '0;
    if (dispatch) begin
      for (int s = 0; s < W; s++) if (uop[s].v && uop[s].wr) alloc_mask[new_ptag[s]] = 1'b1;
    end
    wk_mask = '0;
    for (int p = 0; p < NLANE; p++) if (wk_v[p]) wk_mask[wk_tag[p]] = 1'b1;
  end

  // ---------------------------------------------------------------- state update
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int i = 0; i < 32; i++) begin
        spec_rat[i] <= ptag_t'(i);
        arch_rat[i] <= ptag_t'(i);
      end
      for (int i = 0; i < NPREG; i++) free_q[i] <= (i >= 32);
      rdy_q              <= '1;
      recovery_pending_q <= 1'b0;
      pending_rob_idx_q  <= '0;
    end else begin
      arch_rat <= arch_rat_next;

      if (ret_recover) begin
        // §9 step 4: rebuild from the architectural map including this cycle's retirements
        spec_rat <= arch_rat_next;
        free_q   <= ~arch_used & ~ONE_P0;
        rdy_q    <= '1;
      end else begin
        if (dispatch) begin
          for (int s = 0; s < W; s++) begin
            if (uop[s].v && uop[s].wr) spec_rat[uop[s].rd] <= new_ptag[s]; // last writer wins
          end
        end
        free_q <= ((free_q & ~alloc_mask) | ret_free_mask) & ~ONE_P0;
        rdy_q  <= ((rdy_q | wk_mask) & ~alloc_mask) | ONE_P0;
      end

      if (flush_act) begin
        recovery_pending_q <= 1'b1;
        pending_rob_idx_q  <= flush_rob_idx;
      end else if (ret_recover) begin
        recovery_pending_q <= 1'b0;
      end
    end
  end

endmodule
