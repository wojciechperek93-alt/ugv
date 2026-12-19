# Testy stanowiskowe i akceptacyjne (kontrolowane)

Kolejność z `KARTA_PIERWSZEGO_URUCHOMIENIA.md`; koła uniesione, E-stop
w zasięgu, 10S (bez 12S przed weryfikacją płyt/kondensatorów):
1. ESP32 sam na USB: telemetria, `estop:1` bez grzybka.
2. RC bez płyt: impulsy, typ przycisków CH3/CH4, failsafe odbiornika
   na WSZYSTKICH kanałach po wyłączeniu nadajnika (bramka sprzętowa).
3. Jedna płyta EFeru, koła w górze: kierunki, `INV_*`, fb, vbat.
4. Druga płyta: arm tylko z obiema, utrata płyty = FAULT.
5. Failsafe/arm/E-stop/STOP na klockach wg scenariuszy z
   `tests/test_sim_scenarios.py` (odpowiedniki fizyczne).
6. Dopiero potem jazda po ziemi, min. limit CH6, pusty teren.
Akceptacja etapu: wyniki zapisane, TBD z `hardware/PYTANIA_I_POMIARY_TBD.md`
uzupełnione pomiarami, decyzja Wojtka o scaleniu PR.
