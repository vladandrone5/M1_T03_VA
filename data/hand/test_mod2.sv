module test_mod2 #(parameter int ADDR_W = 4, parameter int DATA_W = 16) (
    input logic [ADDR_W-1:0] addr,
    inout wire [DATA_W-1:0] bus_io,
    output logic valid
);
    assign valid = 1'b0;

endmodule