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
