"""Phase 5.6: real process-crash and SQLite recovery E2E.

All writes target pytest tmp_path. No live EventStore, checkpoint, AAS or
production Workflow database is opened. The child process intentionally exits
abruptly using os._exit(23) after a durable RUNNING attempt is recorded.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
for relative in ('orchestrator', 'orchestrator/store', 'orchestrator/engine', 'orchestrator/activities'):
    path = ROOT / relative
    if not path.is_dir():
        raise RuntimeError(f'Required project directory missing: {path}')
    sys.path.insert(0, str(path))

from workflow_repository import WorkflowRepository, StaleOwnerError, ConflictError
from workflow_engine import WorkflowEngine
from observation import ObservationPorts

WORKFLOW_ID = 'equipment-phase-observation'
WORKFLOW_VERSION = '1.0.0'
EVENT_ID = '019b1f68-7f00-7000-8000-000000000901'
EVENT = {'event_id': EVENT_ID, 'event_type': 'equipment.phase.changed',
         'equipment_id': 'EQ-101', 'current_phase': 'RAMPING'}
DEFINITION = {'trigger_event_type': 'equipment.phase.changed', 'steps': [
    {'step_id': 'validate', 'activity_type': 'ValidateTrigger'},
    {'step_id': 'resolve', 'activity_type': 'ResolveEquipment'},
    {'step_id': 'read', 'activity_type': 'ReadAASState'},
    {'step_id': 'evaluate', 'activity_type': 'EvaluateObservation'},
    {'step_id': 'persist', 'activity_type': 'PersistResult'},
]}


def setup(tmp_path):
    path = tmp_path / 'workflow-recovery.db'
    repo = WorkflowRepository(path)
    repo.initialize()
    repo.register_definition(WORKFLOW_ID, WORKFLOW_VERSION, DEFINITION)
    outcome, iid = repo.accept(WORKFLOW_ID, WORKFLOW_VERSION, EVENT_ID,
                               EVENT['event_type'], 'a' * 64, 'EQ-101')
    assert outcome == 'ACCEPTED'
    return path, repo, iid


def crash_child(path, iid):
    """A separate interpreter commits one step, starts another, then dies."""
    script = r'''
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[3])))
from workflow_repository import WorkflowRepository
repo = WorkflowRepository(sys.argv[1])
iid = sys.argv[2]
generation = repo.claim(iid, 'crashed-worker', lease_seconds=30)
first = repo.start_step(iid, 'validate', 'crashed-worker', generation)
repo.finish_step(iid, 'validate', first, 'crashed-worker', generation,
                 result={'valid': True, 'equipment_id': 'EQ-101'})
repo.start_step(iid, 'resolve', 'crashed-worker', generation)
os._exit(23)
'''
    completed = subprocess.run([sys.executable, '-c', script, str(path), iid,
                                str(ROOT / 'orchestrator/store')],
                               cwd=ROOT, capture_output=True, text=True, timeout=20,
                               check=False)
    assert completed.returncode == 23, (
        f'Child did not reach intentional crash: rc={completed.returncode}\n'
        f'stdout={completed.stdout}\nstderr={completed.stderr}')


def expire_lease_for_test(repo, iid):
    """Simulate elapsed time without sleeping or altering production clocks."""
    with repo.tx() as conn:
        conn.execute('UPDATE workflow_instances SET lease_expires_at=? '
                     'WHERE workflow_instance_id=?',
                     ('2000-01-01T00:00:00.000000Z', iid))


def ports():
    return ObservationPorts(
        resolve_equipment=lambda eid: {'equipment_id': eid},
        read_aas_state=lambda eid: {
            'status': 'OK', 'current_phase': 'RAMPING', 'phase_event_id': EVENT_ID},
    )


def get_attempts(repo, iid, step):
    return repo.attempts(iid, step)


def test_crash_recovery_to_completion(tmp_path):
    path, repo, iid = setup(tmp_path)
    crash_child(path, iid)
    assert repo.get(iid)['execution_status'] == 'RUNNING'
    assert repo.steps(iid)[0]['execution_status'] == 'SUCCEEDED'
    assert repo.steps(iid)[1]['execution_status'] == 'RUNNING'
    assert len(get_attempts(repo, iid, 'validate')) == 1
    stale_generation = repo.get(iid)['execution_generation']
    expire_lease_for_test(repo, iid)

    # Simulate a restarted process by creating a fresh Repository object.
    restarted = WorkflowRepository(path)
    restarted.initialize()
    engine = WorkflowEngine(restarted, ports(), owner_id='restarted-worker')
    assert engine.recover() == [iid]
    assert engine.recover() == []  # recovery is idempotent
    assert restarted.get(iid)['execution_status'] == 'WAITING_RETRY'
    assert restarted.get(iid)['execution_generation'] > stale_generation
    assert get_attempts(restarted, iid, 'resolve')[0]['execution_status'] == 'INTERRUPTED'
    with pytest.raises(StaleOwnerError):
        restarted.renew(iid, 'crashed-worker', stale_generation)

    outcome = engine.run_one(iid, EVENT)
    assert outcome.status == 'COMPLETED'
    assert outcome.steps_executed == 4
    assert restarted.get(iid)['observation_result'] == 'MATCHED'
    assert len(get_attempts(restarted, iid, 'validate')) == 1
    assert len(get_attempts(restarted, iid, 'resolve')) == 2
    assert [s['execution_status'] for s in restarted.steps(iid)] == ['SUCCEEDED'] * 5
    assert [t['to_status'] for t in restarted.transitions(iid)] == [
        'PENDING', 'RUNNING', 'WAITING_RETRY', 'RUNNING', 'COMPLETED']
    assert engine.run_one(iid, EVENT).steps_executed == 0
    with restarted.connect() as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []


def test_not_expired_is_not_recovered(tmp_path):
    path, repo, iid = setup(tmp_path)
    crash_child(path, iid)
    assert repo.recover_expired() == []
    assert repo.get(iid)['execution_status'] == 'RUNNING'
    with pytest.raises(ConflictError):
        repo.claim(iid, 'another-worker')


def test_exhausted_attempt_crash_terminates(tmp_path):
    path, repo, iid = setup(tmp_path)
    generation = repo.claim(iid, 'worker')
    for number in range(2):
        attempt = repo.start_step(iid, 'validate', 'worker', generation)
        assert repo.finish_step(iid, 'validate', attempt, 'worker', generation,
                                error_code='TEMPORARY', retryable=True,
                                retry_seconds=0) == 'WAITING_RETRY'
        generation = repo.claim(iid, 'worker')
    repo.start_step(iid, 'validate', 'worker', generation)
    expire_lease_for_test(repo, iid)
    assert repo.recover_expired() == [iid]
    assert repo.get(iid)['execution_status'] == 'FAILED'
    assert len(get_attempts(repo, iid, 'validate')) == 3
    assert get_attempts(repo, iid, 'validate')[-1]['execution_status'] == 'INTERRUPTED'
    assert repo.due() == []
    assert WorkflowEngine(repo, ports()).run_one(iid, EVENT).status == 'FAILED'


def test_recovery_keeps_workflow_identity_and_definition(tmp_path):
    path, repo, iid = setup(tmp_path)
    crash_child(path, iid)
    expire_lease_for_test(repo, iid)
    restarted = WorkflowRepository(path)
    restarted.recover_expired()
    status, duplicate_id = restarted.accept(WORKFLOW_ID, WORKFLOW_VERSION,
        EVENT_ID, EVENT['event_type'], 'a' * 64, 'EQ-101')
    assert (status, duplicate_id) == ('ALREADY_ACCEPTED', iid)
    with restarted.connect() as conn:
        assert conn.execute('SELECT count(*) FROM workflow_instances').fetchone()[0] == 1
        assert conn.execute('SELECT count(*) FROM workflow_definitions').fetchone()[0] == 1
