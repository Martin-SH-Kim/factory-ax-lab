"""
Factory AX Lab V2
Equipment Phase State Machine - Failure Test

Test scenario
-------------
1. HEATING initial observation is committed.
2. Confirmed Phase becomes HEATING.
3. FERMENTING is observed.
4. Event Store intentionally fails the first phase-change write.
5. Confirmed Phase must remain HEATING.
6. PendingTransition must remain.
7. Retry the same observation.
8. The same eventId must be reused.
9. Event Store write succeeds.
10. Confirmed Phase becomes FERMENTING.
11. PendingTransition is cleared.

Architecture principle under test
---------------------------------
Persist Event Before Advancing Confirmed State.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from models import (
    Observation,
    ObservationQuality,
    SourceType,
)

from state_machine import (
    EquipmentPhaseStateMachine,
    EventStoreWriteError,
    ProcessStatus,
)


# ---------------------------------------------------------------------------
# Failure-injection Event Store
# ---------------------------------------------------------------------------


class FailOnceEventStore:
    """
    In-memory Event Store that intentionally fails exactly once
    for equipment.phase.changed.

    equipment.phase.observed is committed normally.

    The first equipment.phase.changed write fails.
    A retry of that same Event succeeds.

    eventId is used as the idempotency key.
    """

    def __init__(self) -> None:
        self._events: dict[str, dict[str, Any]] = {}

        self._phase_change_failure_injected = False

        self.failed_event_id: str | None = None
        self.retry_event_id: str | None = None

    def append(
        self,
        event: dict[str, Any],
    ) -> None:
        event_id = event.get("eventId")
        event_type = event.get("eventType")

        if not isinstance(event_id, str):
            raise EventStoreWriteError(
                "Event requires a string eventId."
            )

        # ---------------------------------------------------------------
        # Idempotency
        # ---------------------------------------------------------------

        existing = self._events.get(event_id)

        if existing is not None:
            if existing != event:
                raise EventStoreWriteError(
                    "The same eventId already exists with "
                    "different event content."
                )

            return

        # ---------------------------------------------------------------
        # Failure injection
        # ---------------------------------------------------------------

        if (
            event_type == "equipment.phase.changed"
            and not self._phase_change_failure_injected
        ):
            self._phase_change_failure_injected = True

            self.failed_event_id = event_id

            raise EventStoreWriteError(
                "Intentional Event Store failure for test."
            )

        # ---------------------------------------------------------------
        # Retry observation
        # ---------------------------------------------------------------

        if (
            event_type == "equipment.phase.changed"
            and self.failed_event_id is not None
        ):
            self.retry_event_id = event_id

        # ---------------------------------------------------------------
        # Commit
        # ---------------------------------------------------------------

        self._events[event_id] = event

    def count(self) -> int:
        return len(self._events)

    def all_events(
        self,
    ) -> list[dict[str, Any]]:
        return list(
            self._events.values()
        )


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def check(
    condition: bool,
    message: str,
) -> None:
    """
    Simple assertion helper with readable output.
    """

    if condition:
        print(
            f"[PASS] {message}"
        )

        return

    print(
        f"[FAIL] {message}"
    )

    raise AssertionError(
        message
    )


# ---------------------------------------------------------------------------
# Failure test
# ---------------------------------------------------------------------------


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Failure Test ==="
    )

    store = FailOnceEventStore()

    machine = EquipmentPhaseStateMachine(
        event_store=store,
    )

    base_time = datetime.now(
        UTC
    )

    # ------------------------------------------------------------------
    # STEP 1
    # Initial HEATING observation
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 1: Initial HEATING ---"
    )

    heating = Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase="HEATING",
        occurred_at=base_time,
        observed_at=base_time,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )

    initial_result = machine.process(
        heating
    )

    state = machine.get_state(
        plant_id="PLANT-001",
        equipment_id="EQ-301",
    )

    check(
        initial_result.status
        == ProcessStatus.EVENT_COMMITTED,
        "Initial observation Event committed.",
    )

    check(
        state is not None,
        "Runtime state exists.",
    )

    if state is None:
        raise AssertionError(
            "Runtime state unexpectedly missing."
        )

    check(
        state.confirmed_phase == "HEATING",
        "Confirmed Phase is HEATING.",
    )

    check(
        state.pending_transition is None,
        "No pending transition after initial commit.",
    )

    check(
        store.count() == 1,
        "Event Store contains one committed Event.",
    )

    # ------------------------------------------------------------------
    # STEP 2
    # FERMENTING observation
    #
    # The Event Store intentionally fails this write.
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 2: FERMENTING / Store Failure ---"
    )

    fermenting_time = base_time + timedelta(
        seconds=1
    )

    fermenting = Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase="FERMENTING",
        occurred_at=fermenting_time,
        observed_at=fermenting_time,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )

    failed_result = machine.process(
        fermenting
    )

    state = machine.get_state(
        plant_id="PLANT-001",
        equipment_id="EQ-301",
    )

    check(
        failed_result.status
        == ProcessStatus.STORE_FAILED,
        "Phase-change Event Store write failed as intended.",
    )

    if state is None:
        raise AssertionError(
            "Runtime state unexpectedly missing."
        )

    check(
        state.confirmed_phase == "HEATING",
        "Confirmed Phase remains HEATING after Store failure.",
    )

    check(
        state.pending_transition is not None,
        "Pending transition is retained after Store failure.",
    )

    if state.pending_transition is None:
        raise AssertionError(
            "Pending transition unexpectedly missing."
        )

    first_event_id = str(
        state.pending_transition.event_id
    )

    print(
        f"PENDING EVENT ID = {first_event_id}"
    )

    check(
        store.failed_event_id
        == first_event_id,
        "Pending eventId matches failed Event Store write.",
    )

    check(
        store.count() == 1,
        "Failed phase-change Event was not committed.",
    )

    # ------------------------------------------------------------------
    # STEP 3
    # Retry the exact same FERMENTING observation
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 3: Retry FERMENTING ---"
    )

    retry_result = machine.process(
        fermenting
    )

    state = machine.get_state(
        plant_id="PLANT-001",
        equipment_id="EQ-301",
    )

    check(
        retry_result.status
        == ProcessStatus.EVENT_COMMITTED,
        "Pending phase-change Event committed on retry.",
    )

    check(
        retry_result.event_id is not None,
        "Retry returned an Event ID.",
    )

    retry_event_id = str(
        retry_result.event_id
    )

    print(
        f"RETRY EVENT ID   = {retry_event_id}"
    )

    check(
        retry_event_id
        == first_event_id,
        "Retry reused the same eventId.",
    )

    check(
        store.retry_event_id
        == first_event_id,
        "Event Store received the same eventId on retry.",
    )

    if state is None:
        raise AssertionError(
            "Runtime state unexpectedly missing."
        )

    check(
        state.confirmed_phase
        == "FERMENTING",
        "Confirmed Phase advanced to FERMENTING after commit.",
    )

    check(
        state.pending_transition is None,
        "Pending transition cleared after successful commit.",
    )

    check(
        store.count() == 2,
        "Event Store contains exactly two committed Events.",
    )

    # ------------------------------------------------------------------
    # STEP 4
    # Verify committed Event history
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 4: Event History ---"
    )

    events = store.all_events()

    check(
        events[0]["eventType"]
        == "equipment.phase.observed",
        "First committed Event is equipment.phase.observed.",
    )

    check(
        events[1]["eventType"]
        == "equipment.phase.changed",
        "Second committed Event is equipment.phase.changed.",
    )

    check(
        events[1]["eventId"]
        == first_event_id,
        "Committed changed Event uses the original pending eventId.",
    )

    check(
        events[1]["payload"]["previousPhase"]
        == "HEATING",
        "Changed Event previousPhase is HEATING.",
    )

    check(
        events[1]["payload"]["currentPhase"]
        == "FERMENTING",
        "Changed Event currentPhase is FERMENTING.",
    )

    # ------------------------------------------------------------------
    # Final result
    # ------------------------------------------------------------------

    print()
    print(
        "=== Failure Test Summary ==="
    )

    print(
        f"FAILED EVENT ID = {store.failed_event_id}"
    )

    print(
        f"RETRY EVENT ID  = {store.retry_event_id}"
    )

    print(
        f"EVENT COUNT     = {store.count()}"
    )

    print(
        f"FINAL PHASE     = {state.confirmed_phase}"
    )

    print(
        "PENDING         = "
        f"{state.pending_transition is not None}"
    )

    print()
    print(
        "RESULT          = PASS"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )