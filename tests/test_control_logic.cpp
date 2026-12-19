// g++ -std=c++17 -I firmware tests/test_control_logic.cpp -o /tmp/t && /tmp/t
#include "../firmware/control_logic.h"
#include <cassert>
#include <cmath>
#include <cstdio>
int main() {
  // neutral = deadband
  assert(rcNeutralPulse(1500, 1500));
  assert(rcNeutralPulse(1539, 1461));
  assert(!rcNeutralPulse(1540, 1500));
  // throttle: failsafe/brake zone, reverse peak, forward
  assert(throttleFromPulse(1000) == 0.0f);
  assert(throttleFromPulse(1080) == 0.0f);
  assert(std::fabs(throttleFromPulse(1250) + 0.5f) < 1e-6);
  assert(throttleFromPulse(1500) == 0.0f);
  assert(throttleFromPulse(2000) == 1.0f);
  // ciągłość wstecznego (brak skoku -0,7 -> 0)
  float prev = throttleFromPulse(1460);
  for (int p = 1459; p >= 1000; p--) {
    float v = throttleFromPulse((uint16_t)p);
    assert(std::fabs(v - prev) < 0.01f);
    prev = v;
  }
  // zbocze arm: LOW->MID->HIGH uzbraja raz, trzymanie HIGH nie ponawia
  assert(!armEdge(false, false));
  assert(armEdge(false, true));
  assert(!armEdge(true, true));
  assert(!armEdge(true, false));
  std::printf("control_logic: OK\n");
  return 0;
}
