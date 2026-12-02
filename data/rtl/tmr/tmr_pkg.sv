// tmr_pkg.sv -- register offsets for TMR-Lite
// NOTE: keep in sync with the datasheet table 4-1 (Ioana: last synced at rev 0.8)
package tmr_pkg;

  localparam logic [7:0] OFF_CTRL     = 8'h00;
  localparam logic [7:0] OFF_LOAD     = 8'h04;
  localparam logic [7:0] OFF_COUNT    = OFF_LOAD + 8'd4;
  localparam logic [7:0] OFF_PRESCALE = 8'h0C;
  localparam logic [7:0] OFF_STATUS   = 8'h10;
  localparam logic [7:0] OFF_IRQ_EN   = 8'h14;
  localparam logic [7:0] OFF_IRQ_STAT = 8'h18;
  localparam logic [7:0] OFF_SCRATCH  = 8'h1C;
  // ID/VERSION were at 0x40/0x44 in rev 0.6, moved down to close the hole
  localparam logic [7:0] OFF_ID       = OFF_SCRATCH + 8'd4;
  localparam logic [7:0] OFF_VERSION  = OFF_SCRATCH + 8'd8;

  localparam int unsigned VER_MAJOR = 1;
  localparam int unsigned VER_MINOR = 2;

  typedef enum logic [1:0] {RESP_OKAY = 2'b00, RESP_EXOKAY = 2'b01, RESP_SLVERR = 2'b10, RESP_DECERR = 2'b11} axi_resp_e;

endpackage
