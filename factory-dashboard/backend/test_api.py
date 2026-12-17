import json
import sqlite3
from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
import main
import historian_reader

@pytest.fixture
def client(tmp_path,monkeypatch):
    reg=tmp_path/'registry.json'
    reg.write_text(json.dumps({'tags':[{'tag_id':'TAG-00001','equipment_id':'EQ-101','process_id':'PROC-101','plc_id':'PLC-001'}],
       'equipment':[{'equipment_id':'EQ-101','process_id':'PROC-101'}],'processes':[{'process_id':'PROC-101'}]}))
    db=tmp_path/'rt.db'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE tag_telemetry_v21(id INTEGER,observation_id TEXT,plant_id TEXT,batch_id TEXT,tag_id TEXT,plc_id TEXT,process_id TEXT,equipment_id TEXT,measurement_type TEXT,value_numeric REAL,value_text TEXT,source_timestamp TEXT,collected_at TEXT,opcua_good INTEGER,status_code_value INTEGER,quality_status TEXT,telemetry_schema_version TEXT)')
        c.execute('INSERT INTO tag_telemetry_v21 VALUES(1,"O1","PLANT-001",NULL,"TAG-00001","PLC-001","PROC-101","EQ-101","Temperature",35.35,NULL,"2026-12-16","2026-12-16",1,0,"GOOD","2.1")')
    ev=tmp_path/'events.db'
    with sqlite3.connect(ev) as c:
        c.execute('CREATE TABLE equipment_phase_events(event_id TEXT,event_type TEXT,event_version TEXT,plant_id TEXT,process_id TEXT,equipment_id TEXT,occurred_at TEXT,observed_at TEXT,committed_at TEXT,batch_id TEXT,event_json TEXT)')
        c.execute('INSERT INTO equipment_phase_events VALUES("E1","equipment.phase.changed","v2","PLANT-001","PROC-101","EQ-101","2026","2026","2026",NULL,"{}")')
    monkeypatch.setattr(main,'REGISTRY',reg);monkeypatch.setattr(main,'RTDB',db);monkeypatch.setattr(main,'EVENTS',ev)
    return TestClient(main.app)

def test_legacy(client):
    assert client.get('/api/health').status_code==200
    assert client.get('/api/factory/overview').json()['counts']['equipment']==1
    assert client.get('/api/equipment').json()['count']==1
    assert client.get('/api/telemetry/latest').json()['count']==1
    assert client.get('/api/events/recent').json()['count']==1

def test_trend_contract(client,monkeypatch):
    monkeypatch.setattr(main,'trend',lambda eid,tag,ran,lim:{'status':'OK','equipment_id':eid,'tag_id':tag,'points':[],'count':0})
    r=client.get('/api/historian/trend?equipment_id=EQ-101&tag_id=TAG-00001&range=1h')
    assert r.status_code==200 and r.json()['status']=='OK'

def test_unregistered_and_limits(client):
    assert client.get('/api/historian/trend?equipment_id=EQ-101&tag_id=INVALID').status_code==404
    assert client.get('/api/historian/trend?equipment_id=EQ-101&tag_id=TAG-00001&range=100d').status_code==422
    assert client.get('/api/historian/trend?equipment_id=EQ-101&tag_id=TAG-00001&limit=10000').status_code==422

def test_missing_credentials(client,monkeypatch):
    monkeypatch.delenv('INFLUX_DATABASE_V2',raising=False)
    monkeypatch.delenv('INFLUXDB3_AUTH_TOKEN',raising=False)
    r=client.get('/api/historian/trend?equipment_id=EQ-101&tag_id=TAG-00001')
    assert r.status_code==503 and r.json()['detail']['status']=='NOT_CONFIGURED'

def test_reader_sql_and_points(monkeypatch):
    monkeypatch.setenv('INFLUX_DATABASE_V2','factory_ax')
    monkeypatch.setenv('INFLUXDB3_AUTH_TOKEN','TEST_ONLY')
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self,n):return json.dumps([{'time':'2026-12-16T00:40:05','value_numeric':35.83,'measurement_type':'Temperature','quality_status':'GOOD'}, {'time':'2026-12-16T00:40:02','value_numeric':35.35,'measurement_type':'Temperature','quality_status':'GOOD'}]).encode()
    def fake(req,timeout):
        body=json.loads(req.data)
        assert 'SELECT time' in body['q'] and 'ORDER BY time DESC LIMIT 300' in body['q']
        assert req.get_header('Authorization')=='Bearer TEST_ONLY'
        return Response()
    monkeypatch.setattr(historian_reader,'urlopen',fake)
    out=historian_reader.trend('EQ-101','TAG-00001')
    assert out['count']==2 and out['points'][0]['value_numeric']==35.35

def test_aas_routes(client,monkeypatch):
    monkeypatch.setattr(main,'read_all',lambda ids:{'total':len(ids),'successful':len(ids),'items':[]})
    monkeypatch.setattr(main,'read_phase',lambda eid:{'equipment_id':eid,'status':'OK'})
    assert client.get('/api/aas/equipment/phases').json()['total']==1
    assert client.get('/api/aas/equipment/EQ-101/phase').json()['status']=='OK'
