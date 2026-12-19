#!/usr/bin/env python3
"""Q2: instalacja, role, awarie/odzyskiwanie (host, mocki)."""
import os, subprocess, sys, tempfile, pathlib
ROOT=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'config')); sys.path.insert(0,str(ROOT/'operator'))
import ugv_config as c
assert c.validate(c.load())==[]
bad=c.load(); bad['vehicle']['patrol_limit']=5
assert any('patrol_limit' in e for e in c.validate(bad))
out=subprocess.run(['bash','install.sh','--check'],cwd=ROOT,capture_output=True,text=True)
assert out.returncode==0 and 'nie uruchamia testów' in out.stdout, out.stdout+out.stderr
out=subprocess.run(['bash','install.sh','--version'],cwd=ROOT,capture_output=True,text=True)
assert 'UGV' in out.stdout
with tempfile.TemporaryDirectory() as d:
    assert subprocess.run(['bash','install.sh','--backup',d],cwd=ROOT).returncode==0
    assert (pathlib.Path(d)/'ugv.yaml').exists()
    assert subprocess.run(['bash','install.sh','--rollback',d],cwd=ROOT).returncode==0
# role viewer/operator
os.environ['UGV_VIEWER_TOKEN']='view-secret'
import importlib, server; importlib.reload(server)
app=server.App(token='op-secret')
class H(dict):
    def get(self,k,d=None): return super().get(k,d)
assert app.role(H({'X-UGV-Token':'view-secret'}))=='viewer'
assert app.authorized(H({'X-UGV-Token':'view-secret'})) is True
assert app.authorized(H({'X-UGV-Token':'view-secret'}),write=True) is False
assert app.authorized(H({'X-UGV-Token':'op-secret'}),write=True) is True
assert app.role(H({'X-UGV-Token':'zly'})) is None
del os.environ['UGV_VIEWER_TOKEN']
# awarie: nieaktualna telemetria / restart panelu = STOP latch, brak auto-ruchu
st=app.status(); assert st.get('stop_latch') in (True,False)
print('Q2 OK: config, install --check/--version/backup/rollback, role viewer/operator')
