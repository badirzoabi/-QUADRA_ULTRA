// QUADRA Ultra - IQ / IS: issue queue, wakeup, select and the IS/EX registers (SPEC.md §6)
module quadra_ultra_iq
  import quadra_ultra_pkg::*;
(
  input  logic        clk,
  input  logic        rst_n,

  // dispatch (slot order); d_v = valid & cls != ILLEGAL
  input  logic        dispatch,
  input  logic        d_v     [W],
  input  iq_entry_t   d_entry [W],

  input  robidx_t     rob_head,
  input  logic        halted,

  // pipe availability (lane claimed by a load picked this cycle, §8)
  input  logic        lane_claim [NLANE],

  // merged wakeup buses of this cycle (select + load pick)
  input  logic        wk_v   [NLANE],
  input  ptag_t       wk_tag [NLANE],

  // flush at resolve
  input  logic        flush_act,
  input  robidx_t     flush_rob_idx,

  // select-driven wakeup (to be merged in the top)
  output logic        sel_wk_v   [NLANE],
  output ptag_t       sel_wk_tag [NLANE],

  // IS/EX registers
  output logic        isex_v [NLANE],
  output iq_entry_t   isex_e [NLANE],

  output iqcnt_t      count
);

  logic       v_q [NIQ];
  iq_entry_t  e_q [NIQ];

  always_comb begin
    count = '0;
    for (int i = 0; i < NIQ; i++) count = count + iqcnt_t'(v_q[i]);
  end

  function automatic logic is_cf(input cls_t c);
    return (c == CLS_BR) || (c == CLS_JAL) || (c == CLS_JALR);
  endfunction

  // ---------------------------------------------------------------- age-ordered request vectors
  robidx_t    age [NIQ];
  logic [NROB-1:0] req_all, req_nb;     // indexed by ROB age
  iqidx_t          ent_of_age [NROB];

  always_comb begin
    req_all = '0;
    req_nb  = '0;
    for (int a = 0; a < NROB; a++) ent_of_age[a] = '0;
    for (int i = 0; i < NIQ; i++) begin
      age[i] = e_q[i].rob_idx - rob_head;
      if (v_q[i]) begin
        ent_of_age[age[i]] = ent_of_age[age[i]] | iqidx_t'(i);   // rob_idx is unique among valid entries
        if (e_q[i].src1_rdy && e_q[i].src2_rdy && !halted) begin
          req_all[age[i]] = 1'b1;
          if (!is_cf(e_q[i].cls)) req_nb[age[i]] = 1'b1;
        end
      end
    end
  end

  // ---------------------------------------------------------------- select (§6 policy)
  logic       sel_v   [NLANE];
  iqidx_t     sel_ent [NLANE];

  always_comb begin
    logic [NROB-1:0] rem;
    logic            found;
    robidx_t         a_sel;

    for (int p = 0; p < NLANE; p++) begin
      sel_v[p]   = 1'b0;
      sel_ent[p] = '0;
    end

    // P0: oldest ready of any class
    found = 1'b0; a_sel = '0;
    for (int a = NROB - 1; a >= 0; a--) if (req_all[a]) begin found = 1'b1; a_sel = robidx_t'(a); end
    rem = req_nb;
    if (!lane_claim[0] && found) begin
      sel_v[0]   = 1'b1;
      sel_ent[0] = ent_of_age[a_sel];
      rem[a_sel] = 1'b0;
    end

    // P1..P3 in order: oldest remaining non-control-flow ready entry
    for (int p = 1; p < NLANE; p++) begin
      found = 1'b0; a_sel = '0;
      for (int a = NROB - 1; a >= 0; a--) if (rem[a]) begin found = 1'b1; a_sel = robidx_t'(a); end
      if (!lane_claim[p] && found) begin
        sel_v[p]   = 1'b1;
        sel_ent[p] = ent_of_age[a_sel];
        rem[a_sel] = 1'b0;
      end
    end
  end

  // select-driven wakeup: ALU/JAL/JALR with wr
  always_comb begin
    for (int p = 0; p < NLANE; p++) begin
      sel_wk_v[p]   = sel_v[p] && e_q[sel_ent[p]].wr &&
                      (e_q[sel_ent[p]].cls == CLS_ALU || e_q[sel_ent[p]].cls == CLS_JAL ||
                       e_q[sel_ent[p]].cls == CLS_JALR);
      sel_wk_tag[p] = e_q[sel_ent[p]].dst_tag;
    end
  end

  // ---------------------------------------------------------------- free slots for allocation
  iqidx_t free_slot [W];
  always_comb begin
    logic [NIQ-1:0] m;
    for (int i = 0; i < NIQ; i++) m[i] = !v_q[i];
    for (int k = 0; k < W; k++) begin
      free_slot[k] = '0;
      for (int i = NIQ - 1; i >= 0; i--) if (m[i]) free_slot[k] = iqidx_t'(i);
      m[free_slot[k]] = 1'b0;
    end
  end

  robidx_t flush_age;
  assign flush_age = flush_rob_idx - rob_head;

  function automatic logic younger_than_flush(input robidx_t idx, input robidx_t head, input robidx_t fage);
    robidx_t a;
    a = idx - head;
    return a > fage;
  endfunction

  // ---------------------------------------------------------------- state
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int i = 0; i < NIQ; i++) begin
        v_q[i] <= 1'b0;
        e_q[i] <= '0;
      end
      for (int p = 0; p < NLANE; p++) begin
        isex_v[p] <= 1'b0;
        isex_e[p] <= '0;
      end
    end else begin
      // wakeup of waiting sources
      for (int i = 0; i < NIQ; i++) begin
        for (int p = 0; p < NLANE; p++) begin
          if (wk_v[p] && e_q[i].src1_tag == wk_tag[p]) e_q[i].src1_rdy <= 1'b1;
          if (wk_v[p] && e_q[i].src2_tag == wk_tag[p]) e_q[i].src2_rdy <= 1'b1;
        end
      end

      // IS/EX registers; selected entries leave the IQ
      for (int p = 0; p < NLANE; p++) begin
        isex_v[p] <= sel_v[p] &&
                     !(flush_act && younger_than_flush(e_q[sel_ent[p]].rob_idx, rob_head, flush_age));
        isex_e[p] <= e_q[sel_ent[p]];
        if (sel_v[p]) v_q[sel_ent[p]] <= 1'b0;
      end

      // flush younger entries
      if (flush_act) begin
        for (int i = 0; i < NIQ; i++) begin
          if (younger_than_flush(e_q[i].rob_idx, rob_head, flush_age)) v_q[i] <= 1'b0;
        end
      end

      // allocation (never concurrent with flush_act)
      if (dispatch) begin
        int k;
        k = 0;
        for (int s = 0; s < W; s++) begin
          if (d_v[s]) begin
            v_q[free_slot[k]] <= 1'b1;
            e_q[free_slot[k]] <= d_entry[s];
            k = k + 1;
          end
        end
      end
    end
  end

endmodule
