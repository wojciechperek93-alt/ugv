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
