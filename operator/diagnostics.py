"""Diagnostyka użytkownika UGV (Q1): jeden widok stanu podzespołów.

Zasada: brak czujnika/danych = state "unknown" i wartość „brak danych"
(nigdy zielony/OK). Źródła: status pojazdu (w tym status.diagnostics
z mostu/ROS /diagnostics), ustawienia panelu (modele kamer), lokalny
dysk panelu. Nic nie jest wymyślane dla trybu real; demo oznacza swoje
wartości źródłem "demo".
"""
import shutil
from pathlib import Path

UNKNOWN = "brak danych"
STALE_S = 10.0  # starsze źródło diagnostyki = nieaktualne, nigdy OK


def _item(id_, label, state, value, hint="", age_s=None, source=None):
    if state not in ("ok", "warn", "error", "unknown"):
        state = "unknown"
    if state == "unknown":
        value = UNKNOWN
    return {"id": id_, "label": label, "state": state,
            "state_pl": {"ok": "OK", "warn": "uwaga", "error": "błąd",
                         "unknown": UNKNOWN}[state],
            "value": value, "hint": hint, "age_s": age_s,
            "source": source}


def _diag_entry(diag, *names):
    for n in names:
        v = diag.get(n)
        if v is not None:
            return v
    # /diagnostics: nazwy typu "ugv: lidar" — dopasowanie po fragmencie
    for k, v in diag.items():
        if any(n in str(k).lower() for n in names):
            return v
    return None


def _entry_state_value(entry):
    """(state, value, age_s) z wpisu diagnostics o dowolnym kształcie."""
    if entry is None:
        return "unknown", UNKNOWN, None
    if isinstance(entry, bool):
        return ("ok" if entry else "error"), ("działa" if entry else "błąd"), None
    if isinstance(entry, (int, float, str)):
        return "ok", str(entry), None
    if isinstance(entry, dict):
        age = entry.get("age_s")
        if entry.get("available") is False or entry.get("ok") is False:
            return "error", str(entry.get("message") or "niedostępny"), age
        level = entry.get("level")
        state = entry.get("state")
        if state in ("ok", "warn", "error", "unknown"):
            pass
        elif isinstance(level, int):
            state = {0: "ok", 1: "warn"}.get(level, "error")
        elif entry.get("ok") is True or entry.get("available") is True:
            state = "ok"
        elif entry.get("value") is not None or entry.get("message"):
            state = "ok"
        else:
            state = "unknown"
        # Wygasanie: stary wpis nie potwierdza stanu (LiDAR age 120 s).
        if isinstance(age, (int, float)) and age > STALE_S:
            return "unknown", f"nieaktualne ({age:.0f} s)", age
        values = entry.get("values") or {}
        value = entry.get("value", entry.get("message"))
        if value is None and values:
            value = ", ".join(f"{k}={v}" for k, v in list(values.items())[:4])
        if entry.get("model"):
            value = f"{entry['model']}" + (f" · {value}" if value else "")
        return state, (str(value) if value is not None else UNKNOWN), age
    return "unknown", UNKNOWN, None


def block_hint(status):
    """Przyczyna blokady napędu + podpowiedź dla operatora (PL)."""
    if status.get("stop_latch"):
        return ("STOP operatora (zatrzask)",
                "Sprawdź otoczenie pojazdu, potem użyj „Reset STOP”.")
    if not status.get("available"):
        return (status.get("stop_reason") or "pojazd niedostępny",
                "Sprawdź zasilanie SBC i most ROS 2 (/ugv/status); "
                "panel nie pokazuje danych zastępczych.")
    reason = status.get("stop_reason")
    if reason:
        hints = [
            ("rc", "Włącz nadajnik RC i sprawdź odbiornik; teleop i misja "
                   "wymagają aktywnego RC."),
            ("fault", "Sprawdź płyty hoverboard i okablowanie UART; "
                      "nie resetuj STOP bez usunięcia przyczyny."),
            ("bater", "Naładuj/wymień pakiet; patrol poniżej progu baterii "
                      "nie startuje."),
            ("sbc", "Sprawdź łącze SBC–ESP32 (USB/UART) i proces mostu."),
        ]
        low = str(reason).lower()
        for key, hint in hints:
            if key in low:
                return str(reason), hint
        return str(reason), "Usuń przyczynę i potwierdź świeży status."
    if not status.get("rc_ok"):
        return ("brak aktywnego RC",
                "Włącz nadajnik RC; bez RC teleop jest zablokowany.")
    return None, "Brak blokady — napęd dostępny wg statusu."


def build_diagnostics(status, settings=None, cameras=None, disk_path=None):
    """Lista pozycji diagnostyki + blokada. cameras: wynik probe kamer."""
    settings = settings or {}
    diag = status.get("diagnostics") or {}
    if not isinstance(diag, dict):
        diag = {}
    fresh = status.get("freshness") or {}
    items = []

    # Kamery: model z ustawień/diagnostyki, dostępność z probe URL.
    for i in (1, 2):
        entry = _diag_entry(diag, f"camera{i}", "camera" if i == 1 else "camera2")
        state, value, age = _entry_state_value(entry)
        model = settings.get(f"camera{i}_model") or ""
        probe = (cameras or {}).get(f"camera{i}") or {}
        if probe.get("configured"):
            state = "ok" if probe.get("available") else "error"
            value = ("dostępna" if probe.get("available")
                     else f"niedostępna ({probe.get('error') or 'brak odpowiedzi'})")
            age = probe.get("age_s", age)
        elif state == "unknown" and not settings.get(f"camera{i}"):
            value = UNKNOWN
        if model:
            value = f"{model} · {value}" if state != "unknown" else model
            if state == "unknown":
                value = f"{model} · {UNKNOWN} o dostępności"
        items.append(_item(
            f"camera{i}", f"Kamera {i}", state, value,
            "Ustaw URL MJPEG/RTSP-proxy i model w Ustawieniach; sprawdź "
            "zasilanie/PoE kamery." if state != "ok" else "",
            age, "probe" if probe else None))

    # Model detekcji: osobno od dostępności obrazu kamery (probe wyżej).
    det = _diag_entry(diag, "detection")
    if isinstance(det, dict) and det:
        d_age = det.get("age_s")
        d_state_raw = str(det.get("detection") or "unavailable")
        if isinstance(d_age, (int, float)) and d_age > STALE_S:
            d_state, d_value = "unknown", f"nieaktualne ({d_age:.0f} s)"
        elif d_state_raw == "ready":
            d_state = "ok"
            d_value = f"gotowy · {det.get('reason') or ''}".strip(" ·")
        elif d_state_raw == "mock":
            d_state, d_value = "warn", "mock (symulacja, nie model)"
        else:
            d_state = "error"
            d_value = f"niedostępny: {det.get('reason') or 'brak powodu'}"
        items.append(_item("detection", "Model detekcji", d_state, d_value,
                           "Sprawdź model_path/wagi YOLO i węzeł detekcji; "
                           "dostępność obrazu kamery to osobna pozycja."
                           if d_state != "ok" else "", d_age,
                           "/ugv/detection_status"))
    else:
        items.append(_item("detection", "Model detekcji", "unknown",
                           UNKNOWN,
                           "Brak /ugv/detection_status — węzeł detekcji "
                           "nie działa; obraz kamery może działać osobno."))

    specs = [
        ("lidar", "LiDAR", ("lidar",), "Sprawdź zasilanie i USB/UART LiDARa oraz węzeł sterownika."),
        ("imu", "IMU", ("imu",), "Sprawdź magistralę I2C i węzeł IMU."),
        ("gnss", "GNSS/GPS", ("gnss", "gps"), "Sprawdź antenę i widoczność nieba; fix może trwać kilka minut."),
        ("boards", "Płyty hoverboard", ("boards", "hoverboard", "board"),
         "Sprawdź zasilanie płyt i UART ESP32↔płyty (EFeru)."),
        ("router", "Router", ("router", "network", "lte"),
         "Sprawdź zasilanie routera, kartę SIM/LTE i WireGuard."),
    ]
    diag_age = status.get("diagnostics_age_s")
    for id_, label, names, hint in specs:
        state, value, age = _entry_state_value(_diag_entry(diag, *names))
        eff_age = age if age is not None else diag_age
        if state == "ok" and isinstance(eff_age, (int, float)) \
                and eff_age > STALE_S:
            state, value, age = "unknown", f"nieaktualne ({eff_age:.0f} s)", eff_age
        items.append(_item(id_, label, state, value,
                           hint if state != "ok" else "", age))

    # RC: ze statusu mostu (brak pola = False = błąd, nie nieznane,
    # gdy status świeży; bez statusu = brak danych).
    if status.get("available"):
        rc = bool(status.get("rc_ok"))
        items.append(_item("rc", "RC (nadajnik)", "ok" if rc else "error",
                           "aktywne" if rc else "brak sygnału",
                           "" if rc else "Włącz nadajnik i sprawdź odbiornik/failsafe.",
                           fresh.get("status_age_s")))
    else:
        items.append(_item("rc", "RC (nadajnik)", "unknown", UNKNOWN,
                           "Brak świeżego statusu pojazdu.",
                           fresh.get("status_age_s")))

    # SBC: świeżość statusu = dowód życia mostu na SBC.
    age = fresh.get("status_age_s", status.get("status_age_s"))
    sbc_entry = _diag_entry(diag, "sbc", "computer")
    s_state, s_value, s_age = _entry_state_value(sbc_entry)
    if s_state == "unknown" and status.get("available"):
        s_state = "ok"
        s_value = "panel demo (mock)" if status.get("demo") \
            else "most ROS odpowiada"
    items.append(_item("sbc", "SBC (komputer)", s_state, s_value,
                       "Sprawdź zasilanie SBC i proces mostu ROS 2."
                       if s_state != "ok" else "", s_age or age))

    # BMS / prąd.
    bms = _diag_entry(diag, "bms", "battery")
    b_state, b_value, b_age = _entry_state_value(bms)
    batt = status.get("battery_pct")
    current = None
    if isinstance(bms, dict):
        current = bms.get("current_a", (bms.get("values") or {}).get("current_a"))
    if batt is not None:
        soc_state = "error" if batt < 15 else "warn" if batt < 30 else "ok"
        # Błąd BMS (level>=2) zostaje mimo dobrego SOC.
        order = {"ok": 0, "unknown": 1, "warn": 2, "error": 3}
        if order.get(b_state, 1) < order[soc_state] or b_state == "unknown":
            b_state = soc_state
        b_value = f"{batt}%" + (f" · {b_value}" if b_state == "error"
                                and b_value not in (UNKNOWN, f"{batt}%")
                                else "")
        if current is not None:
            b_value += f" · prąd {current} A"
    items.append(_item("bms", "BMS / bateria / prąd", b_state, b_value,
                       "Brak telemetrii BMS — nie zakładaj poziomu baterii."
                       if b_state == "unknown" else
                       "Naładuj pakiet." if b_state in ("warn", "error") else "",
                       b_age or fresh.get("battery_age_s")))

    # Temperatury.
    temps = _diag_entry(diag, "temperatures", "temperature", "thermal", "temp")
    t_state, t_value, t_age = _entry_state_value(temps)
    if isinstance(temps, dict) and temps.get("values"):
        vals = temps["values"]
        t_value = ", ".join(f"{k}: {v}°C" for k, v in list(vals.items())[:6])
        try:
            hottest = max(float(str(v).replace(",", ".")) for v in vals.values())
            t_state = "error" if hottest >= 80 else "warn" if hottest >= 65 else "ok"
        except (ValueError, TypeError):
            pass
    items.append(_item("temperatures", "Temperatury", t_state, t_value,
                       "Brak czujników temperatury w telemetrii."
                       if t_state == "unknown" else "", t_age))

    # Dysk panelu (lokalny, prawdziwy pomiar).
    try:
        usage = shutil.disk_usage(str(Path(disk_path or ".").parent
                                       if disk_path else "."))
        free_pct = usage.free / usage.total * 100 if usage.total else 0
        items.append(_item(
            "disk", "Dysk (panel/SBC)",
            "error" if free_pct < 5 else "warn" if free_pct < 15 else "ok",
            f"wolne {usage.free / 1e9:.1f} GB ({free_pct:.0f}%)",
            "Usuń stare nagrania/zdarzenia." if free_pct < 15 else "",
            None, "lokalny pomiar"))
    except OSError:
        items.append(_item("disk", "Dysk (panel/SBC)", "unknown", UNKNOWN))

    # Świeżość danych.
    ages = {k: v for k, v in fresh.items() if v is not None}
    if ages:
        worst = max(ages.values())
        items.append(_item(
            "freshness", "Świeżość telemetrii",
            "ok" if worst <= 2 else "warn" if worst <= 10 else "error",
            ", ".join(f"{k.replace('_age_s', '')}: {v} s"
                      for k, v in ages.items()),
            "Stare dane nie potwierdzają stanu pojazdu." if worst > 2 else ""))
    else:
        items.append(_item("freshness", "Świeżość telemetrii", "unknown",
                           UNKNOWN, "Brak znaczników czasu telemetrii."))

    reason, hint = block_hint(status)
    return {"items": items,
            "block": {"reason": reason, "hint": hint,
                      "blocked": reason is not None},
            "source_label": status.get("source_label", "NIEZNANY")}
