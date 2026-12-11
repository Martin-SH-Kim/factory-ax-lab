"""
Factory AX Lab V2
Equipment Phase State Machine

Responsibilities
----------------
- Accept Equipment Phase observations.
- Maintain reconstructable runtime working state.
- Create equipment.phase.observed events.
- Create equipment.phase.changed events.
- Validate Event V2 documents.
- Persist events before advancing confirmed runtime state.
- Retain pending transitions across Event Store retries.

Architecture principles
-----------------------
- Persist Fact, Rebuild State.
- Persist Event Before Advancing Confirmed State.
- Event Store is the System of Record for committed event history.
- Runtime state is reconstructable working state.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid7

from models import (
    EquipmentPhaseRuntimeState,
    Observation,
    ObservationQuality,
    PendingTransition,
    RuntimeModelError,
    SourceType,
)

from validate_event import (
    EventValidationError,
    load_json,
    validate_event,
    validate_schema_definition,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EVENT_VERSION = "v2"

EVENT_TYPE_PHASE_OBSERVED = "equipment.phase.observed"
EVENT_TYPE_PHASE_CHANGED = "equipment.phase.changed"

DEFAULT_SCHEMA_PATH = (
    Path(__file__).resolve().parent
    / "schemas"
    / "event_v2.schema.json"
)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class StateMachineError(RuntimeError):
    """
    Base exception for Equipment Phase State Machine errors.
    """


class RuntimeIdentityError(StateMachineError):
    """
    Raised when an observation identity does not match
    an existing runtime-state identity.
    """


class RuntimeEventValidationError(StateMachineError):
    """
    Raised when a generated Event V2 document fails validation.
    """


class EventStoreWriteError(StateMachineError):
    """
    Raised when an Event Store cannot persist an event.
    """


# ---------------------------------------------------------------------------
# Event Store interface
# ---------------------------------------------------------------------------


class EventStore(Protocol):
    """
    Event Store write boundary.

    The state machine depends only on this interface.

    A future SQLite, JSONL, Kafka, PostgreSQL, or other Event Store
    implementation can be connected without changing the state machine.
    """

    def append(self, event: dict[str, Any]) -> None:
        """
        Persist one Event V2 document.

        Requirements
        ------------
        - Must be idempotent by eventId.
        - Repeated append calls with the same eventId must not create
          duplicate committed events.
        - Must raise EventStoreWriteError when the write is not confirmed.
        """


# ---------------------------------------------------------------------------
# Processing result
# ---------------------------------------------------------------------------


class ProcessStatus(str, Enum):
    """
    Result of processing one Observation.
    """

    EVENT_COMMITTED = "EVENT_COMMITTED"
    NO_EVENT = "NO_EVENT"
    IGNORED_QUALITY = "IGNORED_QUALITY"
    IGNORED_OUT_OF_ORDER = "IGNORED_OUT_OF_ORDER"
    STORE_FAILED = "STORE_FAILED"
    BLOCKED_BY_PENDING = "BLOCKED_BY_PENDING"


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """
    Result returned to the caller after processing an Observation.
    """

    status: ProcessStatus
    state_key: tuple[str, str]

    event_type: str | None = None
    event_id: UUID | None = None

    message: str = ""
    event: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Internal pending initial observation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PendingInitialObservation:
    """
    Internal delivery state for equipment.phase.observed.

    PendingTransition represents only equipment.phase.changed.
    Initial observation persistence still needs retry identity,
    so the state machine retains this internal pending model.

    This is delivery state, not Event History and not a new SoR.
    """

    event_id: UUID
    observation: Observation
    event: dict[str, Any]


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------


def to_utc_rfc3339(value: Any) -> str:
    """
    Convert a validated UTC datetime to RFC 3339 with a Z suffix.

    The models already enforce timezone-aware UTC datetime values.
    """

    return value.isoformat(
        timespec="microseconds"
    ).replace(
        "+00:00",
        "Z",
    )


def optional_uuid_to_string(
    value: UUID | None,
) -> str | None:
    """
    Convert an optional UUID to a canonical string.
    """

    if value is None:
        return None

    return str(value)


# ---------------------------------------------------------------------------
# In-memory Event Store
# ---------------------------------------------------------------------------


class InMemoryEventStore:
    """
    Minimal idempotent Event Store implementation for runtime tests.

    This implementation is not intended as the final persistent
    Event Store. It is useful for validating state-machine behavior.
    """

    def __init__(self) -> None:
        self._events: dict[str, dict[str, Any]] = {}

    def append(
        self,
        event: dict[str, Any],
    ) -> None:
        event_id = event.get("eventId")

        if not isinstance(event_id, str):
            raise EventStoreWriteError(
                "Event Store append requires a string eventId."
            )

        existing = self._events.get(event_id)

        if existing is not None:
            if existing != event:
                raise EventStoreWriteError(
                    "The same eventId already exists with "
                    "different event content."
                )

            # Idempotent success.
            return

        self._events[event_id] = event

    def get(
        self,
        event_id: str,
    ) -> dict[str, Any] | None:
        """
        Return one event by eventId.
        """

        return self._events.get(event_id)

    def all_events(self) -> list[dict[str, Any]]:
        """
        Return all committed events in insertion order.
        """

        return list(self._events.values())

    def count(self) -> int:
        """
        Return the number of unique committed events.
        """

        return len(self._events)


# ---------------------------------------------------------------------------
# Equipment Phase State Machine
# ---------------------------------------------------------------------------


class EquipmentPhaseStateMachine:
    """
    Runtime state machine for Equipment Phase observations.

    State lifecycle
    ---------------
    Observation
        -> identity and quality checks
        -> compare with confirmed runtime state
        -> create pending event
        -> validate Event V2
        -> append to Event Store
        -> advance confirmed state only after append succeeds
    """

    def __init__(
        self,
        *,
        event_store: EventStore,
        schema_path: Path | None = None,
    ) -> None:
        self._event_store = event_store

        self._schema_path = (
            schema_path
            if schema_path is not None
            else DEFAULT_SCHEMA_PATH
        )

        self._schema = self._load_schema(
            self._schema_path
        )

        self._states: dict[
            tuple[str, str],
            EquipmentPhaseRuntimeState,
        ] = {}

        self._pending_initial: dict[
            tuple[str, str],
            PendingInitialObservation,
        ] = {}

    # ------------------------------------------------------------------
    # Public state access
    # ------------------------------------------------------------------

    def get_state(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentPhaseRuntimeState | None:
        """
        Return runtime state for one equipment.
        """

        return self._states.get(
            (
                plant_id,
                equipment_id,
            )
        )

    def all_states(
        self,
    ) -> list[EquipmentPhaseRuntimeState]:
        """
        Return all runtime-state objects.
        """

        return list(
            self._states.values()
        )

    def state_count(self) -> int:
        """
        Return the number of managed equipment states.
        """

        return len(self._states)

    # ------------------------------------------------------------------
    # Observation processing
    # ------------------------------------------------------------------

    def process(
        self,
        observation: Observation,
    ) -> ProcessResult:
        """
        Process one Equipment Phase Observation.

        This method performs the complete state-machine flow.
        """

        state = self._get_or_create_state(
            observation
        )

        state_key = state.state_key

        self._validate_observation_identity(
            state=state,
            observation=observation,
        )

        # A non-GOOD observation is evidence about data quality,
        # but cannot advance Equipment Phase state.
        if not observation.is_trusted:
            return ProcessResult(
                status=ProcessStatus.IGNORED_QUALITY,
                state_key=state_key,
                message=(
                    "Observation was ignored because its quality "
                    f"is {observation.quality.value}."
                ),
            )

        # Pending initial observation retries take priority while the
        # runtime state is still uninitialized.
        pending_initial = self._pending_initial.get(
            state_key
        )

        if pending_initial is not None:
            return self._retry_initial_observation(
                state=state,
                observation=observation,
                pending=pending_initial,
            )

        # A changed event that failed to commit must be retried
        # before the state machine accepts a different transition.
        if state.pending_transition is not None:
            return self._retry_pending_transition(
                state=state,
                observation=observation,
            )

        # The first trusted observation creates
        # equipment.phase.observed.
        if not state.initialized:
            return self._handle_initial_observation(
                state=state,
                observation=observation,
            )

        # Older observations must not move current online state
        # backward.
        if state.is_out_of_order(observation):
            return ProcessResult(
                status=ProcessStatus.IGNORED_OUT_OF_ORDER,
                state_key=state_key,
                message=(
                    "Observation was ignored because occurredAt "
                    "is older than the confirmed runtime timeline."
                ),
            )

        # Same Phase: update accepted observation metadata only.
        if observation.phase == state.confirmed_phase:
            state.record_same_phase_observation(
                observation
            )

            return ProcessResult(
                status=ProcessStatus.NO_EVENT,
                state_key=state_key,
                message=(
                    "Observed Phase matches confirmed Phase. "
                    "No Event was created."
                ),
            )

        # Different trusted Phase: create and commit a transition.
        return self._handle_phase_change(
            state=state,
            observation=observation,
        )

    # ------------------------------------------------------------------
    # State initialization
    # ------------------------------------------------------------------

    def _get_or_create_state(
        self,
        observation: Observation,
    ) -> EquipmentPhaseRuntimeState:
        state_key = (
            observation.plant_id,
            observation.equipment_id,
        )

        existing = self._states.get(
            state_key
        )

        if existing is not None:
            return existing

        state = EquipmentPhaseRuntimeState(
            plant_id=observation.plant_id,
            process_id=observation.process_id,
            equipment_id=observation.equipment_id,
        )

        self._states[state_key] = state

        return state

    def _validate_observation_identity(
        self,
        *,
        state: EquipmentPhaseRuntimeState,
        observation: Observation,
    ) -> None:
        if observation.plant_id != state.plant_id:
            raise RuntimeIdentityError(
                "Observation plant_id does not match runtime state."
            )

        if observation.equipment_id != state.equipment_id:
            raise RuntimeIdentityError(
                "Observation equipment_id does not match "
                "runtime state."
            )

        if observation.process_id != state.process_id:
            raise RuntimeIdentityError(
                "Observation process_id does not match runtime state. "
                "Process reassignment must be handled through the "
                "reference-model lifecycle, not silently by the "
                "Equipment Phase State Machine."
            )

    # ------------------------------------------------------------------
    # Initial observation
    # ------------------------------------------------------------------

    def _handle_initial_observation(
        self,
        *,
        state: EquipmentPhaseRuntimeState,
        observation: Observation,
    ) -> ProcessResult:
        event_id = uuid7()

        event = self._build_phase_observed_event(
            event_id=event_id,
            observation=observation,
        )

        pending = PendingInitialObservation(
            event_id=event_id,
            observation=observation,
            event=event,
        )

        self._pending_initial[
            state.state_key
        ] = pending

        return self._commit_initial_observation(
            state=state,
            pending=pending,
        )

    def _retry_initial_observation(
        self,
        *,
        state: EquipmentPhaseRuntimeState,
        observation: Observation,
        pending: PendingInitialObservation,
    ) -> ProcessResult:
        original = pending.observation

        same_observation = (
            observation.plant_id == original.plant_id
            and observation.process_id == original.process_id
            and observation.equipment_id == original.equipment_id
            and observation.phase == original.phase
            and observation.occurred_at == original.occurred_at
        )

        if not same_observation:
            return ProcessResult(
                status=ProcessStatus.BLOCKED_BY_PENDING,
                state_key=state.state_key,
                event_type=EVENT_TYPE_PHASE_OBSERVED,
                event_id=pending.event_id,
                message=(
                    "A different observation cannot replace the "
                    "pending initial observation until its Event "
                    "Store outcome is resolved."
                ),
                event=pending.event,
            )

        return self._commit_initial_observation(
            state=state,
            pending=pending,
        )

    def _commit_initial_observation(
        self,
        *,
        state: EquipmentPhaseRuntimeState,
        pending: PendingInitialObservation,
    ) -> ProcessResult:
        self._validate_generated_event(
            pending.event
        )

        try:
            self._event_store.append(
                pending.event
            )

        except Exception as exc:
            return ProcessResult(
                status=ProcessStatus.STORE_FAILED,
                state_key=state.state_key,
                event_type=EVENT_TYPE_PHASE_OBSERVED,
                event_id=pending.event_id,
                message=(
                    "Event Store write failed. The pending initial "
                    "observation was retained with the same eventId. "
                    f"Cause: {exc}"
                ),
                event=pending.event,
            )

        # Event has been committed. Confirmed runtime state may now
        # advance.
        state.commit_initial_observation(
            observation=pending.observation,
            event_id=pending.event_id,
        )

        del self._pending_initial[
            state.state_key
        ]

        return ProcessResult(
            status=ProcessStatus.EVENT_COMMITTED,
            state_key=state.state_key,
            event_type=EVENT_TYPE_PHASE_OBSERVED,
            event_id=pending.event_id,
            message=(
                "Initial Equipment Phase observation was committed "
                "and runtime state was initialized."
            ),
            event=pending.event,
        )

    # ------------------------------------------------------------------
    # Phase transition
    # ------------------------------------------------------------------

    def _handle_phase_change(
        self,
        *,
        state: EquipmentPhaseRuntimeState,
        observation: Observation,
    ) -> ProcessResult:
        if state.confirmed_phase is None:
            raise StateMachineError(
                "Initialized runtime state has no confirmed Phase."
            )

        transition = PendingTransition(
            event_id=uuid7(),
            plant_id=observation.plant_id,
            process_id=observation.process_id,
            equipment_id=observation.equipment_id,
            previous_phase=state.confirmed_phase,
            current_phase=observation.phase,
            occurred_at=observation.occurred_at,
            observed_at=observation.observed_at,
            source_type=observation.source_type,
            source_id=observation.source_id,
            batch_id=observation.batch_id,
            correlation_id=observation.batch_id,
            causation_id=state.last_event_id,
            reason_type="NORMAL",
            reason_detail="Equipment Phase transition detected",
        )

        state.set_pending_transition(
            transition
        )

        return self._commit_pending_transition(
            state
        )

    def _retry_pending_transition(
        self,
        *,
        state: EquipmentPhaseRuntimeState,
        observation: Observation,
    ) -> ProcessResult:
        pending = state.pending_transition

        if pending is None:
            raise StateMachineError(
                "Pending transition retry was requested "
                "without pending state."
            )

        same_transition = (
            pending.plant_id == observation.plant_id
            and pending.process_id == observation.process_id
            and pending.equipment_id == observation.equipment_id
            and pending.current_phase == observation.phase
            and pending.occurred_at == observation.occurred_at
        )

        if not same_transition:
            return ProcessResult(
                status=ProcessStatus.BLOCKED_BY_PENDING,
                state_key=state.state_key,
                event_type=pending.event_type,
                event_id=pending.event_id,
                message=(
                    "A new observation cannot replace the existing "
                    "pending transition until its Event Store outcome "
                    "is resolved."
                ),
                event=self._build_phase_changed_event(
                    pending
                ),
            )

        return self._commit_pending_transition(
            state
        )

    def _commit_pending_transition(
        self,
        state: EquipmentPhaseRuntimeState,
    ) -> ProcessResult:
        pending = state.pending_transition

        if pending is None:
            raise StateMachineError(
                "No pending transition exists."
            )

        event = self._build_phase_changed_event(
            pending
        )

        try:
            self._validate_generated_event(
                event
            )

        except RuntimeEventValidationError:
            # Generated invalid events must not permanently block
            # the runtime. They represent a code/configuration defect,
            # not a retryable Event Store failure.
            state.clear_pending_transition()
            raise

        try:
            self._event_store.append(
                event
            )

        except Exception as exc:
            # Do not advance confirmed state.
            # Keep the existing PendingTransition and eventId.
            return ProcessResult(
                status=ProcessStatus.STORE_FAILED,
                state_key=state.state_key,
                event_type=pending.event_type,
                event_id=pending.event_id,
                message=(
                    "Event Store write failed. Pending transition "
                    "and eventId were retained for retry. "
                    f"Cause: {exc}"
                ),
                event=event,
            )

        # Only an acknowledged Event Store write permits confirmed
        # runtime state to advance.
        state.commit_pending_transition()

        return ProcessResult(
            status=ProcessStatus.EVENT_COMMITTED,
            state_key=state.state_key,
            event_type=EVENT_TYPE_PHASE_CHANGED,
            event_id=pending.event_id,
            message=(
                "Equipment Phase change Event was committed and "
                "confirmed runtime state was advanced."
            ),
            event=event,
        )

    # ------------------------------------------------------------------
    # Event builders
    # ------------------------------------------------------------------

    def _build_phase_observed_event(
        self,
        *,
        event_id: UUID,
        observation: Observation,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "processId": observation.process_id,
            "equipmentId": observation.equipment_id,
            "currentPhase": observation.phase,
            "batchId": observation.batch_id,
        }

        return {
            "eventId": str(event_id),
            "eventType": EVENT_TYPE_PHASE_OBSERVED,
            "eventVersion": EVENT_VERSION,
            "occurredAt": to_utc_rfc3339(
                observation.occurred_at
            ),
            "observedAt": to_utc_rfc3339(
                observation.observed_at
            ),
            "plantId": observation.plant_id,
            "source": {
                "type": observation.source_type.value,
                "id": observation.source_id,
            },
            "correlationId": observation.batch_id,
            "causationId": None,
            "payload": payload,
        }

    def _build_phase_changed_event(
        self,
        transition: PendingTransition,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "processId": transition.process_id,
            "equipmentId": transition.equipment_id,
            "previousPhase": transition.previous_phase,
            "currentPhase": transition.current_phase,
            "batchId": transition.batch_id,
        }

        if transition.reason_type is not None:
            payload["reason"] = {
                "type": transition.reason_type,
                "detail": transition.reason_detail,
            }

        return {
            "eventId": str(
                transition.event_id
            ),
            "eventType": transition.event_type,
            "eventVersion": transition.event_version,
            "occurredAt": to_utc_rfc3339(
                transition.occurred_at
            ),
            "observedAt": to_utc_rfc3339(
                transition.observed_at
            ),
            "plantId": transition.plant_id,
            "source": {
                "type": transition.source_type.value,
                "id": transition.source_id,
            },
            "correlationId": transition.correlation_id,
            "causationId": optional_uuid_to_string(
                transition.causation_id
            ),
            "payload": payload,
        }

    # ------------------------------------------------------------------
    # Event validation
    # ------------------------------------------------------------------

    def _validate_generated_event(
        self,
        event: dict[str, Any],
    ) -> None:
        schema_errors, business_errors = validate_event(
            event=event,
            schema=self._schema,
        )

        if not schema_errors and not business_errors:
            return

        sections: list[str] = []

        if schema_errors:
            sections.append(
                "Schema validation errors:\n"
                + "\n".join(
                    f"  - {error}"
                    for error in schema_errors
                )
            )

        if business_errors:
            sections.append(
                "Business validation errors:\n"
                + "\n".join(
                    f"  - {error}"
                    for error in business_errors
                )
            )

        raise RuntimeEventValidationError(
            "\n".join(sections)
        )

    # ------------------------------------------------------------------
    # Schema loading
    # ------------------------------------------------------------------

    @staticmethod
    def _load_schema(
        schema_path: Path,
    ) -> dict[str, Any]:
        try:
            schema = load_json(
                schema_path
            )

            validate_schema_definition(
                schema
            )

            return schema

        except (
            FileNotFoundError,
            ValueError,
            EventValidationError,
        ) as exc:
            raise StateMachineError(
                f"Unable to load Event V2 schema: {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# Optional command-line smoke test
# ---------------------------------------------------------------------------


def main() -> int:
    """
    Minimal executable smoke test.

    This verifies:
    1. Initial GOOD observation creates equipment.phase.observed.
    2. Same Phase creates no Event.
    3. Changed Phase creates equipment.phase.changed.
    """

    from datetime import UTC, datetime, timedelta

    event_store = InMemoryEventStore()

    machine = EquipmentPhaseStateMachine(
        event_store=event_store,
    )

    initial_time = datetime.now(
        UTC
    )

    initial_observation = Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase="HEATING",
        occurred_at=initial_time,
        observed_at=initial_time,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )

    result_1 = machine.process(
        initial_observation
    )

    same_time = initial_time + timedelta(
        seconds=1
    )

    same_observation = Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase="HEATING",
        occurred_at=same_time,
        observed_at=same_time,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )

    result_2 = machine.process(
        same_observation
    )

    changed_time = initial_time + timedelta(
        seconds=2
    )

    changed_observation = Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase="FERMENTING",
        occurred_at=changed_time,
        observed_at=changed_time,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )

    result_3 = machine.process(
        changed_observation
    )

    state = machine.get_state(
        plant_id="PLANT-001",
        equipment_id="EQ-301",
    )

    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase State Machine ==="
    )

    print(
        f"INITIAL  = {result_1.status.value}"
    )

    print(
        f"SAME     = {result_2.status.value}"
    )

    print(
        f"CHANGED  = {result_3.status.value}"
    )

    print(
        f"EVENTS   = {event_store.count()}"
    )

    print(
        "PHASE    = "
        f"{state.confirmed_phase if state else '<missing>'}"
    )

    print(
        "PENDING  = "
        f"{state.has_pending_transition if state else '<missing>'}"
    )

    print()

    for event in event_store.all_events():
        print(
            json.dumps(
                event,
                ensure_ascii=False,
                indent=2,
            )
        )

    expected = (
        result_1.status == ProcessStatus.EVENT_COMMITTED
        and result_1.event_type == EVENT_TYPE_PHASE_OBSERVED
        and result_2.status == ProcessStatus.NO_EVENT
        and result_3.status == ProcessStatus.EVENT_COMMITTED
        and result_3.event_type == EVENT_TYPE_PHASE_CHANGED
        and event_store.count() == 2
        and state is not None
        and state.confirmed_phase == "FERMENTING"
        and not state.has_pending_transition
    )

    print()

    if expected:
        print(
            "RESULT   = PASS"
        )

        return 0

    print(
        "RESULT   = FAILED"
    )

    return 1


if __name__ == "__main__":
    raise SystemExit(
        main()
    )