"""One simulated pair of EFeru boards through the production parser, bridge and operator."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_codex12_rpm_current_trip import GOOD, ns, status_telemetry_fields
from test_operator import FakeNode, RosAdapter, op_server

ROOT = Path(__file__).resolve().parents[1]
VALID = ns["valid_telemetry"]
# Use the actual C producer and the ESP C++ reader in the same process.
PRODUCER = r'''
#include "ugv_sample.h"
void sample(DriveFrame *out, int trip) {
    DriveSample s={0};
    driveEdges(&s,7,0,0);
    if (trip) {
        driveEdges(&s,CHOP_L|6,0,0);
        driveEdges(&s,7,0,0);
    }
    s.iqL=1600; s.iqR=-2400;
    s.dcL=-25; s.dcR=125;
    drivePack(out,s,50,0,4100,307,trip+1);
}
'''
RECEIVER = r'''
#include "drive_monitor.h"
extern "C" void sample(DriveFrame *, int);
int main() {
    DriveLink port;
    for (int i=0;i<2;++i) {
        DriveFrame f;
        sample(&f,i);
        for (size_t j=0;j<sizeof f;++j) port.push(((uint8_t*)&f)[j],10*i);
        port.check(10*i,true);
        char out[112];
        port.json(out,sizeof out);
        puts(out);
    }
}
'''


def produce(tmp):
    (tmp / "producer.c").write_text(PRODUCER)
    (tmp / "receiver.cpp").write_text(RECEIVER)
    subprocess.run(["gcc", "-std=c11", "-Wall", "-Werror", "-I", ROOT / "firmware",
                    "-I", ROOT / "hardware/eferu", "-c", "producer.c"], check=True, cwd=tmp)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-I", ROOT / "firmware",
                    "receiver.cpp", "producer.o", "-o", "rx"], check=True, cwd=tmp)
    return list(map(json.loads, subprocess.check_output([tmp / "rx"]).splitlines()))


def test_drive():
    with tempfile.TemporaryDirectory() as path:
        tmp = Path(path)
        healthy, cut = produce(tmp)
        assert healthy == [50, -250, 200, -300, 0, 0, 0, 0, 0, 0, 7, 0, 0]
        assert cut[4] == 1 and cut[-1] == 1
        good = dict(GOOD, drive_v=1, drive_f=healthy, drive_r=healthy)
        assert VALID(good)
        for k, v in (("drive_v", True), ("drive_v", 2), ("drive_r", []),
                     ("drive_r", cut), ("fb_f", 0), ("drive_f", healthy[:-1])):
            assert not VALID(dict(good, **{k: v}))
        for index, value in ((0, True), (1, 32768), (2, "0"), (4, -1), (8, 1),
                             (9, 256), (10, 0), (10, 15), (10, 263), (12, 16384)):
            bad = healthy.copy()
            bad[index] = value
            assert not VALID(dict(good, drive_f=bad))
        fault = dict(good, drive_f=cut, state="FAULT", armed=0, fault=1,
                     auto_ready=0, rearm_blocked=1)
        assert VALID(fault)
        assert not status_telemetry_fields(fault, False)["drive"]
        time = [1.]
        node = FakeNode()
        adapter = RosAdapter(node=node, clock=lambda: time[0])
        app = op_server.App(real=True, adapter=adapter, token="test-local-only",
                            data_path=tmp/"settings.json", events_path=tmp/"events.db")
        def update(tel):
            fields = status_telemetry_fields(tel, True)
            node.send("/ugv/status", dict(fields, telemetry_valid=True,
                      state=tel["state"], armed=bool(tel["armed"]), rc_ok=True))
            app.monitoring_tick()
            return adapter.status()
        ok = update(good)
        assert not ok["drive_alerts"]
        assert ok["drive"]["front"]["right"]["iq_a"] == -3
        assert ok["drive"]["rear"]["left"]["dc_a"] == .5
        assert ok["current_a"] is None
        warning = healthy.copy()
        warning[6] = 9
        warning[10] |= 64
        assert "Przód · ograniczenie Iq L" in update(dict(good, drive_f=warning))["drive_alerts"]
        st = update(fault)
        assert "Przód · odcięcie PWM L" in st["drive_alerts"]
        events = app.monitor.store.list(kind="drive_state")
        assert len(events) == 3 and events[0]["payload"]["drive"]["front"]["left"]["cuts"] == 1
        update(fault)
        assert len(app.monitor.store.list(kind="drive_state")) == 3
        lost = update(dict(fault, fb_f=0))
        assert lost["drive"]["front"] == {"fresh": False, "trip": 1}
        assert lost["drive"]["rear"]["fresh"]
        for bit, word in ((7, "obrotów"), (10, "termiczne"), (11, "napięciu"),
                          (12, "bezczynności"), (13, "przycisk")):
            a = healthy.copy()
            a[12] = 1 << bit
            alerts = update(dict(fault, drive_f=healthy, drive_r=a))["drive_alerts"]
            assert any("Tył" in m and word in m for m in alerts), alerts
        time[0] += 10
        assert not adapter.status()["drive"]
        if shutil.which("node"):
            html = (ROOT / "operator/index.html").read_text()
            js = html[html.index("function driveTelemetry"):html.index("function telemetryHtml")]
            js += "const s=" + json.dumps(st) + ",lost=" + json.dumps(lost) + ";"
            js += """
const assert=require("assert");
const out=driveTelemetry(s);
assert(out.includes("DC 0.5 A") && out.includes("Iq -3 A"),out);
assert(out.includes("odcięcia 1") && out.includes("Prąd całego pakietu"),out);
assert(!driveTelemetry(lost).includes("odcięcia 1"));
s.drive.front.left.dc_a="<img>";
assert(!driveTelemetry(s).includes("<img>"));
"""
            subprocess.run(["node", "-e", js], check=True)
        else:
            print("SKIP driveTelemetry JS (node unavailable)")


if __name__ == "__main__":
    test_drive()
    print("C producer -> ESP -> ROS -> panel / journal OK")
