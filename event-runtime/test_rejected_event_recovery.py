from __future__ import annotations

from typing import Any

from equipment_phase_recovery import (
    rebuild_equipment_phase_states,
)

from recovery_policy import (
    EVENT_TYPE_PHASE_CHANGED,
    EVENT_TYPE_PHASE_OBSERVED,
    EVENT_TYPE_PHASE_TRANSITION_REJECTED,
    RecoveryDecision,
    RecoveryPolicyValidator,
    RecoveryReason,
    filter_events_for_recovery,
)


PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

EVENT_OBSERVED_ID = (
    "019b1f68-7f00-7000-8000-000000000101"
)

EVENT_CHANGED_1_ID = (
    "019b1f68-7f00-7000-8000-000000000102"
)

EVENT_REJECTED_ID = (
    "019b1f68-7f00-7000-8000-000000000103"
)

EVENT_CHANGED_2_ID = (
    "019b1f68-7f00-7000-8000-000000000104"
)

BATCH_ID = "BATCH-RECOVERY-REJECTED-001"


def build_registry() -> dict[str, Any]:
    return {
        "plant": {
            "plant_id": PLANT_ID,
        },
        "equipment": [
            {
                "equipment_id": EQUIPMENT_ID,
                "process_id": PROCESS_ID,
                "status": "ACTIVE",
            }
        ],
    }


def build_observed_event() -> dict[str, Any]:
    return {
        "eventId": EVENT_OBSERVED_ID,
        "eventType": EVENT_TYPE_PHASE_OBSERVED,
        "eventVersion": "v2",
        "occurredAt": (
            "2026-12-15T00:00:00.000000Z"
        ),
        "observedAt": (
            "2026-12-15T00:00:00.100000Z"
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": BATCH_ID,
        "causationId": None,
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "currentPhase": "INACTIVE",
            "batchId": BATCH_ID,
        },
    }


def build_first_changed_event() -> dict[str, Any]:
    return {
        "eventId": EVENT_CHANGED_1_ID,
        "eventType": EVENT_TYPE_PHASE_CHANGED,
        "eventVersion": "v2",
        "occurredAt": (
            "2026-12-15T00:00:01.000000Z"
        ),
        "observedAt": (
            "2026-12-15T00:00:01.100000Z"
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": BATCH_ID,
        "causationId": EVENT_OBSERVED_ID,
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "previousPhase": "INACTIVE",
            "currentPhase": "STARTING",
            "batchId": BATCH_ID,
            "reason": {
                "type": "NORMAL",
                "detail": (
                    "Equipment Phase transition detected"
                ),
            },
            "transitionPolicy": {
                "policyId": "EPTP-STANDARD",
                "policyVersion": "1.0.0",
                "decision": "ALLOW",
                "reasonCode": "NORMAL_START",
                "detail": (
                    "Explicit Transition Policy "
                    "rule matched."
                ),
                "explicitRule": True,
            },
        },
    }


def build_rejected_event() -> dict[str, Any]:
    """
    This Event is committed durable history, but the observed STOPPING
    Phase did not become confirmed Runtime State.
    """

    return {
        "eventId": EVENT_REJECTED_ID,
        "eventType": (
            EVENT_TYPE_PHASE_TRANSITION_REJECTED
        ),
        "eventVersion": "v2",
        "occurredAt": (
            "2026-12-15T00:00:02.000000Z"
        ),
        "observedAt": (
            "2026-12-15T00:00:02.100000Z"
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": BATCH_ID,
        "causationId": EVENT_CHANGED_1_ID,
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "confirmedPhase": "STARTING",
            "observedPhase": "STOPPING",
            "batchId": BATCH_ID,
            "transitionPolicy": {
                "policyId": "EPTP-STANDARD",
                "policyVersion": "1.0.0",
                "decision": "DENY",
                "reasonCode": (
                    "UNDEFINED_TRANSITION"
                ),
                "detail": (
                    "No explicit Transition Policy "
                    "rule exists for "
                    "STARTING -> STOPPING."
                ),
                "explicitRule": False,
            },
        },
    }


def build_second_changed_event() -> dict[str, Any]:
    """
    The rejected Event must not become the confirmed-state causation
    baseline. The next accepted changed Event therefore chains to the
    previous committed state-changing Event.
    """

    return {
        "eventId": EVENT_CHANGED_2_ID,
        "eventType": EVENT_TYPE_PHASE_CHANGED,
        "eventVersion": "v2",
        "occurredAt": (
            "2026-12-15T00:00:03.000000Z"
        ),
        "observedAt": (
            "2026-12-15T00:00:03.100000Z"
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": BATCH_ID,
        "causationId": EVENT_CHANGED_1_ID,
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "previousPhase": "STARTING",
            "currentPhase": "RAMPING",
            "batchId": BATCH_ID,
            "reason": {
                "type": "NORMAL",
                "detail": (
                    "Equipment Phase transition detected"
                ),
            },
            "transitionPolicy": {
                "policyId": "EPTP-STANDARD",
                "policyVersion": "1.0.0",
                "decision": "ALLOW",
                "reasonCode": "START_COMPLETED",
                "detail": (
                    "Explicit Transition Policy "
                    "rule matched."
                ),
                "explicitRule": True,
            },
        },
    }


def build_history() -> list[dict[str, Any]]:
    return [
        build_observed_event(),
        build_first_changed_event(),
        build_rejected_event(),
        build_second_changed_event(),
    ]


def test_rejected_event_is_supported_durable_history() -> None:
    events = build_history()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=events,
    )

    assert report.has_block is False
    assert report.restore_count == 1

    assert len(report.results) == 1

    result = report.results[0]

    assert (
        result.decision
        is RecoveryDecision.RESTORE
    )

    assert (
        result.reason
        is RecoveryReason.VALID_RECOVERY
    )

    # All durable facts remain visible to Recovery Policy accounting.
    assert result.event_count == 4

    # The rejected observation must not replace the committed Phase.
    # The last accepted changed Event determines recovered_phase.
    assert result.recovered_phase == "RAMPING"


def test_rejected_event_is_excluded_from_rebuilder_input() -> None:
    events = build_history()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=events,
    )

    filtered = filter_events_for_recovery(
        events,
        report,
    )

    assert len(events) == 4
    assert len(filtered) == 3

    filtered_types = [
        event["eventType"]
        for event in filtered
    ]

    assert filtered_types == [
        EVENT_TYPE_PHASE_OBSERVED,
        EVENT_TYPE_PHASE_CHANGED,
        EVENT_TYPE_PHASE_CHANGED,
    ]

    filtered_ids = [
        event["eventId"]
        for event in filtered
    ]

    assert EVENT_REJECTED_ID not in filtered_ids

    # Durable input itself is not mutated or deleted.
    assert (
        build_rejected_event()["eventId"]
        == EVENT_REJECTED_ID
    )


def test_rebuild_skips_rejected_event_and_recovers_last_changed_phase() -> None:
    events = build_history()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=events,
    )

    filtered = filter_events_for_recovery(
        events,
        report,
    )

    states = rebuild_equipment_phase_states(
        filtered
    )

    assert len(states) == 1

    state = states[0]

    assert state.plant_id == PLANT_ID
    assert state.process_id == PROCESS_ID
    assert state.equipment_id == EQUIPMENT_ID

    assert state.initialized is True

    assert state.confirmed_phase == "RAMPING"

    assert (
        str(state.last_event_id)
        == EVENT_CHANGED_2_ID
    )

    assert state.pending_transition is None


def test_rejected_event_never_becomes_last_event_id() -> None:
    events = build_history()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=events,
    )

    filtered = filter_events_for_recovery(
        events,
        report,
    )

    states = rebuild_equipment_phase_states(
        filtered
    )

    assert len(states) == 1

    state = states[0]

    assert (
        str(state.last_event_id)
        != EVENT_REJECTED_ID
    )

    assert (
        str(state.last_event_id)
        == EVENT_CHANGED_2_ID
    )


def test_rejected_event_does_not_break_state_causation_chain() -> None:
    """
    The Rebuilder receives only state-affecting Events.

    Therefore the second changed Event must legitimately reference the
    first changed Event, not the rejected Event that occurred between
    them in durable Event history.
    """

    events = build_history()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=events,
    )

    filtered = filter_events_for_recovery(
        events,
        report,
    )

    assert (
        filtered[-1]["causationId"]
        == EVENT_CHANGED_1_ID
    )

    states = rebuild_equipment_phase_states(
        filtered
    )

    assert len(states) == 1
    assert states[0].confirmed_phase == "RAMPING"


def test_rejected_only_history_cannot_restore_confirmed_state() -> None:
    """
    Defensive contract:

    An ACTIVE Equipment whose durable history contains only rejected
    observations has no committed baseline from which confirmed state
    can be rebuilt.
    """

    rejected_only = [
        build_rejected_event()
    ]

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=rejected_only,
    )

    assert report.has_block is True
    assert report.block_count == 1

    assert len(report.results) == 1

    result = report.results[0]

    assert (
        result.decision
        is RecoveryDecision.BLOCK
    )

    assert (
        result.reason
        is RecoveryReason.NO_STATE_REBUILD_HISTORY
    )

    assert result.event_count == 1
    assert result.recovered_phase is None


def test_filter_does_not_forward_rejected_only_history() -> None:
    rejected_only = [
        build_rejected_event()
    ]

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(),
        events=rejected_only,
    )

    filtered = filter_events_for_recovery(
        rejected_only,
        report,
    )

    # BLOCK means the Equipment is not restorable.
    assert filtered == []