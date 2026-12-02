import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.extract_regs import extract_registers, write_jsonl


def test_tmr_lite_all_registers():
    unsupported: list[str] = []
    recs = extract_registers(
        Path("data/rtl/tmr/tmr_lite.sv"),
        extra_files=[Path("data/rtl/tmr/tmr_pkg.sv")],
        include_dirs=[Path("data/rtl/tmr")],
        unsupported=unsupported,
    )
    assert unsupported == []
    by_name = {r["name"]: r for r in recs}

    expected = {
        "CTRL":     (0x00, 0x00000000, "RW"),
        "LOAD":     (0x04, 0x0000FFFF, "RW"),
        "COUNT":    (0x08, 0x00000000, "RO"),
        "PRESCALE": (0x0C, 0x00000007, "RW"),  # RTL uses TMR_PRESCALE_RST=7 (not comment's 3)
        "STATUS":   (0x10, 0x00000001, "RO"),  # 2'b01
        "IRQ_EN":   (0x14, 0x00000000, "RW"),
        "IRQ_STAT": (0x18, 0x00000000, "W1C"),
        "SCRATCH":  (0x1C, 0x00000000, "RW"),
        "ID":       (0x20, 0x544D5201, "RO"),
        "VERSION":  (0x24, 0x00010002, "RO"),  # VER_MAJOR=1, VER_MINOR=2 (not comment's 1.1)
    }

    assert set(by_name.keys()) == set(expected.keys())
    for name, (off, rst, acc) in expected.items():
        r = by_name[name]
        assert r["id"] == f"TMR-{name}"
        assert r["ip"] == "TMR"
        assert r["offset"] == off
        assert r["reset"] == rst
        assert r["access"] == acc
        assert r["width"] == 32


def test_tmr_matches_seed_registers():
    seed_lines = Path("data/seed/tmr_lite_two_registers.reg.jsonl").read_text(encoding="utf-8").splitlines()
    seed = {json.loads(line)["id"]: json.loads(line) for line in seed_lines if line.strip()}

    recs = extract_registers(
        Path("data/rtl/tmr/tmr_lite.sv"),
        extra_files=[Path("data/rtl/tmr/tmr_pkg.sv")],
        include_dirs=[Path("data/rtl/tmr")],
    )
    by_id = {r["id"]: r for r in recs}

    for reg_id, s in seed.items():
        assert reg_id in by_id
        for key in ("id", "ip", "kind", "name", "offset", "width", "reset", "access"):
            assert by_id[reg_id][key] == s[key], f"{reg_id}.{key} mismatch"


def test_gpio_lite_default_and_dbg_config():
    recs_def = extract_registers(
        Path("data/rtl/gpio/gpio_lite.sv"),
        include_dirs=[Path("data/rtl/gpio")],
    )
    by_name_def = {r["name"]: r for r in recs_def}
    assert len(by_name_def) == 8
    assert "DBG" not in by_name_def
    assert by_name_def["DATA_IN"]["access"] == "RO"
    assert by_name_def["IRQ_STAT"]["access"] == "W1C"
    assert by_name_def["DEBOUNCE"]["reset"] == 16
    assert len(by_name_def["DEBOUNCE"]["fields"]) == 2
    assert by_name_def["ID"]["reset"] == 0x4750494F

    recs_dbg = extract_registers(
        Path("data/rtl/gpio/gpio_lite.sv"),
        include_dirs=[Path("data/rtl/gpio")],
        defines=["GPIO_DBG"],
    )
    by_name_dbg = {r["name"]: r for r in recs_dbg}
    assert len(by_name_dbg) == 9
    assert by_name_dbg["DBG"]["offset"] == 0x20
    assert by_name_dbg["DBG"]["reset"] == 0xDEADBEEF
    assert by_name_dbg["DBG"]["access"] == "RW"


def test_schema_validation_passes(tmp_path):
    recs = extract_registers(
        Path("data/rtl/tmr/tmr_lite.sv"),
        extra_files=[Path("data/rtl/tmr/tmr_pkg.sv")],
        include_dirs=[Path("data/rtl/tmr")],
    )
    out_file = tmp_path / "tmr.reg.jsonl"
    write_jsonl(recs, out_file)

    for target in [
        "data/seed/tmr_lite_two_registers.reg.jsonl",
        "data/hand/three_registers.reg.jsonl",
        str(out_file),
    ]:
        res = subprocess.run(
            [sys.executable, "common/validate.py", target, "--inputs", "data"],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{target} failed:\n{res.stdout}\n{res.stderr}"