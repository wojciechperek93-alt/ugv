#!/usr/bin/env python3
"""CYBER-4: SBOM, skan sekretów, manifest, update guard."""
import json, pathlib, sys, tempfile
ROOT=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"scripts"))
import generate_sbom, scan_secrets, verify_release, update_guard
def main():
    sbom=generate_sbom.main(out="/tmp/ugv-sbom-test.json")
    assert sbom["components"] and sbom["metadata"]["component"]["name"]=="ugv"
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d)/"x.txt"; p.write_text("token = 'abcdefghijklmnop1234'\n")
        assert scan_secrets.scan(d), "atrapa sekretu wykryta"
        p.write_text("token = os.environ.get('X')\n")
        assert not scan_secrets.scan(d)
    m=verify_release.manifest(); assert not verify_release.verify(m)
    m2=json.loads(json.dumps(m)); k=next(iter(m2["files"])); m2["files"][k]="0"*64
    assert verify_release.verify(m2)==[k]
    assert update_guard.allowed({"armed":True,"stop_latch":True})[0] is False
    assert update_guard.allowed({"armed":False,"stop_latch":False})[0] is False
    assert update_guard.allowed({"armed":False,"stop_latch":True,"state":"DISARMED"})[0] is True
    ci=(ROOT/"docs/ci-workflow.yml").read_text()
    assert "permissions:" in ci and "contents: read" in ci
    assert "scan_secrets" in ci and "generate_sbom" in ci
    print("test_cyber4_integrity OK")
if __name__=="__main__": main()
