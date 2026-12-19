# UGV — architektura, instalacja, konfiguracja, obsługa

## Architektura
HOTRC CT-6A/F-06A (RC, bramka bezpieczeństwa) → ESP32 (maszyna stanów,
ALC, failsafe, UART EFeru ×2) → 2 płyty hoverboard EFeru FOC → 4× BLDC
350 W. SBC Linux (kandydat RK3588, TBD): ROS 2 (bridge/bringup/
description/navigation/missions/perception), Vizanti, router LTE/Wi-Fi
VPN (kandydat RUT901, TBD). AUTO wymaga żywego RC; autonomia bez RC to
osobna decyzja po ocenie ryzyka.

## Instalacja
1. Firmware: `pio run -e esp32-c3 -e esp32-s3` (USB CDC On Boot), karta
   `KARTA_PIERWSZEGO_URUCHOMIENIA.md`.
2. SBC: `ros2_ws/INSTALACJA_SBC.md` (colcon, udev, systemd).
3. Sieć/Vizanti: `ros2_ws/SIEC_I_VIZANTI.md` (bez sekretów w repo).

## Konfiguracja i kalibracja
`config/kalibracja_kol.yaml` (znaki RPM, promień koła, rozstaw — TBD
pomiary), `hardware/eferu/` (szablony per rewizja), parametry ROS w
`ros2_ws/src/*/config/*.yaml`. Elektryka/BOM: `hardware/`.

## Obsługa
Arm: CH5 dół przy neutralnych drążkach → CH5 góra (zbocze). CH3 stop
zatrzaskowy, CH4 AUTO (świeża zerowa komenda SBC), CH6 limit prędkości.
E-stop grzybkowy + tor sprzętowy (walidacja fizyczna TBD). Procedury:
`docs/TESTY_STANOWISKOWE_I_AKCEPTACYJNE.md`.
