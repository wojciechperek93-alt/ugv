#!/usr/bin/env python3
"""SBOM (CycloneDX-like JSON) firmware/SBC/panel z plików repo, bez sieci."""
import hashlib, json, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parent.parent
GROUPS={"firmware":["firmware","platformio.ini"],"sbc-ros2":["ros2_ws/src"],
        "panel":["operator"]}
def main(out=None):
    comps=[]
    for group,paths in GROUPS.items():
        for rel in paths:
            p=ROOT/rel
            files=[p] if p.is_file() else sorted(
                f for f in p.rglob("*") if f.is_file()
                and "__pycache__" not in str(f) and f.suffix not in (".pyc",".db"))
            for f in files:
                data=f.read_bytes()
                comps.append({"type":"file","group":group,
                    "name":str(f.relative_to(ROOT)),
                    "hashes":[{"alg":"SHA-256","content":hashlib.sha256(data).hexdigest()}]})
    version=(ROOT/"VERSION").read_text().strip() if (ROOT/"VERSION").exists() else "dev"
    sbom={"bomFormat":"CycloneDX","specVersion":"1.5",
          "metadata":{"component":{"name":"ugv","version":version}},
          "components":comps,
          "dependencies_note":"runtime Python: stdlib; ROS2/Nav2 z dystrybucji SBC (TBD wersje); PlatformIO platform przypieta w platformio.ini"}
    txt=json.dumps(sbom,indent=1)
    if out: pathlib.Path(out).write_text(txt)
    else: print(txt)
    return sbom
if __name__=="__main__":
    main(sys.argv[1] if len(sys.argv)>1 else None)
