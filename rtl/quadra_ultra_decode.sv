// QUADRA Ultra - single-slot decoder (SPEC.md §4)
// Purely combinational. force_illegal implements the §2 [SPEC] slot rules.
module quadra_ultra_decode
  import quadra_ultra_pkg::*;
(
  input  logic [31:0] instr,
  input  logic [31:0] pc,
  input  logic        force_illegal,
  output uop_t        uop
);

  logic [6:0] opcode;
  logic [2:0] f3;
  logic [6:0] f7;
  logic [4:0] rd, rs1, rs2;
  logic [31:0] imm_i, imm_s, imm_b, imm_u, imm_j;

  assign opcode = instr[6:0];
  assign rd     = instr[11:7];
  assign f3     = instr[14:12];
  assign rs1    = instr[19:15];
  assign rs2    = instr[24:20];
  assign f7     = instr[31:25];

  assign imm_i = {{20{instr[31]}}, instr[31:20]};
  assign imm_s = {{20{instr[31]}}, instr[31:25], instr[11:7]};
  assign imm_b = {{19{instr[31]}}, instr[31], instr[7], instr[30:25], instr[11:8], 1'b0};
  assign imm_u = {instr[31:12], 12'b0};
  assign imm_j = {{11{instr[31]}}, instr[31], instr[19:12], instr[20], instr[30:21], 1'b0};

  always_comb begin
    uop            = '0;
    uop.v          = 1'b1;
    uop.pc         = pc;
    uop.cls        = CLS_ILLEGAL;
    uop.aluop      = ALU_ADD;
    uop.rs1        = rs1;
    uop.rs2        = rs2;
    uop.rd         = rd;
    uop.funct3     = f3;
    uop.mem_size   = f3[1:0];
    uop.mem_signed = ~f3[2];

    unique case (opcode)
      7'b0110111: begin // LUI
        uop.cls = CLS_ALU; uop.aluop = ALU_PASSB; uop.src_b_imm = 1'b1;
        uop.imm = imm_u; uop.wr = (rd != 5'd0);
      end
      7'b0010111: begin // AUIPC
        uop.cls = CLS_ALU; uop.aluop = ALU_ADD; uop.src_a_pc = 1'b1; uop.src_b_imm = 1'b1;
        uop.imm = imm_u; uop.wr = (rd != 5'd0);
      end
      7'b1101111: begin // JAL
        uop.cls = CLS_JAL; uop.imm = imm_j; uop.wr = (rd != 5'd0);
      end
      7'b1100111: begin // JALR
        if (f3 == 3'b000) begin
          uop.cls = CLS_JALR; uop.imm = imm_i; uop.use_rs1 = 1'b1; uop.wr = (rd != 5'd0);
        end
      end
      7'b1100011: begin // Bxx
        if (f3 != 3'b010 && f3 != 3'b011) begin
          uop.cls = CLS_BR; uop.imm = imm_b; uop.use_rs1 = 1'b1; uop.use_rs2 = 1'b1;
          uop.pred_taken = imm_b[31] | (imm_b == 32'd0); // target <= pc (SPEC v1.2, BUG-004)
        end
      end
      7'b0000011: begin // loads
        if (f3 == 3'b000 || f3 == 3'b001 || f3 == 3'b010 || f3 == 3'b100 || f3 == 3'b101) begin
          uop.cls = CLS_LOAD; uop.aluop = ALU_ADD; uop.src_b_imm = 1'b1; uop.imm = imm_i;
          uop.use_rs1 = 1'b1; uop.wr = (rd != 5'd0);
        end
      end
      7'b0100011: begin // stores
        if (f3 == 3'b000 || f3 == 3'b001 || f3 == 3'b010) begin
          uop.cls = CLS_STORE; uop.aluop = ALU_ADD; uop.src_b_imm = 1'b1; uop.imm = imm_s;
          uop.use_rs1 = 1'b1; uop.use_rs2 = 1'b1;
        end
      end
      7'b0010011: begin // OP-IMM
        uop.imm = imm_i; uop.src_b_imm = 1'b1; uop.use_rs1 = 1'b1; uop.wr = (rd != 5'd0);
        uop.cls = CLS_ALU;
        unique case (f3)
          3'b000: uop.aluop = ALU_ADD;
          3'b010: uop.aluop = ALU_SLT;
          3'b011: uop.aluop = ALU_SLTU;
          3'b100: uop.aluop = ALU_XOR;
          3'b110: uop.aluop = ALU_OR;
          3'b111: uop.aluop = ALU_AND;
          3'b001: begin
            uop.aluop = ALU_SLL;
            if (f7 != 7'b0000000) uop.cls = CLS_ILLEGAL;
          end
          3'b101: begin
            if (f7 == 7'b0000000)      uop.aluop = ALU_SRL;
            else if (f7 == 7'b0100000) uop.aluop = ALU_SRA;
            else                       uop.cls   = CLS_ILLEGAL;
          end
          default: uop.cls = CLS_ILLEGAL;
        endcase
      end
      7'b0110011: begin // OP
        uop.use_rs1 = 1'b1; uop.use_rs2 = 1'b1; uop.wr = (rd != 5'd0);
        uop.cls = CLS_ALU;
        if (f7 == 7'b0000000) begin
          unique case (f3)
            3'b000: uop.aluop = ALU_ADD;
            3'b001: uop.aluop = ALU_SLL;
            3'b010: uop.aluop = ALU_SLT;
            3'b011: uop.aluop = ALU_SLTU;
            3'b100: uop.aluop = ALU_XOR;
            3'b101: uop.aluop = ALU_SRL;
            3'b110: uop.aluop = ALU_OR;
            3'b111: uop.aluop = ALU_AND;
            default: uop.cls = CLS_ILLEGAL;
          endcase
        end else if (f7 == 7'b0100000 && f3 == 3'b000) begin
          uop.aluop = ALU_SUB;
        end else if (f7 == 7'b0100000 && f3 == 3'b101) begin
          uop.aluop = ALU_SRA;
        end else if (f7 == 7'b0000001 && f3 == 3'b000) begin
          uop.aluop = ALU_MUL;
        end else begin
          uop.cls = CLS_ILLEGAL;
        end
      end
      7'b0001111: begin // FENCE: dropped (Q6)
        uop.v = 1'b0;
      end
      default: ;
    endcase

    // canonical NOP is dropped (Q6)
    if (instr == NOP_INSTR) uop.v = 1'b0;

    // §2 [SPEC] placement rules override everything
    if (force_illegal) begin
      uop.v   = 1'b1;
      uop.cls = CLS_ILLEGAL;
    end

    // ILLEGAL uops read nothing and write nothing
    if (uop.cls == CLS_ILLEGAL) begin
      uop.use_rs1 = 1'b0;
      uop.use_rs2 = 1'b0;
      uop.wr      = 1'b0;
      uop.pred_taken = 1'b0;
    end
    if (!uop.v) uop.wr = 1'b0;
  end

endmodule
