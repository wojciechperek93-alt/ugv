# Macierz CYBER-1–5 + bramki M3/Q3 (implementacja → test → wynik → TBD)
Bez deklaracji certyfikacji. SKIP/TBD ≠ PASS.

| ID | Implementacja | Test | Wynik | TBD |
|---|---|---|---|---|
| CYBER-1 | docs/security/MODEL_ZAGROZEN_I_STREFY.md, config/security/firewall.nft+apply-firewall.sh, wireguard/, sros2/policies/*, scripts/check_sros2_profile.sh | tests/test_cyber1_config.py | host PASS (patrz PR) | router/segmentacja fizyczna, MFA, HTTPS proxy, SROS2 runtime na SBC |
| CYBER-2 | operator/server.py, security.py, ptz.py, index.html (role/sesje/CSRF/limity/escaping, #7 zachowane) | tests/test_cyber2_api.py + regresje | host PASS | tokeny/allowlista kamer w env u Wojtka |
| CYBER-3 | systemd hardening, dziennik security, docs/security/INCYDENTY_I_PRYWATNOSC.md | test_cyber1/2 | host PASS | secure boot hardware (bez eFuse), SSH/USB fizyczne |
| CYBER-4 | scripts/{generate_sbom,scan_secrets,verify_release,update_guard}.py, docs/ci-workflow.yml, SECURITY.md, platformio pin | tests/test_cyber4_integrity.py | host PASS | aktywacja CI (workflows), klucz podpisu, przypięcie Actions do SHA |
| CYBER-5 | testy pozytywne/negatywne host/demo | test_cyber1/2/4 + wszystkie hosta | host PASS | Playwright/ROS2 runtime SKIP, fizyczny odbiór |
| M3/Q3 geofence | safety_gates.py, mission_logic bramki, mission_node TF/scan/battery, Nav2 keepout | tests/test_safety_gates.py | host PASS | granice/margines/maska posesji, droga hamowania |
| M3/Q3 percepcja | monitor świeżości /scan fail-closed, brak auto-resume | test_safety_gates | host PASS | pole ochronne sprzętowe |
| M3/Q3 energia | rezerwa start/resume ręczny+planowy, zakończenie AUTO, bez powrotu do bazy | test_safety_gates | host PASS | próg/kalibracja SOC, temperatury G5 |
