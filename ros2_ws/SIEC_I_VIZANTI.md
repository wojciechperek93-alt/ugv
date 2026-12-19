# Sieć, Vizanti, kamery — konfiguracja i checklisty (M2)

Kandydaci (do potwierdzenia zakupem): router Teltonika RUT901,
kamera TP-Link Tapo C530WS. Sekrety (hasła Wi-Fi, klucze WireGuard,
poświadczenia kamer) NIGDY w repo — tylko na urządzeniu / w menedżerze
haseł Wojtka.

## Topologia
- LAN pojazdu: router jako brama; SBC, kamery IP (PoE), ESP32 (USB).
- Dostęp zdalny: klient WireGuard na routerze do sieci domowej;
  Vizanti i ROS 2 dostępne tylko przez VPN/LAN, nie publicznie.
- Failover: Wi-Fi domowe (priorytet) <-> LTE SIM; watchdog połączenia;
  pojazd lokalnie działa bez internetu (RC i autonomia lokalna).

## Checklista routera
- [ ] LAN: stałe DHCP dla SBC i kamer (MAC TBD po zakupie)
- [ ] Wi-Fi klient do domu + LTE failover, test przełączenia
- [ ] WireGuard klient, trasy tylko do LAN pojazdu
- [ ] Firewall: brak portów otwartych na WAN
- [ ] Zdalne zarządzanie tylko przez VPN
- [ ] Anteny zewnętrzne, zakres temperatur (TBD model)

## Vizanti

Pakiet: `vizanti_server` z gałęzi `ros2` repo
https://github.com/MoffKalast/vizanti (Humble/22.04, Jazzy/24.04).
Instalacja do tego samego workspace co UGV:

    cd ~/ugv/ros2_ws/src
    git clone -b ros2 https://github.com/MoffKalast/vizanti.git
    cd ~/ugv/ros2_ws
    rosdep install -i --from-path src/vizanti -y
    colcon build --symlink-install
    source install/setup.bash

Uruchomienie ręczne:

    ros2 launch vizanti_server vizanti_server.launch.py

Panel: `http://<IP_SBC>:5000`, rosbridge zajmuje port 5001. Jako usługa
systemd: `ugv-vizanti.service` (instalacja unitów i logi
`journalctl -u ugv-vizanti -f`: `INSTALACJA_SBC.md` pkt 5).

Konfiguracja panelu dla UGV:
- mapa/pozycja: TF `odom -> base_footprint` (właściciel: EKF),
  `/odom_filtered`; status: `/ugv/status` (m.in. `rc_ok`, `auto_ready`,
  `stop_reason`), `/diagnostics`, `/battery_state`;
- teleop wysyła na `/cmd_vel_teleop` (priorytet nad Nav2 `/cmd_vel`,
  timeout 0,5 s). Po zaniku teleopa most zatrzaskuje STOP i NIE wraca
  sam do Nav2 — powrót wymaga nowego polecenia teleop albo nowej sesji
  Nav2 po przerwie w publikacji `/cmd_vel`. NaN z teleopa = jawny STOP;
- teleop działa tylko przy bramce RC: ESP32 wymaga CH4 AUTO
  i uzbrojenia; utrata komend = stop=1 i kasowanie gotowości AUTO.
- [ ] Dostęp tylko przez VPN/LAN (porty 5000/5001 zamknięte na WAN);
      hasło panelu, jeśli ustawiane, tylko na SBC (nie w repo)

## Kamery RTSP/PoE
- [ ] Strumień RTSP do SBC (adres/poświadczenia poza repo)
- [ ] Zasilanie PoE ze switcha/injectora, budżet mocy w BOM (M1)
- [ ] Nagrywanie zdarzeń lokalnie, retencja TBD
- [ ] YOLO (M3) na strumieniu; detekcja = zdarzenie, bez konfrontacji
