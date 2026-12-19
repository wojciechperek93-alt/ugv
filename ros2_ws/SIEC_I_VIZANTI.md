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
- Instalacja na SBC wg projektu Vizanti (ROS 2, rosbridge);
  panel: mapa, pozycja, /ugv/status, /diagnostics, podgląd kamer,
  teleop na /cmd_vel_teleop (priorytet nad Nav2, timeout 0,5 s).
- Teleop z panelu działa tylko przy bramce RC: ESP32 wymaga CH4 AUTO
  i uzbrojenia; utrata komend = stop=1 i kasowanie gotowości AUTO.
- [ ] Hasło panelu ustawione na SBC (nie w repo), dostęp tylko VPN

## Kamery RTSP/PoE
- [ ] Strumień RTSP do SBC (adres/poświadczenia poza repo)
- [ ] Zasilanie PoE ze switcha/injectora, budżet mocy w BOM (M1)
- [ ] Nagrywanie zdarzeń lokalnie, retencja TBD
- [ ] YOLO (M3) na strumieniu; detekcja = zdarzenie, bez konfrontacji
