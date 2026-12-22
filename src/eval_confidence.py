#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

FACT_FIELDS = ("offset", "width", "reset", "access")
CONFIDENCE_FIELD = "confidence"


def _iter_reg_files(path_or_dir: Path) -> list[Path]:
    """Return register JSONL files from a directory or a single file path.

    Supports both `*.reg.jsonl` and `regs_*_gold.jsonl`. Loads `*.reg.jsonl` first,
    then `regs_*_gold.jsonl` so full gold files take precedence when deduplicating by (IP, NAME).
    """
    if path_or_dir.is_file():
        return [path_or_dir]
    seen: set[Path] = set()
    files: list[Path] = []
    for pattern in ("*.reg.jsonl", "regs_*_gold.jsonl"):
        for p in sorted(path_or_dir.glob(pattern)):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
    return files


def load_json(directory: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in _iter_reg_files(directory):
        with path.open("r", encoding="utf-8") as fh:
            for line_no, raw in enumerate(fh, start=1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON in {path}:{line_no}: {exc}") from exc
                if row.get("kind", "register") == "register":
                    rows.append(row)
    return rows


def get_row_key(row: dict[str, Any]) -> tuple[str, str]:
    ip = str(row.get("ip", "UNKNOWN")).strip().upper()
    name = str(row.get("name", "")).strip().upper()
    if not name and row.get("id"):
        name = str(row["id"]).strip().upper()
    return (ip, name)


def normalize_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, int):
        return hex(value).lower()
    text = str(value).strip().lower()
    if text.startswith("0x"):
        try:
            return hex(int(text, 16)).lower()
        except ValueError:
            return text
    if text.isdigit():
        return hex(int(text, 10)).lower()
    return text


def get_confidence(row: dict[str, Any], field: str) -> str:
    conf = row.get(CONFIDENCE_FIELD)
    if isinstance(conf, dict):
        return str(conf.get(field, "none")).strip().lower()
    if conf is not None:
        return str(conf).strip().lower()
    return "none"


def evaluate_ip(
    gold_by_key: dict[tuple[str, str], dict[str, Any]],
    pred_by_key: dict[tuple[str, str], dict[str, Any]],
    fact_fields: tuple[str, ...] = FACT_FIELDS,
    stratify_by_confidence: bool = True,
) -> dict[str, dict[str, int]]:
    gold_total_facts = len(gold_by_key) * len(fact_fields)
    buckets: dict[str, dict[str, int]] = defaultdict(
        lambda: {"facts_total": 0, "facts_correct": 0, "gold_total": gold_total_facts}
    )

    for key, gold_row in gold_by_key.items():
        pred_row = pred_by_key.get(key)
        if pred_row is None:
            continue
        for field in fact_fields:
            bucket = get_confidence(pred_row, field) if stratify_by_confidence else "all"
            buckets[bucket]["facts_total"] += 1
            if normalize_value(pred_row.get(field)) == normalize_value(gold_row.get(field)):
                buckets[bucket]["facts_correct"] += 1

    if not buckets:
        buckets["none" if stratify_by_confidence else "all"] = {
            "facts_total": 0,
            "facts_correct": 0,
            "gold_total": gold_total_facts,
        }

    return dict(buckets)


def build_csv(
    ip_name: str,
    system_name: str,
    buckets: dict[str, dict[str, int]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for level in sorted(buckets.keys()):
        stats = buckets[level]
        total = stats["facts_total"]
        correct = stats["facts_correct"]
        gold_total = stats["gold_total"]
        share_right = (correct / total) if total else 0.0
        recall = (correct / gold_total) if gold_total else 0.0
        rows.append(
            {
                "input": ip_name,
                "system": system_name,
                "confidence_level": level,
                "facts_predicted": total,
                "facts_correct": correct,
                "gold_facts": gold_total,
                "share_right": f"{share_right:.4f}",
                "recall": f"{recall:.4f}",
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate RTL register extraction confidence.")
    parser.add_argument(
        "--gold-dir",
        type=Path,
        nargs="+",
        required=True,
        help="One or more directories/files containing gold *.reg.jsonl or regs_*_gold.jsonl files",
    )
    parser.add_argument("--pred-dir", type=Path, required=True, help="Directory with predicted *.reg.jsonl files")
    parser.add_argument(
        "--baseline-dir",
        type=Path,
        default=None,
        help="Optional directory with plain baseline *.reg.jsonl files (defaults to unstratified pred-dir)",
    )
    parser.add_argument("--out", type=Path, default=Path("results/eval_m2.csv"), help="Output CSV path")
    args = parser.parse_args()

    gold_by_ip: dict[str, dict[tuple[str, str], dict[str, Any]]] = defaultdict(dict)
    for gdir in args.gold_dir:
        for row in load_json(gdir):
            key = get_row_key(row)
            gold_by_ip[key[0]][key] = row

    if not gold_by_ip:
        raise FileNotFoundError(f"No gold register rows found in {args.gold_dir}")

    pred_by_key = {get_row_key(r): r for r in load_json(args.pred_dir)}
    if args.baseline_dir is not None:
        base_by_key = {get_row_key(r): r for r in load_json(args.baseline_dir)}
    else:
        base_by_key = pred_by_key

    total_gold_all = sum(len(ip_gold) * len(FACT_FIELDS) for ip_gold in gold_by_ip.values())
    all_rows: list[dict[str, Any]] = []
    agg_tool: dict[str, dict[str, int]] = defaultdict(
        lambda: {"facts_total": 0, "facts_correct": 0, "gold_total": total_gold_all}
    )
    agg_base: dict[str, dict[str, int]] = defaultdict(
        lambda: {"facts_total": 0, "facts_correct": 0, "gold_total": total_gold_all}
    )

    for ip_name in sorted(gold_by_ip.keys()):
        ip_gold = gold_by_ip[ip_name]

        tool_buckets = evaluate_ip(ip_gold, pred_by_key, stratify_by_confidence=True)
        all_rows.extend(build_csv(ip_name, "tool_confidence", tool_buckets))
        for lvl, st in tool_buckets.items():
            agg_tool[lvl]["facts_total"] += st["facts_total"]
            agg_tool[lvl]["facts_correct"] += st["facts_correct"]

        base_buckets = evaluate_ip(ip_gold, base_by_key, stratify_by_confidence=False)
        all_rows.extend(build_csv(ip_name, "baseline_no_confidence", base_buckets))
        for lvl, st in base_buckets.items():
            agg_base[lvl]["facts_total"] += st["facts_total"]
            agg_base[lvl]["facts_correct"] += st["facts_correct"]

    all_rows.extend(build_csv("ALL", "tool_confidence", dict(agg_tool)))
    all_rows.extend(build_csv("ALL", "baseline_no_confidence", dict(agg_base)))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "input",
        "system",
        "confidence_level",
        "facts_predicted",
        "facts_correct",
        "gold_facts",
        "share_right",
        "recall",
    ]
    with args.out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Wrote {len(all_rows)} rows to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())