module test_mod1 #(parameter int WIDTH = 8) (
    input logic clk,
    input logic rst_n,
    input logic [WIDTH-1:0] data_in,
    output logic [WIDTH-1:0] data_out
);

    assign data_out = data_in;
endmodule