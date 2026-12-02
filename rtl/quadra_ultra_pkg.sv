// QUADRA Ultra - shared parameters and types (SPEC.md v1.0 §0, §4, §6, §10)
package quadra_ultra_pkg;

  // ---------------------------------------------------------------- §0
  // Sizes. Every width and per-port bound in the RTL is derived from these
  // (SPEC §0 [CHG-001]); they may be swept.
  localparam int W      = 4;    // fetch/decode/dispatch/issue/retire width
  localparam int NPREG  = 64;   // physical registers
  localparam int NROB   = 16;   // ROB entries
  localparam int NIQ    = 16;   // issue-queue entries
  localparam int NLSQ   = 16;   // load/store-queue entries   [CHG-001]
  localparam int NMPORT = 4;    // data-memory ports           [CHG-001]
  localparam int NSB    = 8;    // store-buffer entries        [CHG-001]
  localparam int NLANE  = 4;    // completion / CDB lanes (= pipes)

  // derived widths
  localparam int PTW   = $clog2(NPREG);      // ptag
  localparam int ROBW  = $clog2(NROB);       // ROB index
  localparam int IQW   = $clog2(NIQ);        // IQ index
  localparam int LSQW  = $clog2(NLSQ);       // LSQ index
  localparam int SBW   = $clog2(NSB);        // SB index
  localparam int WCW   = $clog2(W + 1);      // count of 0..W
  localparam int MPW   = $clog2(NMPORT + 1); // count of 0..NMPORT
  localparam int FCW   = $clog2(NPREG + 1);  // free count
  // loads picked per cycle: one lane each (i-th pick -> lane NLANE-1-i), one port each
  localparam int NPICK = (NMPORT < NLANE) ? NMPORT : NLANE;

  localparam logic [31:0] RESET_PC  = 32'h0000_0000;
  localparam logic [31:0] NOP_INSTR = 32'h0000_0013;

  typedef logic [PTW-1:0]  ptag_t;     // physical register tag
  typedef logic [ROBW-1:0] robidx_t;   // ROB index
  typedef logic [ROBW:0]   robptr_t;   // ROB pointer with wrap bit (also ROB count)
  typedef logic [IQW:0]    iqcnt_t;    // IQ count 0..NIQ
  typedef logic [IQW-1:0]  iqidx_t;    // IQ index
  typedef logic [LSQW-1:0] lsqidx_t;   // LSQ index
  typedef logic [LSQW:0]   lsqptr_t;   // LSQ pointer with wrap bit (also LSQ count)
  typedef logic [SBW-1:0]  sbidx_t;    // SB index
  typedef logic [SBW:0]    sbptr_t;    // SB pointer with wrap bit (also SB count)
  typedef logic [WCW-1:0]  wcnt_t;     // 0..W
  typedef logic [MPW-1:0]  mpcnt_t;    // 0..NMPORT

  // ---------------------------------------------------------------- uop class (§4)
  typedef logic [2:0] cls_t;
  localparam cls_t CLS_ALU     = 3'd0;
  localparam cls_t CLS_LOAD    = 3'd1;
  localparam cls_t CLS_STORE   = 3'd2;
  localparam cls_t CLS_BR      = 3'd3;
  localparam cls_t CLS_JAL     = 3'd4;
  localparam cls_t CLS_JALR    = 3'd5;
  localparam cls_t CLS_ILLEGAL = 3'd6;

  // ---------------------------------------------------------------- ALU ops (§4)
  typedef logic [3:0] aluop_t;
  localparam aluop_t ALU_ADD   = 4'd0;
  localparam aluop_t ALU_SUB   = 4'd1;
  localparam aluop_t ALU_SLL   = 4'd2;
  localparam aluop_t ALU_SLT   = 4'd3;
  localparam aluop_t ALU_SLTU  = 4'd4;
  localparam aluop_t ALU_XOR   = 4'd5;
  localparam aluop_t ALU_SRL   = 4'd6;
  localparam aluop_t ALU_SRA   = 4'd7;
  localparam aluop_t ALU_OR    = 4'd8;
  localparam aluop_t ALU_AND   = 4'd9;
  localparam aluop_t ALU_MUL   = 4'd10;
  localparam aluop_t ALU_PASSB = 4'd11;

  // ---------------------------------------------------------------- exception causes (§10)
  typedef logic [1:0] cause_t;
  localparam cause_t EXC_ILLEGAL           = 2'd0;
  localparam cause_t EXC_MISALIGNED_ADDR   = 2'd1;
  localparam cause_t EXC_MISALIGNED_TARGET = 2'd2;

  // ---------------------------------------------------------------- decoded micro-op (§4)
  typedef struct packed {
    logic        v;
    logic [31:0] pc;
    cls_t        cls;
    aluop_t      aluop;
    logic [4:0]  rs1;
    logic [4:0]  rs2;
    logic [4:0]  rd;
    logic        use_rs1;
    logic        use_rs2;
    logic        wr;
    logic [31:0] imm;
    logic        src_a_pc;
    logic        src_b_imm;
    logic [1:0]  mem_size;
    logic        mem_signed;
    logic [2:0]  funct3;
    logic        pred_taken;
  } uop_t;

  // ---------------------------------------------------------------- IQ entry payload (§6), v kept separately
  typedef struct packed {
    robidx_t     rob_idx;
    cls_t        cls;
    aluop_t      aluop;
    logic [2:0]  funct3;
    logic [1:0]  mem_size;
    logic        mem_signed;
    ptag_t       src1_tag;
    logic        src1_rdy;
    ptag_t       src2_tag;
    logic        src2_rdy;
    ptag_t       dst_tag;
    logic        wr;
    logic [31:0] imm;
    logic [31:0] pc;
    logic        src_a_pc;
    logic        src_b_imm;
    logic        pred_taken;
    lsqidx_t     lsq_idx;
  } iq_entry_t;

  // ---------------------------------------------------------------- ROB allocation record (§10)
  typedef struct packed {
    logic [31:0] pc;
    logic [4:0]  rd;
    logic        wr;
    ptag_t       new_ptag;
    ptag_t       old_ptag;
    logic        is_store;
    logic        is_load;
    lsqidx_t     lsq_idx;
    logic        is_br;
    logic        illegal;
    lsqptr_t     lsq_tail_snap;
  } rob_alloc_t;

  // ---------------------------------------------------------------- completion port (§7)
  typedef struct packed {
    logic    v;
    robidx_t rob_idx;
    logic    exc;
    cause_t  exc_cause;
    logic    mispredict;
  } cmp_t;

  // ---------------------------------------------------------------- PRF write port
  typedef struct packed {
    logic        v;
    ptag_t       tag;
    logic [31:0] data;
  } prfw_t;

  // ---------------------------------------------------------------- EX -> LSQ write
  typedef struct packed {
    logic        v;
    lsqidx_t     idx;
    logic [31:0] addr;
    logic [31:0] data;
    logic        fault;
  } lsqw_t;

  // ---------------------------------------------------------------- LSQ allocation record
  typedef struct packed {
    logic    is_store;
    robidx_t rob_idx;
    logic [1:0] size;
    logic    sgn;
    ptag_t   dst_tag;
    logic    wr;
  } lsq_alloc_t;

  // ---------------------------------------------------------------- retire record (ROB -> others)
  typedef struct packed {
    logic        v;
    logic [31:0] pc;
    logic [4:0]  rd;
    logic        wr;
    ptag_t       new_ptag;
    ptag_t       old_ptag;
    logic        is_store;
    logic        is_load;
    lsqidx_t     lsq_idx;
  } ret_t;

endpackage
