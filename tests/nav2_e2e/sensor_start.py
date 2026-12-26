"""Require a continuous second of recent scan and odometry before SIL start."""


class StartupWindow:
    def __init__(self):
        self.reset()

    def reset(self):
        self.start = None
        self.last = {}

    def observe(self, topic, stamp_ns, now_ns):
        previous = self.last.get(topic)
        if not 0 <= now_ns - stamp_ns <= 200_000_000 or (
                previous is not None and stamp_ns <= previous):
            self.reset()
            return
        if previous is not None and stamp_ns - previous > 200_000_000:
            self.reset()
        self.last[topic] = stamp_ns
        if self.start is None and self.last.keys() == {'scan', 'odom'}:
            self.start = max(self.last.values())

    def ready(self, now_ns):
        return (self.start is not None
                and min(self.last.values()) - self.start >= 1_000_000_000
                and all(0 <= now_ns - stamp <= 200_000_000
                        for stamp in self.last.values()))
