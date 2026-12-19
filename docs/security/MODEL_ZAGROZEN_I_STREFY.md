# CYBER-1 — model zagrożeń i strefy (bez deklaracji certyfikacji)

Punkty odniesienia: CRA UE 2024/2847 zał. I, ETSI EN 303 645,
IEC 62443-3-2, OWASP ASVS, ROS 2 security. To nie jest deklaracja
certyfikacji ani prawnej stosowalności. Priorytet: obce sterowanie,
prywatne dane, bezpieczne zatrzymanie.

## Strefy
| Strefa | Elementy | Zaufanie |
|---|---|---|
| Napęd | ESP32, płyty EFeru, RC, E-stop | najwyższe; tylko UART/USB z SBC, PWM z RC |
| SBC/ROS | most, misje, percepcja, Nav2 | wysokie; brak wejścia z niezaufanych sieci |
| Kamery/IoT | Tapo/ONVIF, radar, router | niskie; osobna podsieć/VLAN, tylko SBC inicjuje |
| Panel | kiosk ścienny (viewer), telefon/PC operatora | kiosk=viewer; operator po autoryzacji |
| Dom | zaufane urządzenia domowe | średnie; dostęp tylko przez VPN/panel |
| LTE/WiFi | WAN, failover RUT901 | niezaufane; zero usług wejściowych |
| Serwis | SSH, USB, debug | tylko VPN/lokalnie, klucze per osoba, logowane |

## Przepływy (domyślna odmowa; wszystko inne DROP)
| Kierunek | Port/protokół | Uwagi |
|---|---|---|
| telefon/PC -> SBC | WireGuard UDP 51820 | klucze per urządzenie, odwołanie/rotacja |
| VPN -> panel | TCP 8080 (HTTPS przez proxy TBD) | tylko adresy VPN; TLS weryfikacja nigdy wyłączana |
| VPN -> SBC | SSH TCP 22 | tylko klucze, bez haseł |
| SBC -> kamera | TCP 80/443/554 (RTSP/ONVIF) | allowlista kamer, dane per kamera z env |
| SBC -> internet | DNS 53, NTP 123, HTTPS 443 (aktualizacje) | egress ograniczony |
| ROS/DDS/rosbridge/Vizanti | — | NIGDY z niezaufanych sieci; tylko loopback/VPN + SROS2 |
| WAN -> cokolwiek | — | brak port-forward, brak UPnP, brak P2P/cloud kamer |

Failover WiFi↔LTE nie otwiera dodatkowej drogi dostępu: te same reguły
firewalla na obu interfejsach WAN. MFA zdalnego admina: jeśli router/VPN
obsługuje — TBD sprzętowe. Bootstrap: pierwszy token generowany lokalnie
przy instalacji (install.sh), zapisywany tylko w env usługi 0600; brak
domyślnych haseł. Odzyskanie: fizyczny dostęp do SBC + rotacja tokenów
i kluczy WireGuard. Demo oddzielone od REAL (osobny proces/dane, demo
nie ma dostępu do napędu).
