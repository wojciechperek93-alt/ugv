#!/usr/bin/env python3
"""Skan sekretów repo (CYBER-4): wzorce kluczy/tokenów, placeholdery OK."""
import re, sys, pathlib
PATTERNS=[r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----",
 r"ghp_[A-Za-z0-9]{30,}", r"github_pat_[A-Za-z0-9_]{30,}",
 r"AKIA[0-9A-Z]{16}", r"xox[baprs]-[A-Za-z0-9-]{10,}",
 r"(?i)(password|passwd|secret|token)\s*[:=]\s*['\"][^'\"<>{} ]{12,}['\"]"]
ALLOW=("example","placeholder","<","TBD","os.environ","getenv","redacted")
def scan(root):
    bad=[]
    for p in pathlib.Path(root).rglob("*"):
        if p.is_dir() or p.suffix in (".png",".jpg",".webp",".db",".pyc") or "__pycache__" in str(p):
            continue
        try: txt=p.read_text(errors="ignore")
        except OSError: continue
        for i,line in enumerate(txt.splitlines(),1):
            if any(a in line for a in ALLOW): continue
            for pat in PATTERNS:
                if re.search(pat,line): bad.append(f"{p}:{i}")
    return bad
if __name__=="__main__":
    bad=scan(sys.argv[1] if len(sys.argv)>1 else ".")
    print("\n".join(bad) if bad else "scan_secrets: czysto")
    sys.exit(1 if bad else 0)
