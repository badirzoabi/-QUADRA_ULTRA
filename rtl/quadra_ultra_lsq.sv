// QUADRA Ultra - LSQ, store buffer & memory pipeline (SPEC.md §8, v1.3 CHG-001)
// LSQ: program-ordered NLSQ-entry queue, dispatch -> retirement. Retiring loads and
// stores free their entries in the retire cycle; retiring stores are copied into
// the NSB-entry store buffer (SB), which drains to DMEM on up to NMPORT ports.
// Load pick with lane claim (i-th pick -> lane NLANE-1-i), exact-match forwarding
// from the youngest older overlapping store (LSQ or SB), and the MEM stage.
// The DMEM array itself lives in the top; this block drives its ports.
module quadra_ultra_lsq
  import quadra_ultra_pkg::*;
#(
  parameter int DMEM_BYTES = 65536
)(
  input  logic        clk,
  input  logic        rst_n,

  // allocation at RN (slot order, only LOAD/STORE uops)
  input  logic        dispatch,
  input  logic        d_v     [W],
  input  lsq_alloc_t  d_entry [W],
  input  wcnt_t       n_lsq,

  // EX writes (one per pipe), also the same-cycle address bypass for load pick
  input  lsqw_t       ex_w [NLANE],

  // retirement (§10): frees LSQ entries, pushes stores into the SB
  input  ret_t        ret [W],

  // flush at resolve
  input  logic        flush_act,
  input  lsqptr_t     flush_snap,

  input  logic        halted,

  // lane claim and load wakeup (cycle c)
  output logic        lane_claim [NLANE],
  output logic        ld_wk_v    [NLANE],
  output ptag_t       ld_wk_tag  [NLANE],

  // MEM stage completion (cycle c+1)
  output cmp_t        mem_cmp [NLANE],
  output prfw_t       mem_prf [NLANE],

  // DMEM read ports (one per MEM slot) and write ports (one per drain port)
  output logic [31:0] dmem_raddr [NPICK],
  input  logic [31:0] dmem_rdata [NPICK],   // bytes raddr..raddr+3, little-endian
  output logic        dmem_we    [NMPORT],
  output logic [31:0] dmem_waddr [NMPORT],
  output logic [31:0] dmem_wdata [NMPORT],
  output logic [1:0]  dmem_wsize [NMPORT],

  // occupancy and pointers
  output lsqptr_t     tail_q,
  output lsqptr_t     count,
  output sbptr_t      sb_count,

  // store info for the retire trace (read in the retire cycle)
  output logic [31:0] st_addr [NLSQ],
  output logic [31:0] st_data [NLSQ],
  output logic [1:0]  st_size [NLSQ]
);

  localparam int DAW = $clog2(DMEM_BYTES);

  // ================================================================ LSQ entry state
  logic        v_q         [NLSQ];
  logic        is_store_q  [NLSQ];
  robidx_t     rob_idx_q   [NLSQ];
  logic        addr_v_q    [NLSQ];
  logic [31:0] addr_q      [NLSQ];
  logic [1:0]  size_q      [NLSQ];
  logic        sgn_q       [NLSQ];
  logic [31:0] data_q      [NLSQ];
  logic        fault_q     [NLSQ];
  logic        picked_q    [NLSQ];
  ptag_t       dst_q       [NLSQ];
  logic        wr_q        [NLSQ];
  lsqptr_t     head_q;

  // ================================================================ store buffer
  logic [31:0] sb_addr_q [NSB];
  logic [1:0]  sb_size_q [NSB];
  logic [31:0] sb_data_q [NSB];
  sbptr_t      sb_head_q, sb_tail_q;
  mpcnt_t      sb_drn_q;          // entries sb_head..sb_head+sb_drn_q-1 drain this cycle

  // ================================================================ MEM stage registers (one per pick slot)
  logic        mem_v_q     [NPICK];
  logic [31:0] mem_addr_q  [NPICK];
  logic [1:0]  mem_size_q  [NPICK];
  logic        mem_sgn_q   [NPICK];
  logic        mem_fwd_q   [NPICK];
  logic [31:0] mem_fdata_q [NPICK];
  ptag_t       mem_dst_q   [NPICK];
  logic        mem_wr_q    [NPICK];
  robidx_t     mem_rob_q   [NPICK];

  assign count    = tail_q - head_q;
  assign sb_count = sb_tail_q - sb_head_q;

  always_comb begin
    for (int i = 0; i < NLSQ; i++) begin
      st_addr[i] = addr_q[i];
      st_data[i] = data_q[i];
      st_size[i] = size_q[i];
    end
  end

  // ================================================================ helpers
  function automatic logic [3:0] bmask(input logic [1:0] a, input logic [1:0] sz);
    unique case (sz)
      2'd0:    return 4'b0001 << a;
      2'd1:    return 4'b0011 << a;
      default: return 4'b1111;
    endcase
  endfunction

  // [BUG-007] byte ranges intersect modulo DMEM_BYTES (natural alignment guaranteed:
  // misaligned accesses fault and are ignored).
  /* verilator lint_off UNUSEDSIGNAL */ // address bits >= DAW alias in DMEM
  function automatic logic overlap(input logic [31:0] a1, input logic [1:0] s1,
                                   input logic [31:0] a2, input logic [1:0] s2);
    return (a1[DAW-1:2] == a2[DAW-1:2]) && ((bmask(a1[1:0], s1) & bmask(a2[1:0], s2)) != 4'b0000);
  endfunction
  /* verilator lint_on UNUSEDSIGNAL */

  // ================================================================ age order views
  lsqidx_t ord  [NLSQ];          // ord[k] = LSQ entry at age k (0 = head)
  logic    in_q [NLSQ];
  always_comb begin
    for (int k = 0; k < NLSQ; k++) begin
      ord[k]  = head_q[LSQW-1:0] + lsqidx_t'(k);
      in_q[k] = (k < int'(count));
    end
  end

  sbidx_t  sb_ord  [NSB];        // sb_ord[k] = SB entry at age k (0 = sb_head, oldest)
  logic    sb_in_q [NSB];
  always_comb begin
    for (int k = 0; k < NSB; k++) begin
      sb_ord[k]  = sb_head_q[SBW-1:0] + sbidx_t'(k);
      sb_in_q[k] = (k < int'(sb_count));
    end
  end

  // ================================================================ effective address (EX bypass)
  logic        e_addr_v [NLSQ];
  logic [31:0] e_addr   [NLSQ];
  logic        e_fault  [NLSQ];
  always_comb begin
    for (int i = 0; i < NLSQ; i++) begin
      e_addr_v[i] = addr_v_q[i];
      e_addr[i]   = addr_q[i];
      e_fault[i]  = fault_q[i];
      for (int p = 0; p < NLANE; p++) begin
        if (ex_w[p].v && ex_w[p].idx == lsqidx_t'(i)) begin
          e_addr_v[i] = 1'b1;
          e_addr[i]   = ex_w[p].addr;
          e_fault[i]  = ex_w[p].fault;
        end
      end
    end
  end

  // ================================================================ SB drain choice (cycle c for c+1)
  // d = min(NMPORT, #valid SB entries excluding those draining in c) (BUG-002 carried over)
  int d_cnt;
  always_comb begin
    d_cnt = int'(sb_count) - int'(sb_drn_q);
    if (d_cnt > NMPORT) d_cnt = NMPORT;
  end

  // ================================================================ load eligibility
  logic        elig  [NLSQ];   // indexed by age k
  logic        fwd   [NLSQ];
  logic [31:0] fdata [NLSQ];
  // observability only (read by the private smoke test for coverage; no logic depends on it)
  /* verilator lint_off UNUSEDSIGNAL */
  logic        cov_sb_fwd;     // some eligible load forwards from an SB entry this cycle
  logic        cov_sb_wait;    // some load is held only by an inexact SB overlap this cycle
  /* verilator lint_on UNUSEDSIGNAL */
  always_comb begin
    lsqidx_t i, j;
    logic    blocked, ov_lsq, ov_sb, ex_lsq, ex_sb;
    logic [31:0] d_lsq, d_sb;
    cov_sb_fwd  = 1'b0;
    cov_sb_wait = 1'b0;
    for (int k = 0; k < NLSQ; k++) begin
      i       = ord[k];
      j       = '0;
      blocked = 1'b0;
      ov_lsq  = 1'b0; ex_lsq = 1'b0; d_lsq = '0;
      ov_sb   = 1'b0; ex_sb  = 1'b0; d_sb  = '0;
      // SB entries: all older than every LSQ entry; scan oldest -> youngest, last wins
      for (int m = 0; m < NSB; m++) begin
        if (sb_in_q[m] && overlap(e_addr[i], size_q[i], sb_addr_q[sb_ord[m]], sb_size_q[sb_ord[m]])) begin
          ov_sb = 1'b1;
          ex_sb = (sb_addr_q[sb_ord[m]] == e_addr[i]) && (sb_size_q[sb_ord[m]] == size_q[i]);
          d_sb  = sb_data_q[sb_ord[m]];
        end
      end
      // older LSQ stores: scan oldest -> youngest, last wins
      for (int m = 0; m < NLSQ; m++) begin
        if (m < k) begin
          j = ord[m];
          if (v_q[j] && is_store_q[j]) begin
            if (!addr_v_q[j]) begin
              blocked = 1'b1;                       // every older LSQ store must have addr_v registered
            end else if (!fault_q[j] && overlap(e_addr[i], size_q[i], addr_q[j], size_q[j])) begin
              ov_lsq = 1'b1;
              ex_lsq = (addr_q[j] == e_addr[i]) && (size_q[j] == size_q[i]);
              d_lsq  = data_q[j];
            end
          end
        end
      end
      // the youngest overlapping store decides: any LSQ store is younger than every SB entry
      fwd[k]   = ov_lsq || ov_sb;
      fdata[k] = ov_lsq ? d_lsq : d_sb;
      elig[k]  = in_q[k] && v_q[i] && !is_store_q[i] && !picked_q[i] &&
                 e_addr_v[i] && !e_fault[i] && !blocked && !halted &&
                 (ov_lsq ? ex_lsq : (!ov_sb || ex_sb));
      if (elig[k] && !ov_lsq && ov_sb) cov_sb_fwd = 1'b1;
      if (in_q[k] && v_q[i] && !is_store_q[i] && !picked_q[i] && e_addr_v[i] && !e_fault[i] &&
          !blocked && !ov_lsq && ov_sb && !ex_sb) cov_sb_wait = 1'b1;
    end
  end

  // ================================================================ pick: i-th oldest eligible -> slot i
  // slot i uses DMEM port M(d+i) and claims lane NLANE-1-i ([SPEC] §8)
  logic        pk_v    [NPICK];
  lsqidx_t     pk_idx  [NPICK];
  logic        pk_fwd  [NPICK];
  logic [31:0] pk_data [NPICK];
  always_comb begin
    int n, lim;
    n   = 0;
    lim = NMPORT - d_cnt;
    if (lim > NPICK) lim = NPICK;
    for (int q = 0; q < NPICK; q++) begin
      pk_v[q]    = 1'b0;
      pk_idx[q]  = '0;
      pk_fwd[q]  = 1'b0;
      pk_data[q] = '0;
    end
    for (int k = 0; k < NLSQ; k++) begin
      if (elig[k] && n < lim) begin
        for (int q = 0; q < NPICK; q++) begin
          if (q == n) begin
            pk_v[q]    = 1'b1;
            pk_idx[q]  = ord[k];
            pk_fwd[q]  = fwd[k];
            pk_data[q] = fdata[k];
          end
        end
        n = n + 1;
      end
    end
  end

  /* verilator lint_off UNUSEDSIGNAL */ // observability only (packed copy for the smoke test)
  logic [NLANE-1:0] cov_lane_claim;
  /* verilator lint_on UNUSEDSIGNAL */
  always_comb for (int l = 0; l < NLANE; l++) cov_lane_claim[l] = lane_claim[l];

  always_comb begin
    for (int l = 0; l < NLANE; l++) begin
      lane_claim[l] = 1'b0;
      ld_wk_v[l]    = 1'b0;
      ld_wk_tag[l]  = '0;
    end
    for (int q = 0; q < NPICK; q++) begin
      lane_claim[NLANE-1-q] = pk_v[q];
      ld_wk_v[NLANE-1-q]    = pk_v[q] && wr_q[pk_idx[q]];
      ld_wk_tag[NLANE-1-q]  = dst_q[pk_idx[q]];
    end
  end

  // ================================================================ MEM stage (c+1)
  always_comb begin
    logic [31:0] raw, val;
    for (int l = 0; l < NLANE; l++) begin
      mem_cmp[l] = '0;
      mem_prf[l] = '0;
    end
    for (int q = 0; q < NPICK; q++) begin
      dmem_raddr[q] = mem_addr_q[q];
      raw = mem_fwd_q[q] ? mem_fdata_q[q] : dmem_rdata[q];
      unique case (mem_size_q[q])
        2'd0:    val = mem_sgn_q[q] ? {{24{raw[7]}},  raw[7:0]}  : {24'b0, raw[7:0]};
        2'd1:    val = mem_sgn_q[q] ? {{16{raw[15]}}, raw[15:0]} : {16'b0, raw[15:0]};
        default: val = raw;
      endcase
      mem_cmp[NLANE-1-q].v       = mem_v_q[q];
      mem_cmp[NLANE-1-q].rob_idx = mem_rob_q[q];
      mem_prf[NLANE-1-q].v       = mem_v_q[q] && mem_wr_q[q];
      mem_prf[NLANE-1-q].tag     = mem_dst_q[q];
      mem_prf[NLANE-1-q].data    = val;
    end
  end

  // ================================================================ SB drain ports (c+1): oldest on M0
  always_comb begin
    for (int q = 0; q < NMPORT; q++) begin
      dmem_we[q]    = (q < int'(sb_drn_q));
      dmem_waddr[q] = sb_addr_q[sb_ord[q % NSB]];
      dmem_wdata[q] = sb_data_q[sb_ord[q % NSB]];
      dmem_wsize[q] = sb_size_q[sb_ord[q % NSB]];
    end
  end

  // ================================================================ retirement bookkeeping
  int n_mem_ret;
  always_comb begin
    n_mem_ret = 0;
    for (int k = 0; k < W; k++) if (ret[k].v && (ret[k].is_load || ret[k].is_store)) n_mem_ret = n_mem_ret + 1;
  end

  // ================================================================ flush range [snap, tail)
  lsqptr_t n_flush;
  assign n_flush = tail_q - flush_snap;
  function automatic logic in_flush(input lsqidx_t idx, input lsqidx_t snap, input lsqptr_t nf);
    lsqidx_t off;
    off = idx - snap;
    return lsqptr_t'(off) < nf;
  endfunction

  // ================================================================ state
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      head_q    <= '0;
      tail_q    <= '0;
      sb_head_q <= '0;
      sb_tail_q <= '0;
      sb_drn_q  <= '0;
      for (int i = 0; i < NLSQ; i++) begin
        v_q[i]        <= 1'b0;
        is_store_q[i] <= 1'b0;
        rob_idx_q[i]  <= '0;
        addr_v_q[i]   <= 1'b0;
        addr_q[i]     <= '0;
        size_q[i]     <= '0;
        sgn_q[i]      <= 1'b0;
        data_q[i]     <= '0;
        fault_q[i]    <= 1'b0;
        picked_q[i]   <= 1'b0;
        dst_q[i]      <= '0;
        wr_q[i]       <= 1'b0;
      end
      for (int i = 0; i < NSB; i++) begin
        sb_addr_q[i] <= '0;
        sb_size_q[i] <= '0;
        sb_data_q[i] <= '0;
      end
      for (int q = 0; q < NPICK; q++) begin
        mem_v_q[q]     <= 1'b0;
        mem_addr_q[q]  <= '0;
        mem_size_q[q]  <= '0;
        mem_sgn_q[q]   <= 1'b0;
        mem_fwd_q[q]   <= 1'b0;
        mem_fdata_q[q] <= '0;
        mem_dst_q[q]   <= '0;
        mem_wr_q[q]    <= 1'b0;
        mem_rob_q[q]   <= '0;
      end
    end else begin
      // EX address/data writes
      for (int p = 0; p < NLANE; p++) begin
        if (ex_w[p].v) begin
          addr_v_q[ex_w[p].idx] <= 1'b1;
          addr_q[ex_w[p].idx]   <= ex_w[p].addr;
          fault_q[ex_w[p].idx]  <= ex_w[p].fault;
          if (is_store_q[ex_w[p].idx]) data_q[ex_w[p].idx] <= ex_w[p].data;
        end
      end

      // SB: drains of this cycle free their entries; schedule the next drains
      sb_head_q <= sb_head_q + sbptr_t'(sb_drn_q);
      sb_drn_q  <= mpcnt_t'(d_cnt);

      // load pick -> MEM registers; picked set at the end of the pick cycle [BUG-001]
      for (int q = 0; q < NPICK; q++) begin
        mem_v_q[q]     <= pk_v[q] && !(flush_act && in_flush(pk_idx[q], flush_snap[LSQW-1:0], n_flush));
        mem_addr_q[q]  <= e_addr[pk_idx[q]];
        mem_size_q[q]  <= size_q[pk_idx[q]];
        mem_sgn_q[q]   <= sgn_q[pk_idx[q]];
        mem_fwd_q[q]   <= pk_fwd[q];
        mem_fdata_q[q] <= pk_data[q];
        mem_dst_q[q]   <= dst_q[pk_idx[q]];
        mem_wr_q[q]    <= wr_q[pk_idx[q]];
        mem_rob_q[q]   <= rob_idx_q[pk_idx[q]];
        if (pk_v[q]) picked_q[pk_idx[q]] <= 1'b1;
      end

      // retirement: free the oldest LSQ entries, copy retiring stores to the SB tail
      begin
        int ns;
        ns = 0;
        for (int k = 0; k < W; k++) begin
          if (ret[k].v && (ret[k].is_load || ret[k].is_store)) v_q[ret[k].lsq_idx] <= 1'b0;
          if (ret[k].v && ret[k].is_store) begin
            sb_addr_q[sb_tail_q[SBW-1:0] + sbidx_t'(ns)] <= addr_q[ret[k].lsq_idx];
            sb_size_q[sb_tail_q[SBW-1:0] + sbidx_t'(ns)] <= size_q[ret[k].lsq_idx];
            sb_data_q[sb_tail_q[SBW-1:0] + sbidx_t'(ns)] <= data_q[ret[k].lsq_idx];
            ns = ns + 1;
          end
        end
        sb_tail_q <= sb_tail_q + sbptr_t'(ns);
      end
      head_q <= head_q + lsqptr_t'(n_mem_ret);

      // flush / allocate (mutually exclusive)
      if (flush_act) begin
        for (int i = 0; i < NLSQ; i++) begin
          if (in_flush(lsqidx_t'(i), flush_snap[LSQW-1:0], n_flush)) v_q[i] <= 1'b0;
        end
        tail_q <= flush_snap;
      end else if (dispatch) begin
        lsqidx_t k;
        k = '0;
        for (int s = 0; s < W; s++) begin
          if (d_v[s]) begin
            v_q[tail_q[LSQW-1:0] + k]        <= 1'b1;
            is_store_q[tail_q[LSQW-1:0] + k] <= d_entry[s].is_store;
            rob_idx_q[tail_q[LSQW-1:0] + k]  <= d_entry[s].rob_idx;
            addr_v_q[tail_q[LSQW-1:0] + k]   <= 1'b0;
            addr_q[tail_q[LSQW-1:0] + k]     <= '0;
            size_q[tail_q[LSQW-1:0] + k]     <= d_entry[s].size;
            sgn_q[tail_q[LSQW-1:0] + k]      <= d_entry[s].sgn;
            data_q[tail_q[LSQW-1:0] + k]     <= '0;
            fault_q[tail_q[LSQW-1:0] + k]    <= 1'b0;
            picked_q[tail_q[LSQW-1:0] + k]   <= 1'b0;
            dst_q[tail_q[LSQW-1:0] + k]      <= d_entry[s].dst_tag;
            wr_q[tail_q[LSQW-1:0] + k]       <= d_entry[s].wr;
            k = k + lsqidx_t'(1);
          end
        end
        tail_q <= tail_q + lsqptr_t'(n_lsq);
      end
    end
  end

endmodule
