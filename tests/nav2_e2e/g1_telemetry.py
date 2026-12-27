#!/usr/bin/env python3
"""Syntetyczne zrodla telemetrii G1.5 dla SIL Nav2 (czysta logika).

Odtwarza kontrakty produkcyjne, bez oslabiania bramek:

- heartbeat operatora (Codex 10): JSON {source: "operator_panel",
  session_id, seq, ts} na /ugv/operator_heartbeat; most
  (ugv_bridge.OperatorLink) mierzy wiek od odbioru i odrzuca replay
  oraz stare sesje. Zanik = brak publikacji (utrata WAN/panelu),
  powrot = ta sama sesja z rosnacym seq.
- status detekcji osoba/zwierze (Codex 04/P0-B + PR #44
  docs/G1_FRESHNESS.md): JSON z polami detection, status_stamp_ns
  (czas ROS w ns przed publikacja), session_id (jedna sesja procesu),
  status_seq (rosnacy od 1), trzema polami wieku (last_frame_age_s =
  odbior klatki, capture_age_s = wykonanie zdjecia,
  inference_age_s = ostatnia poprawna inferencja) oraz
  consecutive_errors. Tryby awarii: silent (zanik), stale_capture
  (zamrozony obraz), no_inference (brak poprawnej inferencji),
  errors (bledy dekodowania/modelu pod rzad), unavailable, replay
  (zalegla wiadomosc: zamrozona ostatnia zdrowa ramka 1:1),
  restart (nowy proces: nowa sesja, seq od 1).

Modul jest czysty (bez rclpy), zeby kontrakt dalo sie testowac na
hoscie wzgledem produkcyjnych parserow/bramek
(tests/test_g1_sil_telemetry.py). Publikacja: synthetic_node.py,
sterowanie trybami: /synthetic/telemetry_cmd z run_extended.py.
"""
import uuid

HEARTBEAT_MODES = ("on", "off")
DETECTION_MODES = ("healthy", "silent", "stale_capture",
                   "no_inference", "errors", "unavailable",
                   "replay", "restart")

# Zdrowe wieki syntetycznego detektora [s]: znacznie ponizej limitu
# bramki 2 s, ale niezerowe — bramka ma starzec je od statusu.
HEALTHY_AGES = {
    "last_frame_age_s": 0.10,
    "capture_age_s": 0.15,
    "inference_age_s": 0.10,
}
STALE_AGE_S = 60.0
ERRORS_CONSECUTIVE = 10


class OperatorHeartbeat:
    """Heartbeat panelu operatora; sesja procesu, seq rosnie od 1."""

    def __init__(self, session_id=None):
        self.session_id = session_id or uuid.uuid4().hex
        self.seq = 0
        self.mode = "on"

    def set_mode(self, mode):
        if mode not in HEARTBEAT_MODES:
            raise ValueError(f"nieznany tryb heartbeat: {mode!r}")
        self.mode = mode

    def next_payload(self, ts_epoch):
        """Ramka heartbeat albo None przy zaniku (mode=off)."""
        if self.mode == "off":
            return None
        self.seq += 1
        return {
            "source": "operator_panel",
            "session_id": self.session_id,
            "seq": self.seq,
            "ts": float(ts_epoch),
        }


class DetectionTelemetry:
    """Status detekcji osoba/zwierze wg kontraktu PR #44."""

    def __init__(self, session_id=None):
        self.session_id = session_id or uuid.uuid4().hex
        self.seq = 0
        self.mode = "healthy"
        self._frozen = None  # ostatnia zdrowa ramka do replay

    def set_mode(self, mode):
        if mode not in DETECTION_MODES:
            raise ValueError(f"nieznany tryb detekcji: {mode!r}")
        if mode == "restart":
            # Nowy proces detektora: nowa sesja, licznik od zera;
            # dalej publikuje zdrowy status.
            self.session_id = uuid.uuid4().hex
            self.seq = 0
            self._frozen = None
            self.mode = "healthy"
            return
        self.mode = mode

    def next_payload(self, stamp_ns):
        """Status detekcji albo None przy zaniku (mode=silent).

        stamp_ns: czas ROS w ns przed publikacja (status_stamp_ns).
        W trybie replay zwraca zamrozona zdrowa ramke bez zmian —
        ten sam stempel, sesja i seq, jak zalegla wiadomosc z sieci.
        """
        if self.mode == "silent":
            return None
        if self.mode == "replay":
            return dict(self._frozen) if self._frozen else None
        self.seq += 1
        ages = dict(HEALTHY_AGES)
        detection = "ready"
        errors = 0
        if self.mode == "stale_capture":
            ages["capture_age_s"] = STALE_AGE_S
        elif self.mode == "no_inference":
            ages["inference_age_s"] = STALE_AGE_S
        elif self.mode == "errors":
            errors = ERRORS_CONSECUTIVE
        elif self.mode == "unavailable":
            detection = "unavailable"
        payload = {
            "detection": detection,
            "reason": ("syntetyczny detektor SIL"
                       if detection == "ready"
                       else "syntetyczny detektor SIL: niedostepny"),
            "status_stamp_ns": int(stamp_ns),
            "session_id": self.session_id,
            "status_seq": self.seq,
            "last_frame_age_s": ages["last_frame_age_s"],
            "capture_age_s": ages["capture_age_s"],
            "inference_age_s": ages["inference_age_s"],
            "consecutive_errors": errors,
            "healthy": detection == "ready" and errors == 0
                       and max(ages.values()) <= 2.0,
            "source": "synthetic_detection_sil",
        }
        if self.mode == "healthy":
            self._frozen = dict(payload)
        return payload
