// QUADRA Ultra - EX: one execution pipe (SPEC.md §7)
// Full ALU with combinational MUL and AGU on every pipe. HAS_BRANCH=1 (P0 only)
// adds the branch compare / target adder and the JAL/JALR link path.
module quadra_ultra_exu
  import quadra_ultra_pkg::*;
#(
  parameter bit HAS_BRANCH = 1'b0
)(
  input  logic        v,
  /* verilator lint_off UNUSEDSIGNAL */ // source tags/ready bits are consumed by the PRF read in the top
  input  iq_entry_t   e,
  /* verilator lint_on UNUSEDSIGNAL */
  input  logic [31:0] rs1_val,
  input  logic [31:0] rs2_val,

  output prfw_t       prf_w,        // lane write (ALU / JAL / JALR)
  output cmp_t        cmp,          // ROB completion from EX
  output lsqw_t       lsq_w,        // LOAD/STORE address (and store data) to the LSQ

  // P0 control-flow results (tied off when HAS_BRANCH = 0)
  output logic        br_resolve,   // a Bxx is in EX
  output logic        br_mispredict,
  output logic [31:0] br_correct,
  output logic        jalr_resolve,
  output logic [31:0] jalr_target
);

  logic [31:0] a, b, alu;
  assign a = e.src_a_pc  ? e.pc  : rs1_val;
  assign b = e.src_b_imm ? e.imm : rs2_val;

  always_comb begin
    unique case (e.aluop)
      ALU_ADD:   alu = a + b;
      ALU_SUB:   alu = a - b;
      ALU_SLL:   alu = a << b[4:0];
      ALU_SLT:   alu = {31'b0, $signed(a) < $signed(b)};
      ALU_SLTU:  alu = {31'b0, a < b};
      ALU_XOR:   alu = a ^ b;
      ALU_SRL:   alu = a >> b[4:0];
      ALU_SRA:   alu = $unsigned($signed(a) >>> b[4:0]);
      ALU_OR:    alu = a | b;
      ALU_AND:   alu = a & b;
      ALU_MUL:   alu = a * b;
      ALU_PASSB: alu = b;
      default:   alu = '0;
    endcase
  end

  // AGU: memory address is rs1 + imm (same adder as ALU_ADD with src_b_imm)
  logic [31:0] addr;
  logic        misal;
  assign addr  = rs1_val + e.imm;
  assign misal = ((e.mem_size == 2'd1) && addr[0]) ||
                 ((e.mem_size == 2'd2) && (addr[1:0] != 2'b00));

  // branch unit
  logic        taken;
  logic [31:0] link, br_tgt, jt;
  always_comb begin
    unique case (e.funct3)
      3'b000:  taken = (rs1_val == rs2_val);
      3'b001:  taken = (rs1_val != rs2_val);
      3'b100:  taken = ($signed(rs1_val) <  $signed(rs2_val));
      3'b101:  taken = ($signed(rs1_val) >= $signed(rs2_val));
      3'b110:  taken = (rs1_val <  rs2_val);
      3'b111:  taken = (rs1_val >= rs2_val);
      default: taken = 1'b0;
    endcase
  end
  assign link   = e.pc + 32'd16;              // BUG-001 convention: group_pc + 16
  assign br_tgt = e.pc + e.imm;
  assign jt     = (rs1_val + e.imm) & ~32'd1;

  always_comb begin
    prf_w         = '0;
    cmp           = '0;
    lsq_w         = '0;
    br_resolve    = 1'b0;
    br_mispredict = 1'b0;
    br_correct    = '0;
    jalr_resolve  = 1'b0;
    jalr_target   = '0;

    cmp.rob_idx = e.rob_idx;
    prf_w.tag   = e.dst_tag;
    lsq_w.idx   = e.lsq_idx;
    lsq_w.addr  = addr;
    lsq_w.data  = rs2_val;
    lsq_w.fault = misal;

    if (v) begin
      unique case (e.cls)
        CLS_ALU: begin
          prf_w.v    = e.wr;
          prf_w.data = alu;
          cmp.v      = 1'b1;
        end
        CLS_LOAD: begin
          lsq_w.v = 1'b1;
          if (misal) begin
            cmp.v         = 1'b1;
            cmp.exc       = 1'b1;
            cmp.exc_cause = EXC_MISALIGNED_ADDR;
          end
        end
        CLS_STORE: begin
          lsq_w.v       = 1'b1;
          cmp.v         = 1'b1;
          cmp.exc       = misal;
          cmp.exc_cause = EXC_MISALIGNED_ADDR;
        end
        CLS_BR: if (HAS_BRANCH) begin
          cmp.v         = 1'b1;
          cmp.mispredict = (taken != e.pred_taken);
          cmp.exc       = taken && (br_tgt[3:0] != 4'b0000);
          cmp.exc_cause = EXC_MISALIGNED_TARGET;
          br_resolve    = 1'b1;
          br_mispredict = (taken != e.pred_taken);
          br_correct    = taken ? br_tgt : link;
        end
        CLS_JAL: if (HAS_BRANCH) begin
          // link write; the target was redirected in ID. A misaligned JAL target is
          // flagged here (interpretation, see IMPLEMENTATION_NOTES.md).
          prf_w.v       = e.wr;
          prf_w.data    = link;
          cmp.v         = 1'b1;
          cmp.exc       = (br_tgt[3:0] != 4'b0000);
          cmp.exc_cause = EXC_MISALIGNED_TARGET;
        end
        CLS_JALR: if (HAS_BRANCH) begin
          prf_w.v       = e.wr;
          prf_w.data    = link;
          cmp.v         = 1'b1;
          cmp.exc       = (jt[3:0] != 4'b0000);
          cmp.exc_cause = EXC_MISALIGNED_TARGET;
          jalr_resolve  = 1'b1;
          jalr_target   = jt;
        end
        default: ;
      endcase
    end
  end

endmodule
