#pragma once
#include "../firmware/drive_monitor.h"
#include "../hardware/eferu/ugv_sample.h"
#include <cassert>
#include <initializer_list>

static void driveCases() {
  DriveSample s{};
  driveEdges(&s,7,0,0);
  s.dcL=-25; s.dcR=125; s.iqL=1600; s.iqR=-2400;
  DriveFrame f{};
  drivePack(&f,s,50,0,4100,307,65535);
  assert(f.dcL==50 && f.dcR==-250 && f.iqL==200 && f.iqR==-300);
  auto feed=[](DriveLink &l,const DriveFrame &p,uint32_t ms) {
    for (size_t i=0;i<sizeof p;++i) l.push(((const uint8_t*)&p)[i],ms);
  };
  DriveLink front,rear;
  for (int i=0;i<18;i++) front.push(i?0xab:0xcd,0); // legacy traffic
  assert(!front.fresh(1));
  for (size_t bit=0;bit<8*sizeof f;++bit) {
    DriveFrame bad=f;
    ((uint8_t*)&bad)[bit/8]^=(1u<<(bit%8));
    feed(front,bad,10);
    assert(!front.fresh(10));
  }
  for (unsigned n=1;n<sizeof f;n++) {
    DriveLink tmp;
    for (unsigned i=0;i<n;++i) tmp.push(((uint8_t*)&f)[i],10);
    feed(tmp,f,11);
    assert(tmp.fresh(11));
  }
  feed(front,f,20);
  feed(rear,f,20);
  assert(!front.check(20,true) && !rear.check(20,true));
  // One short pulse in the ISR, gone before the main loop, then a good frame.
  driveEdges(&s,6|CHOP_L,0,0);
  driveEdges(&s,6|CHOP_L,0,0);
  driveEdges(&s,7,0,0);
  drivePack(&f,s,50,0,4100,300,0);
  assert(f.cutsL==1 && f.cutsR==0);
  feed(front,f,30);
  driveSeal(&f,1);
  feed(front,f,40);
  assert(front.check(40,true)==CUT_LEFT);
  assert(!front.check(41,true) && front.latched==CUT_LEFT && !rear.latched);
  // A repeated valid frame cannot extend the freshness window.
  feed(front,f,170);
  assert(front.fresh(189) && !front.fresh(190));
  assert(front.check(190,true)==DATA_LOSS);
  assert(!front.fresh(40)); // old frames must not return after millis wrap
  driveEdges(&s,7|LIMIT_R,0,0);
  drivePack(&f,s,50,0,4100,310,2);
  assert(f.limitsR==1 && !driveReason(f)); // current cap alone is not PWM loss
  driveEdges(&s,0,0,3);
  drivePack(&f,s,50,1,4100,310,3);
  assert(f.faults==1 && driveReason(f)==(ERROR_RIGHT|OUTPUT_OFF|DRIVE_TIMEOUT));
  for (int flag : {OFF_IDLE,OFF_TEMP,OFF_BATTERY,OFF_BUTTON}) {
    f.flags=flag; f.errR=0;
    assert(driveReason(f)==(OUTPUT_OFF|(flag<<2)));
  }
  driveEdges(&s,7,0,0);
  drivePack(&f,s,50,0,4100,310,4);
  DriveLink gap;
  feed(gap,f,0xfffffff0u);
  assert(gap.fresh(10));
  driveSeal(&f,1); // board restart
  feed(gap,f,12);
  assert(gap.check(12,true)&DATA_LOSS);
  WheelWatch w;
  assert(!w.update(true,0,0) && !w.update(true,0,999));
  assert(w.update(true,0,1000));
  assert(!w.update(false,0,1001) && !w.update(true,0,3000));
  assert(!w.update(true,-40,3999) && !w.update(true,0,4000));
  for(bool automatic:{false,true}) {
    SmState st{};
    SmInputs in{};
    in.rcOk=in.neutral=in.fbF=in.fbR=in.wdtOk=in.ch3Fresh=in.ch4Fresh=true;
    st.armed=true;
    st.prevCh5High=in.ch5High=true;
    in.ch4High=automatic;
    in.driveTrip=true;
    smStep(st,in);
    assert(st.fault && !st.armed && st.rearmBlocked);
    in.driveTrip=false;
    in.ch5High=false; in.ch5Down=true;
    for (int i=0;i<1000;++i) smStep(st,in);
    assert(st.fault && !st.armed);
    in.ch4High=false; in.ch5High=true; in.ch5Down=false;
    smStep(st,in);
    assert(!st.armed && st.fault);
    in.ch5High=false; in.ch5Down=true;
    smStep(st,in);
    assert(!st.fault && !st.armed);
    in.ch5High=true; in.ch5Down=false;
    smStep(st,in);
    assert(st.armed);
  }
  // Bounded resync under continuous serial noise.
  DriveLink noise;
  uint32_t value=123;
  for (uint32_t i=0;i<500000;++i) {
    value=value*1664525u+1013904223u;
    noise.push((uint8_t)(value>>24),i);
    assert(noise.used<sizeof f);
  }
  assert(!noise.timer.seen);
  feed(noise,f,510000);
  assert(noise.fresh(510000));
  puts("DriveFrame v1 / ISR / UART / drive latch OK");
}
