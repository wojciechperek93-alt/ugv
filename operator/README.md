# Centrum operatorskie UGV (M4)

Działający panel ścienny (kiosk) / telefon / PC — jeden serwer Python
stdlib, bez zależności, responsywny UI.

## Uruchomienie
```bash
python3 operator/server.py            # DEMO: mock protokołu, działa od razu
python3 operator/server.py --real     # REAL: ROS 2 /ugv/status + /cmd_vel_teleop
```
Panel: `http://<adres-komputera>:8080`. Kiosk: przeglądarka w trybie
pełnoekranowym na ten adres. Telefon/PC: ten sam adres w sieci LAN/VPN.
**Nie wystawiaj panelu do internetu** — dostęp tylko LAN/VPN (WireGuard).

## Widoki
Status (stan, bateria, prędkość, tryb, przyczyna stopu), mapa canvas
z pozycją i waypointami, kamery (URL MJPEG/RTSP-proxy w Ustawieniach),
sterowanie teleop deadman, misje patrolowe start/pauza/stop,
harmonogramy (przygotowane pod M5), zdarzenia, ustawienia.

## Bezpieczeństwo
- Teleop tylko przy aktywnym RC (`rc_ok` ze statusu) — inaczej HTTP 403.
- Deadman: komenda wygasa po 0,4 s bez odświeżenia.
- STOP zawsze dostępny, zatrzaskuje się; reset tylko świadomie w panelu.
- Brak samowznowienia misji po STOP/awarii.
- Tryb real bez ROS 2 pokazuje `unavailable`, nie udaje danych.

## Testy
`python3 tests/test_operator.py` — uruchamia serwer demo i sprawdza
endpointy, bramkę RC, deadman, STOP i misje.
