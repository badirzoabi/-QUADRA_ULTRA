// QUADRA Ultra - IF + ID stages (SPEC.md §3, §4)
// Holds pc_q, fetch_hold_q, the IF/ID register and the ID/RN register.
// IMEM itself lives in the top; this block receives the 4 fetched words.
module quadra_ultra_frontend
  import quadra_ultra_pkg::*;
(
  input  logic        clk,
  input  logic        rst_n,

  // IF
  output logic [31:0] pc_q,
  input  logic [31:0] if_words [W],

  // controls
  input  logic        ex_redirect,     // §3 priority 1 (Bxx mispredict or JALR resolve)
  /* verilator lint_off UNUSEDSIGNAL */ // [3:0]: pc_q is kept 16-byte aligned (§3)
  input  logic [31:0] ex_target,
  /* verilator lint_on UNUSEDSIGNAL */
  input  logic        halted,          // §3 priority 2
  input  logic        rn_block,        // RN cannot dispatch the ID/RN group (excl. EX redirect)

  // ID/RN register
  output logic        idrn_valid,
  output uop_t        idrn_uop [W],

  output logic        fetch_hold_q
);

  // ---------------------------------------------------------------- IF/ID register
  logic        ifid_valid;
  logic [31:0] ifid_pc;
  logic [31:0] ifid_words [W];

  // ---------------------------------------------------------------- ID decode
  uop_t  id_uop [W];
  logic  slot0_cf;
  logic  force_ill [W];

  function automatic logic is_cf_opcode(input logic [6:0] op);
    return (op == 7'b1100011) || (op == 7'b1101111) || (op == 7'b1100111);
  endfunction

  assign slot0_cf = is_cf_opcode(ifid_words[0][6:0]);

  always_comb begin
    force_ill[0] = 1'b0;
    for (int s = 1; s < W; s++) begin
      force_ill[s] = is_cf_opcode(ifid_words[s][6:0]) || (slot0_cf && (ifid_words[s] != NOP_INSTR));
    end
  end

  for (genvar s = 0; s < W; s++) begin : g_dec
    quadra_ultra_decode u_dec (
      .instr         (ifid_words[s]),
      .pc            (ifid_pc + 32'(4 * s)),
      .force_illegal (force_ill[s]),
      .uop           (id_uop[s])
    );
  end

  // ---------------------------------------------------------------- stall / control-flow actions
  logic fe_stall;
  logic id_advance;
  logic id_redirect;
  logic id_jalr;
  /* verilator lint_off UNUSEDSIGNAL */ // [3:0]: pc_q is kept 16-byte aligned (§3)
  logic [31:0] id_target;
  /* verilator lint_on UNUSEDSIGNAL */

  // Front-end stall: the ID/RN group cannot dispatch (or core halted) -> IF/ID/RN freeze.
  assign fe_stall   = halted || (idrn_valid && rn_block);
  assign id_advance = ifid_valid && !fe_stall && !ex_redirect;

  assign id_redirect = id_advance && id_uop[0].v &&
                       ((id_uop[0].cls == CLS_JAL) ||
                        ((id_uop[0].cls == CLS_BR) && id_uop[0].pred_taken));
  assign id_jalr     = id_advance && id_uop[0].v && (id_uop[0].cls == CLS_JALR);
  assign id_target   = id_uop[0].pc + id_uop[0].imm;

  // ---------------------------------------------------------------- sequential
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pc_q         <= RESET_PC;
      fetch_hold_q <= 1'b0;
      ifid_valid   <= 1'b0;
      ifid_pc      <= '0;
      for (int s = 0; s < W; s++) ifid_words[s] <= '0;
      idrn_valid   <= 1'b0;
      for (int s = 0; s < W; s++) idrn_uop[s] <= '0;
    end else begin
      if (ex_redirect) begin
        // priority 1: EX redirect. Targets are forced 16-byte aligned (pc_q is always
        // aligned, §3); a misaligned target has already flagged an exception.
        pc_q         <= {ex_target[31:4], 4'b0000};
        fetch_hold_q <= 1'b0;
        ifid_valid   <= 1'b0;
        idrn_valid   <= 1'b0;
      end else if (fe_stall) begin
        // priority 2/3: halted or front-end stall -> everything holds
      end else begin
        // ID -> RN
        idrn_valid <= ifid_valid;
        for (int s = 0; s < W; s++) idrn_uop[s] <= id_uop[s];

        if (id_redirect) begin
          pc_q       <= {id_target[31:4], 4'b0000};
          ifid_valid <= 1'b0;
        end else if (id_jalr) begin
          // JALR decode squashes the IF group and holds fetch (Q9).
          // fetch_hold_q is not yet set this cycle, so §3 priority 6 applies to pc_q.
          pc_q         <= pc_q + 32'd16;
          ifid_valid   <= 1'b0;
          fetch_hold_q <= 1'b1;
        end else if (fetch_hold_q) begin
          ifid_valid <= 1'b0;
        end else begin
          pc_q       <= pc_q + 32'd16;
          ifid_valid <= 1'b1;
          ifid_pc    <= pc_q;
          for (int s = 0; s < W; s++) ifid_words[s] <= if_words[s];
        end
      end
    end
  end

endmodule
