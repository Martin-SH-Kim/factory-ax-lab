from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sqlite_event_store import (
    EventStoreIntegrityError,
    SQLiteEquipmentPhaseEventStore,
)


REJECTED_EVENT_ID = (
    "019b1f68-9000-7000-8000-000000000401"
)

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

BATCH_ID = "BATCH-REJECTED-PERSISTENCE-001"


def build_rejected_event() -> dict[str, Any]:
    """
    Build one canonical policy-rejected Equipment Phase Event.

    The Event is a durable historical fact, but it does not represent
    a confirmed Phase state transition.
    """

    return {
        "eventId": REJECTED_EVENT_ID,
        "eventType": (
            "equipment.phase.transition.rejected"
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
        "causationId": (
            "019b1f68-9000-7000-8000-000000000400"
        ),
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "confirmedPhase": "STABLE",
            "observedPhase": "STARTING",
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
                    "STABLE -> STARTING."
                ),
                "explicitRule": False,
            },
        },
    }


@pytest.fixture
def database_path(
    tmp_path: Path,
) -> Path:
    return (
        tmp_path
        / "equipment_phase_rejected_test.db"
    )


@pytest.fixture
def store(
    database_path: Path,
) -> SQLiteEquipmentPhaseEventStore:
    event_store = (
        SQLiteEquipmentPhaseEventStore(
            database_path=database_path
        )
    )

    yield event_store

    event_store.close()


def test_rejected_event_can_be_persisted(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)

    assert store.count() == 1


def test_rejected_event_can_be_read_by_event_id(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)

    stored = store.get(
        REJECTED_EVENT_ID
    )

    assert stored is not None
    assert stored == event


def test_rejected_event_appears_in_replay_stream(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)

    events = store.all_events()

    assert len(events) == 1
    assert events[0] == event

    assert (
        events[0]["eventType"]
        == "equipment.phase.transition.rejected"
    )


def test_identical_rejected_event_retry_is_idempotent(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)
    store.append(event)

    assert store.count() == 1

    stored = store.get(
        REJECTED_EVENT_ID
    )

    assert stored == event


def test_conflicting_rejected_event_retry_is_rejected(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)

    conflicting = build_rejected_event()

    conflicting["payload"][
        "observedPhase"
    ] = "RAMPING"

    with pytest.raises(
        EventStoreIntegrityError
    ):
        store.append(
            conflicting
        )

    assert store.count() == 1

    stored = store.get(
        REJECTED_EVENT_ID
    )

    assert stored == event


def test_rejected_event_survives_reopen(
    database_path: Path,
) -> None:
    first_store = (
        SQLiteEquipmentPhaseEventStore(
            database_path=database_path
        )
    )

    event = build_rejected_event()

    first_store.append(event)

    assert first_store.count() == 1

    first_store.close()

    reopened = (
        SQLiteEquipmentPhaseEventStore(
            database_path=database_path
        )
    )

    try:
        assert reopened.count() == 1

        stored = reopened.get(
            REJECTED_EVENT_ID
        )

        assert stored == event

        # Retry after process/store reopen remains idempotent.
        reopened.append(event)

        assert reopened.count() == 1

    finally:
        reopened.close()


def test_rejected_event_passes_integrity_verification(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)

    verified = (
        store.verify_integrity()
    )

    assert verified == 1


def test_rejected_event_return_value_is_detached(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    event = build_rejected_event()

    store.append(event)

    returned = store.get(
        REJECTED_EVENT_ID
    )

    assert returned is not None

    returned["payload"][
        "observedPhase"
    ] = "MUTATED"

    reread = store.get(
        REJECTED_EVENT_ID
    )

    assert reread is not None

    assert (
        reread["payload"][
            "observedPhase"
        ]
        == "STARTING"
    )

    assert store.count() == 1