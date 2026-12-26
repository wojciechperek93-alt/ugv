// Codex 14: zawinięcie uint32 ms (~49,7 dnia). Kanał bez nowych próbek
// ma zostać nieświeży także po pełnym okresie 2^32 ms; tylko NOWA
// próbka (mark) przywraca świeżość. g++ -std=c++17 -I firmware ...
#include "../firmware/control_logic.h"
#include <cassert>
#include <cstdio>
int main() {
  const uint32_t RC = 300, FB = 500, SBC = 500;
  {  // brak próbki = nieświeży; próbka w t=0 też jest próbką (nie sentinel)
    Freshness f; assert(!f.fresh(100, RC));
    f.mark(0); assert(f.fresh(0, RC)); assert(f.fresh(299, RC));
    assert(!f.fresh(300, RC));
  }
  {  // zanik kanału + pełny okres: stary znacznik nie wraca do łask
    Freshness f; uint32_t t0 = 1000; f.mark(t0);
    assert(f.fresh(t0 + 100, RC));
    assert(!f.fresh(t0 + 400, RC));                 // latch nieświeżości
    uint32_t wrapped = t0 + 100;                    // t0 + 2^32 + 100 (mod)
    assert(!f.fresh(wrapped, RC));                  // NIE świeży po okresie
    assert(!f.fresh(t0 + 50, RC));
    f.mark(wrapped);                                // dopiero nowa próbka
    assert(f.fresh(wrapped + 100, RC));
  }
  {  // próbka tuż przed zawinięciem, świeżość przechodzi przez 2^32
    Freshness f; f.mark(0xFFFFFF00u);
    assert(f.fresh(0xFFFFFF00u + 200, FB));         // now już po zawinięciu
    assert(!f.fresh(0xFFFFFF00u + 600, FB));
    assert(!f.fresh(0xFFFFFF00u + 100, FB));        // latch, nie cofa się
  }
  {  // SBC: cisza > limit, potem zegar zatacza koło — nadal nieświeży
    Freshness f; f.mark(5000);
    for (uint32_t dt = 0; dt <= 2000; dt += 100)
      assert(f.fresh(5000 + dt, SBC) == (dt < SBC));
    assert(!f.fresh(5000 + 100, SBC));              // +2^32 ms później
  }
  {  // znacznik z przyszłości (wyścig snapshotu) = fail-closed do nowej próbki
    Freshness f; f.mark(10000);
    assert(!f.fresh(9900, RC));
    f.mark(9900); assert(f.fresh(9950, RC));
  }
  std::printf("freshness_wrap: OK\n");
  return 0;
}
