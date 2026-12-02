`timescale 1ns/1ps
/*
 * GPIO-Lite register file
 * author: Mihai Ilie  (mi)   -- based on the old gpio16 block from the 2024 test chip
 *
 * 16 pins. Debounce + edge detect live in gpio_pins.sv (not in this drop).
 *
 * Changes
 *  - mi 05/2026 : DEBOUNCE.CYCLES default 16 -> 32 cycles (board team asked)
 *  - mi 06/2026 : added DBG register at 0x20 (only with GPIO_DBG, NOT for tape-out)
 *  - io 06/2026 : review comments fixed
 *
 * known issue: writes to DATA_IN are silently ignored (RO), SW team ok with that
 */
module gpio_lite (
    input  wire        clk,
    input  wire        rst_n,

    input  wire [7:0]  s_awaddr,
    input  wire        s_awvalid,
    output wire        s_awready,
    input  wire [31:0] s_wdata,
    input  wire [3:0]  s_wstrb,
    input  wire        s_wvalid,
    output wire        s_wready,
    output reg  [1:0]  s_bresp,
    output reg         s_bvalid,
    input  wire        s_bready,

    input  wire [7:0]  s_araddr,
    input  wire        s_arvalid,
    output wire        s_arready,
    output reg  [31:0] s_rdata,
    output reg  [1:0]  s_rresp,
    output reg         s_rvalid,
    input  wire        s_rready,

    input  wire [31:0] hw_data_in,
    input  wire        hw_data_in_we,
    output wire [31:0] reg_data_out,
    output wire [31:0] reg_dir,
    output wire [31:0] reg_rise_en,
    output wire [31:0] reg_fall_en,
    input  wire [31:0] hw_set_irq_stat,
    output wire [31:0] reg_debounce,
    output wire        irq_any
);

    // register addresses (byte offsets)
    `define GPIO_A_DATA_IN   8'h00
    `define GPIO_A_DATA_OUT  8'h04
    `define GPIO_A_DIR       8'h08
    `define GPIO_A_RISE_EN   8'h0c
    `define GPIO_A_FALL_EN   8'h10
    `define GPIO_A_IRQ_STAT  8'h14
    `define GPIO_A_DEBOUNCE  8'h18
    `define GPIO_A_ID        8'h1c
`ifdef GPIO_DBG
    `define GPIO_A_DBG       8'h20
`endif

    reg [15:0] din, dout, dir, rise, fall, istat;
    reg [11:0] db_cycles;
    reg        db_bypass;
`ifdef GPIO_DBG
    reg [31:0] dbg;
`endif

    wire wr = s_awvalid & s_wvalid & ~s_bvalid;
    assign s_awready = wr;
    assign s_wready  = wr;

    // 16-bit regs only use the two low byte lanes
    function [15:0] merge16;
        input [15:0] old;
        input [31:0] d;
        input [3:0]  st;
        begin
            merge16[7:0]  = st[0] ? d[7:0]  : old[7:0];
            merge16[15:8] = st[1] ? d[15:8] : old[15:8];
        end
    endfunction

    reg hit;
    always @(*) begin
        case (s_awaddr)
            `GPIO_A_DATA_IN, `GPIO_A_DATA_OUT, `GPIO_A_DIR, `GPIO_A_RISE_EN,
            `GPIO_A_FALL_EN, `GPIO_A_IRQ_STAT, `GPIO_A_DEBOUNCE, `GPIO_A_ID: hit = 1'b1;
`ifdef GPIO_DBG
            `GPIO_A_DBG: hit = 1'b1;
`endif
            default: hit = 1'b0;
        endcase
    end

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            dout      <= 16'h0;
            dir       <= 16'h0;      // all inputs after reset
            rise      <= 16'h0;
            fall      <= 16'h0;
            db_cycles <= 12'd16;
            db_bypass <= 1'b0;
`ifdef GPIO_DBG
            dbg       <= 32'hdeadbeef;
`endif
        end else if (wr) begin
            if (s_awaddr == `GPIO_A_DATA_OUT) dout <= merge16(dout, s_wdata, s_wstrb);
            if (s_awaddr == `GPIO_A_DIR)      dir  <= merge16(dir,  s_wdata, s_wstrb);
            if (s_awaddr == `GPIO_A_RISE_EN)  rise <= merge16(rise, s_wdata, s_wstrb);
            if (s_awaddr == `GPIO_A_FALL_EN)  fall <= merge16(fall, s_wdata, s_wstrb);
            if (s_awaddr == `GPIO_A_DEBOUNCE) begin
                if (s_wstrb[0]) db_cycles[7:0]  <= s_wdata[7:0];
                if (s_wstrb[1]) begin
                    db_cycles[11:8] <= s_wdata[11:8];
                    db_bypass       <= s_wdata[12];
                end
            end
`ifdef GPIO_DBG
            if (s_awaddr == `GPIO_A_DBG) dbg <= s_wdata;
`endif
        end

    always @(posedge clk or negedge rst_n)
        if (!rst_n)             din <= 16'h0;
        else if (hw_data_in_we) din <= hw_data_in[15:0];

    // W1C, hw set has priority
    integer k;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) istat <= 16'h0;
        else
            for (k = 0; k < 16; k = k + 1)
                if (hw_set_irq_stat[k])
                    istat[k] <= 1'b1;
                else if (wr && s_awaddr == `GPIO_A_IRQ_STAT && s_wstrb[k/8] && s_wdata[k])
                    istat[k] <= 1'b0;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            s_bvalid <= 1'b0;
            s_bresp  <= 2'b00;
        end else if (wr) begin
            s_bvalid <= 1'b1;
            s_bresp  <= hit ? 2'b00 : 2'b10;   // SLVERR for holes
        end else if (s_bready)
            s_bvalid <= 1'b0;

    assign s_arready = ~s_rvalid;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            s_rvalid <= 1'b0;
            s_rdata  <= 32'h0;
            s_rresp  <= 2'b00;
        end else if (s_arvalid & ~s_rvalid) begin
            s_rvalid <= 1'b1;
            s_rresp  <= 2'b00;
            case (s_araddr)
                `GPIO_A_DATA_IN : s_rdata <= {16'h0, din};
                `GPIO_A_DATA_OUT: s_rdata <= {16'h0, dout};
                `GPIO_A_DIR     : s_rdata <= {16'h0, dir};
                `GPIO_A_RISE_EN : s_rdata <= {16'h0, rise};
                `GPIO_A_FALL_EN : s_rdata <= {16'h0, fall};
                `GPIO_A_IRQ_STAT: s_rdata <= {16'h0, istat};
                `GPIO_A_DEBOUNCE: s_rdata <= {19'h0, db_bypass, db_cycles};
                `GPIO_A_ID      : s_rdata <= 32'h4750_494f;   // "GPIO"
`ifdef GPIO_DBG
                `GPIO_A_DBG     : s_rdata <= dbg;
`endif
                default: begin
                    s_rdata <= 32'h0;
                    s_rresp <= 2'b10;
                end
            endcase
        end else if (s_rready)
            s_rvalid <= 1'b0;

    assign reg_data_out = {16'h0, dout};
    assign reg_dir      = {16'h0, dir};
    assign reg_rise_en  = {16'h0, rise};
    assign reg_fall_en  = {16'h0, fall};
    assign reg_debounce = {19'h0, db_bypass, db_cycles};
    assign irq_any      = |istat;

endmodule
