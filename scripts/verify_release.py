#!/usr/bin/env python3
"""Podpisany manifest wydania: SHA256 artefaktów + HMAC-SHA256.

Klucz podpisu poza repo: zmienna UGV_RELEASE_HMAC_KEY albo plik
UGV_RELEASE_HMAC_KEY_FILE (albo --key-file). Bez klucza manifestu nie
da się ani podpisać, ani zweryfikować (fail-closed) — pusty manifest,
zmieniona lista plików, brakujący/dodatkowy artefakt względem dysku
i zły podpis są błędami weryfikacji.

verify(manifest, key=None, root=ROOT) -> lista błędów ([] = OK),
kontrakt jak dotychczas; pusty/niepodpisany manifest zwraca niepustą listę.
"""
import hashlib, hmac, json, os, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEY_ENV = "UGV_RELEASE_HMAC_KEY"
KEY_FILE_ENV = "UGV_RELEASE_HMAC_KEY_FILE"
MIN_KEY_BYTES = 16
_SIGNATURE_PREFIX = "hmac-sha256:"
_EXCLUDE_SUFFIXES = (".pyc", ".db", ".png", ".jpg", ".webp")
# Sam manifest wydania w korzeniu nie jest artefaktem wydania.
_EXCLUDE_RELPATHS = ("release-manifest.json",)


def _iter_artifacts(root):
    root = pathlib.Path(root)
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        if "__pycache__" in rel or ".git" in p.relative_to(root).parts \
                or ".pio" in p.relative_to(root).parts:
            continue  # cache/build, nie artefakty wydania
        if p.suffix in _EXCLUDE_SUFFIXES or rel in _EXCLUDE_RELPATHS:
            continue
        yield rel, p


def _artifact_hashes(root):
    return {rel: hashlib.sha256(p.read_bytes()).hexdigest()
            for rel, p in _iter_artifacts(root)}


def load_key(key=None, key_file=None, env=None):
    """Klucz HMAC (bytes) z argumentu, pliku albo środowiska; None gdy brak."""
    env = os.environ if env is None else env
    if key is not None:
        raw = key.encode() if isinstance(key, str) else bytes(key)
        return raw or None
    path = key_file or env.get(KEY_FILE_ENV)
    if path:
        try:
            raw = pathlib.Path(path).read_bytes().strip()
        except OSError:
            return None
        return raw or None
    value = env.get(KEY_ENV)
    if value:
        return value.encode()
    return None


def _canonical(version, files):
    return json.dumps({"version": version, "files": files},
                      sort_keys=True, separators=(",", ":")).encode()


def sign_manifest(m, key=None, key_file=None, env=None):
    """Kopia manifestu z podpisem HMAC-SHA256; ValueError bez klucza
    albo przy pustej liście plików."""
    raw = load_key(key, key_file, env)
    if raw is None or len(raw) < MIN_KEY_BYTES:
        raise ValueError("brak/za krotki klucz podpisu (env/plik poza repo)")
    files = m.get("files") if isinstance(m, dict) else None
    if not isinstance(files, dict) or not files:
        raise ValueError("pusta lista plikow manifestu")
    signed = dict(m)
    signed["signature"] = _SIGNATURE_PREFIX + hmac.new(
        raw, _canonical(signed.get("version"), files),
        hashlib.sha256).hexdigest()
    return signed


def manifest(root=ROOT, key=None, key_file=None, env=None):
    """Manifest bieżących artefaktów; podpisany, gdy dostępny klucz
    (bez klucza signature=None i verify() go odrzuci)."""
    root = pathlib.Path(root)
    version_file = root / "VERSION"
    m = {"version": version_file.read_text().strip()
         if version_file.exists() else "dev",
         "files": _artifact_hashes(root),
         "signature": None}
    raw = load_key(key, key_file, env)
    if raw is not None and len(raw) >= MIN_KEY_BYTES:
        m = sign_manifest(m, key=key, key_file=key_file, env=env)
    return m


def verify(m, key=None, key_file=None, env=None, root=ROOT):
    """Lista błędów manifestu względem dysku i podpisu ([] = OK)."""
    root = pathlib.Path(root)
    if not isinstance(m, dict):
        return ["manifest nie jest obiektem JSON"]
    errors = []
    version = m.get("version")
    if not isinstance(version, str) or not version.strip():
        errors.append("brak wersji w manifiescie")
    files = m.get("files")
    if not isinstance(files, dict) or not files:
        errors.append("pusta/brakujaca lista plikow manifestu")
        files = {}
    raw = load_key(key, key_file, env)
    if raw is None or len(raw) < MIN_KEY_BYTES:
        errors.append("brak klucza weryfikacji podpisu (env/plik poza repo)")
    signature = m.get("signature")
    if not isinstance(signature, str) \
            or not signature.startswith(_SIGNATURE_PREFIX):
        errors.append("brak podpisu HMAC-SHA256 manifestu")
    elif raw is not None and len(raw) >= MIN_KEY_BYTES and files:
        expected = _SIGNATURE_PREFIX + hmac.new(
            raw, _canonical(version, files), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            errors.append("zly podpis manifestu (lista/wersja zmieniona "
                          "albo zly klucz)")
    for rel, digest in files.items():
        if not isinstance(rel, str) or not rel \
                or pathlib.PurePosixPath(rel).is_absolute() \
                or ".." in pathlib.PurePosixPath(rel).parts:
            errors.append(f"niedozwolona sciezka w manifiescie: {rel!r}")
            continue
        if not isinstance(digest, str) or len(digest) != 64 \
                or any(c not in "0123456789abcdef" for c in digest):
            errors.append(f"zly hash SHA256 w manifiescie: {rel}")
            continue
        p = root / rel
        if not p.is_file():
            errors.append(rel)  # artefakt z manifestu brak na dysku
        elif hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            errors.append(rel)  # artefakt zmieniony
    # Kompletność: żaden artefakt na dysku nie może być poza manifestem
    # (usunięcie wpisu z listy = błąd, nie tylko zły podpis).
    for rel in _artifact_hashes(root):
        if rel not in files:
            errors.append(f"artefakt poza manifestem: {rel}")
    return errors


def _cli(argv):
    key_file = None
    args = list(argv)
    if "--key-file" in args:
        i = args.index("--key-file")
        if i + 1 >= len(args):
            print("brak sciezki po --key-file"); return 2
        key_file = args[i + 1]
        del args[i:i + 2]
    if len(args) > 2 and args[1] == "--write":
        try:
            m = sign_manifest(manifest(key_file=key_file),
                              key_file=key_file)
        except ValueError as e:
            print("ODMOWA zapisu manifestu:", e); return 1
        pathlib.Path(args[2]).write_text(json.dumps(m, indent=1))
        print("manifest podpisany zapisany"); return 0
    if len(args) > 2 and args[1] == "--verify":
        try:
            m = json.loads(pathlib.Path(args[2]).read_text())
        except Exception as e:
            print("NIEZGODNE: nieczytelny manifest:", e); return 1
        bad = verify(m, key_file=key_file)
        print("NIEZGODNE:", bad) if bad else print("manifest OK")
        return 1 if bad else 0
    print(json.dumps(manifest(key_file=key_file), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
