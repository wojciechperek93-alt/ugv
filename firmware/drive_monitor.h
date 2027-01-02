#pragma once
#include "drive_wire.h"
#include "control_logic.h"
#include <string.h>
#include <stdio.h>
#include <stdlib.h>

// Per-axle latched reasons. Missing frames never imply a specific electrical cause.
enum DriveReason {
  CUT_LEFT=1, CUT_RIGHT=2, ERROR_LEFT=4, ERROR_RIGHT=8, OUTPUT_OFF=16,
  DRIVE_TIMEOUT=32, DATA_LOSS=64, STILL_LEFT=128, STILL_RIGHT=256, TRANSIENT=512
};

static inline uint16_t driveReason(const DriveFrame &p) {
  return ((p.flags & 0x0f00u) << 2) | ((p.flags & CHOP_L) ? CUT_LEFT : 0) |
         ((p.flags & CHOP_R) ? CUT_RIGHT : 0) |
         (p.errL ? ERROR_LEFT : 0) | (p.errR ? ERROR_RIGHT : 0) |
         ((p.flags & 7) != 7 ? OUTPUT_OFF : 0) |
         ((p.flags & INPUT_LOST) ? DRIVE_TIMEOUT : 0);
}

struct DriveLink {
  DriveFrame last{};
  uint8_t bytes[sizeof(DriveFrame)]{};
  size_t used=0;
  Freshness timer;
  uint32_t received=0;
  uint16_t events=0, latched=0;

  bool fresh(uint32_t now) { return timer.fresh(now,150); }

  // Retain a possible partial header after noise, truncation or bad CRC.
  void push(uint8_t b, uint32_t now) {
    bytes[used++]=b;
    while (used) {
      if (bytes[0]==(DRIVE_MAGIC & 255) &&
          (used<2 || bytes[1]==(DRIVE_MAGIC>>8)) &&
          (used<3 || bytes[2]==DRIVE_VERSION) &&
          (used<4 || bytes[3]==sizeof(DriveFrame))) {
        if (used<sizeof(DriveFrame)) return;
        DriveFrame p;
        memcpy(&p,bytes,sizeof p);
        if (p.crc==driveCRC(&p) && p.flags<=4095 &&
            p.batVoltage>=0 && p.batVoltage<=6000) {
          used=0;
          if (timer.seen) {
            uint16_t delta=(uint16_t)(p.seq-last.seq);
            if (!delta) return;  // never extend freshness with a duplicate
            if (!fresh(now) || delta>15) events |= DATA_LOSS;
            if (p.cutsL!=last.cutsL) events |= CUT_LEFT;
            if (p.cutsR!=last.cutsR) events |= CUT_RIGHT;
            if (p.faults!=last.faults) events |= TRANSIENT;
          }
          events |= driveReason(p);
          timer.mark(now);
          received=now;
          last=p;
          return;
        }
      }
      --used;
      memmove(bytes,bytes+1,used);
    }
  }

  uint16_t check(uint32_t now, bool armed) {
    uint16_t issue=events;
    events=0;
    if (fresh(now)) issue |= driveReason(last);
    else if (armed) issue |= DATA_LOSS;
    latched |= issue;
    return issue;
  }
  void json(char *buf, size_t n) const {
    snprintf(buf,n,"[%d,%d,%d,%d,%u,%u,%u,%u,%u,%u,%u,%u,%u]",
      last.dcL,last.dcR,last.iqL,last.iqR,(unsigned)last.cutsL,(unsigned)last.cutsR,
      (unsigned)last.limitsL,(unsigned)last.limitsR,(unsigned)last.errL,
      (unsigned)last.errR,(unsigned)last.flags,(unsigned)last.faults,(unsigned)latched);
  }
};

// Bench hypothesis only. Never infer a jam during intentional pivot/skid.
// The candidate must persist across distinct frames, not repeated loop reads.
struct WheelWatch {
  bool tracking=false;
  uint32_t start=0;
  bool update(bool straight, int rpm, uint32_t sample) {
    if (!straight || abs(rpm)>2) { tracking=false; return false; }
    if (!tracking) { tracking=true; start=sample; }
    return sample-start>=1000;
  }
};
struct AxleWatch {
  WheelWatch left, right;
  uint16_t check(bool straight, DriveLink &link) {
    uint16_t issue=0;
    if (left.update(straight,link.last.speedL_meas,link.received)) issue |= STILL_LEFT;
    if (right.update(straight,link.last.speedR_meas,link.received)) issue |= STILL_RIGHT;
    link.latched |= issue;
    return issue;
  }
};
