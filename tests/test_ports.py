import sys
import json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])) # for test compatibility

from src.extract_ports import extract_module

def test_module1():
    unsupported = []
    mods = extract_module(Path("data/hand/test_mod1.sv"), unsupported = unsupported)

    assert len(mods) == 1
    m = mods[0]
    assert m["module"] == "test_mod1"
    assert m["params"] == [{"name": "WIDTH", "default": 8, "line": 1}]
    names = {p["name"]: (p["dir"], p["width"]) for p in m["ports"]}
    assert names == {
        "clk": ("in", 1),
        "rst_n": ("in", 1),
        "data_in": ("in", 8),
        "data_out": ("out", 8),
    }


def test_module2():
    unsupported = []
    mods = extract_module(Path("data/hand/test_mod2.sv"), unsupported = unsupported)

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


def test_uart_if_matches_seed():
    
    seed = json.loads(Path("data/seed/uart_tx_ports.json").read_text(encoding = "utf-8"))

    unsupported = []
    mods = extract_module(
        Path("data/rtl/third_party/verilog-uart/uart_tx.v"),
        unsupported = unsupported,
    )

    assert len(mods) == 1
    assert mods[0] == seed