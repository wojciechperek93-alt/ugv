// SPDX-License-Identifier: GPL-3.0-or-later
// Only the fast ISR writes these counters. No I/O, allocation or division there.
#pragma once
#ifndef UGV_DRIVE_WIRE_INCLUDED
#include "drive_wire.h"
#endif
typedef struct {
  uint16_t flags, cutsL, cutsR, limitsL, limitsR, faults;
  uint8_t errL, errR;
  int16_t iqL, iqR, dcL, dcR, rpmL, rpmR;
} DriveSample;
extern volatile DriveSample ugvSample;

static inline void driveEdges(volatile DriveSample *s, uint16_t flags,
                              uint8_t errL, uint8_t errR) {
  const uint16_t rising = flags & ~s->flags;
  if (rising & CHOP_L) ++s->cutsL;
  if (rising & CHOP_R) ++s->cutsR;
  if (rising & LIMIT_L) ++s->limitsL;
  if (rising & LIMIT_R) ++s->limitsR;
  if ((errL && !s->errL) || (errR && !s->errR) ||
      ((s->flags & MOTOR_ENABLE) && !(flags & MOTOR_ENABLE))) ++s->faults;
  s->errL=errL;
  s->errR=errR;
  s->flags=flags;
}

static inline int16_t driveCA(int32_t value, int32_t countsPerAmp) {
  int32_t ca=value*100/countsPerAmp;
  return (int16_t)(ca>32767 ? 32767 : ca < -32768 ? -32768 : ca);
}

static inline void drivePack(DriveFrame *f, DriveSample s, int32_t scale,
                             uint8_t timeout, int16_t volts, int16_t temp, uint16_t seq) {
  f->speedL_meas=s.rpmL;
  f->speedR_meas=s.rpmR;
  f->batVoltage=volts;
  f->boardTemp=temp;
  f->dcL=driveCA(-(int32_t)s.dcL,scale);
  f->dcR=driveCA(-(int32_t)s.dcR,scale);
  f->iqL=driveCA(s.iqL,scale*16);
  f->iqR=driveCA(s.iqR,scale*16);
  f->errL=s.errL;
  f->errR=s.errR;
  f->cutsL=s.cutsL;
  f->cutsR=s.cutsR;
  f->limitsL=s.limitsL;
  f->limitsR=s.limitsR;
  f->flags=s.flags | (timeout ? INPUT_LOST : 0);
  f->faults=s.faults;
  driveSeal(f,seq);
}
