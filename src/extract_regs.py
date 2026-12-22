#!/usr/bin/env python3
"""Extract register facts (offset, width, reset, access, fields, confidence) from SV/Verilog RTL using pyslang.

Supports idioms across open-source CPUs (Ibex, ISOLDE/Cheshire, CVA6, BOOM, SERV, CV32E40P),
bus/peripheral interfaces (AXI4-Lite, APB, AHB, Wishbone, OBI/reg_intf, SPI, I2C, USB),
and memories (SRAM, DRAM CSRs, ROM).
"""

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

# Multi-protocol data, write-enable, and reset signal matchers
RDATA_RE = re.compile(
    r"(?:^|[._])(?:s_|m_|p|h|wb_|csr_|reg_rsp_o\.|mem_)?(?:rdata|prdata|hrdata|dat_o|rdt|dout|q_o)(?:_[io]|$)",
    re.IGNORECASE,
)
WDATA_RE = re.compile(
    r"(?:^|[._])(?:s_|m_|p|h|wb_|csr_|reg_req_i\.|mem_)?(?:wdata|pwdata|hwdata|dat_i|din)(?:_[io]|$)",
    re.IGNORECASE,
)
PWRITE_RE = re.compile(r"(?:^|[._])(?:pwrite|hwrite|hwrite_q|wb_we|we_i|we|write)(?:_q|_i|$)", re.IGNORECASE)
RST_RE = re.compile(
    r"(?:^|[._])(?:p?h?a?s?m?(?:rst|reset)n?|i_rst|rst_n|rst_ni|rst_i|sync_rst|soft_rst|presetn|hresetn|aresetn)(?:$|[._])",
    re.IGNORECASE,
)

# Matches common/schema/register_row.schema.json enums strictly
SCHEMA_FIELD_ACCESS = {"RW", "RO", "WO", "W1C", "W0C", "RC"}
PRIM_SUBREG_RE = re.compile(r"^prim_subreg(?:_ext|_shadow)?$", re.IGNORECASE)


def _is_read_addr(name: str | None) -> bool:
    """Match read/shared address buses (AXI araddr, APB paddr, AHB haddr/haddr_q, WB wb_adr, reg_req_i.addr, csr_addr)."""
    if not name:
        return False
    low = name.lower()
    if any(tok in low for tok in ("awaddr", "waddr")):
        return False
    return any(tok in low for tok in ("araddr", "raddr", "paddr", "haddr", "wb_adr", "csr_addr", "addr", "adr"))


def _is_write_addr(name: str | None) -> bool:
    """Match write/shared address buses (AXI awaddr, APB paddr, AHB haddr_q/haddr, WB wb_adr, reg_req_i.addr, csr_addr)."""
    if not name:
        return False
    low = name.lower()
    if any(tok in low for tok in ("araddr", "raddr")):
        return False
    return any(tok in low for tok in ("awaddr", "waddr", "paddr", "haddr", "wb_adr", "csr_addr", "addr", "adr"))


def _kind(node: Any) -> str:
    return str(getattr(node, "kind", "")).split(".")[-1]


def _format_diag(sm: Any, diag: Any) -> str:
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


def _eval_const(expr: Any, const_env: dict[str, int], baseline: bool = False) -> int | None:
    if expr is None:
        return None

    if not baseline:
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
        if not baseline and hasattr(sym, "value"):
            iv = _svint_to_int(sym.value)
            if iv is not None:
                return iv
        return const_env.get(sym.name)

    if k == "Conversion":
        return _eval_const(getattr(expr, "operand", None), const_env, baseline=baseline)

    if baseline:
        # Plain baseline only handles direct literals and simple named constants
        return None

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
    """Unwrap bit selects, conversions, and struct member accesses (e.g. `reg_req_i.addr`, `csr_addr.address`)."""
    if expr is None:
        return None
    k = _kind(expr)
    if k == "NamedValue":
        sym = getattr(expr, "symbol", None)
        return sym.name if sym is not None else None
    if k == "MemberAccess":
        parent = _base_var_name(getattr(expr, "value", None))
        member = getattr(expr, "member", None)
        mname = getattr(member, "name", None)
        if parent and mname:
            return f"{parent}.{mname}"
        return mname or parent
    if k in ("RangeSelect", "ElementSelect"):
        return _base_var_name(getattr(expr, "value", None))
    if k == "Conversion":
        return _base_var_name(getattr(expr, "operand", None))
    return None


def _collect_var_names(expr: Any) -> set[str]:
    names: set[str] = set()
    if expr is None:
        return names
    k = _kind(expr)
    if k == "NamedValue":
        sym = getattr(expr, "symbol", None)
        if sym is not None:
            names.add(sym.name)
        return names
    if k == "MemberAccess":
        full = _base_var_name(expr)
        if full:
            names.add(full)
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
    """Detect active-low (!rst_n, ~rst_ni, rst_ni == 1'b0) and active-high (reset, i_rst, rst == 1'b1) resets."""
    return any(RST_RE.search(n) for n in _collect_var_names(expr))


def _expr_has_negated_wdata(expr: Any) -> bool:
    """Detect W1C bitwise clear patterns such as `reg_q & ~wdata`."""
    if expr is None:
        return False
    if _kind(expr) == "UnaryOp":
        op = str(getattr(expr, "op", "")).split(".")[-1]
        if op in ("BitwiseNot", "LogicalNot"):
            return any(WDATA_RE.search(n) for n in _collect_var_names(getattr(expr, "operand", None)))
    for attr in ("operand", "left", "right", "value", "cond", "pred"):
        if _expr_has_negated_wdata(getattr(expr, attr, None)):
            return True
    for attr in ("operands", "arguments"):
        for ch in (getattr(expr, attr, None) or []):
            if _expr_has_negated_wdata(ch):
                return True
    return False


def _expr_has_bitwise_op(expr: Any, target_op: str) -> bool:
    if expr is None:
        return False
    if _kind(expr) == "BinaryOp" and str(getattr(expr, "op", "")).split(".")[-1] == target_op:
        return True
    for attr in ("operand", "left", "right", "value"):
        if _expr_has_bitwise_op(getattr(expr, attr, None), target_op):
            return True
    return False


def _extract_addr_eq(expr: Any, const_env: dict[str, int], baseline: bool = False) -> int | None:
    if expr is None:
        return None
    k = _kind(expr)
    if k == "Conversion":
        return _extract_addr_eq(getattr(expr, "operand", None), const_env, baseline=baseline)
    if k == "BinaryOp":
        op = str(getattr(expr, "op", "")).split(".")[-1]
        left = getattr(expr, "left", None)
        right = getattr(expr, "right", None)
        if op in ("Equality", "CaseEquality"):
            ln, rn = _base_var_name(left), _base_var_name(right)
            if _is_write_addr(ln):
                return _eval_const(right, const_env, baseline=baseline)
            if _is_write_addr(rn):
                return _eval_const(left, const_env, baseline=baseline)
        if op in ("LogicalAnd", "BinaryAnd"):
            found = _extract_addr_eq(left, const_env, baseline=baseline)
            return found if found is not None else _extract_addr_eq(right, const_env, baseline=baseline)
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
    return re.sub(r"^(?:OFF_|REG_|CSR_|[A-Z0-9]+_A_|[A-Z0-9]+_OFF_)", "", name)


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
    base = re.sub(r"(?:_lite|_reg_top|_regs)$", "", module_name, flags=re.IGNORECASE)
    return base.upper()


def _iter_sub_stmts(stmt: Any) -> list[Any]:
    if stmt is None:
        return []
    k = _kind(stmt)
    if k == "Block":
        return [getattr(stmt, "body", None)]
    if k == "List":
        children = getattr(stmt, "list", None)
        if children is None:
            children = getattr(stmt, "body", None) or []
        return list(children)
    if k == "Timed":
        return [getattr(stmt, "stmt", None)]
    if k == "ForLoop":
        return [getattr(stmt, "body", None)]
    return []


# --- Two-process register tracking (Ibex / CVA6 / CV32E40P `foo_q <= foo_d` or `foo_n`) ---
def _collect_ff_next_map(stmt: Any, next_to_q: dict[str, str], in_reset: bool = False) -> None:
    if stmt is None:
        return
    k = _kind(stmt)
    if k == "Conditional":
        conds = getattr(stmt, "conditions", [])
        is_rst = any(_is_reset_cond(getattr(c, "expr", None)) for c in conds)
        _collect_ff_next_map(getattr(stmt, "ifTrue", None), next_to_q, in_reset=in_reset or is_rst)
        _collect_ff_next_map(getattr(stmt, "ifFalse", None), next_to_q, in_reset=in_reset)
        return
    if k == "ExpressionStatement" and not in_reset:
        expr = getattr(stmt, "expr", None)
        if _kind(expr) == "Assignment":
            lhs = _base_var_name(getattr(expr, "left", None))
            rhs = _base_var_name(getattr(expr, "right", None))
            if lhs and rhs and lhs != rhs and not WDATA_RE.search(rhs):
                if re.search(r"_(?:d|n|next)$", rhs, re.IGNORECASE):
                    next_to_q[rhs] = lhs
        return
    for sub in _iter_sub_stmts(stmt):
        _collect_ff_next_map(sub, next_to_q, in_reset=in_reset)


# --- Stage 2: Reset values (if !rst_n, if reset, ternary reset ? VAL : ...) ---
def _collect_resets(
    stmt: Any,
    const_env: dict[str, int],
    resets: dict[str, tuple[int, str]],
    in_reset: bool = False,
    baseline: bool = False,
) -> None:
    if stmt is None:
        return
    k = _kind(stmt)
    if k == "Conditional":
        conds = getattr(stmt, "conditions", [])
        is_rst = any(_is_reset_cond(getattr(c, "expr", None)) for c in conds)
        _collect_resets(getattr(stmt, "ifTrue", None), const_env, resets, in_reset=in_reset or is_rst, baseline=baseline)
        _collect_resets(getattr(stmt, "ifFalse", None), const_env, resets, in_reset=in_reset, baseline=baseline)
        return
    if k == "ExpressionStatement":
        expr = getattr(stmt, "expr", None)
        if _kind(expr) == "Assignment":
            lhs = _base_var_name(getattr(expr, "left", None))
            rhs = getattr(expr, "right", None)
            if in_reset and lhs:
                rhs_val = _eval_const(rhs, const_env, baseline=baseline)
                if rhs_val is not None:
                    resets[lhs] = (rhs_val, "high")
            elif not baseline and lhs and _kind(rhs) == "ConditionalOp":
                # BOOM / Chisel ternary inline reset: `reg_q <= reset ? 32'h0 : ...`
                preds = getattr(rhs, "conditions", [])
                if any(_is_reset_cond(getattr(p, "expr", None)) for p in preds):
                    t_val = _eval_const(getattr(rhs, "left", None), const_env)
                    if t_val is not None:
                        resets.setdefault(lhs, (t_val, "medium"))
        return
    for sub in _iter_sub_stmts(stmt):
        _collect_resets(sub, const_env, resets, in_reset=in_reset, baseline=baseline)


# --- Stage 3: Access types (RW / W1C / W0C / WO / W1S-as-RW) from write-decode logic ---
def _collect_writes(
    stmt: Any,
    const_env: dict[str, int],
    writes: dict[tuple[int, str], tuple[str, str, str]],
    write_meta: dict[int, tuple[str, int]],
    next_to_q: dict[str, str],
    raw_lines: list[str],
    sm: Any,
    rtl_name: str,
    cur_addr: int | None = None,
    wdata_gated: bool = False,
    wdata_neg_gated: bool = False,
    write_en_seen: bool = False,
    baseline: bool = False,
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
                    item_addr = _eval_const(exprs[0], const_env, baseline=baseline)
                    if item_addr is not None and item_addr not in write_meta:
                        ln = _loc_line(exprs[0], sm, rtl_name) or 1
                        rname = _reg_name_from_case_item(exprs[0], raw_lines, sm, rtl_name, item_addr, fallback_line=ln)
                        write_meta[item_addr] = (rname, ln)
            _collect_writes(
                getattr(item, "stmt", None),
                const_env, writes, write_meta, next_to_q, raw_lines, sm, rtl_name,
                item_addr, wdata_gated, wdata_neg_gated, write_en_seen, baseline=baseline,
            )
        return

    if k == "Conditional":
        conds = getattr(stmt, "conditions", [])
        if any(_is_reset_cond(getattr(c, "expr", None)) for c in conds):
            _collect_writes(
                getattr(stmt, "ifFalse", None),
                const_env, writes, write_meta, next_to_q, raw_lines, sm, rtl_name,
                cur_addr, wdata_gated, wdata_neg_gated, write_en_seen, baseline=baseline,
            )
            return
        next_addr = cur_addr
        next_wdata_gated = wdata_gated
        next_wdata_neg_gated = wdata_neg_gated
        next_we = write_en_seen
        for c in conds:
            ce = getattr(c, "expr", None)
            eq_addr = _extract_addr_eq(ce, const_env, baseline=baseline)
            if eq_addr is not None:
                next_addr = eq_addr
            cvars = _collect_var_names(ce)
            if any(WDATA_RE.search(n) for n in cvars):
                next_wdata_gated = True
                if _expr_has_negated_wdata(ce):
                    next_wdata_neg_gated = True
            if any(PWRITE_RE.search(n) for n in cvars):
                next_we = True
        _collect_writes(
            getattr(stmt, "ifTrue", None),
            const_env, writes, write_meta, next_to_q, raw_lines, sm, rtl_name,
            next_addr, next_wdata_gated, next_wdata_neg_gated, next_we, baseline=baseline,
        )
        _collect_writes(
            getattr(stmt, "ifFalse", None),
            const_env, writes, write_meta, next_to_q, raw_lines, sm, rtl_name,
            cur_addr, wdata_gated, wdata_neg_gated, write_en_seen, baseline=baseline,
        )
        return

    if k == "ExpressionStatement" and cur_addr is not None:
        expr = getattr(stmt, "expr", None)
        if _kind(expr) == "Assignment":
            raw_lhs = _base_var_name(getattr(expr, "left", None))
            rhs = getattr(expr, "right", None)
            if not raw_lhs or RDATA_RE.search(raw_lhs):
                return
            via_next = (not baseline) and (raw_lhs in next_to_q)
            lhs_var = next_to_q[raw_lhs] if via_next else raw_lhs
            conf = "medium" if via_next else "high"

            rhs_const = _eval_const(rhs, const_env, baseline=baseline)
            rhs_vars = _collect_var_names(rhs)
            has_wdata = any(WDATA_RE.search(n) for n in rhs_vars)

            if not baseline and wdata_gated and rhs_const == 0:
                acc = "W0C" if wdata_neg_gated else "W1C"
                writes[(cur_addr, lhs_var)] = (acc, conf, f"{acc} gated clear")
            elif not baseline and has_wdata and _expr_has_negated_wdata(rhs) and _expr_has_bitwise_op(rhs, "BinaryAnd") and lhs_var in rhs_vars:
                writes[(cur_addr, lhs_var)] = ("W1C", conf, "W1C bitwise mask clear")
            elif not baseline and has_wdata and _expr_has_bitwise_op(rhs, "BinaryAnd") and not _expr_has_bitwise_op(rhs, "BinaryOr") and lhs_var in rhs_vars:
                writes[(cur_addr, lhs_var)] = ("W0C", "medium", "W0C bitwise mask clear")
            elif not baseline and has_wdata and _expr_has_bitwise_op(rhs, "BinaryOr") and not _expr_has_bitwise_op(rhs, "BinaryAnd") and lhs_var in rhs_vars:
                writes.setdefault((cur_addr, lhs_var), ("RW", "medium", "W1S bitwise set (schema RW)"))
            elif has_wdata:
                writes.setdefault((cur_addr, lhs_var), ("RW", conf, "direct/masked wdata write"))
        return

    for sub in _iter_sub_stmts(stmt):
        _collect_writes(
            sub, const_env, writes, write_meta, next_to_q, raw_lines, sm, rtl_name,
            cur_addr, wdata_gated, wdata_neg_gated, write_en_seen, baseline=baseline,
        )


# --- Stage 4: Read-decode (`case (s_araddr/paddr/haddr/csr_addr)`) -> offsets, bit fields, RC ---
def _parse_rdata_assignment(
    lhs: Any,
    rhs: Any,
    const_env: dict[str, int],
    var_widths: dict[str, int],
    baseline: bool = False,
) -> tuple[list[dict[str, Any]], int | None]:
    const_val = _eval_const(rhs, const_env, baseline=baseline)
    if const_val is not None:
        return [], const_val

    while _kind(rhs) == "Conversion":
        rhs = getattr(rhs, "operand", None)

    lhs_lsb, lhs_msb = 0, 31
    if _kind(lhs) == "RangeSelect":
        lv = _eval_const(getattr(lhs, "left", None), const_env, baseline=baseline)
        rv = _eval_const(getattr(lhs, "right", None), const_env, baseline=baseline)
        if lv is not None and rv is not None:
            lhs_lsb, lhs_msb = min(lv, rv), max(lv, rv)

    if _kind(rhs) == "Concatenation":
        if baseline:
            return [], None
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
    read_clears: set[tuple[int, str]],
    unsupported: list[tuple[str, int, str, str]],
    rtl_rel: str,
    baseline: bool = False,
) -> None:
    if stmt is None:
        return
    k = _kind(stmt)
    if k == "Case":
        sel = _base_var_name(getattr(stmt, "expr", None))
        if _is_read_addr(sel):
            is_pipelined = bool(sel and re.search(r"_(?:q|r|reg)$", sel, re.IGNORECASE))
            for item in getattr(stmt, "items", []):
                exprs = getattr(item, "expressions", [])
                if len(exprs) != 1:
                    ln = _loc_line(item, sm, rtl_name) or 0
                    unsupported.append((rtl_rel, ln, "multi-expression read case item", "skipped case arm"))
                    continue
                offset = _eval_const(exprs[0], const_env, baseline=baseline)
                if offset is None:
                    ln = _loc_line(exprs[0], sm, rtl_name) or 0
                    unsupported.append((rtl_rel, ln, "non-constant read case offset", "skipped register"))
                    continue

                assigns: list[tuple[Any, Any, int | None]] = []

                def scan_case_arm(s: Any) -> None:
                    if s is None:
                        return
                    if _kind(s) == "ExpressionStatement":
                        e = getattr(s, "expr", None)
                        if _kind(e) == "Assignment":
                            lv = _base_var_name(getattr(e, "left", None))
                            rv = getattr(e, "right", None)
                            if lv and RDATA_RE.search(lv):
                                assigns.append((getattr(e, "left", None), rv, _loc_line(s, sm, rtl_name)))
                            elif not baseline and lv and _eval_const(rv, const_env) == 0:
                                read_clears.add((offset, lv))
                    for sub in _iter_sub_stmts(s):
                        scan_case_arm(sub)

                scan_case_arm(getattr(item, "stmt", None))
                if not assigns:
                    continue

                lhs, rhs, line_no = assigns[0]
                if line_no is None:
                    line_no = _loc_line(exprs[0], sm, rtl_name) or 1
                reg_name = _reg_name_from_case_item(exprs[0], raw_lines, sm, rtl_name, offset, fallback_line=line_no)

                field_specs, const_val = _parse_rdata_assignment(lhs, rhs, const_env, var_widths, baseline=baseline)
                if not field_specs and const_val is None:
                    unsupported.append((rtl_rel, line_no, f"unsupported rdata RHS for {reg_name}", "skipped register"))
                    continue

                reads.append({
                    "name": reg_name,
                    "offset": offset,
                    "fields": field_specs,
                    "const_val": const_val,
                    "line": line_no,
                    "offset_conf": "medium" if is_pipelined else "high",
                })
            return

    if k == "Conditional":
        _collect_reads(getattr(stmt, "ifTrue", None), const_env, var_widths, raw_lines, sm, rtl_name, reads, read_clears, unsupported, rtl_rel, baseline=baseline)
        _collect_reads(getattr(stmt, "ifFalse", None), const_env, var_widths, raw_lines, sm, rtl_name, reads, read_clears, unsupported, rtl_rel, baseline=baseline)
        return

    for sub in _iter_sub_stmts(stmt):
        _collect_reads(sub, const_env, var_widths, raw_lines, sm, rtl_name, reads, read_clears, unsupported, rtl_rel, baseline=baseline)


# --- OpenTitan `prim_subreg` instance recovery ---
def _collect_prim_subregs(body: Any, const_env: dict[str, int]) -> dict[str, dict[str, Any]]:
    subregs: dict[str, dict[str, Any]] = {}
    for member in body:
        if _kind(member) != "Instance":
            continue
        def_name = getattr(getattr(member, "body", None), "name", "")
        if not PRIM_SUBREG_RE.match(str(def_name)):
            continue
        params: dict[str, Any] = {}
        for sub_m in member.body:
            if _kind(sub_m) == "Parameter":
                params[sub_m.name.upper()] = getattr(sub_m, "value", None)
        dw = _svint_to_int(params.get("DW")) or 1
        resval = _svint_to_int(params.get("RESVAL")) or 0
        sw_raw = str(params.get("SWACCESS", "RW")).strip().strip('"').upper()
        acc_map = {"RW": "RW", "RO": "RO", "WO": "WO", "W1C": "W1C", "W0C": "W0C", "RC": "RC", "RW1C": "W1C", "RW0C": "W0C"}
        subregs[member.name] = {"dw": dw, "reset": resval, "access": acc_map.get(sw_raw, "RW")}
    return subregs


# --- Stage 1 + 5: Compile RTL & assemble schema v0 records ---
def extract_registers(
    rtl_path: Path,
    extra_files: list[Path] | None = None,
    include_dirs: list[Path] | None = None,
    defines: list[str] | None = None,
    inputs_root: Path = DATA_ROOT,
    unsupported: list[Any] | None = None,
    baseline: bool = False,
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

    cmd_parts = ["slang", "--timescale", "1ns/1ps"]
    for d in (include_dirs or [rtl_path.parent]):
        cmd_parts.extend(["-I", f'"{Path(d).as_posix()}"'])
    for macro in (defines or []):
        cmd_parts.extend(["-D", macro])
    for ef in (extra_files or []):
        cmd_parts.append(f'"{Path(ef).as_posix()}"')
    cmd_parts.append(f'"{rtl_path.as_posix()}"')

    if not drv.parseCommandLine(" ".join(cmd_parts), pyslang.driver.CommandLineOptions()):
        unsupported.append((rtl_rel, 0, "failed to parse slang driver options", "aborted register extraction"))
        return []
    if not drv.processOptions():
        unsupported.append((rtl_rel, 0, "failed to process slang options", "aborted register extraction"))
        return []
    drv.parseAllSources()

    compilation = drv.createCompilation()
    sm = compilation.sourceManager

    for diag in compilation.getAllDiagnostics():
        if diag.isError():
            loc = getattr(diag, "location", None)
            ln = int(sm.getLineNumber(loc)) if loc and sm.getFileName(loc) else 0
            unsupported.append((rtl_rel, ln, f"compile error: {_format_diag(sm, diag)}", "logged error; continued"))

    const_env: dict[str, int] = {}

    def _harvest_consts(scope: Any) -> None:
        for member in scope:
            if _kind(member) in ("Parameter", "EnumValue"):
                iv = _svint_to_int(getattr(member, "value", None))
                if iv is not None:
                    const_env[member.name] = iv

    for pkg in getattr(compilation, "getPackages", lambda: [])():
        _harvest_consts(pkg)

    records: list[dict[str, Any]] = []
    for inst in compilation.getRoot().topInstances:
        body = inst.body
        if Path(sm.getFileName(body.location)).name != rtl_path.name:
            continue

        ip_tag = _normalize_ip_name(inst.name)
        var_widths: dict[str, int] = {}
        proc_blocks: list[Any] = []

        _harvest_consts(body)
        for member in body:
            mk = _kind(member)
            if mk == "Variable":
                var_widths[member.name] = _bit_width(member)
            elif mk == "ProceduralBlock":
                pk = str(getattr(member, "procedureKind", "")).split(".")[-1]
                if pk == "Initial":
                    continue
                proc_blocks.append(getattr(member, "body", None))

        subregs = {} if baseline else _collect_prim_subregs(body, const_env)

        next_to_q: dict[str, str] = {}
        if not baseline:
            for pb in proc_blocks:
                _collect_ff_next_map(pb, next_to_q)

        resets: dict[str, tuple[int, str]] = {}
        writes: dict[tuple[int, str], tuple[str, str, str]] = {}
        write_meta: dict[int, tuple[str, int]] = {}
        reads: list[dict[str, Any]] = []
        read_clears: set[tuple[int, str]] = set()
        structured_unsup: list[tuple[str, int, str, str]] = []

        for pb in proc_blocks:
            _collect_resets(pb, const_env, resets, baseline=baseline)
            _collect_writes(
                pb, const_env, writes, write_meta, next_to_q,
                raw_lines, sm, rtl_path.name, baseline=baseline,
            )
            _collect_reads(
                pb, const_env, var_widths, raw_lines, sm, rtl_path.name,
                reads, read_clears, structured_unsup, rtl_rel, baseline=baseline,
            )

        unsupported.extend(structured_unsup)

        bus_width = 32
        width_conf = "medium"
        for m in body:
            if _kind(m) == "Port" and (RDATA_RE.search(m.name) or WDATA_RE.search(m.name)):
                w = _bit_width(m)
                if w in (8, 16, 32, 64):
                    bus_width = w
                    width_conf = "high"
                    break

        seen_read_offsets = {r["offset"] for r in reads}
        if not baseline:
            wo_by_offset: dict[int, list[str]] = {}
            for (w_off, w_var) in writes:
                if w_off not in seen_read_offsets:
                    wo_by_offset.setdefault(w_off, []).append(w_var)
            for w_off, w_vars in sorted(wo_by_offset.items()):
                w_name, w_line = write_meta.get(w_off, (f"REG_0x{w_off:02X}", 1))
                w_fields = []
                bit_pos = 0
                for vn in sorted(set(w_vars)):
                    w = min(var_widths.get(vn, bus_width), bus_width - bit_pos)
                    if w > 0:
                        w_fields.append({"var": vn, "lsb": bit_pos, "msb": bit_pos + w - 1})
                        bit_pos += w
                if w_fields:
                    reads.append({
                        "name": w_name,
                        "offset": w_off,
                        "fields": w_fields,
                        "const_val": None,
                        "line": w_line,
                        "offset_conf": "high",
                        "is_write_only": True,
                    })

        reads.sort(key=lambda r: r["offset"])
        cfg_note = f"defines={','.join(defines)}" if defines else "default config"

        for r in reads:
            offset = r["offset"]
            reg_name = r["name"]
            line_no = r["line"]
            quote = raw_lines[line_no - 1].strip() if 1 <= line_no <= len(raw_lines) else reg_name

            fields_out: list[dict[str, Any]] = []
            reset_confs: list[str] = []
            access_confs: list[str] = []
            notes: list[str] = []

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
                reset_confs.append("high")
                access_confs.append("high")
            else:
                reg_reset = 0
                accesses: set[str] = set()
                for f in r["fields"]:
                    vn, msb, lsb = f["var"], f["msb"], f["lsb"]
                    f_mask = (1 << (msb - lsb + 1)) - 1

                    if vn in resets:
                        f_rst_raw, r_conf = resets[vn]
                        f_rst = f_rst_raw & f_mask
                        reset_confs.append(r_conf)
                    elif vn in subregs:
                        f_rst = subregs[vn]["reset"] & f_mask
                        reset_confs.append("high")
                    else:
                        f_rst = 0
                        reset_confs.append("medium")

                    if r.get("is_write_only"):
                        f_acc, a_conf = "WO", "high"
                    elif (offset, vn) in read_clears and (offset, vn) not in writes:
                        f_acc, a_conf = "RC", "high"
                    elif (offset, vn) in writes:
                        f_acc, a_conf, w_note = writes[(offset, vn)]
                        if "W1S" in w_note:
                            notes.append(w_note)
                    elif vn in subregs:
                        f_acc, a_conf = subregs[vn]["access"], "high"
                    else:
                        f_acc, a_conf = "RO", "high"

                    if f_acc not in SCHEMA_FIELD_ACCESS:
                        f_acc, a_conf = "RW", "low"

                    accesses.add(f_acc)
                    access_confs.append(a_conf)
                    reg_reset |= (f_rst << lsb)
                    fields_out.append({
                        "name": vn,
                        "msb": msb,
                        "lsb": lsb,
                        "access": f_acc,
                        "reset": f_rst,
                    })

                reg_access = next(iter(accesses)) if len(accesses) == 1 else "MIXED"
                if reg_access == "MIXED":
                    access_confs.append("medium")

            def _min_conf(levels: list[str]) -> str:
                order = {"low": 0, "medium": 1, "high": 2}
                return min(levels, key=lambda lv: order.get(lv, 0)) if levels else "low"

            desc = f"Extracted from {rtl_rel} ({cfg_note})"
            if notes:
                desc += f" [{'; '.join(notes)}]"

            rec: dict[str, Any] = {
                "id": f"{ip_tag}-{reg_name}",
                "ip": ip_tag,
                "kind": "register",
                "name": reg_name,
                "offset": offset,
                "width": bus_width,
                "reset": reg_reset,
                "access": reg_access,
                "desc": desc,
                "fields": fields_out,
                "source": {
                    "file": rtl_rel,
                    "page": None,
                    "line": line_no,
                    "section": None,
                    "quote": quote,
                },
            }
            if not baseline:
                rec["confidence"] = {
                    "offset": r.get("offset_conf", "high"),
                    "width": width_conf,
                    "reset": _min_conf(reset_confs),
                    "access": _min_conf(access_confs),
                }
            records.append(rec)

    return records


def write_jsonl(records: list[dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")


def _append_unsupported(items: list[Any]) -> None:
    """Append register diagnostics in the exact `file | line | construct | what_was_done` table format."""
    if not items:
        return
    UNSUPPORTED_LOG.parent.mkdir(parents=True, exist_ok=True)

    header = [
        "file | line | construct | what_was_done",
        "-" * 72,
    ]
    existing_rows: list[str] = []
    if UNSUPPORTED_LOG.exists():
        for raw in UNSUPPORTED_LOG.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s or s.startswith("file | line") or set(s) == {"-"} or s.startswith("none | 0 | none"):
                continue
            existing_rows.append(s)

    for item in items:
        if isinstance(item, tuple) and len(item) == 4:
            f_path, ln, construct, action = item
            clean_c = " ".join(str(construct).split())
            existing_rows.append(f"{f_path} | {int(ln)} | {clean_c} | {action}")
        else:
            existing_rows.append(f"unknown | 0 | {' '.join(str(item).split())} | logged by extract_regs")

    unique_rows = sorted(set(existing_rows))
    UNSUPPORTED_LOG.write_text("\n".join(header + unique_rows) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract RTL register maps to schema v0 JSONL.")
    parser.add_argument("--define", action="append", default=[], help="Preprocessor macro define (e.g., GPIO_DBG)")
    parser.add_argument("--baseline", action="store_true", help="Run plain baseline extractor into out/baseline/")
    args = parser.parse_args()

    target_dir = OUT_DIR / "baseline" if args.baseline else OUT_DIR
    unsupported: list[Any] = []

    tmr_sv = RTL_ROOT / "tmr" / "tmr_lite.sv"
    if tmr_sv.exists():
        tmr_recs = extract_registers(
            tmr_sv,
            extra_files=sorted(tmr_sv.parent.glob("*_pkg.sv")),
            include_dirs=[tmr_sv.parent],
            defines=args.define,
            unsupported=unsupported,
            baseline=args.baseline,
        )
        write_jsonl(tmr_recs, target_dir / "tmr.reg.jsonl")

    gpio_sv = RTL_ROOT / "gpio" / "gpio_lite.sv"
    if gpio_sv.exists():
        gpio_recs = extract_registers(
            gpio_sv,
            include_dirs=[gpio_sv.parent],
            defines=args.define,
            unsupported=unsupported,
            baseline=args.baseline,
        )
        write_jsonl(gpio_recs, target_dir / "gpio.reg.jsonl")

    if not args.baseline:
        _append_unsupported(unsupported)


if __name__ == "__main__":
    main()