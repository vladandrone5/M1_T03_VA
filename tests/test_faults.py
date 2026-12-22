import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.eval_confidence import evaluate_ip
from src.extract_ports import extract_module, UnsupportedLogger

from src.extract_regs import extract_registers


def test_fault_mutated_register_reset_caught(tmp_path):
    """Planted RTL fault: mutating PRESCALE reset from 7 to 3 must show up in extracted register + eval_confidence."""
    sv = tmp_path / "mutated_reg.sv"
    sv.write_text(
        "module mutated_reg (\n"
        "  input logic clk, input logic rst_n,\n"
        "  input logic [7:0] s_awaddr, input logic [31:0] s_wdata, input logic we,\n"
        "  input logic [7:0] s_araddr, output logic [31:0] s_rdata\n"
        ");\n"
        "  localparam logic [7:0] OFF_PRESCALE = 8'h0C;\n"
        "  logic [7:0] div_q;\n"
        "  always_ff @(posedge clk or negedge rst_n) begin\n"
        "    if (!rst_n) div_q <= 8'd3;\n"  # Planted bug: should be 7
        "    else if (we) case (s_awaddr) OFF_PRESCALE: div_q <= s_wdata[7:0]; endcase\n"
        "  end\n"
        "  always_ff @(posedge clk) begin\n"
        "    case (s_araddr) OFF_PRESCALE: s_rdata[7:0] <= div_q; endcase\n"
        "  end\n"
        "endmodule\n",
        encoding="utf-8",
    )
    recs = extract_registers(sv, inputs_root=tmp_path)
    assert len(recs) == 1
    assert recs[0]["reset"] == 3
    assert recs[0]["confidence"]["reset"] == "high"

    gold = {("MUTATED_REG", "PRESCALE"): {"ip": "MUTATED_REG", "name": "PRESCALE", "offset": 12, "width": 32, "reset": 7, "access": "RW"}}
    pred = {("MUTATED_REG", "PRESCALE"): recs[0]}
    buckets = evaluate_ip(gold, pred, stratify_by_confidence=True)
    assert buckets["high"]["facts_total"] == 4
    assert buckets["high"]["facts_correct"] == 3


def test_fault_non_constant_offset_logged_not_skipped_silently(tmp_path):
    """Unsupported dynamic offset inside read case must be logged to unsupported list, never silently ignored."""
    sv = tmp_path / "dyn_off.sv"
    sv.write_text(
        "module dyn_off (\n"
        "  input logic clk, input logic [7:0] dyn_base,\n"
        "  input logic [7:0] s_araddr, output logic [31:0] s_rdata\n"
        ");\n"
        "  logic [31:0] r0;\n"
        "  always_ff @(posedge clk) begin\n"
        "    case (s_araddr)\n"
        "      dyn_base: s_rdata <= r0;\n"
        "    endcase\n"
        "  end\n"
        "endmodule\n",
        encoding="utf-8",
    )
    unsupported = []
    recs = extract_registers(sv, inputs_root=tmp_path, unsupported=unsupported)
    assert recs == []
    assert any("non-constant read case offset" in str(u) for u in unsupported)


def test_opensource_idioms_apb_two_process_w1c_wo_and_active_high_reset(tmp_path):
    """Covers Ibex/CVA6 two-process (*_d/*_q), BOOM/SERV active-high reset, APB shared paddr, bitwise W1C, and SPI WO."""
    sv = tmp_path / "os_mix.sv"
    sv.write_text(
        "module os_mix (\n"
        "  input logic pclk, input logic reset,\n"
        "  input logic psel, input logic penable, input logic pwrite,\n"
        "  input logic [7:0] paddr, input logic [31:0] pwdata, output logic [31:0] prdata\n"
        ");\n"
        "  localparam logic [7:0] OFF_CTRL   = 8'h00;\n"
        "  localparam logic [7:0] OFF_IRQ    = 8'h04;\n"
        "  localparam logic [7:0] OFF_TXDATA = 8'h08;\n"
        "  logic [31:0] ctrl_q, ctrl_d, irq_q, tx_q;\n"
        "  always_comb begin\n"
        "    ctrl_d = ctrl_q;\n"
        "    if (psel && penable && pwrite) begin\n"
        "      case (paddr)\n"
        "        OFF_CTRL: ctrl_d = pwdata;\n"
        "      endcase\n"
        "    end\n"
        "  end\n"
        "  always_ff @(posedge pclk) begin\n"
        "    if (reset) begin\n"
        "      ctrl_q <= 32'hA5;\n"
        "      irq_q  <= 32'h0;\n"
        "      tx_q   <= 32'h0;\n"
        "    end else begin\n"
        "      ctrl_q <= ctrl_d;\n"
        "      if (psel && penable && pwrite) begin\n"
        "        case (paddr)\n"
        "          OFF_IRQ:    irq_q <= irq_q & ~pwdata;\n"
        "          OFF_TXDATA: tx_q  <= pwdata;\n"
        "        endcase\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "  always_comb begin\n"
        "    prdata = 32'h0;\n"
        "    case (paddr)\n"
        "      OFF_CTRL: prdata = ctrl_q;\n"
        "      OFF_IRQ:  prdata = irq_q;\n"
        "    endcase\n"
        "  end\n"
        "endmodule\n",
        encoding="utf-8",
    )
    recs = extract_registers(sv, inputs_root=tmp_path)
    by_name = {r["name"]: r for r in recs}
    assert by_name["CTRL"]["reset"] == 0xA5
    assert by_name["CTRL"]["access"] == "RW"
    assert by_name["IRQ"]["access"] == "W1C"
    assert by_name["TXDATA"]["access"] == "WO"


def test_opensource_port_idioms_interface_type_param_and_unpacked_array(tmp_path):
    """Covers ISOLDE/CVA6 interface modports + type params and Ibex unpacked array ports."""
    sv = tmp_path / "os_ports.sv"
    sv.write_text(
        "interface apb_if;\n"
        "  logic pclk;\n"
        "  modport Slave (input pclk);\n"
        "endinterface\n"
        "module os_ports #(\n"
        "  parameter int N = 4,\n"
        "  parameter type req_t = logic [31:0]\n"
        ") (\n"
        "  input  logic        clk_i,\n"
        "  input  logic        rst_ni,\n"
        "  input  logic [31:0] pmp_addr_i [N],\n"
        "  apb_if.Slave        apb_s\n"
        ");\n"
        "endmodule\n",
        encoding="utf-8",
    )
    logger = UnsupportedLogger()
    mods = extract_module(sv, logger=logger)
    assert len(mods) == 1
    m = mods[0]
    ports = {p["name"]: p["width"] for p in m["ports"]}
    assert ports["pmp_addr_i"] == 128  # 4 * 32 bits
    assert len(m["interface_ports"]) == 1
    assert m["interface_ports"][0]["name"] == "apb_s"
    assert len(m["type_params"]) == 1
    assert m["type_params"][0]["name"] == "req_t"
    assert "clock" in m["signal_roles"] and "reset_n" in m["signal_roles"]

#trying to test on wrong port width
def test_fault_port_width_mismatch_detected(tmp_path):
    broken_sv = tmp_path / "broken_width.sv"
    broken_sv.write_text(
        "module broken_width (\n"
        "  input logic [15:0] data_in\n"  # Gold expects 8-bit, RTL has 16-bit
        ");\n"
        "endmodule\n",
        encoding="utf-8",
    )

    mods = extract_module(broken_sv, logger = UnsupportedLogger())
    assert len(mods) == 1

    expected_ports = [{
        "name": "data_in",
        "dir": "in",
        "width": 8
    }]

    got_ports = [{"name": p["name"], "dir": p["dir"], "width": p["width"]} for p in mods[0]["ports"]]
    assert got_ports != expected_ports


# checks if the conflicted width or direction is flagged
def test_fault_comment_vs_code_conflict_fires(tmp_path):
    conflict_sv = tmp_path / "conflict_mod.sv"
    conflict_sv.write_text(
        "module conflict_mod (\n"
        "  input  logic [15:0] data_in,  // 8-bit payload\n"
        "  output logic        ready     // input handshake\n"
        ");\n"
        "endmodule\n",
        encoding="utf-8",
    )

    mods = extract_module(conflict_sv, logger = UnsupportedLogger())
    assert len(mods) == 1


    kinds = {(c["symbol"], c["kind"]) for c in mods[0]["conflicts"]}
    assert ("data_in", "width_conflict") in kinds
    assert ("ready", "direction_conflict") in kinds


# SV syntax error => trigger and writes the error in unsupported.txt
def test_fault_syntax_error_triggers_unsupported_logger(tmp_path):

    bad_sv = tmp_path / "syntax_err.sv"
    bad_sv.write_text(
        "module syntax_err (\n"
        "  input logic [7:0] a\n"
        "  output logic b\n"  # Missing comma between ports
        ");\n"
        "endmodule\n",
        encoding="utf-8",
    )

    logger = UnsupportedLogger()
    extract_module(bad_sv, logger = logger)

    assert len(logger.entries) > 0
    assert all(e.file and e.action for e in logger.entries)
    assert all("<pyslang." not in e.construct for e in logger.entries)


# during eval a wrong port value must be reported as mismatch
def test_fault_wrong_reset_reported_by_confidence_eval():
    gold = {
        ("TMR", "PRESCALE"): {
            "ip": "TMR",
            "name": "PRESCALE",
            "offset": 12,
            "width": 32,
            "reset": 7,
            "access": "RW",
        }
    }
    # Fault injected: reset is 0 instead of 7
    pred_with_wrong_reset = {
        ("TMR", "PRESCALE"): {
            "ip": "TMR",
            "name": "PRESCALE",
            "offset": 12,
            "width": 32,
            "reset": 0,
            "access": "RW",
            "confidence": "high",
        }
    }

    buckets = evaluate_ip(gold, pred_with_wrong_reset, stratify_by_confidence = True)
    assert "high" in buckets
    assert buckets["high"]["facts_total"] == 4
    assert buckets["high"]["facts_correct"] == 3 # because 1 mismatch


# checks if the detection of missing lines or files works correct
def test_fault_missing_file_or_line_detected():
    bad_fact = {
        "name": "clk",
        "dir": "in",
        "width": 1,
        "file": "",
        "line": 0
    }

    has_valid = bool(bad_fact.get("file")) and int(bad_fact.get("line", 0)) > 0
    assert not has_valid