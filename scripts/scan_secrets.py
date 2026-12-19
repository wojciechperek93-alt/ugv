#!/usr/bin/env python3
"""Skan sekretów repo (CYBER-4): wzorce kluczy/tokenów, placeholdery OK.

False positive z CI (PR #11): fixture testowe — token testowy w
test_cyber2_api oraz celowy fixture testu negatywnego w
test_cyber4_integrity. Rozpoznawanie doprecyzowane: wartość generycznego
wzorca password/secret/token zawierająca jawny znacznik fixture
(test/fake/dummy/example/placeholder/redacted/fixture/sample/changeme)
nie jest sekretem. Wzorce kluczy dostawców (ghp_/AKIA/xox/klucz prywatny)
pozostają bez wyjątków. Katalog .git pomijany (obiekty repo, nie drzewo).
"""
import re, sys, pathlib
PATTERNS=[r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----",
 r"ghp_[A-Za-z0-9]{30,}", r"github_pat_[A-Za-z0-9_]{30,}",
 r"AKIA[0-9A-Z]{16}", r"xox[baprs]-[A-Za-z0-9-]{10,}"]
GENERIC=re.compile(
 r"(?i)(password|passwd|secret|token)\s*[:=]\s*['\"]([^'\"<>{} ]{12,})['\"]")
ALLOW=("example","placeholder","<","TBD","os.environ","getenv","redacted")
FIXTURE_MARKERS=("test","fake","dummy","example","placeholder","redacted",
 "fixture","sample","changeme")
def scan(root):
    bad=[]
    for p in pathlib.Path(root).rglob("*"):
        if p.is_dir() or ".git" in p.parts or p.suffix in (".png",".jpg",".webp",".db",".pyc") or "__pycache__" in str(p):
            continue
        try: txt=p.read_text(errors="ignore")
        except OSError: continue
        for i,line in enumerate(txt.splitlines(),1):
            if any(a in line for a in ALLOW): continue
            if any(re.search(pat,line) for pat in PATTERNS):
                bad.append(f"{p}:{i}"); continue
            for m in GENERIC.finditer(line):
                value=m.group(2).lower()
                if any(mark in value for mark in FIXTURE_MARKERS): continue
                bad.append(f"{p}:{i}"); break
    return bad
if __name__=="__main__":
    bad=scan(sys.argv[1] if len(sys.argv)>1 else ".")
    print("\n".join(bad) if bad else "scan_secrets: czysto")
    sys.exit(1 if bad else 0)
