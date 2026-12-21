import json
from pathlib import Path
import pyslang

rtl_root_path = Path("data/rtl")
out_dir = Path("out")
unsupported_log = Path("results/unsupported.txt")

# dir_map = {
#     pyslang.ArgumentDirection.In: "in",
#     pyslang.ArgumentDirection.Out: "out",
#     pyslang.ArgumentDirection.Inout: "inout",
#     pyslang.ArgumentDirection.Ref: "ref",
# }


from dataclasses import dataclass
from pathlib import Path
import re

WIDTH_COMMENT_RE = re.compile(r"\b(\d+)\s*[- ]?bit\b", re.IGNORECASE)
DIR_COMMENT_RE = re.compile(r"\b(input|output|inout)\b", re.IGNORECASE)

@dataclass(frozen = True)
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
                file = Path(file).as_posix(),
                line = int(line),
                construct = clean_construct,
                action = action.strip(),
            )
        )
    
    def write(self, out_path: Path = Path("results/unsupported.txt")) -> None:
        
        out_path.parent.mkdir(parents = True, exist_ok = True)

        unique = sorted(set(self.entries), key = lambda e: (e.file, e.line, e.construct))
        lines = [
            "file | line | construct | what_was_done",
            "-" * 72,
        ]
        if unique:
            for e in unique:
                lines.append(f"{e.file} | {e.line} | {e.construct} | {e.action}")
        else:
            lines.append("none | 0 | none | no unsupported constructs encountered")

        out_path.write_text("\n".join(lines) + "\n", encoding = "utf-8")


def format_diagnostics(sm: pyslang.SourceManager, diag, fallback_file: Path) -> tuple[str, int, str]:
    loc = getattr(diag, "location", None)
    file_name = sm.getFileName(loc) if loc else ""
    line_no = sm.getLineNumber(loc) if file_name else 0

    try:
        raw = pyslang.DiagnosticEngine.reportAll(sm, [diag]).strip()
        msg = raw.splitlines()[0] if raw else str(getattr(diag, "code", "diagnostic"))
    except Exception:
        msg = str(getattr(diag, "code", "diagnostic"))    

    return (file_name or fallback_file.as_posix()), int(line_no), msg

def detect_comment_conflicts(rtl_path: Path, ports: list[dict]) -> list[dict]:

    lines = rtl_path.read_text(encoding = "utf-8", errors = "ignore").splitlines()
    conflicts: list[dict] = []
    dir_aliases = {"in": "input", "out": "output", "inout": "inout"}


    for port in ports:
        line_no = port["line"]
        if not (1 <= line_no <= len(lines)):
            continue

        raw_line = lines[line_no - 1]
        if "//" not in raw_line:
            continue

        comment = raw_line.split("//", 1)[1].strip()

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
        code_dir = dir_aliases.get(port["dir"], port["dir"])
        if m_dir and m_dir.group(1).lower() != code_dir:
            conflicts.append({
                "file": port["file"],
                "line": line_no,
                "symbol": port["name"],
                "kind": "direction_conflict",
                "code_value": code_dir,
                "comment_value": m_dir.group(1).lower(),
                "comment": comment,
            })
    
    return conflicts


def parse_parameter_values(val): #pyslang -> int sau string
    s = str(val)
    try:
        return int(val.value)
    except Exception:
        try:
            return int(s)
        except Exception:
            return s


def iter_instances(instances):
    """Yield top instances and any nested submodule instances."""
    for inst in instances:
        yield inst
        for member in inst.body:
            if member.kind == pyslang.ast.SymbolKind.Instance:
                yield from iter_instances([member])


def extract_module(
    rtl_path: Path,
    extra_files: list[Path] | None = None,
    include_dirs: list[Path] | None = None,
    logger: UnsupportedLogger | None = None,
) -> list[dict]:
    sm = pyslang.SourceManager()
    for inc in (include_dirs or []):
        sm.addUserDirectories(str(inc))

    compilation = pyslang.ast.Compilation()

    for ef in (extra_files or []):
        if ef.resolve() == rtl_path.resolve():
            continue
        t = pyslang.syntax.SyntaxTree.fromFile(str(ef), sm)
        compilation.addSyntaxTree(t)

    main_tree = pyslang.syntax.SyntaxTree.fromFile(str(rtl_path), sm)
    compilation.addSyntaxTree(main_tree)

    sm = compilation.sourceManager

    for diag in compilation.getAllDiagnostics():
        if diag.isError() and logger is not None:
            d_file, d_line, d_msg = format_diagnostics(sm, diag, rtl_path)
            logger.log(d_file, d_line, d_msg, "logged compilation error; continued extraction")

    results = []
    seen_modules: set[str] = set()
    root = compilation.getRoot()

    for inst in iter_instances(root.topInstances):
        body = inst.body
        inst_file = Path(sm.getFileName(body.location)).name
        if inst_file != rtl_path.name or body.name in seen_modules:
            continue
        seen_modules.add(body.name)

        ports = []
        params = []

        for member in body:
            if member.kind == pyslang.ast.SymbolKind.Port:
                direction = str(member.direction).split(".")[-1].lower()
                line_no = sm.getLineNumber(member.location)
                # try:
                #     width = int(member.type.bitWidth)
                # except Exception:
                #     width = 0
                #     if logger is not None:
                #         logger.log(
                #             rtl_path,
                #             line_no,
                #             f"unsupported port type on '{member.name}'",
                #             "set width to 0 and logged as unsupported",
                #         )

                try:
                    is_integral = bool(getattr(member.type, "isIntegral", True))
                    width = int(member.type.bitWidth) if is_integral else 0
                except Exception:
                    width = 0

                if width <= 0 and logger is not None:
                    logger.log(
                        rtl_path,
                        line_no,
                        f"unsupported port type '{member.type}' on '{member.name}'",
                        "set width to 0 and logged as unsupported",
                    )

                ports.append({
                    "name": member.name,
                    "dir": direction,
                    "width": width,
                    "file": rtl_path.as_posix(),
                    "line": line_no,
                })
            elif member.kind == pyslang.ast.SymbolKind.Parameter:
                if getattr(member, "isLocalParam", False):
                    continue
                params.append({
                    "name": member.name,
                    "default": parse_parameter_values(member.value),
                    "file": rtl_path.as_posix(),
                    "line": sm.getLineNumber(member.location),
                })

        conflicts = detect_comment_conflicts(rtl_path, ports)
        results.append({
            "module": body.name,
            "file": rtl_path.as_posix(),
            "ports": ports,
            "params": params,
            "conflicts": conflicts,
        })

    return results


def main():
    out_dir.mkdir(parents=True, exist_ok=True)
    logger = UnsupportedLogger()

    rtl_files = sorted(list(rtl_root_path.rglob("*.v")) + list(rtl_root_path.rglob("*.sv")))

    for rtl_path in rtl_files:
        if rtl_path.name.endswith("_pkg.sv"):
            continue

        # Load packages first, then sibling RTL files so submodule instantiations resolve
        pkgs = sorted(rtl_path.parent.glob("*_pkg.sv"))
        siblings = sorted(
            list(rtl_path.parent.glob("*.v")) + list(rtl_path.parent.glob("*.sv"))
        )
        extra_files = pkgs + [f for f in siblings if f not in pkgs and f != rtl_path]
        include_dirs = [rtl_path.parent]

        modules = extract_module(
            rtl_path,
            extra_files=extra_files,
            include_dirs=include_dirs,
            logger=logger,
        )

        for mod in modules:
            out_file = out_dir / f"{mod['module']}.ports.json"
            out_file.write_text(json.dumps(mod, indent=2) + "\n", encoding="utf-8")

    logger.write(unsupported_log)


if __name__ == "__main__":
    main()