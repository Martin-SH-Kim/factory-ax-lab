import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from uuid import UUID
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'adapters'))
from eventstore_hash_reader import (EventStoreHashReader, EventNotFound,
    EventIntegrityError, EventMismatch, EventStoreUnavailable)

EID = '01a2772e-8632-719d-91ed-bfb33e926220'
EVENT = {'eventId': EID, 'eventType': 'equipment.phase.changed', 'eventVersion': 'v2',
         'payload': {'equipmentId': 'EQ-101', 'currentPhase': 'RAMPING'}}

@pytest.fixture
def stored(tmp_path):
    path = tmp_path / 'equipment_phase_events.db'
    raw = json.dumps(EVENT, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE equipment_phase_events(event_id TEXT PRIMARY KEY, content_hash TEXT, event_json TEXT)')
        conn.execute('INSERT INTO equipment_phase_events VALUES(?,?,?)', (EID, digest, raw))
    return path, raw, digest

def test_verified_evidence(stored):
    path, _, digest = stored
    result = EventStoreHashReader(path).read(EID, delivered_event=EVENT)
    assert result.content_hash == digest and result.event == EVENT

def test_missing_event(stored):
    with pytest.raises(EventNotFound):
        EventStoreHashReader(stored[0]).read('01a2772e-8632-719d-91ed-bfb33e926221')

def test_missing_database(tmp_path):
    with pytest.raises(EventStoreUnavailable):
        EventStoreHashReader(tmp_path / 'missing.db').read(EID)
    assert not (tmp_path / 'missing.db').exists()

def test_corrupt_hash(stored):
    with sqlite3.connect(stored[0]) as conn:
        conn.execute('UPDATE equipment_phase_events SET content_hash=?', ('0' * 64,))
    with pytest.raises(EventIntegrityError):
        EventStoreHashReader(stored[0]).read(EID)

def test_corrupt_json(stored):
    raw = '{broken json'
    with sqlite3.connect(stored[0]) as conn:
        conn.execute('UPDATE equipment_phase_events SET event_json=?,content_hash=?',
                     (raw, hashlib.sha256(raw.encode()).hexdigest()))
    with pytest.raises(EventIntegrityError):
        EventStoreHashReader(stored[0]).read(EID)

def test_delivered_mismatch(stored):
    changed = {**EVENT, 'payload': {**EVENT['payload'], 'currentPhase': 'STABLE'}}
    with pytest.raises(EventMismatch):
        EventStoreHashReader(stored[0]).read(EID, delivered_event=changed)

def test_key_order_does_not_change_semantic_comparison(stored):
    reordered = dict(reversed(list(EVENT.items())))
    assert EventStoreHashReader(stored[0]).read(EID, delivered_event=reordered).event == EVENT

def test_read_does_not_mutate_database(stored):
    path, raw, digest = stored
    EventStoreHashReader(path).read(UUID(EID), delivered_event=EVENT)
    with sqlite3.connect(path) as conn:
        row = conn.execute('SELECT content_hash,event_json FROM equipment_phase_events WHERE event_id=?',(EID,)).fetchone()
    assert row == (digest, raw)
