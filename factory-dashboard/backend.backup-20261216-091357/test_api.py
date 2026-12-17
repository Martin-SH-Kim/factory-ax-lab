import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
import main

@pytest.fixture
def client(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    (config / "plant_registry.json").write_text(json.dumps({"tags": [
        {"tag_id": "T1", "equipment_id": "EQ-101", "process_id": "PROC-101", "plc_id": "PLC-001"},
        {"tag_id": "T2", "equipment_id": "EQ-102", "process_id": "PROC-101", "plc_id": "PLC-001"}
    ]}), encoding="utf-8")
    rt = tmp_path / "rtdb.db"
    with sqlite3.connect(rt) as c:
        c.execute("""CREATE TABLE tag_telemetry_v21(id INTEGER, observation_id TEXT, plant_id TEXT, batch_id TEXT, tag_id TEXT, plc_id TEXT, process_id TEXT, equipment_id TEXT, measurement_type TEXT, value_numeric REAL, value_text TEXT, source_timestamp TEXT, collected_at TEXT, opcua_good INTEGER, status_code_value INTEGER, quality_status TEXT, telemetry_schema_version TEXT)""")
        for i, val in [(1, 10.0), (2, 20.0)]:
            c.execute("INSERT INTO tag_telemetry_v21 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (i, str(i), "PLANT-001", None, "T1", "PLC-001", "PROC-101", "EQ-101", "Temperature", val, None, "2026-12-16T00:00:00Z", "2026-12-16T00:00:00Z", 1, 0, "GOOD", "2.1"))
    ev = tmp_path / "events.db"
    with sqlite3.connect(ev) as c:
        c.execute("CREATE TABLE equipment_phase_events(event_id TEXT,event_type TEXT,event_version TEXT,plant_id TEXT,process_id TEXT,equipment_id TEXT,occurred_at TEXT,observed_at TEXT,committed_at TEXT,batch_id TEXT,event_json TEXT)")
        c.execute("INSERT INTO equipment_phase_events VALUES(?,?,?,?,?,?,?,?,?,?,?)", ("E1", "equipment.phase.changed", "v2", "PLANT-001", "PROC-101", "EQ-101", "2026-12-16", "2026-12-16", "2026-12-16", None, '{"eventId":"E1"}'))
    monkeypatch.setattr(main, "REGISTRY_PATH", config / "plant_registry.json")
    monkeypatch.setattr(main, "RTDB_PATH", rt)
    monkeypatch.setattr(main, "EVENTS_PATH", ev)
    return TestClient(main.app)


def test_overview(client):
    r = client.get("/api/factory/overview")
    assert r.status_code == 200
    assert r.json()["counts"] == {"processes": 1, "equipment": 2, "tags": 2, "plcs": 1}
    assert r.json()["operating_summary"] is None


def test_equipment(client):
    assert client.get("/api/equipment").json()["count"] == 2


def test_latest(client):
    data = client.get("/api/telemetry/latest").json()
    assert data["count"] == 1
    assert data["items"][0]["value_numeric"] == 20.0


def test_events(client):
    data = client.get("/api/events/recent").json()
    assert data["items"][0]["event"]["eventId"] == "E1"


def test_limits(client):
    assert client.get("/api/events/recent?limit=9999").status_code == 422
    assert client.get("/api/telemetry/latest?limit=0").status_code == 422
