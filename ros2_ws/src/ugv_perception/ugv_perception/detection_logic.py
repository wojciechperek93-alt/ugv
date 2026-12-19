"""Mapowanie klas detekcji na zdarzenia UGV (czysta logika, testowana).

Detekcja służy wyłącznie zdarzeniom/alarom dla operatora — bez uzbrojenia
i bez konfrontacji fizycznej.
"""
CLASS_MAP = {  # COCO -> zdarzenie UGV
    "person": "osoba",
    "car": "pojazd", "truck": "pojazd", "bus": "pojazd", "motorcycle": "pojazd",
    "dog": "zwierze", "cat": "zwierze", "horse": "zwierze", "bird": "zwierze",
}

def to_event(label, confidence, min_confidence=0.5):
    kind = CLASS_MAP.get(label)
    if kind is None or confidence < min_confidence:
        return None
    return {"type": kind, "label": label, "confidence": round(float(confidence), 3)}
