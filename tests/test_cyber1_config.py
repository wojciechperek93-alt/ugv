#!/usr/bin/env python3
"""CYBER-1/3: firewall, SROS2, systemd, brak sekretów, fail-closed."""
import pathlib, re, subprocess, sys
ROOT=pathlib.Path(__file__).resolve().parent.parent
def read(rel): return (ROOT/rel).read_text()
def main():
    fw=read("config/security/firewall.nft")
    assert fw.count("policy drop")>=3, "default drop w łańcuchach"
    assert "51820" in fw and "ugv-drop" in fw
    for bad in ("rosbridge","5001","dport 7400","upnp"):
        assert bad not in fw.lower() or "brak" in fw.lower()
    assert "iifname $VPN_IF tcp dport" in fw, "panel/SSH tylko VPN"
    # SROS2 polityki ograniczone, vizanti bez publikacji
    for name in ("ugv_bridge","ugv_missions","ugv_perception","operator_panel","vizanti"):
        x=read(f"config/security/sros2/policies/{name}.xml")
        assert "<enclave" in x and "DENY" in x
    viz=read("config/security/sros2/policies/vizanti.xml")
    assert "/cmd_vel" not in viz, "diagnostyka bez prawa jazdy"
    # systemd hardening
    for unit in ("ugv.service","ugv-panel.service","ugv-vizanti.service"):
        s=read(f"ros2_ws/src/ugv_bringup/systemd/{unit}")
        for k in ("NoNewPrivileges=true","ProtectSystem=strict","CapabilityBoundingSet="):
            assert k in s, (unit,k)
    # brak kluczy prywatnych w config/security
    for p in (ROOT/"config/security").rglob("*"):
        if p.is_file():
            assert "PRIVATE KEY-----" not in p.read_text(errors="ignore")
    # fail-closed profil chroniony bez keystore
    env={"UGV_PROTECTED_PROFILE":"1","ROS_SECURITY_ENABLE":"true",
         "ROS_SECURITY_STRATEGY":"Enforce","ROS_SECURITY_KEYSTORE":"/nonexistent-ugv"}
    r=subprocess.run(["sh","scripts/check_sros2_profile.sh"],cwd=ROOT,
                     env={**__import__("os").environ,**env},capture_output=True)
    assert r.returncode!=0, "brak kluczy = kontrola zdalna niedostępna"
    print("test_cyber1_config OK")
if __name__=="__main__": main()
