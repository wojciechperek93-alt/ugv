# WireGuard — klucze per urządzenie (CYBER-1)
Każdy telefon/PC/kiosk ma własną parę kluczy i własny adres /32.
Klucze prywatne generowane na urządzeniu, NIGDY w repo.
Szablon peera: peer.conf.example (placeholdery).
Odwołanie zgubionego telefonu: usuń jego [Peer] z wg0.conf routera/SBC,
`wg syncconf wg0 <(wg-quick strip wg0)`, odwołać też sesje panelu
(admin DELETE /api/sessions) i zrotować token operatora jeśli był na
telefonie. Rotacja: nowa para kluczy co 12 mies. lub po incydencie.
