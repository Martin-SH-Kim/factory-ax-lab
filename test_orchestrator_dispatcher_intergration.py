"""Phase 5.5 isolated integration: real Dispatcher + SQLite stores + Consumer.
All databases are created inside pytest tmp_path. Never touches project data/.
"""
from __future__ import annotations
import sys
from pathlib import Path
from uuid import UUID
import pytest

ROOT = Path(__file__).resolve().parent
for folder in (ROOT / 'event-runtime', ROOT / 'orchestrator' / 'store',
               ROOT / 'orchestrator' / 'adapters'):
    if not folder.is_dir():
        raise RuntimeError(f'Missing project component: {folder}')
    sys.path.insert(0, str(folder))

from consumer_contracts import ConsumerResult, ConsumerStatus
from event_dispatcher import EquipmentPhaseEventDispatcher, DispatchStopReason
from sqlite_event_store import SQLiteEquipmentPhaseEventStore
from sqlite_checkpoint_store import SQLiteConsumerCheckpointStore
from workflow_repository import WorkflowRepository
from eventstore_hash_reader import EventStoreHashReader
from orchestrator_consumer import OrchestratorConsumer

STREAM = 'equipment-phase-events'
DEF = {'trigger_event_type': 'equipment.phase.changed', 'steps': [
    {'step_id': 'validate-trigger', 'activity_type': 'ValidateTrigger'},
    {'step_id': 'resolve-equipment', 'activity_type': 'ResolveEquipment'},
    {'step_id': 'read-aas-state', 'activity_type': 'ReadAASState'},
    {'step_id': 'evaluate-observation', 'activity_type': 'EvaluateObservation'},
    {'step_id': 'persist-result', 'activity_type': 'PersistResult'},
]}


def event(n=1, kind='equipment.phase.changed'):
    return {
        'eventId': str(UUID(f'019b1f68-7f00-7000-8000-{n:012d}')),
        'eventType': kind,
        'eventVersion': 'v2',
        'occurredAt': f'2026-12-15T00:00:{n:02d}.000000Z',
        'observedAt': f'2026-12-15T00:00:{n:02d}.100000Z',
        'plantId': 'PLANT-001',
        'source': {'type': 'SIMULATOR', 'id': 'isolated-integration-test'},
        'correlationId': 'TEST-BATCH-001',
        'causationId': None,
        'payload': {'processId': 'PROC-101', 'equipmentId': 'EQ-101',
                    'previousPhase': 'STABLE', 'currentPhase': 'RAMPING',
                    'batchId': 'TEST-BATCH-001'},
    }


@pytest.fixture
def system(tmp_path):
    event_db = tmp_path / 'events.db'
    checkpoint_db = tmp_path / 'checkpoints.db'
    workflow_db = tmp_path / 'workflow.db'
    es = SQLiteEquipmentPhaseEventStore(event_db)
    cps = SQLiteConsumerCheckpointStore(checkpoint_db)
    repo = WorkflowRepository(workflow_db)
    repo.initialize()
    repo.register_definition('equipment-phase-observation', '1.0.0', DEF)
    consumer = OrchestratorConsumer(repository=repo, hash_reader=EventStoreHashReader(event_db))
    dispatcher = EquipmentPhaseEventDispatcher(stream_id=STREAM, checkpoint_store=cps)
    yield es, cps, repo, consumer, dispatcher
    es.close()
    cps.close()


def cp(cps, consumer='factory-orchestrator'):
    return cps.get(consumer_id=consumer, stream_id=STREAM)


def instances(repo):
    with repo.connect() as conn:
        return conn.execute('SELECT count(*) FROM workflow_instances').fetchone()[0]


def test_commit_before_checkpoint_and_replay(system):
    es, cps, repo, consumer, dispatcher = system
    e = event()
    es.append(e)
    first = dispatcher.dispatch(consumer=consumer, events=[e])
    assert not first.stopped and first.events_succeeded == 1
    assert cp(cps) is not None and str(cp(cps).last_event_id) == e['eventId']
    assert instances(repo) == 1
    with repo.connect() as conn:
        instance_id = conn.execute('SELECT workflow_instance_id FROM workflow_instances').fetchone()[0]
    assert len(repo.steps(instance_id)) == 5
    second = dispatcher.dispatch(consumer=consumer, events=[e])
    assert second.events_attempted == 0 and instances(repo) == 1


class FailOnceCheckpoint:
    def __init__(self, delegate):
        self.delegate = delegate
        self.fail = True
    def get(self, **kwargs):
        return self.delegate.get(**kwargs)
    def advance(self, **kwargs):
        if self.fail:
            self.fail = False
            raise RuntimeError('injected checkpoint failure')
        return self.delegate.advance(**kwargs)


def test_checkpoint_failure_then_redelivery(system):
    es, cps, repo, consumer, _ = system
    e = event()
    es.append(e)
    fault = FailOnceCheckpoint(cps)
    dispatcher = EquipmentPhaseEventDispatcher(stream_id=STREAM, checkpoint_store=fault)
    first = dispatcher.dispatch(consumer=consumer, events=[e])
    assert first.stopped and first.stop_reason == DispatchStopReason.CHECKPOINT_FAILURE
    assert cp(cps) is None and instances(repo) == 1
    assert consumer.consume(e).status is ConsumerStatus.ALREADY_APPLIED
    second = dispatcher.dispatch(consumer=consumer, events=[e])
    assert not second.stopped and second.events_succeeded == 1
    assert cp(cps) is not None and instances(repo) == 1


def test_store_failure_does_not_advance_checkpoint(system):
    es, cps, repo, consumer, dispatcher = system
    e = event()
    es.append(e)
    class FailingRepo:
        def accept(self, *args):
            raise OSError('injected workflow write failure')
    bad = OrchestratorConsumer(repository=FailingRepo(),
                               hash_reader=EventStoreHashReader(es.database_path))
    result = dispatcher.dispatch(consumer=bad, events=[e])
    assert result.stopped and result.stop_reason == DispatchStopReason.RETRYABLE_FAILURE
    assert cp(cps) is None and instances(repo) == 0


def test_independent_consumer_checkpoints(system):
    es, cps, repo, consumer, dispatcher = system
    e = event()
    es.append(e)
    class OtherConsumer:
        @property
        def consumer_id(self): return 'aas-phase-projector'
        def consume(self, item):
            return ConsumerResult(consumer_id=self.consumer_id,
                                  event_id=UUID(item['eventId']), status=ConsumerStatus.SKIPPED)
    assert not dispatcher.dispatch(consumer=OtherConsumer(), events=[e]).stopped
    assert cp(cps, 'aas-phase-projector') is not None and cp(cps) is None
    assert not dispatcher.dispatch(consumer=consumer, events=[e]).stopped
    assert cp(cps, 'aas-phase-projector').version == 1
    assert cp(cps).version == 1
    assert instances(repo) == 1


def test_skip_unrelated_event(system):
    es, cps, repo, consumer, dispatcher = system
    e = event(kind='equipment.phase.observed')
    es.append(e)
    result = dispatcher.dispatch(consumer=consumer, events=[e])
    assert not result.stopped and cp(cps) is not None and instances(repo) == 0
