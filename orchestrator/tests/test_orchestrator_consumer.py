import importlib.util
import sys
import types
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from uuid import UUID
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'adapters'))

# Isolated contract double. Real deployment imports event-runtime/consumer_contracts.py.
contracts = types.ModuleType('consumer_contracts')
class ConsumerStatus(str, Enum):
    SUCCESS='SUCCESS'
    ALREADY_APPLIED='ALREADY_APPLIED'
    SKIPPED='SKIPPED'
    RETRYABLE_FAILURE='RETRYABLE_FAILURE'
    PERMANENT_FAILURE='PERMANENT_FAILURE'
@dataclass(frozen=True)
class ConsumerResult:
    consumer_id: str
    event_id: UUID
    status: ConsumerStatus
    detail: str = ''
    error_code: str | None = None
contracts.ConsumerStatus=ConsumerStatus
contracts.ConsumerResult=ConsumerResult
sys.modules['consumer_contracts']=contracts
from orchestrator_consumer import OrchestratorConsumer
from eventstore_hash_reader import VerifiedEventEvidence, EventNotFound, EventMismatch

ID='01a2772e-8632-719d-91ed-bfb33e926220'
EVENT={'eventId':ID,'eventType':'equipment.phase.changed','eventVersion':'v2',
       'payload':{'equipmentId':'EQ-101','currentPhase':'RAMPING','previousPhase':'STABLE'}}
class Reader:
    def read(self, event_id, *, delivered_event):
        assert str(event_id)==ID and delivered_event==EVENT
        return VerifiedEventEvidence(ID,'a'*64,dict(EVENT))
class Repo:
    def __init__(self):self.calls=[];self.error=None;self.outcome='ACCEPTED'
    def accept(self,*args):
        self.calls.append(args)
        if self.error:raise self.error
        return self.outcome,'instance-1'

def test_accept_after_evidence():
    repo=Repo();result=OrchestratorConsumer(repository=repo,hash_reader=Reader()).consume(EVENT)
    assert result.status==ConsumerStatus.SUCCESS and result.consumer_id=='factory-orchestrator'
    assert repo.calls==[('equipment-phase-observation','1.0.0',ID,'equipment.phase.changed','a'*64,'EQ-101')]

def test_duplicate():
    repo=Repo();repo.outcome='ALREADY_ACCEPTED'
    assert OrchestratorConsumer(repository=repo,hash_reader=Reader()).consume(EVENT).status==ConsumerStatus.ALREADY_APPLIED

def test_skip():
    repo=Repo();event={**EVENT,'eventType':'equipment.phase.observed'}
    assert OrchestratorConsumer(repository=repo,hash_reader=Reader()).consume(event).status==ConsumerStatus.SKIPPED
    assert not repo.calls

def test_invalid_payload():
    repo=Repo()
    assert OrchestratorConsumer(repository=repo,hash_reader=Reader()).consume({**EVENT,'payload':{}}).status==ConsumerStatus.PERMANENT_FAILURE
    assert not repo.calls

def test_evidence_missing():
    class Missing:
        def read(self,*args,**kwargs):raise EventNotFound('missing')
    repo=Repo();r=OrchestratorConsumer(repository=repo,hash_reader=Missing()).consume(EVENT)
    assert r.status==ConsumerStatus.RETRYABLE_FAILURE and not repo.calls

def test_evidence_mismatch():
    class Bad:
        def read(self,*args,**kwargs):raise EventMismatch('different')
    assert OrchestratorConsumer(repository=Repo(),hash_reader=Bad()).consume(EVENT).status==ConsumerStatus.PERMANENT_FAILURE

def test_store_error_no_ack():
    repo=Repo();repo.error=RuntimeError('disk failed')
    assert OrchestratorConsumer(repository=repo,hash_reader=Reader()).consume(EVENT).status==ConsumerStatus.RETRYABLE_FAILURE

def test_malformed_id_raises():
    with pytest.raises(ValueError):OrchestratorConsumer(repository=Repo(),hash_reader=Reader()).consume({**EVENT,'eventId':'bad'})
