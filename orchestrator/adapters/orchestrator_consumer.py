"""Phase 5.5: Dispatcher-facing, intake-only Orchestrator Consumer.

Requires event-runtime/ on sys.path so that the *existing* ConsumerResult and
ConsumerStatus classes are used. No Dispatcher, EventStore, or Engine edits.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from consumer_contracts import ConsumerResult, ConsumerStatus
from eventstore_hash_reader import (
    EventStoreHashReader, EventNotFound, EventStoreUnavailable,
    EventIntegrityError, EventMismatch,
)

CONSUMER_ID = 'factory-orchestrator'
WORKFLOW_ID = 'equipment-phase-observation'
WORKFLOW_VERSION = '1.0.0'
TRIGGER_TYPE = 'equipment.phase.changed'


class OrchestratorConsumer:
    """Synchronous EventConsumer: durable intake only, never execute Workflow.

    The Repository must already have the versioned definition registered.
    The caller must initialize the Workflow Store separately before dispatch.
    """

    def __init__(self, *, repository: Any, hash_reader: EventStoreHashReader,
                 consumer_id: str = CONSUMER_ID):
        if not isinstance(consumer_id, str) or not consumer_id.strip():
            raise ValueError('consumer_id is required')
        self._consumer_id = consumer_id.strip()
        self.repository = repository
        self.hash_reader = hash_reader

    @property
    def consumer_id(self) -> str:
        return self._consumer_id

    def _result(self, event_id: UUID, status: ConsumerStatus, detail: str,
                error_code: str | None = None) -> ConsumerResult:
        return ConsumerResult(consumer_id=self.consumer_id, event_id=event_id,
                              status=status, detail=detail, error_code=error_code)

    def consume(self, event: dict[str, Any]) -> ConsumerResult:
        if not isinstance(event, dict):
            raise ValueError('Event must be a mapping')
        # A malformed ID cannot be represented as ConsumerResult; fail closed.
        event_id = UUID(str(event.get('eventId')))
        kind = event.get('eventType')
        if kind != TRIGGER_TYPE:
            if not isinstance(kind, str) or not kind.strip():
                return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                    'Missing eventType', 'INVALID_EVENT_TYPE')
            return self._result(event_id, ConsumerStatus.SKIPPED,
                                'Event type outside Orchestrator trigger policy')
        if event.get('eventVersion') != 'v2':
            return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                'Unsupported Event version', 'INVALID_EVENT_VERSION')
        payload = event.get('payload')
        if not isinstance(payload, dict):
            return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                'Missing Event payload', 'INVALID_EVENT_PAYLOAD')
        equipment_id = payload.get('equipmentId')
        if not isinstance(equipment_id, str) or not equipment_id.strip():
            return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                'Missing equipmentId', 'INVALID_EQUIPMENT_ID')
        if not isinstance(payload.get('currentPhase'), str) or not payload['currentPhase'].strip():
            return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                'Missing currentPhase', 'INVALID_CURRENT_PHASE')
        if not isinstance(payload.get('previousPhase'), str) or not payload['previousPhase'].strip():
            return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                'Missing previousPhase', 'INVALID_PREVIOUS_PHASE')

        try:
            evidence = self.hash_reader.read(event_id, delivered_event=event)
        except (EventNotFound, EventStoreUnavailable) as exc:
            return self._result(event_id, ConsumerStatus.RETRYABLE_FAILURE,
                                type(exc).__name__, 'EVENT_EVIDENCE_UNAVAILABLE')
        except (EventIntegrityError, EventMismatch) as exc:
            return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                type(exc).__name__, 'EVENT_EVIDENCE_INVALID')
        except Exception:
            # Unknown reader failures cannot authorize checkpoint advancement.
            return self._result(event_id, ConsumerStatus.RETRYABLE_FAILURE,
                                'Unexpected evidence reader failure', 'EVIDENCE_READER_EXCEPTION')

        try:
            outcome, instance_id = self.repository.accept(
                WORKFLOW_ID, WORKFLOW_VERSION, evidence.event_id,
                kind, evidence.content_hash, equipment_id.strip(),
            )
        except Exception as exc:
            # Classify by contract exception name to avoid importing store modules
            # across package boundaries. Unexpected errors always fail closed.
            if type(exc).__name__ == 'ConflictError':
                return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                    'Workflow idempotency conflict', 'WORKFLOW_CONFLICT')
            if type(exc).__name__ == 'ContractError':
                return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                                    'Workflow intake contract failure', 'WORKFLOW_CONTRACT_ERROR')
            return self._result(event_id, ConsumerStatus.RETRYABLE_FAILURE,
                                'Workflow Store commit not confirmed', 'WORKFLOW_STORE_FAILURE')

        if outcome == 'ACCEPTED':
            return self._result(event_id, ConsumerStatus.SUCCESS,
                                f'Workflow intake committed: {instance_id}')
        if outcome == 'ALREADY_ACCEPTED':
            return self._result(event_id, ConsumerStatus.ALREADY_APPLIED,
                                f'Workflow intake already committed: {instance_id}')
        return self._result(event_id, ConsumerStatus.PERMANENT_FAILURE,
                            'Unexpected Workflow Repository outcome', 'INVALID_INTAKE_RESULT')
