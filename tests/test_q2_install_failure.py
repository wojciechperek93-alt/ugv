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
    # rzeczywiste ścieżki App przez env; pełny restore w test_q_closure.py
    data=pathlib.Path(d)/'data.json'; data.write_text('{"schedules":[],"settings":{}}')
    env={**os.environ,'UGV_OPERATOR_DATA':str(data),
         'UGV_OPERATOR_EVENTS_DB':str(pathlib.Path(d)/'events.db')}
    bak=str(pathlib.Path(d)/'bak')
    assert subprocess.run(['bash','install.sh','--backup',bak],cwd=ROOT,env=env).returncode==0
    assert (pathlib.Path(bak)/'ugv.yaml').exists()
    assert (pathlib.Path(bak)/'data.json').exists()
    data.write_text('{}')
    assert subprocess.run(['bash','install.sh','--rollback',bak],cwd=ROOT,env=env).returncode==0
    assert 'schedules' in data.read_text()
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
# restart panelu REAL = zatrzask STOP, misja zablokowana (E2E w test_q_closure)
from ros_adapter import RosAdapter
class _N:
    def create_publisher(self,*a): return type('P',(),{'publish':lambda s,m:None})()
    def create_subscription(self,*a): pass
with tempfile.TemporaryDirectory() as d:
    app_r=server.App(real=True,adapter=RosAdapter(node=_N(),map_msg_type=object,
                     diag_msg_type=object),token='',
                     data_path=pathlib.Path(d)/'d.json',
                     events_path=pathlib.Path(d)/'e.db')
    assert app_r.status()['stop_latch'] is True
    try:
        app_r.mission('start',[[1,1]]); raise AssertionError('start po restarcie')
    except server.ApiError as e:
        assert e.code==403
print('Q2 OK: config, install --check/--version/backup/rollback, role viewer/operator')
