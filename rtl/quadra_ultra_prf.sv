// QUADRA Ultra - physical register file, 64 x 32, 4 write lanes (SPEC.md §1, §7, §12)
// Reads are combinational; the whole array is exposed and the read ports
// (8 EX + 4 retire-trace + 32 debug) are muxes in the top. p0 always reads 0.
module quadra_ultra_prf
  import quadra_ultra_pkg::*;
(
  input  logic        clk,
  input  logic        rst_n,
  input  prfw_t       wp [NLANE],
  output logic [31:0] regs [NPREG]
);

  logic [31:0] r_q [NPREG];

  always_comb begin
    regs    = r_q;
    regs[0] = '0;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int i = 0; i < NPREG; i++) r_q[i] <= '0;
    end else begin
      for (int p = 0; p < NLANE; p++) begin
        if (wp[p].v && wp[p].tag != '0) r_q[wp[p].tag] <= wp[p].data;
      end
    end
  end

endmodule
