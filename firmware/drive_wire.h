// SPDX-License-Identifier: GPL-3.0-or-later
// EFeru -> ESP32. Both targets little endian. Do not change the command stream.
#pragma once
#define UGV_DRIVE_WIRE_INCLUDED 1
#include <stdint.h>
#include <stddef.h>

enum {
  DRIVE_MAGIC = 0xD65A, DRIVE_VERSION = 1,
  PWM_L = 1, PWM_R = 2, MOTOR_ENABLE = 4, INPUT_LOST = 8,
  CHOP_L = 16, CHOP_R = 32, LIMIT_L = 64, LIMIT_R = 128,
  OFF_TEMP = 256, OFF_BATTERY = 512, OFF_IDLE = 1024, OFF_BUTTON = 2048
};
typedef struct {
  uint16_t start;
  uint8_t version, length;
  uint16_t seq;
  int16_t speedL_meas, speedR_meas, batVoltage, boardTemp;
  int16_t dcL, dcR, iqL, iqR;  // centiamps, signed
  uint16_t cutsL, cutsR, limitsL, limitsR;  // rising edges, modulo 65536
  uint8_t errL, errR;
  uint16_t flags, faults, crc;
} DriveFrame;
typedef char DriveSizeCheck[(sizeof(DriveFrame)==38 && offsetof(DriveFrame,crc)==36)?1:-1];

static inline uint16_t driveCRC(const DriveFrame *p) {
  const uint8_t *b=(const uint8_t *)p;
  uint16_t crc=0xffff;  // CRC-16/CCITT-FALSE
  for (size_t i=0; i<offsetof(DriveFrame,crc); ++i) {
    crc ^= (uint16_t)b[i] << 8;
    for (unsigned j=0; j<8; ++j)
      crc=(uint16_t)((crc<<1) ^ ((crc & 0x8000) ? 0x1021 : 0));
  }
  return crc;
}

static inline void driveSeal(DriveFrame *p, uint16_t seq) {
  p->start=DRIVE_MAGIC;
  p->length=sizeof(*p);
  p->version=DRIVE_VERSION;
  p->seq=seq;
  p->crc=driveCRC(p);
}
