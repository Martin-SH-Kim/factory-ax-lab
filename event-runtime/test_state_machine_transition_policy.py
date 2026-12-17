from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from models import (
    Observation,
    ObservationQuality,
    SourceType,
)

from state_machine import (
    EVENT_TYPE_PHASE_CHANGED,
    EVENT_TYPE_PHASE_OBSERVED,
    EVENT_TYPE_PHASE_TRANSITION_REJECTED,
    EquipmentPhaseStateMachine,
    InMemoryEventStore,
    ProcessStatus,
)

from transition_policy import (
    TransitionDecision,
    TransitionPolicyEvaluator,
    compile_transition_policy_set,
)


PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

BATCH_ID = "BATCH-POLICY-TEST-001"

BASE_TIME = datetime(
    2026,
    12,
    15,
    0,
    0,
    0,
    tzinfo=UTC,
)


def build_policy_document() -> dict[str, Any]:
    """
    Build a deterministic Policy document for State Machine
    integration tests.

    Rules
    -----
    INACTIVE -> STARTING : ALLOW
    STARTING -> RAMPING  : ALLOW
    RAMPING  -> STABLE   : ALLOW
    STABLE   -> RAMPING  : WARN

    All other known Phase combinations use the default DENY.
    Unknown Phases also use DENY.
    """

    return {
        "schema_version": "1.0.0",
        "policy_set_id": "TEST-POLICY-SET",
        "plant_id": PLANT_ID,
        "defaults": {
            "undefined_transition": "DENY",
            "same_phase": "NO_EVENT",
            "unknown_phase": "DENY",
        },
        "policies": [
            {
                "policy_id": "TEST-STANDARD",
                "version": "1.0.0",
                "allowed_phases": [
                    "INACTIVE",
                    "STARTING",
                    "RAMPING",
                    "STABLE",
                    "STOPPING",
                ],
                "transitions": [
                    {
                        "from": "INACTIVE",
                        "to": "STARTING",
                        "decision": "ALLOW",
                        "reason_code": "NORMAL_START",
                    },
                    {
                        "from": "STARTING",
                        "to": "RAMPING",
                        "decision": "ALLOW",
                        "reason_code": "START_COMPLETED",
                    },
                    {
                        "from": "RAMPING",
                        "to": "STABLE",
                        "decision": "ALLOW",
                        "reason_code": "TARGET_REACHED",
                    },
                    {
                        "from": "STABLE",
                        "to": "RAMPING",
                        "decision": "WARN",
                        "reason_code": "PROCESS_READJUSTMENT",
                    },
                ],
            }
        ],
        "assignments": [
            {
                "equipment_id": EQUIPMENT_ID,
                "policy_id": "TEST-STANDARD",
            }
        ],
    }


def build_evaluator() -> TransitionPolicyEvaluator:
    policy_set = compile_transition_policy_set(
        build_policy_document()
    )

    return TransitionPolicyEvaluator(
        policy_set
    )


def build_machine(
    event_store,
) -> EquipmentPhaseStateMachine:
    return EquipmentPhaseStateMachine(
        event_store=event_store,
        transition_policy_evaluator=build_evaluator(),
    )


def build_observation(
    *,
    phase: str,
    seconds: int,
    quality: ObservationQuality = ObservationQuality.GOOD,
) -> Observation:
    timestamp = BASE_TIME + timedelta(
        seconds=seconds
    )

    return Observation(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        phase=phase,
        occurred_at=timestamp,
        observed_at=timestamp,
        quality=quality,
        source_type=SourceType.OPCUA,
        source_id=(
            "ns=2;s=EquipmentContext."
            "EQ-101.OperatingPhase"
        ),
        batch_id=BATCH_ID,
    )


def initialize_machine(
    machine: EquipmentPhaseStateMachine,
    *,
    phase: str = "INACTIVE",
) -> None:
    result = machine.process(
        build_observation(
            phase=phase,
            seconds=0,
        )
    )

    assert (
        result.status
        is ProcessStatus.EVENT_COMMITTED
    )

    assert (
        result.event_type
        == EVENT_TYPE_PHASE_OBSERVED
    )


class FailNextEventStore:
    """
    Test Event Store capable of failing selected append attempts.

    Successfully committed Events are retained using the same
    idempotent semantics as the in-memory Event Store.
    """

    def __init__(
        self,
        *,
        fail_count: int = 0,
    ) -> None:
        self._store = InMemoryEventStore()
        self.fail_count = fail_count
        self.append_calls = 0

    def append(
        self,
        event: dict[str, Any],
    ) -> None:
        self.append_calls += 1

        if self.fail_count > 0:
            self.fail_count -= 1

            raise RuntimeError(
                "Synthetic Event Store failure."
            )

        self._store.append(event)

    def all_events(
        self,
    ) -> list[dict[str, Any]]:
        return self._store.all_events()

    def count(self) -> int:
        return self._store.count()


class FailAfterInitialEventStore:
    """
    Event Store that permits the initial observed Event and then
    fails a configured number of subsequent writes.
    """

    def __init__(
        self,
        *,
        failures_after_initial: int = 1,
    ) -> None:
        self._store = InMemoryEventStore()
        self._initial_committed = False

        self.failures_after_initial = (
            failures_after_initial
        )

        self.append_calls = 0

    def append(
        self,
        event: dict[str, Any],
    ) -> None:
        self.append_calls += 1

        if not self._initial_committed:
            self._store.append(event)
            self._initial_committed = True
            return

        if self.failures_after_initial > 0:
            self.failures_after_initial -= 1

            raise RuntimeError(
                "Synthetic post-initial "
                "Event Store failure."
            )

        self._store.append(event)

    def all_events(
        self,
    ) -> list[dict[str, Any]]:
        return self._store.all_events()

    def count(self) -> int:
        return self._store.count()


def test_allow_commits_event_and_advances_state() -> None:
    store = InMemoryEventStore()
    machine = build_machine(store)

    initialize_machine(machine)

    result = machine.process(
        build_observation(
            phase="STARTING",
            seconds=1,
        )
    )

    state = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        is ProcessStatus.EVENT_COMMITTED
    )

    assert (
        result.event_type
        == EVENT_TYPE_PHASE_CHANGED
    )

    assert (
        result.policy_decision
        is TransitionDecision.ALLOW
    )

    assert result.policy_id == "TEST-STANDARD"
    assert result.policy_reason_code == "NORMAL_START"

    assert state is not None
    assert state.confirmed_phase == "STARTING"
    assert state.has_pending_transition is False

    assert store.count() == 2

    changed_event = store.all_events()[-1]

    policy = changed_event["payload"][
        "transitionPolicy"
    ]

    assert policy["decision"] == "ALLOW"
    assert policy["policyId"] == "TEST-STANDARD"
    assert policy["reasonCode"] == "NORMAL_START"


def test_warn_commits_event_and_advances_state() -> None:
    store = InMemoryEventStore()
    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="STABLE",
    )

    result = machine.process(
        build_observation(
            phase="RAMPING",
            seconds=1,
        )
    )

    state = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        is ProcessStatus.EVENT_COMMITTED
    )

    assert (
        result.event_type
        == EVENT_TYPE_PHASE_CHANGED
    )

    assert (
        result.policy_decision
        is TransitionDecision.WARN
    )

    assert (
        result.policy_reason_code
        == "PROCESS_READJUSTMENT"
    )

    assert state is not None
    assert state.confirmed_phase == "RAMPING"
    assert state.has_pending_transition is False

    assert store.count() == 2

    event = store.all_events()[-1]

    assert (
        event["payload"]
        ["transitionPolicy"]
        ["decision"]
        == "WARN"
    )


def test_deny_commits_rejected_event_without_advancing_state() -> None:
    store = InMemoryEventStore()
    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="STOPPING",
    )

    state_before = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert state_before is not None

    confirmed_before = (
        state_before.confirmed_phase
    )
    occurred_before = (
        state_before.last_occurred_at
    )
    event_id_before = (
        state_before.last_event_id
    )

    result = machine.process(
        build_observation(
            phase="RAMPING",
            seconds=1,
        )
    )

    state_after = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        is ProcessStatus.POLICY_REJECTED
    )

    assert (
        result.event_type
        == EVENT_TYPE_PHASE_TRANSITION_REJECTED
    )

    assert (
        result.policy_decision
        is TransitionDecision.DENY
    )

    assert (
        result.policy_reason_code
        == "UNDEFINED_TRANSITION"
    )

    assert state_after is not None

    assert (
        state_after.confirmed_phase
        == confirmed_before
    )

    assert (
        state_after.last_occurred_at
        == occurred_before
    )

    assert (
        state_after.last_event_id
        == event_id_before
    )

    assert (
        state_after.has_pending_transition
        is False
    )

    assert (
        machine.pending_rejection_count()
        == 0
    )

    assert store.count() == 2

    rejected = store.all_events()[-1]

    assert (
        rejected["eventType"]
        == EVENT_TYPE_PHASE_TRANSITION_REJECTED
    )

    assert (
        rejected["payload"]["confirmedPhase"]
        == "STOPPING"
    )

    assert (
        rejected["payload"]["observedPhase"]
        == "RAMPING"
    )

    assert (
        rejected["payload"]
        ["transitionPolicy"]
        ["decision"]
        == "DENY"
    )


def test_deny_store_failure_keeps_confirmed_state_unchanged() -> None:
    store = FailAfterInitialEventStore(
        failures_after_initial=1
    )

    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="STOPPING",
    )

    state_before = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert state_before is not None

    confirmed_before = (
        state_before.confirmed_phase
    )
    occurred_before = (
        state_before.last_occurred_at
    )
    observed_before = (
        state_before.last_observed_at
    )
    event_before = (
        state_before.last_event_id
    )
    batch_before = state_before.batch_id

    result = machine.process(
        build_observation(
            phase="RAMPING",
            seconds=1,
        )
    )

    state_after = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        is ProcessStatus.STORE_FAILED
    )

    assert (
        result.policy_decision
        is TransitionDecision.DENY
    )

    assert result.event_id is not None

    assert state_after is not None

    assert (
        state_after.confirmed_phase
        == confirmed_before
    )

    assert (
        state_after.last_occurred_at
        == occurred_before
    )

    assert (
        state_after.last_observed_at
        == observed_before
    )

    assert (
        state_after.last_event_id
        == event_before
    )

    assert state_after.batch_id == batch_before

    assert (
        machine.pending_rejection_count()
        == 1
    )

    assert store.count() == 1


def test_same_deny_retry_reuses_event_id_and_frozen_policy() -> None:
    store = FailAfterInitialEventStore(
        failures_after_initial=1
    )

    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="STOPPING",
    )

    observation = build_observation(
        phase="RAMPING",
        seconds=1,
    )

    first = machine.process(
        observation
    )

    assert (
        first.status
        is ProcessStatus.STORE_FAILED
    )

    assert first.event_id is not None

    assert (
        first.policy_decision
        is TransitionDecision.DENY
    )

    retry = machine.process(
        observation
    )

    state = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        retry.status
        is ProcessStatus.POLICY_REJECTED
    )

    assert retry.event_id == first.event_id

    assert (
        retry.policy_decision
        == first.policy_decision
    )

    assert (
        retry.policy_id
        == first.policy_id
    )

    assert (
        retry.policy_version
        == first.policy_version
    )

    assert (
        retry.policy_reason_code
        == first.policy_reason_code
    )

    assert (
        retry.policy_explicit_rule
        == first.policy_explicit_rule
    )

    assert state is not None
    assert state.confirmed_phase == "STOPPING"

    assert (
        machine.pending_rejection_count()
        == 0
    )

    assert store.count() == 2

    committed = store.all_events()[-1]

    assert (
        committed["eventId"]
        == str(first.event_id)
    )


def test_pending_deny_blocks_different_observation() -> None:
    store = FailAfterInitialEventStore(
        failures_after_initial=1
    )

    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="STOPPING",
    )

    denied_observation = build_observation(
        phase="RAMPING",
        seconds=1,
    )

    first = machine.process(
        denied_observation
    )

    assert (
        first.status
        is ProcessStatus.STORE_FAILED
    )

    assert first.event_id is not None

    different = machine.process(
        build_observation(
            phase="STARTING",
            seconds=2,
        )
    )

    state = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        different.status
        is ProcessStatus.BLOCKED_BY_PENDING
    )

    assert (
        different.event_id
        == first.event_id
    )

    assert (
        different.event_type
        == EVENT_TYPE_PHASE_TRANSITION_REJECTED
    )

    assert (
        different.policy_decision
        is TransitionDecision.DENY
    )

    assert state is not None
    assert state.confirmed_phase == "STOPPING"

    assert (
        machine.pending_rejection_count()
        == 1
    )

    assert store.count() == 1


@pytest.mark.parametrize(
    "quality",
    [
        ObservationQuality.BAD,
        ObservationQuality.STALE,
        ObservationQuality.UNKNOWN,
    ],
)
def test_untrusted_quality_never_reaches_policy(
    quality: ObservationQuality,
) -> None:
    store = InMemoryEventStore()
    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="INACTIVE",
    )

    result = machine.process(
        build_observation(
            phase="STARTING",
            seconds=1,
            quality=quality,
        )
    )

    state = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        is ProcessStatus.IGNORED_QUALITY
    )

    assert result.policy_decision is None
    assert result.policy_id is None

    assert state is not None
    assert state.confirmed_phase == "INACTIVE"

    assert store.count() == 1


def test_out_of_order_never_reaches_policy() -> None:
    store = InMemoryEventStore()
    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="INACTIVE",
    )

    newer_same_phase = machine.process(
        build_observation(
            phase="INACTIVE",
            seconds=10,
        )
    )

    assert (
        newer_same_phase.status
        is ProcessStatus.NO_EVENT
    )

    out_of_order = machine.process(
        build_observation(
            phase="STARTING",
            seconds=5,
        )
    )

    state = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        out_of_order.status
        is ProcessStatus.IGNORED_OUT_OF_ORDER
    )

    assert out_of_order.policy_decision is None
    assert out_of_order.policy_id is None

    assert state is not None
    assert state.confirmed_phase == "INACTIVE"

    assert store.count() == 1


def test_allow_store_failure_does_not_advance_state_and_retry_reuses_event_id() -> None:
    store = FailAfterInitialEventStore(
        failures_after_initial=1
    )

    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="INACTIVE",
    )

    observation = build_observation(
        phase="STARTING",
        seconds=1,
    )

    first = machine.process(
        observation
    )

    state_after_failure = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        first.status
        is ProcessStatus.STORE_FAILED
    )

    assert (
        first.policy_decision
        is TransitionDecision.ALLOW
    )

    assert first.event_id is not None

    assert state_after_failure is not None
    assert (
        state_after_failure.confirmed_phase
        == "INACTIVE"
    )

    assert (
        state_after_failure.has_pending_transition
        is True
    )

    assert store.count() == 1

    retry = machine.process(
        observation
    )

    state_after_retry = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        retry.status
        is ProcessStatus.EVENT_COMMITTED
    )

    assert retry.event_id == first.event_id

    assert (
        retry.policy_decision
        is TransitionDecision.ALLOW
    )

    assert state_after_retry is not None
    assert (
        state_after_retry.confirmed_phase
        == "STARTING"
    )

    assert (
        state_after_retry.has_pending_transition
        is False
    )

    assert store.count() == 2


def test_warn_store_failure_does_not_advance_state_and_retry_preserves_warn() -> None:
    store = FailAfterInitialEventStore(
        failures_after_initial=1
    )

    machine = build_machine(store)

    initialize_machine(
        machine,
        phase="STABLE",
    )

    observation = build_observation(
        phase="RAMPING",
        seconds=1,
    )

    first = machine.process(
        observation
    )

    state_after_failure = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        first.status
        is ProcessStatus.STORE_FAILED
    )

    assert (
        first.policy_decision
        is TransitionDecision.WARN
    )

    assert (
        first.policy_reason_code
        == "PROCESS_READJUSTMENT"
    )

    assert first.event_id is not None

    assert state_after_failure is not None
    assert (
        state_after_failure.confirmed_phase
        == "STABLE"
    )

    assert (
        state_after_failure.has_pending_transition
        is True
    )

    retry = machine.process(
        observation
    )

    state_after_retry = machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        retry.status
        is ProcessStatus.EVENT_COMMITTED
    )

    assert retry.event_id == first.event_id

    assert (
        retry.policy_decision
        is TransitionDecision.WARN
    )

    assert (
        retry.policy_reason_code
        == first.policy_reason_code
    )

    assert state_after_retry is not None

    assert (
        state_after_retry.confirmed_phase
        == "RAMPING"
    )

    assert (
        state_after_retry.has_pending_transition
        is False
    )

    assert store.count() == 2