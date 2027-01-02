# Konfiguracja EFeru i elektryka v5

[Instrukcja dla obu sterowników](hardware/eferu/README.md) · [Schemat funkcjonalny](hardware/UGV-v5.pdf)

Ustal typ i konfigurację pakietu oraz zakres napięć wszystkich elementów.
Nie zakładaj zgodności z 12S ani możliwości łączenia pakietów. Sprawdź
napięcia elementów szyny, zapas na przepięcia, drogę odbioru energii
przy rekuperacji i odłączeniu BMS oraz hamowanie po utracie zasilania.
Odczyt napięcia znamionowego kondensatora sam nie wystarczy.

## Elektryka pojazdu — do zaprojektowania przed jazdą docelową

- [ ] BMS zgodny z ogniwami, prądami obu osi, ładowaniem i rekuperacją.
- [ ] Bezpiecznik główny przy pakiecie + bezpieczniki obwodów pomocniczych.
- [ ] Precharge kondensatorów płyt (rezystor + stycznik DC) albo
      udokumentowana procedura podłączania bez iskrzenia.
- [ ] Stycznik / rozłącznik DC dobrany na napięcie i prąd szyny.
- [ ] **Niezależny tor E-stop:** drugi styk NC grzybka w obwodzie cewki
      stycznika (nie tylko GPIO ESP32). Uwaga: samo odcięcie akumulatora
      w ruchu kasuje hamowanie elektryczne — projektuj z rekuperacją.
- [ ] Przetwornice DC/DC: napięcia dobrane do odbiornika RC i płytki ESP32, zasilanie SBC,
      routera i kamer; osobne bezpieczniki, wspólna masa.
- [ ] Pomiar prądu całego pojazdu (telemetria energii, diagnostyka).
- [ ] Zabezpieczenia ładowania dobrane do pakietu i złącza serwisowe.
