"""Mock ESP32: prawdziwy protokół SBC<->ESP32 bez sprzętu (M4).

Odwzorowuje kontrakt firmware v3.9: ścisła ramka
{"throttle":NUM,"steer":NUM[,"stop":0|1]}, gotowość AUTO tylko ze
świeżej zerowej ramki po żądaniu, STOP kasuje gotowość, martwa strefa
0,05, PATROL_LIMIT 0,40, timeout SBC 500 ms = FAULT w AUTO.
Kinematyka 2D skid-steer do scenariuszy misji. To symulacja logiki,
nie dowód bezpieczeństwa fizycznego.
"""
import json, math, re

PATROL_LIMIT = 0.40
SBC_TIMEOUT_S = 0.5
NUM = r'-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?'
FRAME = re.compile(
    r'^\{(?:"throttle":%s,"steer":%s|"steer":%s,"throttle":%s)'
    r'(?:,"stop":[01])?\}$' % (NUM, NUM, NUM, NUM))


def parse_frame(line):
    if not FRAME.match(line):
        return None
    d = json.loads(line)
    if not (-1 <= d["throttle"] <= 1 and -1 <= d["steer"] <= 1):
        return None
    return d["throttle"], d["steer"], bool(d.get("stop", 0))


class MockEsp32:
    def __init__(self, max_speed=5.5, track=0.55):
        self.max_speed, self.track = max_speed, track
        self.x = self.y = self.yaw = 0.0
        self.armed = self.auto_req = self.auto_ready = False
        self.mode_hold = False
        self.fault = self.stop_latch = False
        self.cmd = (0.0, 0.0)
        self.seq = 0
        self.req_seq = None
        self.last_frame_t = None

    def arm(self):
        self.armed, self.fault, self.stop_latch = True, False, False

    def set_auto(self, on, t):
        if self.armed and bool(on) != self.auto_req:
            self.mode_hold = True  # jak firmware: zmiana trybu przy armed
        if on and not self.auto_req:
            self.req_seq = self.seq
        self.auto_req = on
        if not on:
            self.auto_ready = False

    def feed(self, line, t):
        parsed = parse_frame(line)
        if parsed is None:
            return False  # błędna ramka nie odświeża timeoutu
        throttle, steer, stop = parsed
        self.seq += 1
        self.last_frame_t = t
        if stop:
            self.stop_latch, self.auto_ready = True, False
            self.req_seq = self.seq
            self.cmd = (0.0, 0.0)
            return True
        if abs(throttle) < 0.05 and abs(steer) < 0.05:
            self.mode_hold = False  # neutralna komenda SBC zwalnia hold
        if self.auto_req and self.armed and abs(throttle) < 0.05 \
                and abs(steer) < 0.05 and self.seq != self.req_seq:
            self.auto_ready, self.stop_latch = True, False
        self.cmd = (throttle, steer)
        return True

    def step(self, t, dt):
        """Zwraca (v, omega) po bramkach bezpieczeństwa."""
        if self.armed and self.auto_ready and self.last_frame_t is not None \
                and t - self.last_frame_t >= SBC_TIMEOUT_S:
            self.fault, self.armed, self.auto_ready = True, False, False
            self.mode_hold = False
        if not (self.armed and self.auto_req and self.auto_ready
                and not self.mode_hold
                and not self.fault and not self.stop_latch):
            return 0.0, 0.0
        throttle, steer = self.cmd
        throttle = 0.0 if abs(throttle) < 0.05 else throttle * PATROL_LIMIT
        steer = 0.0 if abs(steer) < 0.05 else steer * PATROL_LIMIT
        v = throttle * self.max_speed
        omega = steer * 2 * self.max_speed / self.track
        self.yaw += omega * dt
        self.x += v * math.cos(self.yaw) * dt
        self.y += v * math.sin(self.yaw) * dt
        return v, omega

    def telemetry(self):
        v, omega = self.step(0, 0) if False else (0.0, 0.0)
        return {"state": "FAULT" if self.fault else
                ("ARMED" if self.armed else "DISARMED"),
                "armed": int(self.armed), "auto": int(self.auto_req),
                "estop": 0, "fault": int(self.fault), "rc_ok": 1,
                "fs_guard": 0, "fb_f": 1, "fb_r": 1,
                "auto_ready": int(self.auto_ready),
                "mode_hold": int(self.mode_hold),
                "rpm_fl": 0, "rpm_fr": 0, "rpm_rl": 0, "rpm_rr": 0,
                "vbat_f": 42.0, "vbat_r": 42.0, "x": self.x, "y": self.y}
