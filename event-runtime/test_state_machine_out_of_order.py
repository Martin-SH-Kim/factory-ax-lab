"""
Factory AX Lab V2
Equipment Phase State Machine - Out-of-Order Test

Test scenarios
--------------
1. Initial GOOD / HEATING observation is committed.
2. Newer GOOD / FERMENTING observation is committed.
3. Confirmed Phase becomes FERMENTING.
4. An older GOOD / COOLING observation arrives late.
5. The older observation must be rejected as out-of-order.
6. Confirmed Phase must remain FERMENTING.
7. No PendingTransition may be created.
8. No additional Event may be committed.
9. Runtime timestamps must not regress.
10. A later valid GOOD / COOLING observation must still be accepted.

Architecture principle under test
---------------------------------
The online runtime state must never regress because a late
observation arrives after a newer state has already been confirmed.

Late-data reconciliation, if introduced later, must be handled
through a separate reconciliation path.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from models import (
    Observation,
    ObservationQuality,
    SourceType,
)

from state_machine import (
    EquipmentPhaseStateMachine,
    InMemoryEventStore,
    ProcessStatus,
)


# ---------------------------------------------------------------------------
# Test helper
# ---------------------------------------------------------------------------


def check(
    condition: bool,
    message: str,
) -> None:
    """
    Simple assertion helper with readable console output.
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
# Observation factory
# ---------------------------------------------------------------------------


def make_observation(
    *,
    phase: str,
    occurred_at: datetime,
    observed_at: datetime | None = None,
) -> Observation:
    """
    Create one trusted GOOD Observation for the test equipment.
    """

    if observed_at is None:
        observed_at = occurred_at

    return Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase=phase,
        occurred_at=occurred_at,
        observed_at=observed_at,
        quality=ObservationQuality.GOOD,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )


# ---------------------------------------------------------------------------
# Out-of-order test
# ---------------------------------------------------------------------------


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Out-of-Order Test ==="
    )

    store = InMemoryEventStore()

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

    heating_time = base_time

    heating = make_observation(
        phase="HEATING",
        occurred_at=heating_time,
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
        "Initial HEATING observation was committed.",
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
        store.count() == 1,
        "Event Store contains one committed Event.",
    )

    # ------------------------------------------------------------------
    # STEP 2
    # Newer FERMENTING observation
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 2: Newer FERMENTING ---"
    )

    fermenting_time = (
        base_time
        + timedelta(seconds=10)
    )

    fermenting = make_observation(
        phase="FERMENTING",
        occurred_at=fermenting_time,
    )

    fermenting_result = machine.process(
        fermenting
    )

    check(
        fermenting_result.status
        == ProcessStatus.EVENT_COMMITTED,
        "HEATING -> FERMENTING Event was committed.",
    )

    check(
        fermenting_result.event_type
        == "equipment.phase.changed",
        "FERMENTING observation created "
        "equipment.phase.changed.",
    )

    check(
        state.confirmed_phase == "FERMENTING",
        "Confirmed Phase advanced to FERMENTING.",
    )

    check(
        state.pending_transition is None,
        "No pending transition remains after commit.",
    )

    check(
        store.count() == 2,
        "Event Store contains two committed Events.",
    )

    confirmed_event_id = state.last_event_id
    confirmed_occurred_at = state.last_occurred_at
    confirmed_observed_at = state.last_observed_at

    # ------------------------------------------------------------------
    # STEP 3
    # Late COOLING observation
    #
    # The observation arrives after FERMENTING has already been
    # confirmed, but its occurredAt belongs to five seconds before
    # the original HEATING baseline.
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 3: Late COOLING ---"
    )

    late_cooling_occurred_at = (
        base_time
        - timedelta(seconds=5)
    )

    late_cooling_observed_at = (
        base_time
        + timedelta(seconds=20)
    )

    late_cooling = make_observation(
        phase="COOLING",
        occurred_at=late_cooling_occurred_at,
        observed_at=late_cooling_observed_at,
    )

    late_result = machine.process(
        late_cooling
    )

    check(
        late_result.status
        == ProcessStatus.IGNORED_OUT_OF_ORDER,
        "Late COOLING observation was rejected as out-of-order.",
    )

    check(
        state.confirmed_phase == "FERMENTING",
        "Out-of-order observation did not regress confirmed Phase.",
    )

    check(
        state.pending_transition is None,
        "Out-of-order observation did not create "
        "a PendingTransition.",
    )

    check(
        state.last_event_id == confirmed_event_id,
        "Out-of-order observation did not change "
        "last committed Event ID.",
    )

    check(
        state.last_occurred_at == confirmed_occurred_at,
        "Out-of-order observation did not regress "
        "lastOccurredAt.",
    )

    check(
        state.last_observed_at == confirmed_observed_at,
        "Out-of-order observation did not change "
        "accepted lastObservedAt.",
    )

    check(
        store.count() == 2,
        "Out-of-order observation did not create an Event.",
    )

    # ------------------------------------------------------------------
    # STEP 4
    # Verify the existing Event History is intact
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 4: Event History After Late Data ---"
    )

    events = store.all_events()

    check(
        len(events) == 2,
        "Event History still contains exactly two Events.",
    )

    first_event = events[0]
    second_event = events[1]

    check(
        first_event["eventType"]
        == "equipment.phase.observed",
        "First Event remains equipment.phase.observed.",
    )

    check(
        first_event["payload"]["currentPhase"]
        == "HEATING",
        "Initial Event remains HEATING.",
    )

    check(
        second_event["eventType"]
        == "equipment.phase.changed",
        "Second Event remains equipment.phase.changed.",
    )

    check(
        second_event["payload"]["previousPhase"]
        == "HEATING",
        "Committed transition still starts at HEATING.",
    )

    check(
        second_event["payload"]["currentPhase"]
        == "FERMENTING",
        "Committed transition still ends at FERMENTING.",
    )

    # ------------------------------------------------------------------
    # STEP 5
    # Later valid COOLING observation
    #
    # This proves that rejecting late data does not block a future
    # legitimate transition.
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 5: Valid Later COOLING ---"
    )

    valid_cooling_time = (
        base_time
        + timedelta(seconds=30)
    )

    valid_cooling = make_observation(
        phase="COOLING",
        occurred_at=valid_cooling_time,
    )

    valid_result = machine.process(
        valid_cooling
    )

    check(
        valid_result.status
        == ProcessStatus.EVENT_COMMITTED,
        "Later valid COOLING observation was committed.",
    )

    check(
        valid_result.event_type
        == "equipment.phase.changed",
        "Valid COOLING observation created "
        "equipment.phase.changed.",
    )

    check(
        state.confirmed_phase == "COOLING",
        "Confirmed Phase advanced to COOLING.",
    )

    check(
        state.pending_transition is None,
        "No PendingTransition remains after valid commit.",
    )

    check(
        store.count() == 3,
        "Event Store contains exactly three committed Events.",
    )

    # ------------------------------------------------------------------
    # STEP 6
    # Verify complete Event sequence
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 6: Final Event Sequence ---"
    )

    events = store.all_events()

    check(
        events[0]["eventType"]
        == "equipment.phase.observed",
        "Event 1 is equipment.phase.observed.",
    )

    check(
        events[0]["payload"]["currentPhase"]
        == "HEATING",
        "Event 1 establishes HEATING.",
    )

    check(
        events[1]["eventType"]
        == "equipment.phase.changed",
        "Event 2 is equipment.phase.changed.",
    )

    check(
        events[1]["payload"]["previousPhase"]
        == "HEATING"
        and events[1]["payload"]["currentPhase"]
        == "FERMENTING",
        "Event 2 is HEATING -> FERMENTING.",
    )

    check(
        events[2]["eventType"]
        == "equipment.phase.changed",
        "Event 3 is equipment.phase.changed.",
    )

    check(
        events[2]["payload"]["previousPhase"]
        == "FERMENTING"
        and events[2]["payload"]["currentPhase"]
        == "COOLING",
        "Event 3 is FERMENTING -> COOLING.",
    )

    check(
        events[2]["causationId"]
        == events[1]["eventId"],
        "Final COOLING Event points to the previous committed "
        "Phase Event through causationId.",
    )

    # ------------------------------------------------------------------
    # Final result
    # ------------------------------------------------------------------

    print()
    print(
        "=== Out-of-Order Test Summary ==="
    )

    print(
        f"LATE STATUS      = {late_result.status.value}"
    )

    print(
        f"VALID STATUS     = {valid_result.status.value}"
    )

    print(
        f"EVENT COUNT      = {store.count()}"
    )

    print(
        f"FINAL PHASE      = {state.confirmed_phase}"
    )

    print(
        "PENDING          = "
        f"{state.pending_transition is not None}"
    )

    print()

    print(
        "RESULT           = PASS"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )