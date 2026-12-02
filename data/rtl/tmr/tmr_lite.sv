`timescale 1ns/1ps
//------------------------------------------------------------------------------
// tmr_lite.sv  --  TMR-Lite register block, AXI4-Lite slave
//
// Owner : R. Petrescu        Reviewer : I. Marin
// History
//   0.6  2026-02-11  RP  first version, ID/VERSION at 0x40
//   0.7  2026-03-02  RP  resets moved to tmr_defines.svh, W1C for IRQ_STAT
//   0.8  2026-03-20  RP  PRESCALE default now 3 (div by 4), per SW request
//   0.9  2026-05-07  AS  byte strobes, SLVERR on holes
//
// Register summary (see datasheet for details)
//   0x00 CTRL      EN[0] PERIODIC[1] PRESCALE_EN[2]
//   0x04 LOAD      reload value
//   0x08 COUNT     RO, from counter core
//   0x0C PRESCALE  DIV[7:0]
//   0x10 STATUS    RO, IDLE[0] OVF[1]
//   0x14 IRQ_EN
//   0x18 IRQ_STAT  W1C
//   0x1C SCRATCH
//   0x20 ID        RO
//   0x24 VERSION   RO, 1.1
//
// TODO(IM): counter core still in a separate repo, hw_* ports are tied off in
//           the block-level TB
//------------------------------------------------------------------------------
`include "tmr_defines.svh"

module tmr_lite
  import tmr_pkg::*;
(
  input  logic        clk,
  input  logic        rst_n,
  // AXI4-Lite slave
  input  logic [7:0]  s_awaddr,
  input  logic        s_awvalid,
  output logic        s_awready,
  input  logic [31:0] s_wdata,
  input  logic [3:0]  s_wstrb,
  input  logic        s_wvalid,
  output logic        s_wready,
  output logic [1:0]  s_bresp,
  output logic        s_bvalid,
  input  logic        s_bready,
  input  logic [7:0]  s_araddr,
  input  logic        s_arvalid,
  output logic        s_arready,
  output logic [31:0] s_rdata,
  output logic [1:0]  s_rresp,
  output logic        s_rvalid,
  input  logic        s_rready,
  // to / from the counter core
  output logic [31:0] reg_ctrl,
  output logic [31:0] reg_load,
  input  logic [31:0] hw_count,
  input  logic        hw_count_we,
  output logic [31:0] reg_prescale,
  input  logic [31:0] hw_status,
  input  logic        hw_status_we,
  output logic [31:0] reg_irq_en,
  input  logic [31:0] hw_set_irq_stat,
  output logic [31:0] reg_scratch,
  output logic        irq
);

  logic [2:0]  ctrl_q;
  logic [31:0] load_q, count_q, scratch_q;
  logic [7:0]  div_q;
  logic [1:0]  status_q, irq_en_q, irq_stat_q;

  // ---------------------------------------------------------------- write side
  // AW and W must come together (our masters always do this), one B outstanding
  logic        we;
  logic [31:0] be;    // byte enables expanded to bits
  logic        known;

  assign s_awready = s_awvalid & s_wvalid & ~s_bvalid;
  assign s_wready  = s_awready;
  assign we        = s_awvalid & s_wvalid & s_awready;

  always_comb begin
    for (int b = 0; b < 4; b++)
      be[8*b +: 8] = {8{s_wstrb[b]}};
  end

  always_comb begin
    unique case (s_awaddr)
      OFF_CTRL, OFF_LOAD, OFF_COUNT, OFF_PRESCALE, OFF_STATUS,
      OFF_IRQ_EN, OFF_IRQ_STAT, OFF_SCRATCH, OFF_ID, OFF_VERSION: known = 1'b1;
      default: known = 1'b0;
    endcase
  end

  // plain R/W registers
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ctrl_q    <= '0;
      load_q    <= `TMR_LOAD_RST;
      div_q     <= `TMR_PRESCALE_RST;
      // div_q  <= 8'd3;          // 0.8 value, reverted after review
      irq_en_q  <= '0;
      scratch_q <= '0;
    end else if (we) begin
      case (s_awaddr)
        OFF_CTRL     : ctrl_q    <= (ctrl_q    & ~be[2:0]) | (s_wdata[2:0] & be[2:0]);
        OFF_LOAD     : load_q    <= (load_q    & ~be)      | (s_wdata      & be);
        OFF_PRESCALE : div_q     <= (div_q     & ~be[7:0]) | (s_wdata[7:0] & be[7:0]);
        OFF_IRQ_EN   : irq_en_q  <= (irq_en_q  & ~be[1:0]) | (s_wdata[1:0] & be[1:0]);
        OFF_SCRATCH  : scratch_q <= (scratch_q & ~be)      | (s_wdata      & be);
        default      : ;   // RO / W1C / holes handled elsewhere
      endcase
    end
  end

  // values coming back from the counter core
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n)           count_q <= '0;
    else if (hw_count_we) count_q <= hw_count;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n)            status_q <= 2'b01;    // idle after reset
    else if (hw_status_we) status_q <= hw_status[1:0];
  end

  // IRQ_STAT: HW sets, SW writes 1 to clear. If both happen in the same cycle the
  // set wins (otherwise we can lose an expiry, see bug #112)
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      irq_stat_q <= '0;
    else begin
      for (int i = 0; i < 2; i++) begin
        if (hw_set_irq_stat[i])
          irq_stat_q[i] <= 1'b1;
        else if (we && s_awaddr == OFF_IRQ_STAT && s_wstrb[0] && s_wdata[i])
          irq_stat_q[i] <= 1'b0;
      end
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s_bvalid <= 1'b0;
      s_bresp  <= RESP_OKAY;
    end else if (we) begin
      s_bvalid <= 1'b1;
      s_bresp  <= known ? RESP_OKAY : RESP_SLVERR;
    end else if (s_bready) begin
      s_bvalid <= 1'b0;
    end
  end

  // ----------------------------------------------------------------- read side
  assign s_arready = ~s_rvalid;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s_rvalid <= 1'b0;
      s_rdata  <= '0;
      s_rresp  <= RESP_OKAY;
    end else if (s_arvalid && s_arready) begin
      s_rvalid <= 1'b1;
      s_rresp  <= RESP_OKAY;
      s_rdata  <= '0;
      unique case (s_araddr)
        OFF_CTRL     : s_rdata[2:0] <= ctrl_q;
        OFF_LOAD     : s_rdata      <= load_q;
        OFF_COUNT    : s_rdata      <= count_q;
        OFF_PRESCALE : s_rdata[7:0] <= div_q;
        OFF_STATUS   : s_rdata[1:0] <= status_q;
        OFF_IRQ_EN   : s_rdata[1:0] <= irq_en_q;
        OFF_IRQ_STAT : s_rdata[1:0] <= irq_stat_q;
        OFF_SCRATCH  : s_rdata      <= scratch_q;
        OFF_ID       : s_rdata      <= `TMR_ID_VALUE;
        OFF_VERSION  : s_rdata      <= {VER_MAJOR[15:0], VER_MINOR[15:0]};
        default      : s_rresp      <= RESP_SLVERR;
      endcase
    end else if (s_rready) begin
      s_rvalid <= 1'b0;
    end
  end

  assign reg_ctrl     = {29'd0, ctrl_q};
  assign reg_load     = load_q;
  assign reg_prescale = {24'd0, div_q};
  assign reg_irq_en   = {30'd0, irq_en_q};
  assign reg_scratch  = scratch_q;
  assign irq          = |(irq_stat_q & irq_en_q);

endmodule
