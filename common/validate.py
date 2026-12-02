#!/usr/bin/env python3
"""Validate JSON Lines records against the shared schema v0.

File suffix selects the record type:
  *.spec.jsonl  -> spec_sentence     *.reg.jsonl -> register_row     *.vplan.jsonl -> vplan_row
Usage:
  python validate.py FILE.jsonl [...] [--inputs DIR]
With --inputs, every source.quote is also checked against the input file it names
(text files read directly, PDFs via pypdf; whitespace and case are normalized).
Extra checks for register rows: fields inside the width, no overlap, field resets fit, register reset = sum of fields.
Exit code 0 = all valid.
"""
import json, sys, re, pathlib
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
HERE = pathlib.Path(__file__).resolve().parent / "schema"
def load(n): return json.loads((HERE / n).read_text())
reg = Registry().with_resources([(n, Resource.from_contents(load(n))) for n in
      ["source.schema.json","spec_sentence.schema.json","register_row.schema.json","vplan_row.schema.json"]])
KIND = {".spec.jsonl":"spec_sentence.schema.json",".reg.jsonl":"register_row.schema.json",".vplan.jsonl":"vplan_row.schema.json"}
_norm = lambda s: re.sub(r"\s+"," ",s).strip().lower()
_cache = {}
def source_text(path):
    if path not in _cache:
        if path.suffix.lower()==".pdf":
            from pypdf import PdfReader
            _cache[path] = [_norm(p.extract_text() or "") for p in PdfReader(str(path)).pages]
        else:
            _cache[path] = [_norm(path.read_text(encoding="utf-8", errors="replace"))]
    return _cache[path]
def reg_checks(r):
    errs=[]
    if r.get("kind")!="register": return errs
    used=0; total=0
    for f in r["fields"]:
        if f["msb"]<f["lsb"]: errs.append(f"field {f['name']}: msb<lsb")
        if f["msb"]>=r["width"]: errs.append(f"field {f['name']}: outside width {r['width']}")
        m=((1<<(f["msb"]-f["lsb"]+1))-1)<<f["lsb"]
        if used & m: errs.append(f"field {f['name']}: overlaps another field")
        used|=m
        if f["reset"]>>(f["msb"]-f["lsb"]+1): errs.append(f"field {f['name']}: reset does not fit")
        total|=(f["reset"]<<f["lsb"])
    if total!=r["reset"]: errs.append(f"register reset 0x{r['reset']:x} != fields 0x{total:x}")
    if r["offset"] % (r["width"]//8): errs.append("offset not aligned to width")
    return errs
def main(argv):
    files=[a for a in argv if not a.startswith("--")]; inputs=None
    if "--inputs" in argv: inputs=pathlib.Path(argv[argv.index("--inputs")+1]); files.remove(str(inputs)) if str(inputs) in files else None
    bad=0; n=0
    for fn in files:
        kind=next((v for k,v in KIND.items() if fn.endswith(k)),None)
        if not kind: print(f"SKIP {fn}: unknown suffix"); continue
        v=Draft202012Validator(load(kind), registry=reg); ids=set()
        for i,line in enumerate(open(fn,encoding="utf-8"),1):
            if not line.strip(): continue
            n+=1; rec=json.loads(line); errs=[e.message for e in v.iter_errors(rec)]
            if kind.startswith("register") and not errs: errs+=reg_checks(rec)
            if rec.get("id") in ids: errs.append("duplicate id")
            ids.add(rec.get("id"))
            if inputs and not errs and "source" in rec:
                p=inputs/rec["source"]["file"]
                if not p.exists(): errs.append(f"source file not found: {p.name}")
                else:
                    pages=source_text(p); q=_norm(rec["source"]["quote"]); pg=rec["source"].get("page")
                    hay = pages[pg-1] if (pg and p.suffix.lower()==".pdf" and pg<=len(pages)) else " ".join(pages)
                    if q not in hay: errs.append("quote not found in source" + (f" page {pg}" if pg else ""))
            for e in errs: print(f"FAIL {fn}:{i} {rec.get('id')}: {e}"); 
            bad+=bool(errs)
    print(f"{n} records, {bad} invalid"); return 1 if bad else 0
if __name__=="__main__": sys.exit(main(sys.argv[1:]))
