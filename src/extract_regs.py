#!/usr/bin/env python3
"""Extract register facts (offset, width, reset, access, fields) from SV/Verilog RTL using pyslang."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pyslang

DATA_ROOT = Path("data")
RTL_ROOT = DATA_ROOT / "rtl"
OUT_DIR = Path("out")
UNSUPPORTED_LOG = Path("results/unsupported.txt")

RDATA_RE = re.compile(r"(rdata|prdata)", re.IGNORECASE)
WDATA_RE = re.compile(r"(wdata|pwdata)", re.IGNORECASE)
RST_RE = re.compile(r"(rst|reset)", re.IGNORECASE)


def _is_read_addr(name: str | None) -> bool:
    """Match read address buses (s_araddr, raddr) while excluding write address buses (s_awaddr, waddr)."""
    if not name:
        return False
    low = name.lower()
    if "awaddr" in low or "waddr" in low:
        return False
    return "araddr" in low or "raddr" in low or "addr" in low


def _is_write_addr(name: str | None) -> bool:
    """Match write address buses (s_awaddr, waddr) while excluding read address buses (s_araddr, raddr)."""
    if not name:
        return False
    low = name.lower()
    if "araddr" in low or "raddr" in low:
        return False
    return "awaddr" in low or "waddr" in low or "addr" in low


def _kind(node: Any) -> str:
    return str(getattr(node, "kind", "")).split(".")[-1]


def _format_diag(sm: Any, diag: Any) -> str:
    """Render a pyslang Diagnostic into readable text instead of '<Diagnostic object at 0x...>'."""
    try:
        msg = pyslang.DiagnosticEngine.reportAll(sm, [diag]).strip()
        if msg:
            return " | ".join(line.strip() for line in msg.splitlines() if line.strip())
    except Exception:
        pass
    return str(diag)


def _svint_to_int(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, int):
        return val
    try:
        return int(val.value)
    except Exception:
        pass
    s = str(val).strip().replace("_", "")
    if not s:
        return None
    if s in ("'0", "0"):
        return 0
    m = re.fullmatch(r"(?:\d+)?'([sS])?([hHdDbBoO])([0-9a-fA-F]+)", s)
    if m:
        base = {"h": 16, "d": 10, "b": 2, "o": 8}[m.group(2).lower()]
        return int(m.group(3), base)
    try:
        return int(s, 0)
    except Exception:
        return None


def _bit_width(expr: Any) -> int:
    try:
        return int(expr.type.bitWidth)
    except Exception:
        return 0


def _eval_const(expr: Any, const_env: dict[str, int]) -> int | None:
    if expr is None:
        return None

    c = getattr(expr, "constant", None)
    if c is not None:
        iv = _svint_to_int(c)
        if iv is not None:
            return iv

    k = _kind(expr)
    if k in ("IntegerLiteral", "UnbasedUnsizedIntegerLiteral"):
        return _svint_to_int(getattr(expr, "value", None))

    if k == "NamedValue":
        sym = getattr(expr, "symbol", None)
        if sym is None:
            return None
        if hasattr(sym, "value"):
            iv = _svint_to_int(sym.value)
            if iv is not None:
                return iv
        return const_env.get(sym.name)

    if k == "Conversion":
        return _eval_const(getattr(expr, "operand", None), const_env)

    if k == "RangeSelect":
        base = _eval_const(getattr(expr, "value", None), const_env)
        left = _eval_const(getattr(expr, "left", None), const_env)
        right = _eval_const(getattr(expr, "right", None), const_env)
        if base is None or left is None or right is None:
            return None
        lo, hi = min(left, right), max(left, right)
        return (base >> lo) & ((1 << (hi - lo + 1)) - 1)

    if k == "Concatenation":
        total = 0
        for op in getattr(expr, "operands", []):
            val = _eval_const(op, const_env)
            w = _bit_width(op)
            if val is None or w <= 0:
                return None
            total = (total << w) | (val & ((1 << w) - 1))
        return total

    if k == "BinaryOp":
        lhs = _eval_const(getattr(expr, "left", None), const_env)
        rhs = _eval_const(getattr(expr, "right", None), const_env)
        if lhs is None or rhs is None:
            return None
        op = str(getattr(expr, "op", "")).split(".")[-1]
        ops = {
            "Add": lambda a, b: a + b,
            "Subtract": lambda a, b: a - b,
            "Multiply": lambda a, b: a * b,
            "BinaryAnd": lambda a, b: a & b,
            "BinaryOr": lambda a, b: a | b,
            "BinaryXor": lambda a, b: a ^ b,
            "LogicalShiftLeft": lambda a, b: a << b,
            "LogicalShiftRight": lambda a, b: a >> b,
        }
        return ops[op](lhs, rhs) if op in ops else None

    if k == "UnaryOp":
        operand = _eval_const(getattr(expr, "operand", None), const_env)
        if operand is None:
            return None
        op = str(getattr(expr, "op", "")).split(".")[-1]
        if op == "Plus":
            return operand
        if op == "Minus":
            return -operand
    return None


def _base_var_name(expr: Any) -> str | None:
    if expr is None:
        return None
    k = _kind(expr)
    if k == "NamedValue":
        sym = getattr(expr, "symbol", None)
        return sym.name if sym is not None else None
    if k in ("RangeSelect", "ElementSelect"):
        return _base_var_name(getattr(expr, "value", None))
    if k == "Conversion":
        return _base_var_name(getattr(expr, "operand", None))
    return None


def _collect_var_names(expr: Any) -> set[str]:
    names: set[str] = set()
    if expr is None:
        return names
    if _kind(expr) == "NamedValue":
        sym = getattr(expr, "symbol", None)
        if sym is not None:
            names.add(sym.name)
        return names
    for attr in ("operand", "left", "right", "value", "selector", "cond", "pred"):
        child = getattr(expr, attr, None)
        if child is not None:
            names |= _collect_var_names(child)
    for attr in ("operands", "arguments"):
        for ch in (getattr(expr, attr, None) or []):
            names |= _collect_var_names(ch)
    return names


def _is_reset_cond(expr: Any) -> bool:
    return any(RST_RE.search(n) for n in _collect_var_names(expr))


def _extract_addr_eq(expr: Any, const_env: dict[str, int]) -> int | None:
    if expr is None:
        return None
    k = _kind(expr)
    if k == "Conversion":
        return _extract_addr_eq(getattr(expr, "operand", None), const_env)
    if k == "BinaryOp":
        op = str(getattr(expr, "op", "")).split(".")[-1]
        left = getattr(expr, "left", None)
        right = getattr(expr, "right", None)
        if op in ("Equality", "CaseEquality"):
            ln, rn = _base_var_name(left), _base_var_name(right)
            if _is_write_addr(ln):
                return _eval_const(right, const_env)
            if _is_write_addr(rn):
                return _eval_const(left, const_env)
        if op in ("LogicalAnd", "BinaryAnd"):
            found = _extract_addr_eq(left, const_env)
            return found if found is not None else _extract_addr_eq(right, const_env)
    return None


def _expanded_loc(sm: Any, loc: Any) -> Any:
    try:
        if hasattr(sm, "isMacroLoc") and sm.isMacroLoc(loc):
            if hasattr(sm, "getFullyExpandedLoc"):
                return sm.getFullyExpandedLoc(loc)
            if hasattr(sm, "getExpansionLoc"):
                return sm.getExpansionLoc(loc)
    except Exception:
        pass
    return loc


def _loc_line(node: Any, sm: Any, rtl_name: str) -> int | None:
    sr = getattr(node, "sourceRange", None)
    if sr is None:
        return None
    for raw_loc in (sr.start, sr.end):
        loc = _expanded_loc(sm, raw_loc)
        try:
            if Path(sm.getFileName(loc)).name == rtl_name:
                ln = int(sm.getLineNumber(loc))
                if ln >= 1:
                    return ln
        except Exception:
            continue
    return None


def _clean_reg_name(raw: str) -> str:
    name = raw.strip().lstrip("`")
    return re.sub(r"^(?:OFF_|REG_|[A-Z0-9]+_A_|[A-Z0-9]+_OFF_)", "", name)


def _reg_name_from_case_item(
    expr: Any,
    raw_lines: list[str],
    sm: Any,
    rtl_name: str,
    fallback_offset: int,
    fallback_line: int | None = None,
) -> str:
    if _kind(expr) == "NamedValue":
        sym = getattr(expr, "symbol", None)
        if sym is not None:
            return _clean_reg_name(sym.name)

    for line_no in (_loc_line(expr, sm, rtl_name), fallback_line):
        if line_no and 1 <= line_no <= len(raw_lines):
            before_colon = raw_lines[line_no - 1].split(":")[0]
            m = re.search(r"`?([A-Za-z_][A-Za-z0-9_]*)", before_colon)
            if m:
                return _clean_reg_name(m.group(1))
    return f"REG_0x{fallback_offset:02X}"


def _normalize_ip_name(module_name: str) -> str:
    base = re.sub(r"_lite$", "", module_name, flags=re.IGNORECASE)
    return base.upper()


def _iter_sub_stmts(stmt: Any) -> list[Any]:
    if stmt is None:
        return []
    k = _kind(stmt)
    if k == "Block":
        return [getattr(stmt, "body", None)]
    if k == "List":
        # pyslang StatementList stores child statements in `.list` (not `.body`)
        children = getattr(stmt, "list", None)
        if children is None:
            children = getattr(stmt, "body", None) or []
        return list(children)
    if k == "Timed":
        return [getattr(stmt, "stmt", None)]
    if k == "ForLoop":
        return [getattr(stmt, "body", None)]
    return []


# --- Stage 2: Reset values from `if (!rst_n)` branches ---
def _collect_resets(stmt: Any, const_env: dict[str, int], resets: dict[str, int], in_reset: bool = False) -> None:
    if stmt is None:
        return
    k = _kind(stmt)
    if k == "Conditional":
        conds = getattr(stmt, "conditions", [])
        is_rst = any(_is_reset_cond(getattr(c, "expr", None)) for c in conds)
        _collect_resets(getattr(stmt, "ifTrue", None), const_env, resets, in_reset=in_reset or is_rst)
        _collect_resets(getattr(stmt, "ifFalse", None), const_env, resets, in_reset=in_reset)
        return
    if k == "ExpressionStatement" and in_reset:
        expr = getattr(stmt, "expr", None)
        if _kind(expr) == "Assignment":
            lhs = _base_var_name(getattr(expr, "left", None))
            rhs_val = _eval_const(getattr(expr, "right", None), const_env)
            if lhs and rhs_val is not None:
                resets[lhs] = rhs_val
        return
    for sub in _iter_sub_stmts(stmt):
        _collect_resets(sub, const_env, resets, in_reset=in_reset)


# --- Stage 3: Access types (RW / W1C) from write-decode logic ---
def _collect_writes(
    stmt: Any,
    const_env: dict[str, int],
    writes: dict[tuple[int, str], str],
    cur_addr: int | None = None,
    wdata_gated: bool = False,
) -> None:
    if stmt is None:
        return
    k = _kind(stmt)
    if k == "Case":
        sel = _base_var_name(getattr(stmt, "expr", None))
        is_addr_case = _is_write_addr(sel)
        for item in getattr(stmt, "items", []):
            item_addr = cur_addr
            if is_addr_case:
                exprs = getattr(item, "expressions", [])
                if len(exprs) == 1:
                    item_addr = _eval_const(exprs[0], const_env)
            _collect_writes(getattr(item, "stmt", None), const_env, writes, item_addr, wdata_gated)
        return

    if k == "Conditional":
        conds = getattr(stmt, "conditions", [])
        if any(_is_reset_cond(getattr(c, "expr", None)) for c in conds):
            _collect_writes(getattr(stmt, "ifFalse", None), const_env, writes, cur_addr, wdata_gated)
            return
        next_addr = cur_addr
        next_wdata_gated = wdata_gated
        for c in conds:
            ce = getattr(c, "expr", None)
            eq_addr = _extract_addr_eq(ce, const_env)
            if eq_addr is not None:
                next_addr = eq_addr
            if any(WDATA_RE.search(n) for n in _collect_var_names(ce)):
                next_wdata_gated = True
        _collect_writes(getattr(stmt, "ifTrue", None), const_env, writes, next_addr, next_wdata_gated)
        _collect_writes(getattr(stmt, "ifFalse", None), const_env, writes, cur_addr, wdata_gated)
        return

    if k == "ExpressionStatement" and cur_addr is not None:
        expr = getattr(stmt, "expr", None)
        if _kind(expr) == "Assignment":
            lhs_var = _base_var_name(getattr(expr, "left", None))
            rhs = getattr(expr, "right", None)
            if not lhs_var or RDATA_RE.search(lhs_var):
                return
            rhs_const = _eval_const(rhs, const_env)
            rhs_vars = _collect_var_names(rhs)
            if wdata_gated and rhs_const == 0:
                writes[(cur_addr, lhs_var)] = "W1C"
            elif any(WDATA_RE.search(n) for n in rhs_vars):
                writes.setdefault((cur_addr, lhs_var), "RW")
        return

    for sub in _iter_sub_stmts(stmt):
        _collect_writes(sub, const_env, writes, cur_addr, wdata_gated)


# --- Stage 4: Read-decode (`case (s_araddr)`) -> offsets & bit fields ---
def _parse_rdata_assignment(
    lhs: Any,
    rhs: Any,
    const_env: dict[str, int],
    var_widths: dict[str, int],
) -> tuple[list[dict[str, Any]], int | None]:
    const_val = _eval_const(rhs, const_env)
    if const_val is not None:
        return [], const_val

    while _kind(rhs) == "Conversion":
        rhs = getattr(rhs, "operand", None)

    lhs_lsb, lhs_msb = 0, 31
    if _kind(lhs) == "RangeSelect":
        lv = _eval_const(getattr(lhs, "left", None), const_env)
        rv = _eval_const(getattr(lhs, "right", None), const_env)
        if lv is not None and rv is not None:
            lhs_lsb, lhs_msb = min(lv, rv), max(lv, rv)

    if _kind(rhs) == "Concatenation":
        fields: list[dict[str, Any]] = []
        bit_pos = lhs_lsb
        for op in reversed(list(getattr(rhs, "operands", []))):
            w = _bit_width(op)
            if w <= 0:
                vn = _base_var_name(op)
                w = var_widths.get(vn, 1) if vn else 1
            if _eval_const(op, const_env) is None:
                vn = _base_var_name(op)
                if vn:
                    fields.append({"var": vn, "lsb": bit_pos, "msb": bit_pos + w - 1})
            bit_pos += w
        return fields, None

    vn = _base_var_name(rhs)
    if vn:
        w = var_widths.get(vn, lhs_msb - lhs_lsb + 1)
        return [{"var": vn, "lsb": lhs_lsb, "msb": min(lhs_msb, lhs_lsb + w - 1)}], None

    return [], None


def _collect_reads(
    stmt: Any,
    const_env: dict[str, int],
    var_widths: dict[str, int],
    raw_lines: list[str],
    sm: Any,
    rtl_name: str,
    reads: list[dict[str, Any]],
    unsupported: list[str],
    rtl_rel: str,
) -> None:
    if stmt is None:
        return
    k = _kind(stmt)
    if k == "Case":
        sel = _base_var_name(getattr(stmt, "expr", None))
        if _is_read_addr(sel):
            for item in getattr(stmt, "items", []):
                exprs = getattr(item, "expressions", [])
                if len(exprs) != 1:
                    unsupported.append(f"[regs] {rtl_rel}: multi-expression read case item skipped")
                    continue
                offset = _eval_const(exprs[0], const_env)
                if offset is None:
                    unsupported.append(f"[regs] {rtl_rel}: non-constant read case offset")
                    continue

                assigns: list[tuple[Any, Any, int | None]] = []

                def find_rdata_assign(s: Any) -> None:
                    if s is None:
                        return
                    if _kind(s) == "ExpressionStatement":
                        e = getattr(s, "expr", None)
                        if _kind(e) == "Assignment":
                            lv = _base_var_name(getattr(e, "left", None))
                            if lv and RDATA_RE.search(lv):
                                assigns.append((getattr(e, "left", None), getattr(e, "right", None), _loc_line(s, sm, rtl_name)))
                    for sub in _iter_sub_stmts(s):
                        find_rdata_assign(sub)

                find_rdata_assign(getattr(item, "stmt", None))
                if not assigns:
                    reg_name = _reg_name_from_case_item(exprs[0], raw_lines, sm, rtl_name, offset)
                    unsupported.append(f"[regs] {rtl_rel}: read case {reg_name} (0x{offset:x}) has no rdata assignment")
                    continue

                lhs, rhs, line_no = assigns[0]
                if line_no is None:
                    line_no = _loc_line(exprs[0], sm, rtl_name) or 1
                reg_name = _reg_name_from_case_item(exprs[0], raw_lines, sm, rtl_name, offset, fallback_line=line_no)

                field_specs, const_val = _parse_rdata_assignment(lhs, rhs, const_env, var_widths)
                if not field_specs and const_val is None:
                    unsupported.append(f"[regs] {rtl_rel}:{line_no} unsupported rdata RHS for {reg_name}")
                    continue
                reads.append({
                    "name": reg_name,
                    "offset": offset,
                    "fields": field_specs,
                    "const_val": const_val,
                    "line": line_no,
                })
            return

    if k == "Conditional":
        _collect_reads(getattr(stmt, "ifTrue", None), const_env, var_widths, raw_lines, sm, rtl_name, reads, unsupported, rtl_rel)
        _collect_reads(getattr(stmt, "ifFalse", None), const_env, var_widths, raw_lines, sm, rtl_name, reads, unsupported, rtl_rel)
        return

    for sub in _iter_sub_stmts(stmt):
        _collect_reads(sub, const_env, var_widths, raw_lines, sm, rtl_name, reads, unsupported, rtl_rel)


# --- Stage 1 + 5: Compile RTL & assemble schema v0 records ---
def extract_registers(
    rtl_path: Path,
    extra_files: list[Path] | None = None,
    include_dirs: list[Path] | None = None,
    defines: list[str] | None = None,
    inputs_root: Path = DATA_ROOT,
    unsupported: list[str] | None = None,
) -> list[dict[str, Any]]:
    if unsupported is None:
        unsupported = []

    rtl_path = Path(rtl_path)
    try:
        rtl_rel = rtl_path.resolve().relative_to(inputs_root.resolve()).as_posix()
    except ValueError:
        rtl_rel = rtl_path.name

    raw_lines = rtl_path.read_text(encoding="utf-8", errors="replace").splitlines()

    drv = pyslang.driver.Driver()
    drv.addStandardArgs()

    # Use forward slashes (.as_posix()) so Windows backslashes are not treated as escapes
    cmd_parts = ["slang", "--timescale", "1ns/1ps"]
    for d in (include_dirs or [rtl_path.parent]):
        cmd_parts.extend(["-I", f'"{Path(d).as_posix()}"'])
    for macro in (defines or []):
        cmd_parts.extend(["-D", macro])
    for ef in (extra_files or []):
        cmd_parts.append(f'"{Path(ef).as_posix()}"')
    cmd_parts.append(f'"{rtl_path.as_posix()}"')

    if not drv.parseCommandLine(" ".join(cmd_parts), pyslang.driver.CommandLineOptions()):
        unsupported.append(f"[regs] {rtl_rel}: failed to parse slang driver options")
        return []
    if not drv.processOptions() or not drv.parseAllSources():
        unsupported.append(f"[regs] {rtl_rel}: failed to preprocess/parse sources")
        return []

    compilation = drv.createCompilation()
    sm = compilation.sourceManager

    for diag in compilation.getAllDiagnostics():
        if diag.isError():
            unsupported.append(f"[regs] {rtl_rel}: compile error: {_format_diag(sm, diag)}")

    const_env: dict[str, int] = {}
    for pkg in getattr(compilation, "getPackages", lambda: [])():
        for member in pkg:
            if _kind(member) == "Parameter":
                iv = _svint_to_int(getattr(member, "value", None))
                if iv is not None:
                    const_env[member.name] = iv

    records: list[dict[str, Any]] = []
    for inst in compilation.getRoot().topInstances:
        body = inst.body
        if Path(sm.getFileName(body.location)).name != rtl_path.name:
            continue

        ip_tag = _normalize_ip_name(inst.name)
        var_widths: dict[str, int] = {}
        proc_blocks: list[Any] = []

        for member in body:
            mk = _kind(member)
            if mk == "Parameter":
                iv = _svint_to_int(getattr(member, "value", None))
                if iv is not None:
                    const_env[member.name] = iv
            elif mk == "Variable":
                var_widths[member.name] = _bit_width(member)
            elif mk == "ProceduralBlock":
                proc_blocks.append(getattr(member, "body", None))

        resets: dict[str, int] = {}
        writes: dict[tuple[int, str], str] = {}
        reads: list[dict[str, Any]] = []

        for pb in proc_blocks:
            _collect_resets(pb, const_env, resets)
            _collect_writes(pb, const_env, writes)
            _collect_reads(pb, const_env, var_widths, raw_lines, sm, rtl_path.name, reads, unsupported, rtl_rel)

        bus_width = 32
        for m in body:
            if _kind(m) == "Port" and RDATA_RE.search(m.name):
                w = _bit_width(m)
                if w in (8, 16, 32, 64):
                    bus_width = w
                    break

        reads.sort(key=lambda r: r["offset"])
        cfg_note = f"defines={','.join(defines)}" if defines else "default config"

        for r in reads:
            offset = r["offset"]
            reg_name = r["name"]
            line_no = r["line"]
            quote = raw_lines[line_no - 1].strip() if 1 <= line_no <= len(raw_lines) else reg_name

            fields_out: list[dict[str, Any]] = []
            if r["const_val"] is not None:
                cval = r["const_val"] & ((1 << bus_width) - 1)
                fields_out.append({
                    "name": reg_name,
                    "msb": bus_width - 1,
                    "lsb": 0,
                    "access": "RO",
                    "reset": cval,
                })
                reg_access = "RO"
                reg_reset = cval
            else:
                reg_reset = 0
                accesses: set[str] = set()
                for f in r["fields"]:
                    vn, msb, lsb = f["var"], f["msb"], f["lsb"]
                    f_mask = (1 << (msb - lsb + 1)) - 1
                    f_rst = resets.get(vn, 0) & f_mask
                    f_acc = writes.get((offset, vn), "RO")
                    accesses.add(f_acc)
                    reg_reset |= (f_rst << lsb)
                    fields_out.append({
                        "name": vn,
                        "msb": msb,
                        "lsb": lsb,
                        "access": f_acc,
                        "reset": f_rst,
                    })
                reg_access = next(iter(accesses)) if len(accesses) == 1 else "MIXED"

            records.append({
                "id": f"{ip_tag}-{reg_name}",
                "ip": ip_tag,
                "kind": "register",
                "name": reg_name,
                "offset": offset,
                "width": bus_width,
                "reset": reg_reset,
                "access": reg_access,
                "desc": f"Extracted from {rtl_rel} ({cfg_note})",
                "fields": fields_out,
                "source": {
                    "file": rtl_rel,
                    "page": None,
                    "line": line_no,
                    "section": None,
                    "quote": quote,
                },
            })

    return records


def write_jsonl(records: list[dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")


def _append_unsupported(items: list[str]) -> None:
    if not items:
        return
    UNSUPPORTED_LOG.parent.mkdir(parents=True, exist_ok=True)
    existing = UNSUPPORTED_LOG.read_text(encoding="utf-8") if UNSUPPORTED_LOG.exists() else ""
    if existing.strip() == "unsupported not found":
        existing = ""
    with UNSUPPORTED_LOG.open("w", encoding="utf-8") as f:
        if existing:
            f.write(existing.rstrip("\n") + "\n")
        f.write("\n".join(items) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract RTL register maps to schema v0 JSONL.")
    parser.add_argument("--define", action="append", default=[], help="Preprocessor macro define (e.g., GPIO_DBG)")
    args = parser.parse_args()

    unsupported: list[str] = []

    tmr_sv = RTL_ROOT / "tmr" / "tmr_lite.sv"
    if tmr_sv.exists():
        tmr_recs = extract_registers(
            tmr_sv,
            extra_files=sorted(tmr_sv.parent.glob("*_pkg.sv")),
            include_dirs=[tmr_sv.parent],
            defines=args.define,
            unsupported=unsupported,
        )
        write_jsonl(tmr_recs, OUT_DIR / "tmr.reg.jsonl")

    gpio_sv = RTL_ROOT / "gpio" / "gpio_lite.sv"
    if gpio_sv.exists():
        gpio_recs = extract_registers(
            gpio_sv,
            include_dirs=[gpio_sv.parent],
            defines=args.define,
            unsupported=unsupported,
        )
        write_jsonl(gpio_recs, OUT_DIR / "gpio.reg.jsonl")

    _append_unsupported(unsupported)


if __name__ == "__main__":
    main()