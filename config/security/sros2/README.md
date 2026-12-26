# SROS2 — profil chroniony (CYBER-1)
Provisioning kluczy POZA repo (keystore na SBC, 0700):
  ros2 security create_keystore ~/ugv_keystore
  ros2 security create_enclave ~/ugv_keystore /ugv_bridge  (itd. per polityka)
  ros2 security generate_artifacts -k ~/ugv_keystore -e /ugv_bridge \
      -p config/security/sros2/policies/ugv_bridge.xml
Profil chroniony (env usług): ROS_SECURITY_ENABLE=true,
ROS_SECURITY_STRATEGY=Enforce, ROS_SECURITY_KEYSTORE=~/ugv_keystore,
ROS_SECURITY_ENCLAVE_OVERRIDE=/<enclave>.
Fail-closed: scripts/check_sros2_profile.sh odmawia startu kontroli
zdalnej bez keystore/kluczy — brak cichego fallbacku do otwartego ROS.
ROS_DOMAIN_ID nie jest zabezpieczeniem. Vizanti/rosbridge tylko
loopback/VPN, enclave vizanti bez publikacji komend (diagnostyka != jazda).
Test negatywny nieznanego węzła: tests/test_cyber1_config.py (mock/
konfiguracja); runtime SROS2 na SBC = TBD (brak ROS w środowisku hosta).
Zgoda AUTO `/ugv/safety_gate` (Codex 18): publikuje wyłącznie enclave
/ugv_missions, subskrybuje wyłącznie /ugv_bridge — żadna inna polityka
nie ma tego tematu, więc przy Enforce zgody nie wystawi panel ani most.
Po zmianie polityk wygeneruj artefakty od nowa (generate_artifacts per
enclave), inaczej keystore trzyma stare uprawnienia bez safety_gate.
Regresja hostowa: tests/test_codex_17_18_bridge_sros2.py; pełny graf
SROS2 Enforce (dostarczenie zgody + odmowa innym rolom) = test
integracyjny na SBC z ROS 2, niewykonany na hoście.
