"""Loader config/ugv.yaml (stdlib, podzbiór YAML używany w repo).

Jedno źródło prawdy: moduły czytają wartości stąd zamiast własnych kopii.
Obsługuje: mapy zagnieżdżone wcięciami, skalary, mapy inline {a: b},
komentarze. Listy i kotwice YAML celowo poza zakresem.
"""
import os

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ugv.yaml")


def _scalar(v):
    v = v.strip()
    if v.startswith("{") and v.endswith("}"):
        out = {}
        for part in v[1:-1].split(","):
            if ":" in part:
                k, val = part.split(":", 1)
                out[k.strip()] = _scalar(val)
        return out
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def load(path=None):
    path = path or os.environ.get("UGV_CONFIG", DEFAULT_PATH)
    root, stack = {}, [(-1, None)]
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.split("#", 1)[0].rstrip()
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip())
            key, _, val = line.strip().partition(":")
            while stack and indent <= stack[-1][0]:
                stack.pop()
            parent = stack[-1][1] if stack else root
            if parent is None:
                parent = root
            if val.strip():
                parent[key.strip()] = _scalar(val)
            else:
                node = {}
                parent[key.strip()] = node
                stack.append((indent, node))
    return root


def get(cfg, dotted, default=None):
    node = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def validate(cfg):
    """Walidacja konfiguracji; zwraca listę błędów PL (pusta = OK)."""
    errs=[]
    def num(path, lo, hi):
        v=get(cfg,path)
        if not isinstance(v,(int,float)) or isinstance(v,bool) or not (lo<=v<=hi):
            errs.append(f"{path}: oczekiwano liczby {lo}..{hi}, jest {v!r}")
    num('vehicle.max_speed_ms',0.1,10); num('vehicle.patrol_limit',0.05,1)
    num('vehicle.wheel_radius_m',0.01,0.5); num('vehicle.track_width_m',0.1,2)
    num('esp32.baud',9600,921600); num('esp32.sbc_failsafe_ms',100,5000)
    num('esp32.rc_failsafe_ms',100,5000); num('operator.port',1,65535)
    num('monitoring.min_battery_pct',0,100)
    if get(cfg,'vehicle.battery_profile') not in ('10S','12S'):
        errs.append("vehicle.battery_profile: dozwolone 10S albo 12S")
    host=get(cfg,'operator.host')
    if not isinstance(host,str) or not host:
        errs.append("operator.host: wymagany adres (domyślnie 127.0.0.1)")
    return errs
