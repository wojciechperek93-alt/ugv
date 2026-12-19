"""Dowody alarmu: zapis klatki zdarzenia (czysta logika, testowana).

Prywatność: katalog 0700, plik 0600, retencja liczbowa i wiekowa.
Pozycja osoby tylko wiarygodna (jawnie podana przez producenta z TF/
depth); sam frame_id NIE jest lokalizacją — bez wiarygodnej pozycji
zdarzenie ma location=None i location_available=False.
"""
import os
import time
from pathlib import Path

DEFAULT_DIR = Path.home() / ".local" / "share" / "ugv" / "evidence"
_EXT = {"jpeg": ".jpg", "jpg": ".jpg", "png": ".png",
        "rgb8": ".rgb", "bgr8": ".bgr", "mono8": ".gray"}


def save_evidence_frame(data, encoding="jpeg", directory=None,
                        max_files=200, max_age_days=30, now=None,
                        kind="zdarzenie"):
    """Zapisz klatkę; zwraca nazwę pliku albo None (brak danych).
    data: bytes (JPEG/PNG z kamery albo surowe piksele wg encoding)."""
    if not data:
        return None
    now = time.time() if now is None else now
    d = Path(directory) if directory else DEFAULT_DIR
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    ext = _EXT.get(str(encoding).lower().split(";")[0].strip(), ".bin")
    name = f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}" \
           f"-{int(now * 1000) % 1000:03d}-{kind}{ext}"
    path = d / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, bytes(data))
    finally:
        os.close(fd)
    prune_evidence(d, max_files=max_files, max_age_days=max_age_days,
                   now=now)
    return name


def prune_evidence(directory, max_files=200, max_age_days=30, now=None):
    """Retencja: usuń starsze niż max_age_days i nadmiar ponad max_files
    (najstarsze pierwsze). Zwraca liczbę usuniętych."""
    d = Path(directory)
    if not d.is_dir():
        return 0
    now = time.time() if now is None else now
    files = sorted((p for p in d.iterdir() if p.is_file()),
                   key=lambda p: p.stat().st_mtime)
    removed = 0
    cutoff = now - max_age_days * 86400 if max_age_days else None
    keep = []
    for p in files:
        if cutoff is not None and p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
            removed += 1
        else:
            keep.append(p)
    while max_files and len(keep) > max_files:
        keep.pop(0).unlink(missing_ok=True)
        removed += 1
    return removed


def attach_evidence(event, frame_name, location=None):
    """Dopisz dowód i pozycję do zdarzenia. location tylko wiarygodna
    dict {x, y, frame_id} od producenta; inaczej jawnie niedostępna."""
    if frame_name:
        event["evidence"] = f"/api/evidence/{frame_name}"
        event["evidence_file"] = frame_name
    else:
        event["evidence"] = None
    if isinstance(location, dict) and location.get("x") is not None \
            and location.get("y") is not None:
        event["location"] = {"x": float(location["x"]),
                             "y": float(location["y"]),
                             "frame_id": str(location.get("frame_id")
                                             or "map")}
        event["location_available"] = True
    else:
        event["location"] = None
        event["location_available"] = False
    return event
