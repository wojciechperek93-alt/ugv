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

  // --- ścisły parser SBC: pozytywne i negatywne ---
  float t, st; bool stop;
  assert(parseSbcFrame("{\"throttle\":0.2,\"steer\":-0.5}", t, st, stop));
  assert(std::fabs(t - 0.2f) < 1e-6 && std::fabs(st + 0.5f) < 1e-6 && !stop);
  assert(parseSbcFrame("{\"steer\":0,\"throttle\":0,\"stop\":1}", t, st, stop) && stop);
  assert(!parseSbcFrame("{\"throttle\":0.2,\"steer\":0,}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":0.2,\"steer\":0,garbage}", t, st, stop));
  assert(!parseSbcFrame("{\"x\":{\"throttle\":0.2,\"steer\":0}}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":0x1p-1,\"steer\":0}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":1.5,\"steer\":0}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":0.2}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":0.2,\"throttle\":0,\"steer\":0}", t, st, stop));
  assert(!parseSbcFrame(" {\"throttle\":0,\"steer\":0}", t, st, stop));
  // przepełnienie wykładnika: bez UB, ramka odrzucona (audyt v3.8 P0)
  assert(!parseSbcFrame("{\"throttle\":1e4294967296,\"steer\":0}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":1e2147483648,\"steer\":0}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":1e31,\"steer\":0}", t, st, stop));
  assert(!parseSbcFrame("{\"throttle\":1e-31,\"steer\":0}", t, st, stop));
  assert(parseSbcFrame("{\"throttle\":1e-1,\"steer\":0}", t, st, stop));
  assert(std::fabs(t - 0.1f) < 1e-6);

  // zatrzask STOP: paczka stop:1 + stop:0 nie gubi zdarzenia (audyt v3.8 P0)
  {
    StopLatch latch;
    latch.onFrame(true);   // ramka stop:1
    latch.onFrame(false);  // kolejna ramka stop:0 w tej samej paczce
    assert(latch.consume());
    assert(!latch.consume());
  }

  // --- maszyna stanów: sekwencje ---
  auto base = [] {
    SmInputs in{};
    in.rcOk = in.neutral = in.fbF = in.fbR = true;
    in.ch3Fresh = in.ch4Fresh = true;
    in.wdtOk = true;  // watchdog sprawny (W1); osobne sekwencje niżej
    return in;
  };
  {  // LOW -> MID -> HIGH uzbraja; MID rozbraja
    SmState sm; auto in = base();
    in.ch5Down = true; smStep(sm, in); assert(!sm.armed);
    in.ch5Down = false; smStep(sm, in); assert(!sm.armed);  // MID
    in.ch5High = true; smStep(sm, in); assert(sm.armed);
    in.ch5High = false; smStep(sm, in); assert(!sm.armed);  // MID rozbraja
  }
  {  // HIGH bez płyt: nieudana próba, płyty później NIE uzbrajają
    SmState sm; auto in = base(); in.fbR = false;
    in.ch5Down = true; smStep(sm, in);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in);
    assert(!sm.armed);
    in.fbR = true; smStep(sm, in); assert(!sm.armed);
  }
  {  // utrata płyty w ARMED = FAULT do pełnego re-arm
    SmState sm; auto in = base();
    in.ch5Down = true; smStep(sm, in);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in); assert(sm.armed);
    in.fbF = false; smStep(sm, in); assert(sm.fault && !sm.armed);
    in.fbF = true; smStep(sm, in); assert(sm.fault && !sm.armed);
    in.ch5High = false; in.ch5Down = true; smStep(sm, in);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in); assert(sm.armed);
  }
  {  // AUTO: gotowość tylko ze świeżej zerowej ramki PO żądaniu; stop kasuje
    SmState sm; auto in = base();
    in.ch5Down = true; smStep(sm, in);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in); assert(sm.armed);
    in.ch4High = true; in.sbcFresh = true; in.sbcZero = true; in.sbcSeq = 5;
    smStep(sm, in); assert(!sm.autoReady);  // zapamiętana ramka nie wystarcza
    in.sbcSeq = 6; smStep(sm, in); assert(sm.autoReady);
    // Paczka: stop:1 (seq 7) + zerowa stop:0 (seq 8) w jednym przebiegu
    // parsera — smStep widzi zdarzenie STOP przy sekwencji 8.
    in.sbcStop = true; in.sbcSeq = 8; smStep(sm, in); assert(!sm.autoReady);
    in.sbcStop = false; smStep(sm, in);
    assert(!sm.autoReady);  // zerowa z paczki ze STOP nie daje gotowości
    in.sbcZero = false; in.sbcSeq = 9; smStep(sm, in);
    assert(!sm.autoReady);  // niezerowa po STOP bez nowego neutralnego AUTO
    in.sbcZero = true; in.sbcSeq = 10; smStep(sm, in); assert(sm.autoReady);
    in.sbcFresh = false; smStep(sm, in); assert(sm.fault && !sm.armed);
  }
  {  // E-stop CH3 zatrzaskuje do sekwencji re-arm
    SmState sm; auto in = base();
    in.ch5Down = true; smStep(sm, in);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in); assert(sm.armed);
    in.ch3High = true; smStep(sm, in); assert(sm.swEstop && !sm.armed);
    in.ch3High = false; smStep(sm, in); assert(sm.swEstop);
  }

  // --- W1: wynik inicjalizacji watchdoga (esp_err_t jako int, ESP_OK=0) ---
  // init OK / reconfigure po INVALID_STATE / subskrypcja potwierdzona statusem.
  assert(wdtReady(0, -1, 0, -1));          // init+add OK
  assert(wdtReady(0x103, 0, 0, -1));       // INVALID_STATE -> reconfigure OK
  assert(wdtReady(0, -1, 0x102, 0));       // add: już subskrybowany, status OK
  assert(!wdtReady(0x101, -1, 0, 0));      // NO_MEM przy init: fail-closed
  assert(!wdtReady(0x103, 0x101, 0, 0));   // reconfigure też padł
  assert(!wdtReady(0, -1, 0x101, 0x105));  // brak subskrypcji zadania pętli
  {  // W1: niesprawny watchdog = brak arm i brak AUTO, także po re-arm
    SmState sm; auto in = base(); in.wdtOk = false;
    in.ch5Down = true; smStep(sm, in); assert(!sm.armReady && !sm.armed);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in);
    assert(!sm.armed);
    in.ch4High = true; in.sbcFresh = true; in.sbcZero = true; in.sbcSeq = 1;
    smStep(sm, in); in.sbcSeq = 2; smStep(sm, in);
    assert(!sm.armed && !sm.autoReady);
  }
  {  // W1: utrata watchdoga w ARMED/AUTO rozbraja i kasuje gotowość AUTO
    SmState sm; auto in = base();
    in.ch5Down = true; smStep(sm, in);
    in.ch5Down = false; in.ch5High = true; smStep(sm, in); assert(sm.armed);
    in.ch4High = true; in.sbcFresh = true; in.sbcZero = true; in.sbcSeq = 1;
    smStep(sm, in); in.sbcSeq = 2; smStep(sm, in); assert(sm.autoReady);
    in.wdtOk = false; smStep(sm, in);
    assert(!sm.armed && !sm.autoReady && !sm.armReady);
    // powrót wdtOk przy trzymanym CH5 HIGH nie uzbraja samoczynnie
    in.wdtOk = true; smStep(sm, in); assert(!sm.armed);
  }
  std::printf("control_logic: OK\n");
  return 0;
}
