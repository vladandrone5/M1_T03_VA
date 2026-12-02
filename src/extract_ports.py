import json
from pathlib import Path
import pyslang

rtl_root_path = Path("data/rtl")
out_dir = Path("out")
unsupported_log = Path("results/unsupported.txt")

dir_map = {
    pyslang.ArgumentDirection.In: "in",
    pyslang.ArgumentDirection.Out: "out",
    pyslang.ArgumentDirection.Inout: "inout",
    pyslang.ArgumentDirection.Ref: "ref",
}

def parse_parameter_values(val): #pyslang -> int sau string
    s = str(val)
    try:
        return int(val.value)
    except Exception:
        try:
            return int(s)
        except Exception:
            return s


def extract_module(
    rtl_path: Path,
    extra_files: list[Path] | None = None,
    include_dirs: list[Path] | None = None,
    unsupported: list[str] | None = None,
) -> list[dict]:
    bag = pyslang.Bag()
    if include_dirs:
        opts = pyslang.PreprocessorOptions()
        opts.additionalincludePaths = [str(d) for d in include_dirs]
        bag.set(opts)
    
    compilation = pyslang.Compilation(bag)

    for ef in (extra_files or []):
        t = pyslang.SyntaxTree.fromFile(str(ef), compilation.sourceManager, bag)
        compilation.addSyntaxTree(t)
    
    main_tree = pyslang.SyntaxTree.fromFile(str(rtl_path), compilation.sourceManager, bag)
    compilation.addSyntaxTree(main_tree)

    sm = compilation.sourceManager

    for diag in compilation.getAllDiagnostics():
        if diag.isError() and unsupported is not None:
            unsupported.append(f"[ports] {rtl_path}: {diag}")

    
    results = []
    root = compilation.getRoot()
    for inst in root.topInstances:
        body = inst.body
        inst_file = Path(sm.getFileName(body.location)).name
        if inst_file != rtl_path.name:
            continue

        ports = []
        params = []

        for member in body:
            if member.kind == pyslang.SymbolKind.Port:
                direction = dir_map.get(member.direction, str(member.direction).lower())
                try:
                    width = int(member.type.bitWidth)
                except Exception:
                    width = 0
                    if unsupported is not None:
                        unsupported.append(
                            f"[ports] {rtl_path}: {sm.getLineNumber(member.location)} "
                            f"unsupported port type for {member.name}"
                        )
                
                ports.append({
                    "name": member.name,
                    "dir": direction,
                    "width": width,
                    "line": sm.getLineNumber(member.location),
                })
            elif member.kind == pyslang.SymbolKind.Parameter:
                if getattr(member, "isLocalParam", False):
                    continue
                params.append({
                    "name": member.name,
                    "default": parse_parameter_values(member.value),
                    "line": sm.getLineNumber(member.location),
                })
        
        results.append({
            "module": inst.name,
            "file": rtl_path.name,
            "ports": ports,
            "params": params,
        })
    
    return results


def main():
    out_dir.mkdir(parents = True, exist_ok = True)
    unsupported_log.parent.mkdir(parents = True, exist_ok = True)
    unsupported: list[str] = []

    rtl_files = sorted(list(rtl_root_path.rglob("*.v")) + list(rtl_root_path.rglob("*.sv")))


    for rtl_path in rtl_files:
        if rtl_path.name.endswith("_pkg.sv"):
            continue

        extra_files = sorted(rtl_path.parent.glob("*_pkg.sv"))
        include_dirs = [rtl_path.parent]

        modules = extract_module(
            rtl_path,
            extra_files = extra_files,
            inculde_dirs = include_dirs,
            unsupported = unsupported,
        )

        for mod in modules:
            out_file = out_dir / f"{mod['module']}.ports.json"
            out_file.write_text(json.dumps(mod, indent = 2) + "\n", encoding = "utf-8")
        

    with unsupported_log.open("w", encoding = "utf-8") as file:
        if unsupported:
            file.write("\n".join(unsupported) + "\n")
        else:
            file.write("unsupported not found\n")


if __name__ == "__main__":
    main()