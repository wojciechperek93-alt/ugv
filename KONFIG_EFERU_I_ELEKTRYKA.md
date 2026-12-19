# Konfiguracja EFeru i elektryka — checklisty (v3.5)

Sam kod ESP32 to za mało: obie płyty hoverboarda muszą mieć zgodną
konfigurację EFeru hoverboard-firmware-hack-FOC. Gotowego `config.h`
tu nie ma celowo — zależy od rewizji Twoich płyt; poniżej co ustawić
i zweryfikować na każdej z dwóch płyt (przednia i tylna identycznie,
poza ewentualnym kierunkiem silników).

## EFeru — do ustawienia / sprawdzenia

- [ ] Dokładna wersja firmware EFeru zapisana (commit/tag) — ta sama na obu płytach.
- [ ] Wariant USART zgodny z kablem: lewy (długi) = USART2, prawy (krótki) = USART3
      (`CONTROL_SERIAL_USART2/3` + `FEEDBACK_SERIAL_USART2/3`), 115200.
- [ ] **NIE włączaj `ENABLE_ODOMETRY`** — ramka feedbacku rośnie z 18 do 22 B
      i parser ESP32 przestanie ją rozumieć (fb_f/fb_r = 0, napęd stoi).
- [ ] Tryb regulacji: rozważyć SPD_MODE (regulacja prędkości) zamiast
      czystego momentu — stabilniejszy patrol i przewidywalny limit AUTO.
      Uwaga: wtedy skalowanie komendy speed zmienia znaczenie; zweryfikuj
      na klockach, ile RPM daje komenda 0,4 (limit AUTO to limit KOMENDY,
      nie gwarantowane 8 km/h).
- [ ] Timeout komunikacji UART włączony i krótki (rzędu 0,5–1 s): po resecie
      lub zawieszeniu ESP32 płyty muszą same zatrzymać silniki.
- [ ] Limity prądu silników i akumulatora dobrane do pakietu i okablowania.
- [ ] Limit RPM zgodny z założeniami (~1000 RPM programowo, realnie ~620).
- [ ] Hamowanie / rekuperacja: ustawione świadomie, z zapasem napięciowym
      pakietu (rekuperacja przy pełnym pakiecie podnosi napięcie szyny).
- [ ] Przy przejściu 10S → 12S: kalibracja pomiaru napięcia, progi
      low-battery i limity prądu przeliczone na 50,4 V maks.

## 12S a napięcie płyt — zweryfikuj przed podłączeniem

Opracowania społeczności mówią, że płyty znoszą 50 V, ale sprawdź na
SWOICH płytach napięcie znamionowe kondensatorów szyny DC: jeśli są
na 50 V, pakiet 12S naładowany do 50,4 V już je przekracza, a rekuperacja
dokłada więcej. Obejrzyj oznaczenia kondensatorów (foto płyty) przed
pierwszym podłączeniem 12S. Na czas testów RC+ESP32 zostań na 10S.

## Elektryka pojazdu — do zaprojektowania przed jazdą docelową

- [ ] BMS 12S dobrany do prądu napędu (4×350 W) i ładowania.
- [ ] Bezpiecznik główny przy pakiecie + bezpieczniki obwodów pomocniczych.
- [ ] Precharge kondensatorów płyt (rezystor + stycznik DC) albo
      udokumentowana procedura podłączania bez iskrzenia.
- [ ] Stycznik / rozłącznik DC dobrany na napięcie i prąd szyny.
- [ ] **Niezależny tor E-stop:** drugi styk NC grzybka w obwodzie cewki
      stycznika (nie tylko GPIO ESP32). Uwaga: samo odcięcie akumulatora
      w ruchu kasuje hamowanie elektryczne — projektuj z rekuperacją.
- [ ] Przetwornice DC/DC: 5 V (odbiornik RC, ESP32), zasilanie SBC,
      routera i kamer; osobne bezpieczniki, wspólna masa.
- [ ] Pomiar prądu całego pojazdu (telemetria energii, diagnostyka).
- [ ] Zabezpieczenia ładowania 50,4 V i złącza serwisowe.
