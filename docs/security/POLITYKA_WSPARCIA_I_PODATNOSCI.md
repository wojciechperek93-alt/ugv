# CYBER-4 — wsparcie i podatności
Zależności runtime: Python stdlib (panel/monitoring), ROS 2/Nav2 z
dystrybucji SBC, PlatformIO platform przypięta w platformio.ini.
Integralność: SBOM (scripts/generate_sbom.py), manifest SHA256,
skan sekretów/zależności w CI (docs/ci-workflow.yml; aktywacja
.github/workflows = TBD właściciela, brak uprawnienia integracji).
Wydanie wersjonowane (VERSION+CHANGELOG), podpis manifestu TBD klucza.
Aktualizacja tylko stop+disarmed, rollback = poprzedni manifest/wydanie,
kompatybilność: firmware ESP32 i most ROS wersjonowane razem w wydaniu.
