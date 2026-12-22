#!/usr/bin/env python3
"""Extract module ports, parameters, interfaces, and signal roles from Verilog/SystemVerilog RTL."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyslang

rtl_root_path = Path("data/rtl")
out_dir = Path("out")
unsupported_log = Path("results/unsupported.txt")

WIDTH_COMMENT_RE = re.compile(r"\b(\d+)\s*[- ]?bit\b", re.IGNORECASE)
# Require direction word at start of comment or tied to port/signal/handshake to avoid false positives (e.g., "output enable")
DIR_COMMENT_RE = re.compile(
    r"^\s*(input|output|inout)\b|\b(input|output|inout)\s+(?:port|signal|pin|handshake|bus)\b",
    re.IGNORECASE,
)

# Signal role & bus protocol classifiers derived from open-source cores, peripherals, and memories
SIGNAL_ROLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("clock",       re.compile(r"(?:^|_)(?:p?h?a?s?m?clk|clock|sclk|sck|ck_[pn]|tck)(?:_|$|\d)", re.IGNORECASE)),
    ("reset_n",     re.compile(r"(?:^|_)(?:p?h?a?s?m?(?:rst|reset)n|rst_n|rst_ni|rstn|reset_n|presetn|hresetn|aresetn|trst_n)(?:_|$)", re.IGNORECASE)),
    ("reset_pos",   re.compile(r"(?:^|_)(?:i_rst|rst|reset|rst_i|sync_rst|soft_rst)(?:_|$)", re.IGNORECASE)),
    ("axi_stream",   re.compile(r"(?:^|_)(?:[sm]_)?axis_|(?:^|_)(?:tdata|tvalid|tready|tlast|tkeep|tstrb|tuser|tid|tdest)(?:_|$)", re.IGNORECASE)),
    ("axi",          re.compile(r"(?:^|_)(?:awaddr|awvalid|awready|wdata|wstrb|wvalid|wready|bresp|bvalid|bready|araddr|arvalid|arready|rdata|rresp|rvalid|rready|axi_)", re.IGNORECASE)),
    ("apb",         re.compile(r"(?:^|_)(?:psel|penable|pwrite|paddr|pwdata|prdata|pstrb|pready|pslverr|apb_)", re.IGNORECASE)),
    ("ahb",         re.compile(r"(?:^|_)(?:hsel|haddr|htrans|hwrite|hsize|hburst|hwdata|hrdata|hready|hresp|ahb_)", re.IGNORECASE)),
    ("wishbone",    re.compile(r"(?:^|_)(?:wb_|ibus_|dbus_)(?:adr|dat|rdt|we|sel|cyc|stb|ack|err)", re.IGNORECASE)),
    ("obi_regintf", re.compile(r"(?:^|_)(?:instr_|data_|reg_)(?:req|gnt|rvalid|we|be|addr|wdata|rdata|rsp)", re.IGNORECASE)),
    ("tilelink",    re.compile(r"(?:^|_)(?:auto_tl_|tl_.*(?:a|b|c|d|e)_(?:valid|ready|bits))", re.IGNORECASE)),
    ("cvxif",       re.compile(r"(?:^|_)(?:cvxif_|x_issue_|x_register_|x_commit_|x_mem_|x_result_)", re.IGNORECASE)),
    ("spi",         re.compile(r"(?:^|_)(?:mosi|miso|sclk|sck|cs_n|csb|ss_n|spi_sd|qspi_)", re.IGNORECASE)),
    ("i2c",         re.compile(r"(?:^|_)(?:scl|sda)(?:_i|_o|_oe|_t|$)", re.IGNORECASE)),
    ("usb",         re.compile(r"(?:^|_)(?:usb_dp|usb_dn|utmi_|ulpi_)", re.IGNORECASE)),
    ("uart",        re.compile(r"(?:^|_)(?:txd|rxd|uart_tx|uart_rx|rts_n|cts_n)", re.IGNORECASE)),
    ("dram_ddr",    re.compile(r"(?:^|_)(?:ddr_|dram_)?(?:dq|dqs_[pn]|ras_n|cas_n|ba|cke|odt|dm)(?:_|$)", re.IGNORECASE)),
    ("sram_rom",    re.compile(r"(?:^|_)(?:sram_|ram_|rom_|mem_)(?:cs|ce|we|be|wmask|addr|wdata|rdata|din|dout|req|rvalid)", re.IGNORECASE)),
    ("reg_sideband", re.compile(r"^(?:reg_|hw_)", re.IGNORECASE)),
    ("interrupt",    re.compile(r"(?:^|_)(?:irq|intr|ipi|time_irq|eoi|trap)(?:_|$|\d)", re.IGNORECASE)),
    ("debug_jtag",  re.compile(r"(?:^|_)(?:debug_req|jtag_|tdi|tdo|tms|trst|scan_cg|test_mode|hart_?id)", re.IGNORECASE)),
]


@dataclass(frozen=True)
class UnsupportedEntry:
    file: str
    line: int
    construct: str
    action: str


class UnsupportedLogger:
    def __init__(self) -> None:
        self.entries: list[UnsupportedEntry] = []

    def log(self, file: Path | str, line: int, construct: str, action: str) -> None:
        clean_construct = " ".join(str(construct).split())
        self.entries.append(
            UnsupportedEntry(
                file=Path(file).as_posix(),
                line=int(line),
                construct=clean_construct,
                action=action.strip(),
            )
        )

    def write(self, out_path: Path = Path("results/unsupported.txt")) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        unique = sorted(set(self.entries), key=lambda e: (e.file, e.line, e.construct))
        lines = [
            "file | line | construct | what_was_done",
            "-" * 72,
        ]
        if unique:
            for e in unique:
                lines.append(f"{e.file} | {e.line} | {e.construct} | {e.action}")
        else:
            lines.append("none | 0 | none | no unsupported constructs encountered")
        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def format_diagnostics(sm: pyslang.SourceManager, diag: Any, fallback_file: Path) -> tuple[str, int, str]:
    loc = getattr(diag, "location", None)
    file_name = sm.getFileName(loc) if loc else ""
    line_no = sm.getLineNumber(loc) if file_name else 0
    try:
        raw = pyslang.DiagnosticEngine.reportAll(sm, [diag]).strip()
        msg = raw.splitlines()[0] if raw else str(getattr(diag, "code", "diagnostic"))
    except Exception:
        msg = str(getattr(diag, "code", "diagnostic"))
    return (file_name or fallback_file.as_posix()), int(line_no), msg


def _compute_type_bit_width(sv_type: Any) -> tuple[int, str]:
    """Compute bit width for scalars, packed vectors, packed structs, and fixed unpacked arrays."""
    if sv_type is None:
        return 0, "unknown"
    try:
        if bool(getattr(sv_type, "isIntegral", False)):
            return int(sv_type.bitWidth), "integral"
    except Exception:
        pass

    # Fixed-size unpacked arrays (e.g., Ibex `pmp_addr_i [16]`, CVA6 `irq_i [1:0]`, SRAM banks)
    kind_name = str(getattr(sv_type, "kind", "")).split(".")[-1]
    if "UnpackedArray" in kind_name or hasattr(sv_type, "elementType"):
        elem = getattr(sv_type, "elementType", None)
        rng = getattr(sv_type, "range", None)
        if elem is not None and rng is not None:
            elem_w, elem_kind = _compute_type_bit_width(elem)
            try:
                count = int(getattr(rng, "width", 0))
                if count <= 0:
                    count = abs(int(getattr(rng, "left", 0)) - int(getattr(rng, "right", 0))) + 1
            except Exception:
                count = 0
            if elem_w > 0 and count > 0:
                return elem_w * count, f"unpacked_array[{count}]_of_{elem_kind}"

    return 0, kind_name or "non_integral"


def classify_signals(ports: list[dict[str, Any]], iface_ports: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Group ports and SV interface ports by architectural role and detected protocol."""
    roles: dict[str, list[str]] = {}
    for p in ports:
        name = p["name"]
        for role, rx in SIGNAL_ROLE_PATTERNS:
            if rx.search(name):
                roles.setdefault(role, []).append(name)
                break
    for ip in iface_ports:
        label = f"{ip['name']} ({ip.get('interface', 'iface')}.{ip.get('modport', '')})".rstrip(".")
        roles.setdefault("sv_interface", []).append(label)
    return roles


def detect_comment_conflicts(rtl_path: Path, ports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lines = rtl_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    conflicts: list[dict[str, Any]] = []
    dir_aliases = {"in": "input", "out": "output", "inout": "inout"}

    for port in ports:
        line_no = port["line"]
        if not (1 <= line_no <= len(lines)):
            continue

        raw_line = lines[line_no - 1]
        comment = ""
        if "//" in raw_line:
            comment = raw_line.split("//", 1)[1].strip()
        else:
            m_blk = re.search(r"/\*(.*?)\*/", raw_line)
            if m_blk:
                comment = m_blk.group(1).strip()
        if not comment:
            continue

        m_width = WIDTH_COMMENT_RE.search(comment)
        if m_width and port["width"] > 0 and int(m_width.group(1)) != port["width"]:
            conflicts.append({
                "file": port["file"],
                "line": line_no,
                "symbol": port["name"],
                "kind": "width_conflict",
                "code_value": port["width"],
                "comment_value": int(m_width.group(1)),
                "comment": comment,
            })

        m_dir = DIR_COMMENT_RE.search(comment)
        if m_dir:
            found_dir = (m_dir.group(1) or m_dir.group(2)).lower()
            code_dir = dir_aliases.get(port["dir"], port["dir"])
            if found_dir != code_dir:
                conflicts.append({
                    "file": port["file"],
                    "line": line_no,
                    "symbol": port["name"],
                    "kind": "direction_conflict",
                    "code_value": code_dir,
                    "comment_value": found_dir,
                    "comment": comment,
                })

    return conflicts


def parse_parameter_values(val: Any) -> int | str:
    s = str(val)
    try:
        return int(val.value)
    except Exception:
        try:
            return int(s)
        except Exception:
            return s


def iter_instances(instances: Any):
    """Yield top instances and any nested submodule instances."""
    for inst in instances:
        yield inst
        for member in inst.body:
            if member.kind == pyslang.ast.SymbolKind.Instance:
                yield from iter_instances([member])


def _compile_with_driver(
    rtl_path: Path,
    extra_files: list[Path] | None = None,
    include_dirs: list[Path] | None = None,
    defines: list[str] | None = None,
) -> tuple[Any, Any]:
    """Compile RTL via pyslang.driver.Driver so --timescale, -I includes, and -D defines work uniformly."""
    drv = pyslang.driver.Driver()
    drv.addStandardArgs()

    cmd_parts = ["slang", "--timescale", "1ns/1ps"]
    seen_inc: set[str] = set()
    for inc in (include_dirs or []):
        inc_p = Path(inc).as_posix()
        if inc_p not in seen_inc:
            cmd_parts.extend(["-I", f'"{inc_p}"'])
            seen_inc.add(inc_p)
    for macro in (defines or []):
        cmd_parts.extend(["-D", macro])

    seen_files: set[Path] = set()
    for ef in (extra_files or []):
        rp = Path(ef).resolve()
        if rp == rtl_path.resolve() or rp in seen_files:
            continue
        seen_files.add(rp)
        cmd_parts.append(f'"{Path(ef).as_posix()}"')
    cmd_parts.append(f'"{rtl_path.as_posix()}"')

    if not drv.parseCommandLine(" ".join(cmd_parts), pyslang.driver.CommandLineOptions()):
        return None, None
    if not drv.processOptions():
        return None, None
    # Still createCompilation() even if parseAllSources() sees a missing `include so diagnostics & partial AST survive
    drv.parseAllSources()
    comp = drv.createCompilation()
    return comp, comp.sourceManager


def extract_module(
    rtl_path: Path,
    extra_files: list[Path] | None = None,
    include_dirs: list[Path] | None = None,
    defines: list[str] | None = None,
    logger: UnsupportedLogger | None = None,
) -> list[dict[str, Any]]:
    rtl_path = Path(rtl_path)
    inc_dirs = list(include_dirs or [])
    if rtl_path.parent not in inc_dirs:
        inc_dirs.append(rtl_path.parent)

    compilation, sm = _compile_with_driver(
        rtl_path,
        extra_files=extra_files,
        include_dirs=inc_dirs,
        defines=defines,
    )
    if compilation is None:
        if logger is not None:
            logger.log(rtl_path, 0, "driver failed to parse sources", "aborted compilation for file")
        return []

    for diag in compilation.getAllDiagnostics():
        if diag.isError() and logger is not None:
            d_file, d_line, d_msg = format_diagnostics(sm, diag, rtl_path)
            logger.log(d_file, d_line, d_msg, "logged compilation error; continued extraction")

    results: list[dict[str, Any]] = []
    seen_modules: set[str] = set()
    root = compilation.getRoot()

    for inst in iter_instances(root.topInstances):
        body = inst.body
        inst_file = Path(sm.getFileName(body.location)).name
        if inst_file != rtl_path.name or body.name in seen_modules:
            continue
        seen_modules.add(body.name)

        ports: list[dict[str, Any]] = []
        params: list[dict[str, Any]] = []
        interface_ports: list[dict[str, Any]] = []
        type_params: list[dict[str, Any]] = []

        for member in body:
            mk = member.kind
            if mk == pyslang.ast.SymbolKind.Port:
                direction = str(member.direction).split(".")[-1].lower()
                line_no = sm.getLineNumber(member.location)
                width, type_kind = _compute_type_bit_width(getattr(member, "type", None))

                if width <= 0 and logger is not None:
                    logger.log(
                        rtl_path,
                        line_no,
                        f"unsupported port type '{member.type}' ({type_kind}) on '{member.name}'",
                        "set width to 0 and logged as unsupported",
                    )

                ports.append({
                    "name": member.name,
                    "dir": direction,
                    "width": width,
                    "file": rtl_path.as_posix(),
                    "line": line_no,
                })

            elif mk == pyslang.ast.SymbolKind.InterfacePort:
                line_no = sm.getLineNumber(member.location)
                iface_def = getattr(member, "interfaceDef", None)
                iface_name = getattr(iface_def, "name", "unknown_interface")
                modport = getattr(member, "modport", "") or ""
                interface_ports.append({
                    "name": member.name,
                    "interface": str(iface_name),
                    "modport": str(modport),
                    "file": rtl_path.as_posix(),
                    "line": line_no,
                })

            elif mk == pyslang.ast.SymbolKind.Parameter:
                if getattr(member, "isLocalParam", False):
                    continue
                params.append({
                    "name": member.name,
                    "default": parse_parameter_values(member.value),
                    "file": rtl_path.as_posix(),
                    "line": sm.getLineNumber(member.location),
                })

            elif mk == pyslang.ast.SymbolKind.TypeParameter:
                if getattr(member, "isLocalParam", False):
                    continue
                target_t = getattr(member, "targetType", None)
                type_params.append({
                    "name": member.name,
                    "default_type": str(getattr(target_t, "type", target_t)),
                    "file": rtl_path.as_posix(),
                    "line": sm.getLineNumber(member.location),
                })

        conflicts = detect_comment_conflicts(rtl_path, ports)
        signal_roles = classify_signals(ports, interface_ports)

        results.append({
            "module": body.name,
            "file": rtl_path.as_posix(),
            "ports": ports,
            "params": params,
            "interface_ports": interface_ports,
            "type_params": type_params,
            "signal_roles": signal_roles,
            "conflicts": conflicts,
        })

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract Verilog/SV ports, parameters, interfaces, and signal roles.")
    parser.add_argument("--define", action="append", default=[], help="Preprocessor define (e.g., GPIO_DBG)")
    parser.add_argument("--include-dir", action="append", default=[], help="Additional include search directories")
    args = parser.parse_args()

    out_dir.mkdir(parents=True, exist_ok=True)
    logger = UnsupportedLogger()

    rtl_files = sorted(list(rtl_root_path.rglob("*.v")) + list(rtl_root_path.rglob("*.sv")))
    extra_inc = [Path(d) for d in args.include_dir]

    for rtl_path in rtl_files:
        if rtl_path.name.endswith("_pkg.sv"):
            continue

        pkgs = sorted(rtl_path.parent.glob("*_pkg.sv"))
        siblings = sorted(list(rtl_path.parent.glob("*.v")) + list(rtl_path.parent.glob("*.sv")))
        extra_files = pkgs + [f for f in siblings if f not in pkgs and f != rtl_path]
        auto_incs = [rtl_path.parent] + extra_inc
        for sub in ("include", "inc", "pkg"):
            for base in (rtl_path.parent, rtl_path.parent.parent):
                cand = base / sub
                if cand.is_dir():
                    auto_incs.append(cand)

        modules = extract_module(
            rtl_path,
            extra_files=extra_files,
            include_dirs=auto_incs,
            defines=args.define,
            logger=logger,
        )

        for mod in modules:
            out_file = out_dir / f"{mod['module']}.ports.json"
            out_file.write_text(json.dumps(mod, indent=2) + "\n", encoding="utf-8")

    logger.write(unsupported_log)


if __name__ == "__main__":
    main()