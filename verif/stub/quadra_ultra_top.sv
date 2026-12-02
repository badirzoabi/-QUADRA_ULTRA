// ============================================================================
// quadra_ultra_top (SPEC v1.3 ports) -- VERIFICATION STUB, NOT THE DESIGN.
//
// Exposes exactly the SPEC.md v1.0 §13 port list so the cocotb harness can be
// compiled and run end-to-end before (and independently of) the real RTL.
// Internally it is a trivial in-order "group-at-a-time" core written from
// SPEC.md §2/§4/§7/§11 (not from any RTL): each cycle it retires the
// remaining uops of the current fetch group (up to 4, on rt lanes 0..3),
// stopping early before a 2nd store or a load that follows a store in the
// same cycle.  Fault-injection: +define+STUB_BUG_{FWD,DRAIN,HALTPC,MUL,ARCH}
// (used only to prove the harness detects bugs).  Stores are committed into a 1-entry drain buffer at retire and
// written to DMEM one cycle later (mimicking the §8 commit/drain delay), with
// loads forwarding from that buffer.  Occupancy dbg_* ports are tied off.
// ============================================================================
module quadra_ultra_top #(
  parameter int IMEM_BYTES     = 65536,
  parameter int DMEM_BYTES     = 65536,
  parameter     IMEM_INIT_FILE = "",
  parameter     DMEM_INIT_FILE = ""
) (
  input  logic        clk,
  input  logic        rst_n,
  output logic        halted_error,
  output logic [1:0]  halt_cause,
  output logic [31:0] halt_pc,
  output logic [3:0]  rt_valid,
  output logic [31:0] rt_pc      [4],
  output logic [3:0]  rt_wr,          // packed, bit k = slot k (SPEC v1.1 BUG-003)
  output logic [4:0]  rt_rd      [4],
  output logic [31:0] rt_wdata   [4],
  output logic [3:0]  rt_st,          // packed, bit k = slot k (SPEC v1.1 BUG-003)
  output logic [31:0] rt_st_addr [4],
  output logic [31:0] rt_st_data [4],
  output logic [1:0]  rt_st_size [4],
  output logic [31:0] dbg_arch_reg [32],
  output logic [63:0] dbg_cycle,
  output logic [63:0] dbg_instret,
  output logic [4:0]  dbg_rob_count,
  output logic [4:0]  dbg_iq_count,
  output logic [4:0]  dbg_lsq_count,     // 5 bits in v1.3 (NLSQ = 16)
  output logic [6:0]  dbg_free_count,
  output logic [3:0]  dbg_sb_count,      // new in v1.3 (CHG-001)
  output logic        dbg_recovery_pending,
  output logic        dbg_fetch_hold
);
  /* verilator lint_off WIDTHEXPAND */
  /* verilator lint_off WIDTHTRUNC */
  /* verilator lint_off UNUSEDSIGNAL */
  /* verilator lint_off BLKSEQ */

  localparam int IAW = $clog2(IMEM_BYTES);
  localparam int DAW = $clog2(DMEM_BYTES);

  logic [7:0] imem [IMEM_BYTES];
  logic [7:0] dmem [DMEM_BYTES];

  initial begin
    if (IMEM_INIT_FILE != "") $readmemh(IMEM_INIT_FILE, imem);
    if (DMEM_INIT_FILE != "") $readmemh(DMEM_INIT_FILE, dmem);
  end

  localparam logic [2:0] C_ALU = 3'd0, C_LD = 3'd1, C_ST = 3'd2, C_BR = 3'd3,
                         C_JAL = 3'd4, C_JALR = 3'd5, C_ILL = 3'd6;
  localparam logic [3:0] A_ADD = 4'd0, A_SUB = 4'd1, A_SLL = 4'd2, A_SLT = 4'd3,
                         A_SLTU = 4'd4, A_XOR = 4'd5, A_SRL = 4'd6, A_SRA = 4'd7,
                         A_OR = 4'd8, A_AND = 4'd9, A_MUL = 4'd10, A_PASSB = 4'd11;

  typedef struct packed {
    logic        dropped;
    logic [2:0]  cls;
    logic [3:0]  aluop;
    logic [4:0]  rd;
    logic [4:0]  rs1;
    logic [4:0]  rs2;
    logic [31:0] imm;
    logic [2:0]  f3;
    logic        src_a_pc;
    logic        src_b_imm;
    logic        wr;
  } uop_t;

  function automatic uop_t dec(input logic [31:0] w);
    uop_t u;
    logic [6:0] opc, f7;
    logic [2:0] f3;
    opc = w[6:0]; f3 = w[14:12]; f7 = w[31:25];
    u = '0;
    u.cls = C_ILL; u.rd = w[11:7]; u.rs1 = w[19:15]; u.rs2 = w[24:20]; u.f3 = f3;
    if (w == 32'h0000_0013 || opc == 7'b0001111) begin
      u.dropped = 1'b1; u.cls = C_ALU;
      return u;
    end
    case (opc)
      7'b0110111: begin u.cls = C_ALU; u.aluop = A_PASSB; u.src_b_imm = 1; u.imm = {w[31:12], 12'b0}; end
      7'b0010111: begin u.cls = C_ALU; u.aluop = A_ADD; u.src_a_pc = 1; u.src_b_imm = 1; u.imm = {w[31:12], 12'b0}; end
      7'b1101111: begin u.cls = C_JAL; u.imm = {{12{w[31]}}, w[19:12], w[20], w[30:21], 1'b0}; end
      7'b1100111: if (f3 == 3'b000) begin u.cls = C_JALR; u.imm = {{20{w[31]}}, w[31:20]}; end
      7'b1100011: if (f3 != 3'b010 && f3 != 3'b011) begin
                    u.cls = C_BR; u.imm = {{20{w[31]}}, w[7], w[30:25], w[11:8], 1'b0};
                  end
      7'b0000011: if (f3 == 3'b000 || f3 == 3'b001 || f3 == 3'b010 || f3 == 3'b100 || f3 == 3'b101) begin
                    u.cls = C_LD; u.imm = {{20{w[31]}}, w[31:20]};
                  end
      7'b0100011: if (f3 == 3'b000 || f3 == 3'b001 || f3 == 3'b010) begin
                    u.cls = C_ST; u.imm = {{20{w[31]}}, w[31:25], w[11:7]};
                  end
      7'b0010011: begin
        u.imm = {{20{w[31]}}, w[31:20]}; u.src_b_imm = 1;
        case (f3)
          3'b000: begin u.cls = C_ALU; u.aluop = A_ADD; end
          3'b010: begin u.cls = C_ALU; u.aluop = A_SLT; end
          3'b011: begin u.cls = C_ALU; u.aluop = A_SLTU; end
          3'b100: begin u.cls = C_ALU; u.aluop = A_XOR; end
          3'b110: begin u.cls = C_ALU; u.aluop = A_OR; end
          3'b111: begin u.cls = C_ALU; u.aluop = A_AND; end
          3'b001: if (f7 == 7'b0) begin u.cls = C_ALU; u.aluop = A_SLL; end
          3'b101: if (f7 == 7'b0) begin u.cls = C_ALU; u.aluop = A_SRL; end
                  else if (f7 == 7'b0100000) begin u.cls = C_ALU; u.aluop = A_SRA; end
          default: ;
        endcase
      end
      7'b0110011: begin
        if (f7 == 7'b0) begin
          u.cls = C_ALU;
          case (f3)
            3'b000: u.aluop = A_ADD;  3'b001: u.aluop = A_SLL;
            3'b010: u.aluop = A_SLT;  3'b011: u.aluop = A_SLTU;
            3'b100: u.aluop = A_XOR;  3'b101: u.aluop = A_SRL;
            3'b110: u.aluop = A_OR;   default: u.aluop = A_AND;
          endcase
        end else if (f7 == 7'b0100000 && f3 == 3'b000) begin u.cls = C_ALU; u.aluop = A_SUB; end
        else if (f7 == 7'b0100000 && f3 == 3'b101) begin u.cls = C_ALU; u.aluop = A_SRA; end
        else if (f7 == 7'b0000001 && f3 == 3'b000) begin u.cls = C_ALU; u.aluop = A_MUL; end
      end
      default: ;
    endcase
    u.wr = (u.cls == C_ALU || u.cls == C_LD || u.cls == C_JAL || u.cls == C_JALR) && (u.rd != 5'd0);
    return u;
  endfunction

  function automatic logic [31:0] alu(input logic [3:0] op, input logic [31:0] a, input logic [31:0] b);
    case (op)
      A_ADD:  return a + b;
      A_SUB:  return a - b;
      A_SLL:  return a << b[4:0];
      A_SLT:  return {31'b0, $signed(a) < $signed(b)};
      A_SLTU: return {31'b0, a < b};
      A_XOR:  return a ^ b;
      A_SRL:  return a >> b[4:0];
      A_SRA:  return $unsigned($signed(a) >>> b[4:0]);
      A_OR:   return a | b;
      A_AND:  return a & b;
`ifdef STUB_BUG_MUL
      A_MUL:  return (a * b) ^ {31'b0, a[31]};   // injected
`else
      A_MUL:  return a * b;
`endif
      default: return b;
    endcase
  endfunction

  function automatic logic br_cond(input logic [2:0] f3, input logic [31:0] a, input logic [31:0] b);
    case (f3)
      3'b000: return a == b;
      3'b001: return a != b;
      3'b100: return $signed(a) < $signed(b);
      3'b101: return $signed(a) >= $signed(b);
      3'b110: return a < b;
      default: return a >= b;
    endcase
  endfunction

  // ---------------------------------------------------------------- state --
  logic [31:0] pc_q;
  logic [1:0]  slot_q;
  logic [31:0] regs [32];
  logic        halted_q;
  logic [1:0]  cause_q;
  logic [31:0] hpc_q;
  logic        sb_v;
  logic [31:0] sb_addr, sb_data;
  logic [1:0]  sb_size;
  logic [63:0] cyc_q, inst_q;

  // ------------------------------------------------------------ next state --
  logic [31:0] rl [32];
  logic [31:0] nxt_pc;
  logic [1:0]  nxt_slot;
  logic        halt_n;
  logic [1:0]  hc_n;
  logic [31:0] hpc_n;
  logic        nst_v;
  logic [31:0] nst_addr, nst_data;
  logic [1:0]  nst_size;
  logic [2:0]  nret;

  logic [31:0] w   [4];
  uop_t        u   [4];

  always_comb begin
    logic        ctrl0, stop, st_used, mis, taken;
    logic [31:0] a, b, res, addr, tgt, spc, ld;
    logic [7:0]  byt;
    logic [DAW-1:0] bidx, sidx, diff;
    int          bad;

    for (int i = 0; i < 32; i++) rl[i] = regs[i];
    for (int k = 0; k < 4; k++) begin
      rt_pc[k] = '0; rt_rd[k] = '0; rt_wdata[k] = '0;
      rt_st_addr[k] = '0; rt_st_data[k] = '0; rt_st_size[k] = '0;
    end
    rt_valid = '0; rt_wr = '0; rt_st = '0;
    nret = '0; stop = 1'b0; st_used = 1'b0;
    nxt_pc = pc_q; nxt_slot = slot_q;
    halt_n = 1'b0; hc_n = '0; hpc_n = '0;
    nst_v = 1'b0; nst_addr = '0; nst_data = '0; nst_size = '0;
    mis = 1'b0; taken = 1'b0; bad = -1; tgt = '0; a = '0; b = '0; res = '0; addr = '0; ld = '0;
    byt = '0; bidx = '0; sidx = '0; diff = '0; spc = '0;

    for (int s = 0; s < 4; s++) begin
      w[s] = {imem[IAW'(pc_q + 4*s + 3)], imem[IAW'(pc_q + 4*s + 2)],
              imem[IAW'(pc_q + 4*s + 1)], imem[IAW'(pc_q + 4*s)]};
      u[s] = dec(w[s]);
    end
    ctrl0 = !u[0].dropped && (u[0].cls == C_BR || u[0].cls == C_JAL || u[0].cls == C_JALR);
    for (int s = 1; s < 4; s++)
      if (!u[s].dropped && (u[s].cls == C_BR || u[s].cls == C_JAL || u[s].cls == C_JALR)) u[s].cls = C_ILL;
    if (ctrl0)
      for (int s = 1; s < 4; s++)
        if (w[s] != 32'h0000_0013) begin u[s].cls = C_ILL; u[s].dropped = 1'b0; end

    if (!halted_q) begin
      if (ctrl0) begin
        for (int s = 3; s >= 1; s--) if (u[s].cls == C_ILL && !u[s].dropped) bad = s;
        a = rl[u[0].rs1]; b = rl[u[0].rs2];
        nxt_slot = 2'd0;
        if (u[0].cls == C_BR) begin
          taken = br_cond(u[0].f3, a, b);
          tgt = pc_q + u[0].imm;
          mis = taken != (u[0].imm[31] | (u[0].imm == 32'd0));   // SPEC v1.2 BUG-004
          if (taken && tgt[3:0] != 4'd0) begin halt_n = 1; hc_n = 2'd2; hpc_n = pc_q; end
          else begin
            rt_valid[0] = 1'b1; rt_pc[0] = pc_q; nret = 3'd1;
            nxt_pc = taken ? tgt : pc_q + 32'd16;
          end
        end else begin
          tgt = (u[0].cls == C_JAL) ? pc_q + u[0].imm : ((a + u[0].imm) & ~32'd1);
          // JALR and (v1.2 BUG-005) JAL: misaligned target halts
          if (tgt[3:0] != 4'd0) begin halt_n = 1; hc_n = 2'd2; hpc_n = pc_q; end
          else begin
            rt_valid[0] = 1'b1; rt_pc[0] = pc_q; nret = 3'd1;
            rt_wr[0] = u[0].wr; rt_rd[0] = u[0].rd; rt_wdata[0] = pc_q + 32'd16;
            if (u[0].wr) rl[u[0].rd] = pc_q + 32'd16;
            nxt_pc = tgt;
          end
        end
        if (!halt_n && !mis && bad > 0) begin
          halt_n = 1; hc_n = 2'd0; hpc_n = pc_q + 4 * bad;
        end
      end else begin
        for (int s = 0; s < 4; s++) begin
          if (s >= int'(slot_q) && !stop && !u[s].dropped) begin
            spc = pc_q + 4 * s;
            a = rl[u[s].rs1]; b = rl[u[s].rs2];
            if (u[s].cls == C_ILL) begin
              halt_n = 1; hc_n = 2'd0; hpc_n = spc; stop = 1;
            end else if ((u[s].cls == C_LD || u[s].cls == C_ST) && st_used) begin
              stop = 1; nxt_slot = 2'(s);
            end else if (u[s].cls == C_ALU) begin
              res = alu(u[s].aluop, u[s].src_a_pc ? spc : a, u[s].src_b_imm ? u[s].imm : b);
              rt_valid[nret] = 1; rt_pc[nret] = spc; rt_wr[nret] = u[s].wr; rt_rd[nret] = u[s].rd;
              rt_wdata[nret] = res;
              if (u[s].wr) rl[u[s].rd] = res;
              nret = nret + 1;
            end else begin
              addr = a + u[s].imm;
              if ((u[s].f3[1:0] == 2'd1 && addr[0]) || (u[s].f3[1:0] == 2'd2 && addr[1:0] != 2'd0)) begin
                halt_n = 1; hc_n = 2'd1; hpc_n = spc; stop = 1;
              end else if (u[s].cls == C_ST) begin
                st_used = 1;
                nst_v = 1; nst_addr = addr; nst_data = b; nst_size = u[s].f3[1:0];
                rt_valid[nret] = 1; rt_pc[nret] = spc; rt_st[nret] = 1; rt_st_addr[nret] = addr;
                rt_st_data[nret] = b; rt_st_size[nret] = u[s].f3[1:0];
                nret = nret + 1;
              end else begin
                ld = '0;
                for (int i = 0; i < 4; i++) begin
                  bidx = DAW'(addr + i);
                  sidx = DAW'(sb_addr);
                  diff = bidx - sidx;
`ifdef STUB_BUG_FWD
                  if (1'b0) byt = '0;   // injected: no forwarding from the drain buffer
`else
                  if (sb_v && diff < (DAW'(1) << sb_size)) byt = sb_data[8*diff[1:0] +: 8];
`endif
                  else byt = dmem[bidx];
                  ld[8*i +: 8] = byt;
                end
                case (u[s].f3)
                  3'b000: res = {{24{ld[7]}}, ld[7:0]};
                  3'b001: res = {{16{ld[15]}}, ld[15:0]};
                  3'b100: res = {24'b0, ld[7:0]};
                  3'b101: res = {16'b0, ld[15:0]};
                  default: res = ld;
                endcase
                rt_valid[nret] = 1; rt_pc[nret] = spc; rt_wr[nret] = u[s].wr; rt_rd[nret] = u[s].rd;
                rt_wdata[nret] = res;
                if (u[s].wr) rl[u[s].rd] = res;
                nret = nret + 1;
              end
            end
          end
        end
        if (!stop) begin nxt_pc = pc_q + 32'd16; nxt_slot = 2'd0; end
      end
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pc_q <= '0; slot_q <= '0; halted_q <= 1'b0; cause_q <= '0; hpc_q <= '0;
      sb_v <= 1'b0; sb_addr <= '0; sb_data <= '0; sb_size <= '0;
      cyc_q <= '0; inst_q <= '0;
      for (int i = 0; i < 32; i++) regs[i] <= '0;
    end else begin
      cyc_q  <= cyc_q + 64'd1;
      inst_q <= inst_q + 64'(nret);
      sb_v <= nst_v; sb_addr <= nst_addr; sb_data <= nst_data; sb_size <= nst_size;
      if (!halted_q) begin
        for (int i = 1; i < 32; i++) regs[i] <= rl[i];
        if (halt_n) begin
          halted_q <= 1'b1; cause_q <= hc_n;
`ifdef STUB_BUG_HALTPC
          hpc_q <= hpc_n + 32'd4;   // injected
`else
          hpc_q <= hpc_n;
`endif
        end else begin
          pc_q <= nxt_pc; slot_q <= nxt_slot;
        end
      end
    end
  end

  // drain: the store retired last cycle is written to DMEM at the end of this one
  always_ff @(posedge clk) begin
`ifdef STUB_BUG_DRAIN
    if (sb_v && sb_size != 2'd0) begin   // injected: byte stores never drain
`else
    if (sb_v) begin
`endif
      for (int i = 0; i < 4; i++)
        if (i < (1 << sb_size)) dmem[DAW'(sb_addr + i)] <= sb_data[8*i +: 8];
    end
  end

  assign halted_error = halted_q;
  assign halt_cause   = cause_q;
  assign halt_pc      = hpc_q;
`ifdef STUB_BUG_ARCH
  always_comb for (int i = 0; i < 32; i++) dbg_arch_reg[i] = (i == 0) ? 32'd0 : (i == 7 ? regs[i] + 1 : regs[i]);
`else
  always_comb for (int i = 0; i < 32; i++) dbg_arch_reg[i] = (i == 0) ? 32'd0 : regs[i];
`endif
  assign dbg_cycle            = cyc_q;
  assign dbg_instret          = inst_q;
  assign dbg_rob_count        = '0;
  assign dbg_iq_count         = '0;
  assign dbg_lsq_count        = '0;
  assign dbg_free_count       = 7'd32;
  assign dbg_sb_count         = {3'b0, sb_v};   // the stub's 1-entry drain buffer
  assign dbg_recovery_pending = 1'b0;
  assign dbg_fetch_hold       = 1'b0;
endmodule
