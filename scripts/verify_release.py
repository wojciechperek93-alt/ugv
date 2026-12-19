#!/usr/bin/env python3
"""Manifest wydania SHA256 + weryfikacja; podpis kluczem poza repo (TBD)."""
import hashlib, json, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parent.parent
def manifest():
    files={}
    for p in sorted(ROOT.rglob("*")):
        if p.is_file() and "__pycache__" not in str(p) and ".git" not in p.parts \
           and p.suffix not in (".pyc",".db",".png",".jpg",".webp"):
            files[str(p.relative_to(ROOT))]=hashlib.sha256(p.read_bytes()).hexdigest()
    return {"version":(ROOT/"VERSION").read_text().strip()
            if (ROOT/"VERSION").exists() else "dev","files":files,
            "signature":"TBD: klucz podpisu wlasciciela poza repo"}
def verify(m):
    bad=[]
    for rel,h in m["files"].items():
        p=ROOT/rel
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest()!=h:
            bad.append(rel)
    return bad
if __name__=="__main__":
    if len(sys.argv)>2 and sys.argv[1]=="--write":
        pathlib.Path(sys.argv[2]).write_text(json.dumps(manifest(),indent=1)); print("manifest zapisany")
    elif len(sys.argv)>2 and sys.argv[1]=="--verify":
        bad=verify(json.loads(pathlib.Path(sys.argv[2]).read_text()))
        print("NIEZGODNE:",bad) if bad else print("manifest OK")
        sys.exit(1 if bad else 0)
    else:
        print(json.dumps(manifest(),indent=1))
