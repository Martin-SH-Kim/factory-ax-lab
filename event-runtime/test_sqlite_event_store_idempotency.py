from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(EVENT_RUNTIME_DIR))


from sqlite_event_store import (
    EventStoreIntegrityError,
    SQLiteEquipmentPhaseEventStore,
)


# ============================================================================
# Test Event
# ============================================================================


TEST_EVENT_ID = "019b1f68-7f00-7000-8000-000000000001"

TEST_EVENT = {
    "eventId": TEST_EVENT_ID,
    "eventType": "equipment.phase.changed",
    "eventVersion": "v2",
    "occurredAt": "2026-12-14T00:00:00.000000Z",
    "observedAt": "2026-12-14T00:00:00.100000Z",
    "plantId": "PLANT-001",
    "source": {
        "type": "OPCUA",
        "id": "ns=2;s=EquipmentContext.EQ-101.OperatingPhase",
    },
    "correlationId": "BATCH-TEST-001",
    "causationId": None,
    "payload": {
        "processId": "PROC-101",
        "equipmentId": "EQ-101",
        "previousPhase": "RAMPING",
        "currentPhase": "STABLE",
        "batchId": "BATCH-TEST-001",
        "reason": {
            "type": "NORMAL",
            "detail": "Equipment Phase transition detected",
        },
    },
}

# ============================================================================
# Simple assertion helpers
# ============================================================================


def assert_equal(
    actual,
    expected,
    message: str,
) -> None:
    if actual != expected:
        raise AssertionError(
            f"{message}\n"
            f"EXPECTED = {expected!r}\n"
            f"ACTUAL   = {actual!r}"
        )

    print(
        f"[PASS] {message}"
    )


def assert_true(
    condition: bool,
    message: str,
) -> None:
    if not condition:
        raise AssertionError(
            message
        )

    print(
        f"[PASS] {message}"
    )


# ============================================================================
# Tests
# ============================================================================


def test_first_append(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    print()
    print(
        "--- TEST 1: First append ---"
    )

    store.append(
        copy.deepcopy(TEST_EVENT)
    )

    assert_equal(
        store.count(),
        1,
        "First append created exactly one logical Event.",
    )

    stored = store.get(
        TEST_EVENT_ID
    )

    assert_true(
        stored is not None,
        "Stored Event can be retrieved by eventId.",
    )

    assert_equal(
        stored,
        TEST_EVENT,
        "Stored Event content matches original Event.",
    )


def test_identical_retry(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    print()
    print(
        "--- TEST 2: Identical retry ---"
    )

    before_count = store.count()

    store.append(
        copy.deepcopy(TEST_EVENT)
    )

    after_count = store.count()

    assert_equal(
        before_count,
        1,
        "Store contained one Event before retry.",
    )

    assert_equal(
        after_count,
        1,
        "Identical retry did not create a duplicate Event.",
    )

    stored = store.get(
        TEST_EVENT_ID
    )

    assert_equal(
        stored,
        TEST_EVENT,
        "Identical retry preserved original Event content.",
    )


def test_conflicting_retry(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    print()
    print(
        "--- TEST 3: Same eventId / different content ---"
    )

    conflicting_event = copy.deepcopy(
        TEST_EVENT
    )

    conflicting_event["payload"][
        "currentPhase"
    ] = "INACTIVE"

    before_count = store.count()

    exception_raised = False

    try:
        store.append(
            conflicting_event
        )

    except EventStoreIntegrityError as error:
        exception_raised = True

        print(
            "[PASS] Conflicting retry was rejected."
        )
        print(
            f"       ERROR = {error}"
        )

    assert_true(
        exception_raised,
        "Same eventId with different content raised "
        "EventStoreIntegrityError.",
    )

    assert_equal(
        store.count(),
        before_count,
        "Conflicting retry did not change Event count.",
    )

    stored = store.get(
        TEST_EVENT_ID
    )

    assert_equal(
        stored,
        TEST_EVENT,
        "Conflicting retry did not mutate stored Event.",
    )


def test_reopen_idempotency(
    database_path: Path,
) -> None:
    print()
    print(
        "--- TEST 4: Reopen / durable idempotency ---"
    )

    reopened_store = (
        SQLiteEquipmentPhaseEventStore(
            database_path
        )
    )

    assert_equal(
        reopened_store.count(),
        1,
        "Reopened Store retained exactly one Event.",
    )

    stored = reopened_store.get(
        TEST_EVENT_ID
    )

    assert_equal(
        stored,
        TEST_EVENT,
        "Reopened Store returned the original Event.",
    )

    reopened_store.append(
        copy.deepcopy(TEST_EVENT)
    )

    assert_equal(
        reopened_store.count(),
        1,
        "Identical retry after reopen remained idempotent.",
    )

    verified = reopened_store.verify_integrity()

    assert_equal(
        verified,
        1,
        "Integrity verification succeeded after reopen.",
    )

    reopened_store.close()


def test_returned_event_is_detached(
    store: SQLiteEquipmentPhaseEventStore,
) -> None:
    print()
    print(
        "--- TEST 5: Returned Event mutation isolation ---"
    )

    stored = store.get(
        TEST_EVENT_ID
    )

    assert_true(
        stored is not None,
        "Event was available for mutation-isolation test.",
    )

    stored["payload"][
        "currentPhase"
    ] = "CORRUPTED-IN-MEMORY"

    reread = store.get(
        TEST_EVENT_ID
    )

    assert_true(
        reread is not None,
        "Event remained readable after caller mutation.",
    )

    assert_equal(
        reread["payload"]["currentPhase"],
        "STABLE",
        "Caller mutation did not alter durable Event content.",
    )

    assert_equal(
        store.count(),
        1,
        "Caller mutation did not affect logical Event count.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "SQLite EventStore Idempotency Test ==="
    )

    with tempfile.TemporaryDirectory(
        prefix="factory-ax-eventstore-"
    ) as temp_dir:

        database_path = (
            Path(temp_dir)
            / "equipment_phase_test.db"
        )

        print(
            f"TEST DB = {database_path}"
        )

        store = (
            SQLiteEquipmentPhaseEventStore(
                database_path
            )
        )

        test_first_append(
            store
        )

        test_identical_retry(
            store
        )

        test_conflicting_retry(
            store
        )

        test_returned_event_is_detached(
            store
        )

        store.close()

        test_reopen_idempotency(
            database_path
        )

        print()
        print(
            "=== Idempotency Test Summary ==="
        )
        print(
            "FIRST APPEND       = PASS"
        )
        print(
            "IDENTICAL RETRY    = PASS"
        )
        print(
            "CONFLICT REJECTION = PASS"
        )
        print(
            "MUTATION ISOLATION = PASS"
        )
        print(
            "REOPEN RETRY       = PASS"
        )
        print(
            "FINAL EVENT COUNT  = 1"
        )
        print()
        print(
            "RESULT = PASS"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )