# CYBER-3 — odporność hosta, incydenty, prywatność
## Host
Usługi systemd: minimalne uprawnienia (NoNewPrivileges, ProtectSystem,
PrivateTmp, CapabilityBoundingSet=, osobne User, ReadWritePaths tylko
dane/dowody, serial przez grupę dialout). SSH tylko klucze z VPN,
debug/USB wyłączone w produkcji (TBD fizyczne), dowody 0700/0600,
konfiguracja z sekretami 0600 poza repo. ESP32 secure boot/flash
encryption: wyłącznie profil dla potwierdzonego hardware, ŻADNYCH
nieodwracalnych eFuse bez decyzji właściciela (TBD).
## Dziennik i alarmy
Chroniony rotowany dziennik security (operator/security.py): logowania,
odmowy, odwołania, zmiany, komendy, aktualizacje; bez sekretów.
Alarmy agregacja+cooldown (monitoring), stan ochrony w diagnostyce,
stop niezależny od logu/powiadomień. Bez automatycznych działań wobec osób.
## Prywatność
Retencja zdjęć/logów ograniczona czasem i rozmiarem, bezpieczne kasowanie
(shred/trim TBD nośnika), kopia szyfrowana, brak chmury domyślnie,
minimalizacja, bez rozpoznawania tożsamości (detekcja klasy osoba ≠ kto).
## Procedury
- Utrata telefonu: odwołaj peer WireGuard + sesje panelu + rotacja tokena.
- Awaria kamery: diagnostyka 'brak danych', AUTO fail-closed przy braku skanu.
- DNS/VPN niedostępne: pojazd lokalnie bezpieczny, brak auto-resume.
- Przeciążenie: limity API, STOP priorytetowy, sprzętowy E-stop niezależny.
- Restart: zatrzask STOP od startu, misja nie wznawia się sama.
- Zegar nieustawiony: sesje/certyfikaty mogą odmawiać — NTP, fail-closed.
- Izolacja/odzyskanie: odłącz WAN, odwołaj klucze, re-arm tylko operator
  po weryfikacji stanu (karta uruchomienia).
RC odporność na zakłócenia: NIE deklarowana bez fizycznego badania (TBD).
