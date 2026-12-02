// tmr_defines.svh -- reset values that SW asked to keep in one place
// (RP 2026-03) moved here from tmr_lite.sv so the driver header generator can grep them
`ifndef TMR_DEFINES_SVH
`define TMR_DEFINES_SVH

`define TMR_LOAD_RST      32'h0000_FFFF   // 65535 ticks, ~1 ms @ 64 MHz w/o prescaler
`define TMR_PRESCALE_RST  8'd7            // div by 8
`define TMR_ID_VALUE      32'h544D_5201   // "TMR" + rev
// `define TMR_ID_VALUE   32'h544D_5200   // rev0 - do not use

`endif
