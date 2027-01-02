// Czysta logika sterowania UGV — bez Arduino, testowana na hoście
// (tests/test_control_logic.cpp kompiluje TEN SAM nagłówek co firmware).
#pragma once
#include <stdint.h>
#include <stdlib.h>

static inline bool rcNeutralPulse(uint16_t throttleUs, uint16_t steerUs) {
  return abs((int)throttleUs - 1500) < 40 && abs((int)steerUs - 1500) < 40;
}
// Gaz z zabezpieczeniem failsafe odbiornika: <=1080 us = stop,
// wsteczny max -0,5 przy 1250 us, głębsze pchnięcie hamuje do zera.
static inline float throttleFromPulse(uint16_t p) {
  if (p <= 1080) return 0.0f;
  if (p < 1250) return -0.5f * (p - 1080) / 170.0f;
  if (p < 1460) return -0.5f * (1460 - p) / 210.0f;
  int d = (int)p - 1500;
  if (abs(d) < 40) return 0.0f;
  float v = (abs(d) - 40) / 460.0f;
  if (v > 1.0f) v = 1.0f;
  return d > 0 ? v : -v;
}
// Uzbrojenie tylko na zboczu LOW/MID -> HIGH, przy spełnionych warunkach
// W CHWILI zbocza. Nieudana próba konsumuje gotowość (decyzja w firmware).
static inline bool armEdge(bool prevHigh, bool high) { return high && !prevHigh; }

// --- Ścisły parser ramki SBC ---
// Gramatyka: {"throttle":NUM,"steer":NUM} w dowolnej kolejności,
// opcjonalnie ,"stop":0|1. NUM = liczba JSON (bez hex, bez '+', bez
// wiodących zer). Nic poza tym: bez zagnieżdżeń, śmieci i przecinka
// na końcu. Ta sama funkcja w firmware i testach hosta.
static inline bool parseJsonNumber(const char *&p, float &out) {
  const char *start = p;
  if (*p == '-') p++;
  if (*p == '0') p++;
  else if (*p >= '1' && *p <= '9') { while (*p >= '0' && *p <= '9') p++; }
  else return false;
  if (*p == '.') {
    p++;
    if (!(*p >= '0' && *p <= '9')) return false;
    while (*p >= '0' && *p <= '9') p++;
  }
  if (*p == 'e' || *p == 'E') {
    p++;
    if (*p == '+' || *p == '-') p++;
    if (!(*p >= '0' && *p <= '9')) return false;
    while (*p >= '0' && *p <= '9') p++;
  }
  // konwersja ręczna (bez strtof: składnia już zwalidowana)
  bool neg = *start == '-';
  double v = 0;
  const char *q = start + (neg ? 1 : 0);
  while (*q >= '0' && *q <= '9') v = v * 10 + (*q++ - '0');
  if (*q == '.') {
    q++; double f = 0.1;
    while (*q >= '0' && *q <= '9') { v += (*q++ - '0') * f; f *= 0.1; }
  }
  if (*q == 'e' || *q == 'E') {
    q++; bool eneg = false;
    if (*q == '+' || *q == '-') eneg = *q++ == '-';
    int e = 0;
    // Limit sprawdzany W TRAKCIE akumulacji: e <= 30 przed mnożeniem,
    // więc e*10+cyfra <= 309 — bez przepełnienia int dla 1e4294967296.
    while (*q >= '0' && *q <= '9') {
      e = e * 10 + (*q++ - '0');
      if (e > 30) return false;
    }
    while (e-- > 0) v = eneg ? v / 10 : v * 10;
  }
  out = (float)(neg ? -v : v);
  return out >= -1.0f && out <= 1.0f;
}
static inline bool matchLit(const char *&p, const char *lit) {
  while (*lit) { if (*p++ != *lit++) return false; }
  return true;
}
static inline bool parseSbcFrame(const char *s, float &throttle, float &steer,
                                 bool &stop) {
  const char *p = s;
  stop = false;
  bool haveT = false, haveS = false, haveStop = false;
  if (!matchLit(p, "{")) return false;
  for (int i = 0; i < 3; i++) {
    if (i > 0 && !matchLit(p, ",")) break;
    const char *save = p;
    if (matchLit(p, "\"throttle\":")) {
      if (haveT || !parseJsonNumber(p, throttle)) return false;
      haveT = true;
    } else if (p = save, matchLit(p, "\"steer\":")) {
      if (haveS || !parseJsonNumber(p, steer)) return false;
      haveS = true;
    } else if (p = save, matchLit(p, "\"stop\":")) {
      if (haveStop || (*p != '0' && *p != '1')) return false;
      stop = *p++ == '1';
      haveStop = true;
    } else return false;
    if (*p == '}') break;
  }
  return haveT && haveS && matchLit(p, "}") && *p == '\0';
}

// --- Świeżość kanału odporna na zawinięcie uint32 ms (~49,7 dnia) ---
// Sam wiek modulo 2^32 po pełnym okresie znów wygląda świeżo, więc
// przekroczenie limitu ZATRZASKUJE nieświeżość: kanał wraca tylko na
// NOWĄ próbkę (mark), nigdy przez samo zawinięcie zegara. Warunek:
// fresh() odpytywane w każdej iteracji pętli (firmware tak robi;
// watchdog 2 s i tak resetuje przy dłuższym zacięciu). Znacznik
// z przyszłości (wyścig snapshotu) też zatrzaskuje — fail-closed,
// następna prawdziwa próbka odblokowuje. mark(0) to ważna próbka,
// nie sentinel braku danych.
struct Freshness {
  uint32_t lastMs = 0;
  bool seen = false;
  bool stale = true;
  void mark(uint32_t nowMs) { lastMs = nowMs; seen = true; stale = false; }
  bool fresh(uint32_t nowMs, uint32_t limitMs) {
    if (!seen || stale) return false;
    int32_t age = (int32_t)(nowMs - lastMs);
    if (age < 0 || (uint32_t)age >= limitMs) { stale = true; return false; }
    return true;
  }
};

// Zatrzask zdarzenia STOP: parseSbc() może przetworzyć kilka ramek
// w jednym przebiegu (stop:1, potem stop:0 z niezerową komendą) przed
// wywołaniem smStep(). Zdarzenie STOP musi przetrwać do obsłużenia
// przez maszynę stanów, inaczej paczka omija kasowanie gotowości AUTO.
struct StopLatch {
  bool pending = false;
  void onFrame(bool stop) { if (stop) pending = true; }
  bool consume() { bool p = pending; pending = false; return p; }
};

// --- Watchdog zadania pętli (W1): decyzja fail-closed ---
// Wyniki esp_task_wdt_* jako int (ESP_OK = 0), bez zależności od IDF,
// żeby tę samą decyzję testować na hoście. -1 = kroku nie próbowano.
// Konfiguracja jest przyjęta, gdy init się udał ALBO (TWDT już działał
// z sdkconfig i init zwrócił INVALID_STATE) reconfigure się udał.
// Zadanie jest pilnowane, gdy add się udał ALBO status potwierdza
// wcześniejszą subskrypcję. Każdy inny wynik = watchdog niesprawny.
static inline bool wdtReady(int initErr, int reconfigureErr,
                            int addErr, int statusErr) {
  bool configured = (initErr == 0) || (reconfigureErr == 0);
  bool subscribed = (addErr == 0) || (statusErr == 0);
  return configured && subscribed;
}

// --- Maszyna stanów (czysta, testowana na hoście) ---
struct SmInputs {
  bool rcOk, neutral, fbF, fbR, fsGuard, mushroom;  // mushroom: grzybek wciśnięty
  bool ch3High, ch3Fresh, ch4High, ch4Fresh, ch5High, ch5Down;
  bool sbcFresh, sbcZero, sbcStop;
  bool wdtOk = false;  // W1: watchdog pętli sprawny; brak = fail-closed
  bool driveTrip = false;  // hard fault reported by either controller
  uint32_t sbcSeq;  // rośnie przy każdej ważnej ramce SBC
};
struct SmState {
  bool armReady = false, armed = false, fault = false;
  bool swEstop = false, mushLatch = false, autoReady = false;
  bool prevCh5High = false, fbSeenF = false, fbSeenR = false;
  // Po wykrytym zaniku/failsafe pierwsze HIGH nie jest zgodą na ruch.
  bool rearmBlocked = false;
  bool autoReqActive = false;
  uint32_t autoReqSeq = 0;
};
static inline void smStep(SmState &st, const SmInputs &in) {
  if (in.driveTrip) st.fault = true;
  if (in.fbF) st.fbSeenF = true;
  if (in.fbR) st.fbSeenR = true;
  if (in.ch3High) st.swEstop = true;
  if (in.mushroom) st.mushLatch = true;
  if (st.armed && ((st.fbSeenF && !in.fbF) || (st.fbSeenR && !in.fbR))) st.fault = true;
  if (st.armed && in.fsGuard) st.fault = true;
  if (st.armed && !in.ch3Fresh) st.fault = true;
  if (st.armed && st.autoReady && in.ch4High && !in.sbcFresh) st.fault = true;
  if (st.armed && !in.ch4Fresh) st.fault = true;
  const bool inhibit = in.driveTrip || !in.rcOk || !in.ch3Fresh || !in.ch4Fresh ||
      in.ch3High || in.mushroom || in.fsGuard || !in.wdtOk;
  if (inhibit) st.rearmBlocked = true;
  if (inhibit || st.swEstop || st.mushLatch || st.fault || st.rearmBlocked)
    st.armed = false;

  // CH5 LOW może pochodzić z F/S. Nie kasuj zatrzasków takim LOW,
  // nawet jeśli STOP już zniknął. Najpierw pochłoń HIGH w MANUAL,
  // potem wymagaj osobnego LOW i nowego zbocza. Bez timera.
  if (st.rearmBlocked) {
    st.armReady = false;
    if (!inhibit && in.ch5High && !in.ch4High && in.neutral)
      st.rearmBlocked = false;
  } else if (in.ch5Down && !inhibit && in.neutral) {
    st.swEstop = st.mushLatch = st.fault = false;
    st.armReady = true;
  }
  if (inhibit || st.swEstop || st.mushLatch || st.fault || !in.neutral)
    st.armReady = false;
  if (armEdge(st.prevCh5High, in.ch5High)) {
    if (!inhibit && !st.rearmBlocked && st.armReady && in.neutral && in.fbF &&
        in.fbR && in.ch3Fresh && !st.swEstop && !st.mushLatch && !st.fault)
      st.armed = true;
    st.armReady = false;
  }
  st.prevCh5High = in.ch5High;
  if (!in.ch5High) st.armed = false;
  // AUTO: gotowość tylko ze świeżej zerowej ramki odebranej PO żądaniu
  // AUTO (nie z zapamiętanej komendy), stop kasuje gotowość.
  bool autoReq = st.armed && in.wdtOk && in.ch4High;
  if (autoReq && !st.autoReqActive) { st.autoReqActive = true; st.autoReqSeq = in.sbcSeq; }
  if (!autoReq) { st.autoReqActive = false; st.autoReady = false; }
  // STOP kasuje gotowość I punkt odniesienia sekwencji: ponowna gotowość
  // wymaga zerowej ramki nowszej niż ostatnia widziana przy STOP —
  // zerowa ramka z tej samej paczki co STOP nie wystarcza.
  if (in.sbcStop) { st.autoReady = false; st.autoReqSeq = in.sbcSeq; }
  if (autoReq && in.sbcFresh && in.sbcZero && !in.sbcStop &&
      in.sbcSeq != st.autoReqSeq)
    st.autoReady = true;
}
