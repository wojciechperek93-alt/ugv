#!/usr/bin/env python3
"""CYBER-4: SBOM, skan sekretów, podpisany manifest, update guard."""
import json, math, os, pathlib, sys, tempfile, time
ROOT=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"scripts"))
import generate_sbom, scan_secrets, verify_release, update_guard

KEY="testowy-klucz-hmac-do-manifestu-0123456789"

def good_state(now):
    return {"source":"esp32","timestamp":now,"armed":False,
            "stop_latch":True,"state":"DISARMED","speed":0.0}

def test_update_guard(now):
    assert update_guard.allowed(good_state(now),now=now)[0] is True
    assert update_guard.allowed({**good_state(now),"source":"bridge",
        "state":"ESTOP","speed":0.01},now=now)[0] is True
    # sam zatrzask STOP nie wystarcza (regresja A3)
    assert update_guard.allowed({"stop_latch":True},now=now)[0] is False
    assert update_guard.allowed({"armed":True,"stop_latch":True},now=now)[0] is False
    assert update_guard.allowed({"armed":False,"stop_latch":False},now=now)[0] is False
    bad=[{**good_state(now),"armed":True},
         {**good_state(now),"stop_latch":False},
         {**good_state(now),"state":"ARMED"},
         {**good_state(now),"state":"STOPPED"},
         {**good_state(now),"state":""},
         {**good_state(now),"source":"panel"},
         {**good_state(now),"source":None},
         {**good_state(now),"timestamp":now-60},          # stale
         {**good_state(now),"timestamp":now+60},          # przyszłość
         {**good_state(now),"timestamp":float("nan")},
         {**good_state(now),"speed":1.5},                 # w ruchu
         {**good_state(now),"speed":float("nan")},
         {**good_state(now),"speed":None},
         {**good_state(now),"fault":True}]
    for key in ("source","timestamp","armed","stop_latch","state","speed"):
        s=good_state(now); del s[key]; bad.append(s)
    for s in bad:
        assert update_guard.allowed(s,now=now)[0] is False, s
    # sam age_s z pliku JSON NIE dowodzi świeżości (P1 audytu CYBER):
    # zapisany raz age_s=0 odtwarzany po latach nadal daje odmowę
    assert update_guard.allowed(
        dict(source="bridge",age_s=0,armed=False,stop_latch=True,
             state="DISARMED",speed=0),now=2000000000)[0] is False
    s=good_state(now); del s["timestamp"]; s["age_s"]=1.0
    assert update_guard.allowed(s,now=now)[0] is False
    s["age_s"]=0.0
    assert update_guard.allowed(s,now=now)[0] is False
    # opóźniony odczyt: poprawny stan z timestamp=now oceniany później
    # (także z dopisanym age_s=0) jest nieaktualny względem czasu decyzji
    s=good_state(now)
    assert update_guard.allowed(s,now=now+60)[0] is False
    assert update_guard.allowed({**s,"age_s":0.0},now=now+60)[0] is False
    # świeży poprawny odczyt: absolutny timestamp tuż przed decyzją
    assert update_guard.allowed(good_state(now-1),now=now)[0] is True
    assert update_guard.allowed({**good_state(now-1),"age_s":1.0},
                                now=now)[0] is True
    # age_s obok timestamp nadal walidowane (stary deklarowany wiek)
    assert update_guard.allowed({**good_state(now),"age_s":60.0},
                                now=now)[0] is False
    # postój potwierdzony RPM wszystkich kół; jedno koło w ruchu = odmowa
    s=good_state(now); del s["speed"]
    s.update(rpm_fl=0,rpm_fr=0,rpm_rl=0,rpm_rr=0)
    assert update_guard.allowed(s,now=now)[0] is True
    s["rpm_rr"]=120
    assert update_guard.allowed(s,now=now)[0] is False

def test_verify_release():
    # pusty manifest = błąd (kontrakt: niepusta lista błędów)
    assert verify_release.verify({"files":{}},key=KEY)
    assert verify_release.verify({},key=KEY)
    assert verify_release.verify(None,key=KEY)
    with tempfile.TemporaryDirectory() as d:
        root=pathlib.Path(d)
        (root/"VERSION").write_text("9.9.9\n")
        (root/"a.txt").write_text("alfa\n")
        (root/"sub").mkdir(); (root/"sub"/"b.txt").write_text("beta\n")
        m=verify_release.manifest(root=root,key=KEY)
        assert m["signature"].startswith("hmac-sha256:")
        assert verify_release.verify(m,key=KEY,root=root)==[]
        # klucz z pliku (poza korzeniem wydania) i z env
        with tempfile.NamedTemporaryFile("w",delete=False) as f:
            f.write(KEY+"\n"); kf=pathlib.Path(f.name)
        try:
            assert verify_release.verify(m,key_file=str(kf),root=root)==[]
        finally:
            kf.unlink()
        old=os.environ.get(verify_release.KEY_ENV)
        os.environ[verify_release.KEY_ENV]=KEY
        try:
            assert verify_release.verify(m,root=root)==[]
            # brak klucza = odmowa, także dla poprawnie podpisanego
            del os.environ[verify_release.KEY_ENV]
            assert verify_release.verify(m,root=root)
        finally:
            if old is None: os.environ.pop(verify_release.KEY_ENV,None)
            else: os.environ[verify_release.KEY_ENV]=old
        # zły klucz / zły podpis
        assert verify_release.verify(m,key="inny-klucz-hmac-0123456789abcdef",root=root)
        m_bad=json.loads(json.dumps(m)); m_bad["signature"]="hmac-sha256:"+"0"*64
        assert verify_release.verify(m_bad,key=KEY,root=root)
        # brak podpisu
        m_unsigned=json.loads(json.dumps(m)); m_unsigned["signature"]=None
        assert verify_release.verify(m_unsigned,key=KEY,root=root)
        # zmieniony artefakt
        (root/"a.txt").write_text("zmieniony\n")
        assert "a.txt" in verify_release.verify(m,key=KEY,root=root)
        (root/"a.txt").write_text("alfa\n")
        # zmieniona lista: usunięty wpis (artefakt poza manifestem + podpis)
        m_cut=json.loads(json.dumps(m)); del m_cut["files"]["a.txt"]
        errs=verify_release.verify(m_cut,key=KEY,root=root)
        assert errs and any("a.txt" in e for e in errs), errs
        # dopisany wpis / brakujący artefakt
        m_extra=json.loads(json.dumps(m)); m_extra["files"]["brak.txt"]="0"*64
        assert verify_release.verify(m_extra,key=KEY,root=root)
        # nowy artefakt na dysku poza manifestem
        (root/"nowy.txt").write_text("nowy\n")
        errs=verify_release.verify(m,key=KEY,root=root)
        assert any("nowy.txt" in e for e in errs), errs
        (root/"nowy.txt").unlink()
        # pusta lista nawet z podpisem jest błędem; podpisać jej nie wolno
        try:
            verify_release.sign_manifest({"version":"1","files":{}},key=KEY)
            raise AssertionError("pusty manifest podpisany")
        except ValueError:
            pass
        # ścieżka uciekająca z korzenia
        m_trav=json.loads(json.dumps(m)); m_trav["files"]["../x"]="0"*64
        assert verify_release.verify(m_trav,key=KEY,root=root)

def main():
    sbom=generate_sbom.main(out="/tmp/ugv-sbom-test.json")
    assert sbom["components"] and sbom["metadata"]["component"]["name"]=="ugv"
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d)/"x.txt"; p.write_text("token = '"+("Ab3dEf6h"*3)+"'\n")  # fixture dynamiczny
        assert scan_secrets.scan(d), "atrapa sekretu wykryta"
        p.write_text("token = os.environ.get('X')\n")
        assert not scan_secrets.scan(d)
        # fixture jawny tylko w tests/ nie jest flagowany
        tdir=pathlib.Path(d)/"tests"; tdir.mkdir()
        (tdir/"fixture.py").write_text("token = 'test-fixture-placeholder'\n")
        p.unlink()
        assert not scan_secrets.scan(d), "fixture testowy nie moze byc flagowany"
        # regresja PR #11: syntetyczny token z 'test' w srodku w pliku
        # produkcyjnym MUSI byc wykryty (wyjatek fixture tylko dla tests/)
        conf=pathlib.Path(d)/"app.conf"
        conf.write_text("token = '"+("Ab3testEf6h"*3)+"'\n")
        assert scan_secrets.scan(d), "token z 'test' w produkcji wykryty"
        # wzorzec dostawcy wykrywany takze w tests/ (bez wyjatkow)
        conf.unlink()
        (tdir/"fixture.py").write_text("k = 'ghp_"+("A"*36)+"'\n")
        assert scan_secrets.scan(d), "wzorzec dostawcy wykryty"
    # manifest repo: niepusty; pełna weryfikacja na temp korzeniu powyżej
    # (repo może być równolegle edytowane przez inne części poprawek)
    assert verify_release.manifest(key=KEY)["files"]
    test_update_guard(time.time())
    test_verify_release()
    ci=(ROOT/"docs/ci-workflow.yml").read_text()
    assert "permissions:" in ci and "contents: read" in ci
    assert "scan_secrets" in ci and "generate_sbom" in ci
    print("test_cyber4_integrity OK")
if __name__=="__main__": main()
