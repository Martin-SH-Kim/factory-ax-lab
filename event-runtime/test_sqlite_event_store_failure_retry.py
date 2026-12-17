from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


# ============================================================================
# Import boundary
# ============================================================================


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(EVENT_RUNTIME_DIR))


from models import (
    Observation,
    ObservationQuality,
    SourceType,
)
from sqlite_event_store import (
    SQLiteEquipmentPhaseEventStore,
)
from state_machine import (
    EquipmentPhaseStateMachine,
    EventStoreWriteError,
    ProcessStatus,
)


# ============================================================================
# Constants
# ============================================================================


PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"
BATCH_ID = "BATCH-SQLITE-FAILURE-TEST-001"
SOURCE_ID = "ns=2;s=EquipmentContext.EQ-101.OperatingPhase"


# ============================================================================
# Assertions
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


def assert_not_none(
    value,
    message: str,
) -> None:
    if value is None:
        raise AssertionError(
            message
        )

    print(
        f"[PASS] {message}"
    )


# ============================================================================
# Failure injection wrapper
# ============================================================================


class FailNextAppendEventStore:
    """
    Small fault-injection wrapper around the real SQLite EventStore.

    Normal operations are delegated directly to SQLite.

    fail_next_append() arms exactly one simulated persistence failure.
    The failing Event is deliberately NOT forwarded to SQLite.

    This lets us test the State Machine's durable commit boundary without
    modifying production EventStore or State Machine code.
    """

    def __init__(
        self,
        durable_store: SQLiteEquipmentPhaseEventStore,
    ) -> None:
        self._durable_store = durable_store
        self._fail_next = False
        self.failed_event: dict[str, Any] | None = None

    def fail_next_append(self) -> None:
        self._fail_next = True
        self.failed_event = None

    def append(
        self,
        event: dict[str, Any],
    ) -> None:
        if self._fail_next:
            self._fail_next = False
            self.failed_event = dict(
                event
            )

            raise EventStoreWriteError(
                "Injected SQLite EventStore write failure."
            )

        self._durable_store.append(
            event
        )

    def get(
        self,
        event_id,
    ):
        return self._durable_store.get(
            event_id
        )

    def all_events(
        self,
    ):
        return self._durable_store.all_events()

    def count(self) -> int:
        return self._durable_store.count()


# ============================================================================
# Observation builder
# ============================================================================


def build_observation(
    *,
    phase: str,
    occurred_at: datetime,
    observed_at: datetime,
) -> Observation:
    return Observation(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        phase=phase,
        occurred_at=occurred_at,
        observed_at=observed_at,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.OPCUA,
        source_id=SOURCE_ID,
        batch_id=BATCH_ID,
    )


# ============================================================================
# Integration test
# ============================================================================


def run_failure_retry_test(
    database_path: Path,
) -> None:
    durable_store = (
        SQLiteEquipmentPhaseEventStore(
            database_path
        )
    )

    fault_store = FailNextAppendEventStore(
        durable_store
    )

    state_machine = EquipmentPhaseStateMachine(
        event_store=fault_store
    )

    base_time = datetime(
        2026,
        12,
        14,
        0,
        0,
        0,
        tzinfo=timezone.utc,
    )

    # ========================================================================
    # STEP 1
    # Initial HEATING -> durable SQLite commit
    # ========================================================================

    print()
    print(
        "--- STEP 1: Initial HEATING / SQLite commit ---"
    )

    initial_observation = build_observation(
        phase="HEATING",
        occurred_at=base_time,
        observed_at=base_time
        + timedelta(milliseconds=100),
    )

    initial_result = state_machine.process(
        initial_observation
    )
    print("INITIAL RESULT = ", initial_result)
    assert_equal(
        initial_result.status,
        ProcessStatus.EVENT_COMMITTED,
        "Initial HEATING observation was committed.",
    )

    state = state_machine.get_state(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert_not_none(
        state,
        "Runtime state exists after initial commit.",
    )

    assert_true(
        state is not None,
        "Runtime state is available for inspection.",
    )

    assert_equal(
        state.confirmed_phase,
        "HEATING",
        "Confirmed Phase is HEATING.",
    )

    assert_true(
        state.pending_transition is None,
        "No PendingTransition exists after initial commit.",
    )

    assert_equal(
        durable_store.count(),
        1,
        "SQLite contains exactly one committed Event.",
    )

    initial_event_id = str(
        state.last_event_id
    )

    print(
        f"INITIAL EVENT ID = {initial_event_id}"
    )

    # ========================================================================
    # STEP 2
    # FERMENTING -> injected write failure
    # ========================================================================

    print()
    print(
        "--- STEP 2: FERMENTING / injected SQLite failure ---"
    )

    fermenting_observation = build_observation(
        phase="FERMENTING",
        occurred_at=base_time
        + timedelta(seconds=10),
        observed_at=base_time
        + timedelta(
            seconds=10,
            milliseconds=100,
        ),
    )

    fault_store.fail_next_append()

    failure_result = state_machine.process(
        fermenting_observation
    )

    print(
        "FAILURE RESULT =",
        failure_result,
    )

    assert_equal(
        failure_result.status,
        ProcessStatus.STORE_FAILED,
        "Phase-change write failure returned STORE_FAILED.",
    )

    assert_equal(
        failure_result.event_type,
        "equipment.phase.changed",
        "Failed write was an equipment.phase.changed Event.",
    )

    assert_true(
        failure_result.event_id is not None,
        "STORE_FAILED result retained the failed eventId.",
    )

    state_after_failure = (
        state_machine.get_state(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )
    )

    assert_not_none(
        state_after_failure,
        "Runtime state still exists after Store failure.",
    )

    assert_true(
        state_after_failure is not None,
        "Failed-transition Runtime state is inspectable.",
    )

    assert_equal(
        state_after_failure.confirmed_phase,
        "HEATING",
        "Confirmed Phase remained HEATING after Store failure.",
    )

    assert_not_none(
        state_after_failure.pending_transition,
        "PendingTransition was retained after Store failure.",
    )

    assert_true(
        state_after_failure.pending_transition is not None,
        "PendingTransition is available for retry inspection.",
    )

    pending_event_id = str(
        state_after_failure.pending_transition.event_id
    )

    print(
        f"PENDING EVENT ID = {pending_event_id}"
    )

    assert_equal(
        durable_store.count(),
        1,
        "Failed transition was not persisted to SQLite.",
    )

    assert_not_none(
        fault_store.failed_event,
        "Fault wrapper captured the failed Event.",
    )

    assert_true(
        fault_store.failed_event is not None,
        "Failed Event is available for eventId comparison.",
    )

    failed_event_id = fault_store.failed_event[
        "eventId"
    ]

    print(
        f"FAILED EVENT ID  = {failed_event_id}"
    )

    assert_equal(
        failed_event_id,
        pending_event_id,
        "Failed Event eventId matches PendingTransition eventId.",
    )

    # ========================================================================
    # STEP 3
    # Retry same FERMENTING Observation
    # ========================================================================

    print()
    print(
        "--- STEP 3: Retry FERMENTING / SQLite commit ---"
    )

    retry_result = state_machine.process(
        fermenting_observation
    )

    assert_equal(
        retry_result.status,
        ProcessStatus.EVENT_COMMITTED,
        "Pending FERMENTING transition committed on retry.",
    )

    state_after_retry = (
        state_machine.get_state(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )
    )

    assert_not_none(
        state_after_retry,
        "Runtime state exists after successful retry.",
    )

    assert_true(
        state_after_retry is not None,
        "Retried Runtime state is inspectable.",
    )

    assert_equal(
        state_after_retry.confirmed_phase,
        "FERMENTING",
        "Confirmed Phase advanced to FERMENTING after SQLite commit.",
    )

    assert_true(
        state_after_retry.pending_transition is None,
        "PendingTransition cleared after successful retry.",
    )

    retry_event_id = str(
        state_after_retry.last_event_id
    )

    print(
        f"RETRY EVENT ID   = {retry_event_id}"
    )

    assert_equal(
        retry_event_id,
        pending_event_id,
        "Retry reused the original PendingTransition eventId.",
    )

    assert_equal(
        retry_event_id,
        failed_event_id,
        "Retry committed the same eventId that previously failed.",
    )

    assert_equal(
        durable_store.count(),
        2,
        "SQLite contains exactly two logical committed Events.",
    )

    # ========================================================================
    # STEP 4
    # Durable Event history inspection
    # ========================================================================

    print()
    print(
        "--- STEP 4: SQLite durable Event history ---"
    )

    events = durable_store.all_events()

    assert_equal(
        len(events),
        2,
        "SQLite returned exactly two Events.",
    )

    assert_equal(
        events[0]["eventType"],
        "equipment.phase.observed",
        "First durable Event is equipment.phase.observed.",
    )

    assert_equal(
        events[1]["eventType"],
        "equipment.phase.changed",
        "Second durable Event is equipment.phase.changed.",
    )

    assert_equal(
        events[1]["eventId"],
        pending_event_id,
        "Durable changed Event uses the original pending eventId.",
    )

    # Do not assume payload location without validating the generated Event.
    changed_event_json = str(
        events[1]
    )

    assert_true(
        "HEATING" in changed_event_json,
        "Changed Event preserves previous HEATING Phase evidence.",
    )

    assert_true(
        "FERMENTING" in changed_event_json,
        "Changed Event preserves current FERMENTING Phase evidence.",
    )

    # ========================================================================
    # STEP 5
    # Close and reopen SQLite
    # ========================================================================

    print()
    print(
        "--- STEP 5: Close / reopen durable Store ---"
    )

    durable_store.close()

    reopened_store = (
        SQLiteEquipmentPhaseEventStore(
            database_path
        )
    )

    assert_equal(
        reopened_store.count(),
        2,
        "Reopened SQLite Store retained exactly two Events.",
    )

    reopened_events = (
        reopened_store.all_events()
    )

    assert_equal(
        len(reopened_events),
        2,
        "Reopened Store returned complete Event history.",
    )

    assert_equal(
        reopened_events[1]["eventId"],
        pending_event_id,
        "Reopened Store retained retried eventId.",
    )

    verified_count = (
        reopened_store.verify_integrity()
    )

    assert_equal(
        verified_count,
        2,
        "Integrity verification passed for both durable Events.",
    )

    # ========================================================================
    # STEP 6
    # Durable idempotency after reopen
    # ========================================================================

    print()
    print(
        "--- STEP 6: Durable retry idempotency after reopen ---"
    )

    changed_event = reopened_events[1]

    reopened_store.append(
        changed_event
    )

    assert_equal(
        reopened_store.count(),
        2,
        "Re-appending committed changed Event did not create a duplicate.",
    )

    final_events = (
        reopened_store.all_events()
    )

    assert_equal(
        final_events[1]["eventId"],
        pending_event_id,
        "Idempotent retry preserved committed changed Event identity.",
    )

    reopened_store.close()

    # ========================================================================
    # Summary
    # ========================================================================

    print()
    print(
        "=== SQLite Failure/Retry Test Summary ==="
    )

    print(
        f"INITIAL EVENT ID = {initial_event_id}"
    )
    print(
        f"FAILED EVENT ID  = {failed_event_id}"
    )
    print(
        f"PENDING EVENT ID = {pending_event_id}"
    )
    print(
        f"RETRY EVENT ID   = {retry_event_id}"
    )
    print(
        "FINAL EVENT COUNT = 2"
    )
    print(
        "FINAL PHASE       = FERMENTING"
    )
    print(
        "PENDING           = False"
    )
    print()
    print(
        "RESULT = PASS"
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "SQLite EventStore Failure/Retry Test ==="
    )

    with tempfile.TemporaryDirectory(
        prefix="factory-ax-sqlite-failure-"
    ) as temp_dir:

        database_path = (
            Path(temp_dir)
            / "equipment_phase_failure_test.db"
        )

        print(
            f"TEST DB = {database_path}"
        )

        run_failure_retry_test(
            database_path
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )