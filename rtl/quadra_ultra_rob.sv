// QUADRA Ultra - ROB and RT (retire) (SPEC.md §9 step 2, §10, §11)
// Also owns halted_q / halt_cause / halt_pc.
module quadra_ultra_rob
  import quadra_ultra_pkg::*;
(
  input  logic        clk,
  input  logic        rst_n,

  // dispatch
  input  logic        dispatch,
  input  logic        d_v     [W],
  input  rob_alloc_t  d_entry [W],
  input  wcnt_t       n_rob,

  // completion ports (one per lane)
  input  cmp_t        cmp [NLANE],

  // flush at resolve
  input  logic        flush_act,
  input  robidx_t     flush_rob_idx,

  // store-buffer free entries, registered at the start of the cycle (§10 [CHG-001])
  input  sbptr_t      sb_free,

  // pointers / occupancy
  output robptr_t     head_q,
  output robptr_t     tail_q,
  output robptr_t     count,

  // lookup for P0 branch resolution
  input  robidx_t     snap_idx,
  output lsqptr_t     snap_lsq_tail,

  // retire
  output ret_t        ret [W],
  output logic        ret_recover,
  output wcnt_t       n_ret,

  // halt
  output logic        halted_q,
  output cause_t      halt_cause_q,
  output logic [31:0] halt_pc_q
);

  logic        v_q        [NROB];
  logic        complete_q [NROB];
  logic        mispred_q  [NROB];
  logic        exc_q      [NROB];
  cause_t      cause_q    [NROB];
  rob_alloc_t  e_q        [NROB];

  assign count = tail_q - head_q;
  assign snap_lsq_tail = e_q[snap_idx].lsq_tail_snap;

  // ---------------------------------------------------------------- retire window (§10)
  logic        halt_now;
  cause_t      halt_cause_now;
  logic [31:0] halt_pc_now;

  always_comb begin
    logic    go;
    int      nst;
    robidx_t idx;
    go             = !halted_q;
    nst            = 0;
    n_ret          = '0;
    ret_recover    = 1'b0;
    halt_now       = 1'b0;
    halt_cause_now = '0;
    halt_pc_now    = '0;
    for (int i = 0; i < W; i++) begin
      idx    = head_q[ROBW-1:0] + robidx_t'(i);
      ret[i] = '0;
      if (go) begin
        if (v_q[idx] && complete_q[idx] && exc_q[idx]) begin
          // first non-retired entry in the window is an exception -> halt (Q20)
          halt_now       = 1'b1;
          halt_cause_now = cause_q[idx];
          halt_pc_now    = e_q[idx].pc;
          go             = 1'b0;
        end else if (v_q[idx] && complete_q[idx] &&
                     !(e_q[idx].is_store && nst >= int'(sb_free))) begin
          ret[i].v        = 1'b1;
          ret[i].pc       = e_q[idx].pc;
          ret[i].rd       = e_q[idx].rd;
          ret[i].wr       = e_q[idx].wr;
          ret[i].new_ptag = e_q[idx].new_ptag;
          ret[i].old_ptag = e_q[idx].old_ptag;
          ret[i].is_store = e_q[idx].is_store;
          ret[i].is_load  = e_q[idx].is_load;
          ret[i].lsq_idx  = e_q[idx].lsq_idx;
          n_ret           = n_ret + wcnt_t'(1);
          if (e_q[idx].is_store) nst = nst + 1;
          if (mispred_q[idx]) begin
            ret_recover = 1'b1;
            go          = 1'b0;   // stop after a mispredicted branch
          end
        end else begin
          go = 1'b0;              // not complete, or a store that does not fit in the SB
        end
      end
    end
  end

  // ---------------------------------------------------------------- flush: age of the branch
  robidx_t flush_age;
  assign flush_age = flush_rob_idx - head_q[ROBW-1:0];

  // ---------------------------------------------------------------- state
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      head_q       <= '0;
      tail_q       <= '0;
      halted_q     <= 1'b0;
      halt_cause_q <= '0;
      halt_pc_q    <= '0;
      for (int i = 0; i < NROB; i++) begin
        v_q[i]        <= 1'b0;
        complete_q[i] <= 1'b0;
        mispred_q[i]  <= 1'b0;
        exc_q[i]      <= 1'b0;
        cause_q[i]    <= '0;
        e_q[i]        <= '0;
      end
    end else begin
      // completions
      for (int p = 0; p < NLANE; p++) begin
        if (cmp[p].v && v_q[cmp[p].rob_idx]) begin
          complete_q[cmp[p].rob_idx] <= 1'b1;
          if (cmp[p].exc) begin
            exc_q[cmp[p].rob_idx]   <= 1'b1;
            cause_q[cmp[p].rob_idx] <= cmp[p].exc_cause;
          end
          if (cmp[p].mispredict) mispred_q[cmp[p].rob_idx] <= 1'b1;
        end
      end

      // retire
      for (int i = 0; i < W; i++) begin
        if (ret[i].v) v_q[head_q[ROBW-1:0] + robidx_t'(i)] <= 1'b0;
      end
      head_q <= head_q + robptr_t'(n_ret);

      // halt
      if (halt_now) begin
        halted_q     <= 1'b1;
        halt_cause_q <= halt_cause_now;
        halt_pc_q    <= halt_pc_now;
      end

      // flush younger than the resolving branch (§9 step 2); never concurrent with dispatch
      if (flush_act) begin
        for (int i = 0; i < NROB; i++) begin
          if (robidx_t'(robidx_t'(i) - head_q[ROBW-1:0]) > flush_age) v_q[i] <= 1'b0;
        end
        tail_q <= head_q + robptr_t'(flush_age) + robptr_t'(1);
      end else if (dispatch) begin
        robidx_t k;
        k = '0;
        for (int s = 0; s < W; s++) begin
          if (d_v[s]) begin
            v_q[tail_q[ROBW-1:0] + k]        <= 1'b1;
            complete_q[tail_q[ROBW-1:0] + k] <= d_entry[s].illegal;
            exc_q[tail_q[ROBW-1:0] + k]      <= d_entry[s].illegal;
            cause_q[tail_q[ROBW-1:0] + k]    <= EXC_ILLEGAL;
            mispred_q[tail_q[ROBW-1:0] + k]  <= 1'b0;
            e_q[tail_q[ROBW-1:0] + k]        <= d_entry[s];
            k = k + robidx_t'(1);
          end
        end
        tail_q <= tail_q + robptr_t'(n_rob);
      end
    end
  end

endmodule
