import sys
import json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])) # for test compatibility

from src.extract_ports import extract_module, UnsupportedLogger

def test_module1():
    #unsupported = []
    logger = UnsupportedLogger()
    mods = extract_module(Path("data/hand/test_mod1.sv"), logger = logger)

    assert len(mods) == 1
    m = mods[0]
    assert m["module"] == "test_mod1"
    assert m["params"] == [
        {"name": "WIDTH", "default": 8, "file": "data/hand/test_mod1.sv", "line": 1}
    ]
    names = {p["name"]: (p["dir"], p["width"]) for p in m["ports"]}
    assert names == {
        "clk": ("in", 1),
        "rst_n": ("in", 1),
        "data_in": ("in", 8),
        "data_out": ("out", 8),
    }
    assert all(p.get("file") and p.get("line") for p in m["ports"])


def test_module2():
    #unsupported = []
    logger = UnsupportedLogger()
    mods = extract_module(Path("data/hand/test_mod2.sv"), logger = logger)

    assert len(mods) == 1
    m = mods[0]
    assert m["module"] == "test_mod2"
    assert len(m["params"]) == 2
    names = {p["name"]: (p["dir"], p["width"]) for p in m["ports"]}
    assert names == {
        "addr": ("in", 4),
        "bus_io": ("inout", 16),
        "valid": ("out", 1),
    }
    assert all(p.get("file") and p.get("line") for p in m["ports"])
    assert all(p.get("file") and p.get("line") for p in m["params"])


def test_uart_if_matches_seed():
    
    seed = json.loads(Path("data/seed/uart_tx_ports.json").read_text(encoding = "utf-8"))

    #unsupported = []
    
    logger = UnsupportedLogger()
    mods = extract_module(
        Path("data/rtl/third_party/verilog-uart/uart_tx.v"),
        logger = logger,
    )

    assert len(mods) == 1
    m = mods[0]

    assert m["module"] == seed["module"]
    assert Path(m["file"]).name == Path(seed["file"]).name

    # Compare core port and parameter facts against the M1 seed
    got_ports = [{k: p[k] for k in ("name", "dir", "width", "line")} for p in m["ports"]]
    got_params = [{k: p[k] for k in ("name", "default", "line")} for p in m["params"]]
    assert got_ports == seed["ports"]
    assert got_params == seed["params"]

    # Verify M2 file + line metadata on every extracted fact
    assert all(p.get("file") and p.get("line") for p in m["ports"])
    assert all(p.get("file") and p.get("line") for p in m["params"])


def test_all_modules_match_gold():
    gold_path = Path("data/hand/ports_gold.json")
    gold = json.loads(gold_path.read_text(encoding = "utf-8"))

    for mod_name, expected in gold.items():
        out_path = Path("out") / f"{mod_name}.ports.json"
        assert out_path.exists(), f"missing extracted output: {out_path}"
        got = json.loads(out_path.read_text(encoding = "utf-8"))


        assert got["module"] == mod_name
        got_ports = [{"name": p["name"], "dir": p["dir"], "width": p["width"]} for p in got["ports"]]
        got_params = [{"name": p["name"], "default": p["default"]} for p in got["params"]]

        assert got_ports == expected["ports"], f"Port mismatch in {mod_name}"
        assert got_params == expected["params"], f"Param mismatch in {mod_name}"

        assert all(p.get("file") and p.get("line", 0) > 0 for p in got["ports"])
        assert all(p.get("file") and p.get("line", 0) > 0 for p in got["params"])


# Tests for verifying compatibility with the .sv files or .v files

def test_supported_ansi_and_localparam_filtered(tmp_path):
    sv = tmp_path / "ansi_mod.sv"
    sv.write_text(
        "module ansi_mod #(parameter int W = 12, parameter int DEPTH = 4) (\n"
        "  input  logic         clk,\n"
        "  input  logic [W-1:0] din,\n"
        "  inout  wire  [3:0]   dio,\n"
        "  output logic [W-1:0] dout\n"
        ");\n"
        "  localparam int INTERNAL_ONLY = 99;\n"
        "endmodule\n",
        encoding="utf-8",
    )

    logger = UnsupportedLogger()
    mods = extract_module(sv, logger = logger)

    assert len(mods) == 1
    m = mods[0]

    #excluded the localparams
    assert [(p["name"], p["default"]) for p in m["params"]] == [("W", 12), ("DEPTH", 4)]
    assert {p["name"]: (p["dir"], p["width"]) for p in m["ports"]} == {
        "clk": ("in", 1),
        "din": ("in", 12),
        "dio": ("inout", 4),
        "dout": ("out", 12),
    }

    assert logger.entries == []


def test_supported_non_ansi_verilog(tmp_path):
    v = tmp_path / "non_ansi.v"
    v.write_text(
        "module non_ansi (clk, bus, done);\n"
        "  parameter WIDTH = 16;\n"
        "  input clk;\n"
        "  input [WIDTH-1:0] bus;\n"
        "  output done;\n"
        "endmodule\n",
        encoding="utf-8",
    )

    logger = UnsupportedLogger()
    mods = extract_module(v, logger = logger)

    assert len(mods) == 1
    m = mods[0]
    assert [(p["name"], p["default"]) for p in m["params"]] == [("WIDTH", 16)]
    assert {p["name"]: (p["dir"], p["width"]) for p in m["ports"]} == {
        "clk": ("in", 1),
        "bus": ("in", 16),
        "done": ("out", 1),
    }


def test_unsupported_construct_logged_readably(tmp_path):
    sv = tmp_path / "unsup_mod.sv"
    sv.write_text(
        '`include "nonexistent_header.svh"\n'
        "module unsup_mod (\n"
        "  input logic clk,\n"
        "  input real  analog_in\n"
        ");\n"
        "endmodule\n",
        encoding="utf-8",
    )

    logger = UnsupportedLogger()
    mods = extract_module(sv, logger = logger)

    assert len(logger.entries) >= 1
    out_txt = tmp_path / "unsupported_txt"
    logger.write(out_txt)
    content = out_txt.read_text(encoding = "utf-8")

    #checking the "readable format"
    assert "file | line | construct | what_was_done" in content
    assert "<pyslang." not in content
    assert "unsup_mod.sv" in content

    if mods:
        analog = [p for p in mods[0]["ports"] if p["name"] == "analog_in"]
        assert analog and analog[0]["width"] == 0