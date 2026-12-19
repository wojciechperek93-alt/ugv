/*
 * UGV patrolowy 4x4 — kontroler niskiego poziomu ESP32 (v3.7-dev, wg założeń 2026-12-16)
 *
 * Sprzęt:
 *  - 2x płyta hoverboarda z firmware EFeru hoverboard-firmware-hack-FOC
 *    (wariant USART, protokół SerialCommand/SerialFeedback, 115200 8N1)
 *    Płyta PRZEDNIA = koła FL+FR, płyta TYLNA = koła RL+RR.
 *  - Odbiornik RC HOTRC F-06A, wyjścia PWM 1000-2000 us. Mapowanie
 *    dopasowane do fizycznych kontrolek CT-6A (v3.3, 2026-12-19):
 *    CH3/CH4 to PRZYCISKI, a CH5/CH6 to POKRĘTŁA — poprzednie
 *    mapowanie (limit na CH3, E-stop na CH6) nie pasowało do aparatury:
 *      CH1 kółko skrętu, CH2 spust gazu,
 *      CH3 przycisk: stop programowy (zatrzask, kasowany sekwencją arm),
 *      CH4 przycisk: tryb AUTO, dopóki kanał jest wysoki,
 *      CH5 pokrętło: uzbrojenie (arm) powyżej 1600 us,
 *      CH6 pokrętło: limit prędkości 30-100%
 *  - Komputer pokładowy (RK3588) po USB-Serial: JSON, np.
 *      {"throttle":0.5,"steer":-0.2}   throttle/steer -1..1
 *    ESP32 odsyła telemetrię JSON 10 Hz (prędkości kół, napięcie, temp.)
 *
 * Bezpieczeństwo:
 *  - napęd działa tylko po uzbrojeniu CH5 i przy sprawnym RC (failsafe 300 ms,
 *    osobno dla kanałów krytycznych CH1/CH2/CH5; arm wymaga najpierw CH5 w dół)
 *  - UWAGA HOTRC: fabryczny failsafe odbiornika może dawać NAJNIŻSZY gaz
 *    (~1000 us) zamiast neutralnego 1500 us. W naszym mapowaniu 1000 us to
 *    pełny wsteczny, a odbiornik dalej generuje impulsy, więc sam timeout
 *    tego nie wykryje. Dlatego CH2 <= 1080 us traktujemy jako stop
 *    (pełne pchnięcie spustu = hamulec, wsteczny działa powyżej 1080 us),
 *    a w karcie uruchomienia jest ustawienie failsafe HOTRC na neutral
 *    i test z wyłączonym nadajnikiem przed podłączeniem płyt.
 *  - w trybie AUTO: brak komend z SBC przez 500 ms = stop
 *  - przycisk CH3 / grzybek / utrata RC = natychmiastowy stop (bez rampy)
 *  - ALC: ograniczenie różnicy prędkości stron rosnące z prędkością jazdy
 *    + rampa przyspieszenia — mniej szarpania i poślizgu w skid-steer
 *
 * UWAGA piny: ESP32-C3 Super Mini ma mało GPIO i 2 UART-y sprzętowe.
 * Ten sketch używa UART1 (płyta przednia), UART0 przez piny RX/TX
 * remapowane (płyta tylna), a SBC gada po natywnym USB (Serial).
 * Jeśli zabraknie pinów na czujniki — docelowo ESP32-S3; zestaw pinów
 * przełącza się sam per target (patrz Konfiguracja), okablowanie wg
 * KARTA_PIERWSZEGO_URUCHOMIENIA.md w pakiecie.
 */
#include <Arduino.h>
#include <esp_task_wdt.h>
#include <math.h>
#include "control_logic.h"

// ---------------- Konfiguracja ----------------
// Piny zależą od płytki — NIE używaj zestawu C3 na S3:
// na ESP32-S3 GPIO20 to USB D+ (telemetria po USB przestałaby działać),
// a GPIO0/GPIO3 to piny strapping (sygnał RC przy resecie mógłby
// wprowadzić układ w tryb download). Poprawione 2026-12-17.
#if defined(CONFIG_IDF_TARGET_ESP32S3)
static const int PIN_RC[6] = {4, 5, 6, 7, 15, 16};  // CH1..CH6
static const int PIN_FRONT_RX = 17, PIN_FRONT_TX = 18;  // UART1 płyta przednia
static const int PIN_REAR_RX  = 8,  PIN_REAR_TX  = 9;   // UART0 płyta tylna
#else  // ESP32-C3 Super Mini (prototyp); USB na GPIO18/19, wolne od UART-ów
static const int PIN_RC[6] = {0, 1, 2, 3, 4, 5};  // CH1..CH6
static const int PIN_FRONT_RX = 20, PIN_FRONT_TX = 21;  // UART płyta przednia
static const int PIN_REAR_RX  = 6,  PIN_REAR_TX  = 7;   // UART płyta tylna
#endif
static const int PIN_ESTOP = 10;  // grzybek NC do masy (INPUT_PULLUP)

static const float PATROL_LIMIT  = 0.40f;    // tryb AUTO: max 40% (~8 km/h)
static const float RAMP_PER_S    = 1.6f;     // przyspieszanie /s (ALC)
static const float BRAKE_PER_S   = 3.2f;     // hamowanie /s (szybciej niż gaz)
static const float ALC_STEER_AT_SPEED = 0.55f; // ile skrętu zostaje przy pełnej prędkości
static const uint32_t RC_FAILSAFE_MS  = 300;
static const uint32_t SBC_FAILSAFE_MS = 500;
// Kierunki: ustaw na klockach! -1 odwraca stronę/płytę.
static const int INV_FRONT = 1, INV_REAR = 1, INV_STEER = 1;

// ---------------- Protokół EFeru ----------------
struct __attribute__((packed)) SerialCommand {
  uint16_t start;   // 0xABCD
  int16_t  steer;   // -1000..1000
  int16_t  speed;   // -1000..1000
  uint16_t checksum;
};
struct __attribute__((packed)) SerialFeedback {
  uint16_t start;
  int16_t  cmd1;
  int16_t  cmd2;
  int16_t  speedR_meas;  // RPM
  int16_t  speedL_meas;  // RPM
  int16_t  batVoltage;   // V * 100
  int16_t  boardTemp;    // degC * 10
  uint16_t cmdLed;
  uint16_t checksum;
};

HardwareSerial BoardFront(1);
HardwareSerial BoardRear(0);
SerialFeedback fbFront{}, fbRear{};
uint32_t fbFrontMs = 0, fbRearMs = 0;  // ostatnia poprawna ramka feedbacku

void sendBoard(HardwareSerial &port, float speedNorm, float steerNorm) {
  SerialCommand cmd;
  cmd.start = 0xABCD;
  cmd.steer = (int16_t)constrain(steerNorm * 1000, -1000, 1000);
  cmd.speed = (int16_t)constrain(speedNorm * 1000, -1000, 1000);
  cmd.checksum = cmd.start ^ cmd.steer ^ cmd.speed;
  port.write((uint8_t *)&cmd, sizeof(cmd));
}

bool readFeedback(HardwareSerial &port, SerialFeedback &fb) {
  static uint8_t buf[2][sizeof(SerialFeedback)];
  static size_t idx[2] = {0, 0};
  int slot = (&port == &BoardFront) ? 0 : 1;
  bool got = false;
  int budget = 256;  // szum na UART nie może zagłodzić pętli (failsafe!)
  while (port.available() && budget-- > 0) {
    uint8_t b = port.read();
    if (idx[slot] == 0 && b != 0xCD) continue;       // start 0xABCD little-endian
    if (idx[slot] == 1 && b != 0xAB) { idx[slot] = 0; continue; }
    buf[slot][idx[slot]++] = b;
    if (idx[slot] == sizeof(SerialFeedback)) {
      idx[slot] = 0;
      SerialFeedback tmp;
      memcpy(&tmp, buf[slot], sizeof(tmp));
      uint16_t chk = tmp.start ^ tmp.cmd1 ^ tmp.cmd2 ^ tmp.speedR_meas ^
                     tmp.speedL_meas ^ tmp.batVoltage ^ tmp.boardTemp ^ tmp.cmdLed;
      // Kopiuj DOPIERO po zgodnej sumie — inaczej jedna uszkodzona ramka
      // nadpisuje telemetrię śmieciami (vbat/RPM), mimo fb_* = 0.
      if (chk == tmp.checksum) { fb = tmp; got = true; }
    }
  }
  return got;
}

// ---------------- RC PWM ----------------
volatile uint32_t rcRise[6] = {0};
volatile uint16_t rcPulse[6] = {1500, 1500, 1000, 1000, 1000, 1000};
volatile uint32_t rcLastMs[6] = {0, 0, 0, 0, 0, 0};

// Uwaga: tablica pinow w DRAM (nie const/flash) i jeden ISR z argumentem —
// szablonowe ISR-y z IRAM_ATTR nie linkuja sie na ESP32-S3
// (dangerous relocation: literal placed after use). Zweryfikowane
// kompilacja PlatformIO 2026-12-16: ESP32-C3 i ESP32-S3 OK.
static int rcPins[6];
void IRAM_ATTR rcIsr(void *arg) {
  int ch = (int)(intptr_t)arg;
  uint32_t now = micros();
  if (digitalRead(rcPins[ch])) rcRise[ch] = now;
  else {
    uint32_t w = now - rcRise[ch];
    if (w >= 800 && w <= 2200) { rcPulse[ch] = w; rcLastMs[ch] = millis(); }
  }
}

// Atomowy snapshot RC na obieg pętli: decyzje (arm/failsafe) zapadają
// na jednej próbce, a now jest pobierane PO snapshotcie (brak przepełnienia
// now-lastMs, gdy ISR zapisze nowszy timestamp w trakcie obiegu).
static uint16_t snapPulse[6];
static uint32_t snapMs[6];
void snapshotRc() {
  noInterrupts();
  for (int i = 0; i < 6; i++) { snapPulse[i] = rcPulse[i]; snapMs[i] = rcLastMs[i]; }
  interrupts();
}
float rcNorm(int ch) {  // -1..1, martwa strefa 40 us, bez skoku na jej brzegu
  int d = (int)snapPulse[ch] - 1500;
  if (abs(d) < 40) return 0;
  float v = (abs(d) - 40) / 460.0f;
  return constrain(d > 0 ? v : -v, -1.0f, 1.0f);
}
bool rcFresh(int ch, uint32_t now) {
  return snapMs[ch] != 0 && (int32_t)(now - snapMs[ch]) >= 0 && (now - snapMs[ch]) < RC_FAILSAFE_MS;
}
bool rcSwitch(int ch, uint32_t now) {
  return rcFresh(ch, now) && snapPulse[ch] > 1600;
}
// Gaz z zabezpieczeniem przed failsafe odbiornika (patrz nagłówek):
// skrajnie niski impuls CH2 = stop, nie pełny wsteczny.
static const uint16_t RC_FS_GUARD_US = 1080;
float rcThrottle() { return throttleFromPulse(snapPulse[1]); }
bool rcNeutral() { return rcNeutralPulse(snapPulse[1], snapPulse[0]); }

// ---------------- Stan ----------------
float cmdThrottle = 0, cmdSteer = 0;      // po ALC/rampie, -1..1
float sbcThrottle = 0, sbcSteer = 0;
uint32_t sbcLastMs = 0;
String sbcLine;

void parseSbc() {
  static bool discard = false;  // przepełniona ramka: odrzucaj do końca linii
  int budget = 256;
  while (Serial.available() && budget-- > 0) {
    char c = Serial.read();
    if (discard) { if (c == '\n') { discard = false; sbcLine = ""; } continue; }
    if (c == '\n') {
      float t, s;
      // prosty parser: szuka liczb po "throttle" i "steer"
      int ti = sbcLine.indexOf("\"throttle\"");
      int si = sbcLine.indexOf("\"steer\"");
      int tc = ti >= 0 ? sbcLine.indexOf(':', ti) : -1;
      int sc = si >= 0 ? sbcLine.indexOf(':', si) : -1;
      // Pełna walidacja: kompletna ramka {..}, obie liczby w całości
      // (endptr na , lub }), zakres -1..1. Błędna ramka NIE odświeża timeoutu.
      auto parseVal = [](const char *p, float &out) {
        char *end = nullptr;
        out = strtof(p, &end);
        if (end == p || !isfinite(out) || out < -1.0f || out > 1.0f) return false;
        while (*end == ' ') end++;
        return *end == ',' || *end == '}';
      };
      // Klucze dokładnie raz, bez dodatkowego tekstu w ramce.
      auto countKey = [](const String &str, const char *key) {
        int n = 0, i = 0;
        while ((i = str.indexOf(key, i)) >= 0) { n++; i++; }
        return n;
      };
      if (tc >= 0 && sc >= 0 && sbcLine.startsWith("{") &&
          sbcLine.endsWith("}") &&
          countKey(sbcLine, "\"throttle\"") == 1 &&
          countKey(sbcLine, "\"steer\"") == 1 &&
          parseVal(sbcLine.c_str() + tc + 1, t) &&
          parseVal(sbcLine.c_str() + sc + 1, s)) {
        sbcThrottle = t;
        sbcSteer = s * INV_STEER;
        sbcLastMs = millis();
      }
      sbcLine = "";
    } else if (sbcLine.length() < 128) sbcLine += c;
    else { discard = true; sbcLine = ""; }  // reszta linii też odrzucona
  }
}

void setup() {
  Serial.begin(115200);  // USB do SBC
  BoardFront.begin(115200, SERIAL_8N1, PIN_FRONT_RX, PIN_FRONT_TX);
  BoardRear.begin(115200, SERIAL_8N1, PIN_REAR_RX, PIN_REAR_TX);
  for (int i = 0; i < 6; i++) {
    rcPins[i] = PIN_RC[i];
    pinMode(PIN_RC[i], INPUT_PULLDOWN);  // odpięty odbiornik nie pływa i nie udaje RC
    attachInterruptArg(digitalPinToInterrupt(PIN_RC[i]), rcIsr,
                       (void *)(intptr_t)i, CHANGE);
  }
  pinMode(PIN_ESTOP, INPUT_PULLUP);
  // Watchdog: zawieszona pętla = reset ESP32, a płyty EFeru po timeoutcie
  // UART zatrzymują silniki (ustaw timeout w configu EFeru!).
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t wdtCfg = { .timeout_ms = 2000,
      .idle_core_mask = 0, .trigger_panic = true };
  esp_task_wdt_init(&wdtCfg);
#else
  esp_task_wdt_init(2, true);
#endif
  esp_task_wdt_add(nullptr);
}

void loop() {
  esp_task_wdt_reset();
  parseSbc();
  uint32_t nowFb = millis();
  if (readFeedback(BoardFront, fbFront)) fbFrontMs = nowFb;
  if (readFeedback(BoardRear, fbRear)) fbRearMs = nowFb;
  snapshotRc();
  uint32_t now = millis();
  // Świeżość feedbacku: bez tego telemetria po odpięciu płyty pokazuje
  // stare vbat/RPM i wygląda, jakby UART nadal gadał.
  bool fbF = fbFrontMs != 0 && (now - fbFrontMs) < 500;
  bool fbR = fbRearMs != 0 && (now - fbRearMs) < 500;

  // Kanały krytyczne muszą być świeże osobno — jeden żywy kanał nie
  // maskuje martwego gazu/arm. CH3/CH4/CH6 bez sygnału = pozycja bezpieczna.
  bool rcOk = rcFresh(0, now) && rcFresh(1, now) && rcFresh(4, now);
  bool fsGuard = rcFresh(1, now) && snapPulse[1] <= RC_FS_GUARD_US;
  bool ch5Down = rcFresh(4, now) && snapPulse[4] < 1400;

  // --- Maszyna stanów: DISARMED / ARMED / FAULT / ESTOP ---
  // Każda awaria i każdy E-stop wymagają pełnej sekwencji re-arm:
  // CH5 w dół, gaz+skręt neutralne, dopiero potem CH5 w górę.
  static bool armReady = false;    // widziano CH5 w dół przy neutralnych drążkach
  static bool armedLatch = false;
  static bool faultLatch = false;  // utrata płyty / fs_guard w trakcie jazdy
  static bool swEstop = false;     // przycisk CH3 (zatrzask)
  static bool mushLatch = false;   // grzybek (zatrzask)
  static bool fbSeenF = false, fbSeenR = false;
  if (fbF) fbSeenF = true;
  if (fbR) fbSeenR = true;

  if (rcSwitch(2, now)) swEstop = true;
  if (digitalRead(PIN_ESTOP) == HIGH) mushLatch = true;
  // Awarie w trakcie uzbrojenia: jedna płyta nie może ciągnąć pojazdu sama,
  // a fs_guard (możliwy failsafe odbiornika) zatrzymuje WSZYSTKO, też AUTO.
  if (armedLatch && ((fbSeenF && !fbF) || (fbSeenR && !fbR))) faultLatch = true;
  if (armedLatch && fsGuard) faultLatch = true;
  if (armedLatch && !rcFresh(2, now)) faultLatch = true;  // CH3 martwy != zwolniony
  // AUTO wymaga jawnej gotowości: świeżej ZEROWEJ komendy SBC przy CH4
  // HIGH. Uzbrojenie z CH4 już HIGH albo pierwsza komenda niezerowa nie
  // aktywują jazdy. Utrata SBC po aktywacji AUTO albo timeout CH4 w AUTO
  // zatrzaskują FAULT (nie automatyczna zmiana trybu).
  static bool autoReady = false;
  bool sbcFresh = sbcLastMs != 0 && (now - sbcLastMs) < SBC_FAILSAFE_MS;
  if (armedLatch && autoReady && rcSwitch(3, now) && !sbcFresh) faultLatch = true;
  if (armedLatch && autoReady && !rcFresh(3, now)) faultLatch = true;
  if (!rcSwitch(3, now) || !armedLatch) autoReady = false;
  if (armedLatch && rcSwitch(3, now) && sbcFresh &&
      fabsf(sbcThrottle) < 0.05f && fabsf(sbcSteer) < 0.05f) autoReady = true;

  if (!rcOk || swEstop || mushLatch || faultLatch) armedLatch = false;
  if (ch5Down) {
    if (!rcSwitch(2, now)) swEstop = false;
    if (digitalRead(PIN_ESTOP) == LOW) mushLatch = false;
    faultLatch = false;
    if (rcOk && rcNeutral()) armReady = true;  // gotowość z LOW+neutral
  }
  if (!rcOk || swEstop || mushLatch || faultLatch) armReady = false;
  // Uzbrojenie TYLKO na zboczu CH5 ->HIGH i tylko, gdy w tej chwili są:
  // obie świeże płyty, żywy CH3, neutralne drążki. Gotowość przeżywa
  // normalne przejście pokrętła przez MID (LOW->MID->HIGH), ale MID
  // natychmiast rozbraja uzbrojony pojazd, a nieudana próba na zboczu
  // konsumuje gotowość — późniejsze pojawienie się płyt/neutral przy
  // trzymanym HIGH nie uzbraja samo.
  static bool prevCh5High = false;
  bool ch5High = rcSwitch(4, now);
  if (armEdge(prevCh5High, ch5High)) {
    if (rcOk && armReady && rcNeutral() && fbF && fbR && rcFresh(2, now) &&
        !swEstop && !mushLatch && !faultLatch)
      armedLatch = true;
    armReady = false;
  }
  prevCh5High = ch5High;
  if (!ch5High) armedLatch = false;  // MID i LOW rozbrajają od razu

  bool estop = mushLatch || swEstop;
  bool armed = armedLatch && rcOk;
  bool autoMode = rcOk && rcSwitch(3, now);            // CH4
  // Zmiana trybu AUTO<->MANUAL: stop i czekaj na neutralne źródło,
  // inaczej powrót do RC przy wciśniętym spuście rusza pojazdem.
  static bool prevAuto = false, modeHold = false;
  if (armed && autoMode != prevAuto) { modeHold = true; cmdThrottle = cmdSteer = 0; }
  prevAuto = autoMode;
  if (modeHold && rcNeutral() &&
      fabsf(sbcThrottle) < 0.05f && fabsf(sbcSteer) < 0.05f) modeHold = false;
  if (!armed) modeHold = false;

  float wantT = 0, wantS = 0;
  bool boardsOk = fbF && fbR;  // bez obu płyt napęd stoi (test RC: cmd = 0)
  if (armed && !estop && !faultLatch && boardsOk && !modeHold && !fsGuard) {
    if (autoMode) {
      if (autoReady && now - sbcLastMs < SBC_FAILSAFE_MS) {
        wantT = sbcThrottle * PATROL_LIMIT;
        wantS = sbcSteer * PATROL_LIMIT;
      }
    } else if (rcOk) {
      // Limit z pokrętła CH6; bez sygnału = limit minimalny,
      // nie ostatnia pozycja pokrętła.
      float limit = rcFresh(5, now)
          ? 0.3f + 0.7f * constrain((snapPulse[5] - 1000) / 1000.0f, 0.0f, 1.0f)
          : 0.3f;
      wantT = rcThrottle() * limit;
      wantS = rcNorm(0) * limit * INV_STEER;
    }
  }

  // ALC: ograniczenie skrętu od RZECZYWISTEJ prędkości (RPM), nie zadanej.
  float rpmAvg = (fabsf(fbFront.speedL_meas) + fabsf(fbFront.speedR_meas) +
                  fabsf(fbRear.speedL_meas) + fabsf(fbRear.speedR_meas)) / 4.0f;
  float speedFrac = constrain(rpmAvg / 620.0f, 0.0f, 1.0f);  // 620 RPM ~ 20 km/h
  float alc = 1.0f - (1.0f - ALC_STEER_AT_SPEED) * speedFrac;
  wantS *= alc;
  if (fabsf(wantT) < 0.05f)  // obrót w miejscu ograniczony (opory na kostce)
    wantS = constrain(wantS, -0.6f, 0.6f);
  float mix = fabsf(wantT) + fabsf(wantS);  // normalizacja miksu stron
  if (mix > 1.0f) { wantT /= mix; wantS /= mix; }

  // Rampa (łagodne przyspieszanie/hamowanie); E-stop omija rampę
  static uint32_t lastMs = 0;
  float dt = min((now - lastMs) / 1000.0f, 0.05f);  // zacięcie pętli != skok komendy
  lastMs = now;
  if (estop || !armed || faultLatch || modeHold) {
    cmdThrottle = cmdSteer = 0;
  } else {
    auto ramp = [&](float cur, float want) {
      bool braking = fabsf(want) < fabsf(cur) || (want * cur < 0);
      float d = (braking ? BRAKE_PER_S : RAMP_PER_S) * dt;
      return cur + constrain(want - cur, -d, d);
    };
    cmdThrottle = ramp(cmdThrottle, wantT);
    cmdSteer = ramp(cmdSteer, wantS);
  }

  // Miksowanie: EFeru speed = średnia stron, steer = połowa różnicy.
  // speedL = speed - steer, speedR = speed + steer (wariant USART) —
  // ZWERYFIKUJ kierunki na podniesionych kołach, popraw INV_*.
  static uint32_t lastSend = 0;
  if (now - lastSend >= 20) {  // 50 Hz do płyt
    lastSend = now;
    // Płyta obrócona o 180 st. potrzebuje odwrócenia OBU: speed i steer.
    sendBoard(BoardFront, cmdThrottle * INV_FRONT, cmdSteer * INV_FRONT);
    sendBoard(BoardRear,  cmdThrottle * INV_REAR,  cmdSteer * INV_REAR);
  }

  // Telemetria do SBC 10 Hz
  static uint32_t lastTel = 0;
  if (now - lastTel >= 100 && Serial) {  // bez hosta USB nie blokuj pętli
    lastTel = now;
    Serial.printf(
      "{\"state\":\"%s\",\"armed\":%d,\"auto\":%d,\"estop\":%d,\"fault\":%d,\"rc_ok\":%d,\"fs_guard\":%d,\"fb_f\":%d,\"fb_r\":%d,"
      "\"rc\":[%d,%d,%d,%d,%d,%d],\"cmd_t\":%.2f,\"cmd_s\":%.2f,"
      "\"rpm_fl\":%d,\"rpm_fr\":%d,\"rpm_rl\":%d,\"rpm_rr\":%d,"
      "\"vbat_f\":%.2f,\"vbat_r\":%.2f,\"temp_f\":%.1f,\"temp_r\":%.1f}\n",
      estop ? "ESTOP" : faultLatch ? "FAULT" : armed ? "ARMED" : "DISARMED",
      armed, autoMode, estop, faultLatch, rcOk, fsGuard, fbF, fbR,
      snapPulse[0], snapPulse[1], snapPulse[2], snapPulse[3], snapPulse[4], snapPulse[5],
      cmdThrottle, cmdSteer,
      fbFront.speedL_meas, fbFront.speedR_meas,
      fbRear.speedL_meas, fbRear.speedR_meas,
      fbFront.batVoltage / 100.0f, fbRear.batVoltage / 100.0f,
      fbFront.boardTemp / 10.0f, fbRear.boardTemp / 10.0f);
  }
}
