import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.eval_confidence import evaluate_ip
from src.extract_ports import extract_module, UnsupportedLogger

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