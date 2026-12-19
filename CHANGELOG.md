# CHANGELOG — UGV patrolowy 4×4

## RC (pakiet przed testami fizycznymi, M1-M6)
- M5: panel operatora (kiosk/telefon/PC), monitoring, zdarzenia,
  powiadomienia, harmonogramy patroli.
- M6: testy E2E całej ścieżki, install.sh (demo od razu), domyślna
  konfiguracja config/ugv.yaml, dokumentacja PL + wersja do druku.
- Napęd v3.9-dev: maszyna stanów, ścisły parser SBC, STOP, ALC z RPM.
- M1: elektryka, BOM, okablowanie, szablony EFeru, kalibracja, TBD.
- M2: ROS 2 ament (bridge/bringup/description), URDF, telemetria,
  Vizanti/sieć, systemd/udev.
- M3: percepcja/autonomia (missions/perception/navigation, SLAM/Nav2
  konfiguracja, symulacja; modele czujników TBD).
- M4: mock protokołu ESP32 + scenariusze, CI, dokumentacja finalna.
Ograniczenie: brak testów sprzętowych; pakiet nie jest zgodą na jazdę.
