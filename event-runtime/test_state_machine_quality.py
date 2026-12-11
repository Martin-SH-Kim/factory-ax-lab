"""
Factory AX Lab V2
Equipment Phase State Machine - Data Quality Test

Test scenarios
--------------
1. Initial GOOD / HEATING observation is committed.
2. BAD / FERMENTING observation is ignored.
3. STALE / COOLING observation is ignored.
4. UNKNOWN / DRAINING observation is ignored.
5. Confirmed Phase remains HEATING.
6. No additional Equipment Phase Events are committed.
7. No PendingTransition is created.
8. A subsequent GOOD / FERMENTING observation is accepted.
9. Confirmed Phase advances to FERMENTING only after commit.

Architecture principle under test
---------------------------------
Untrusted observations must never advance confirmed runtime state.

Initial quality gate
--------------------
Only GOOD observations may participate in Equipment Phase
state transitions.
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
    quality: ObservationQuality,
    occurred_at: datetime,
) -> Observation:
    """
    Create one test Observation with common equipment context.
    """

    return Observation(
        plant_id="PLANT-001",
        process_id="PROC-300",
        equipment_id="EQ-301",
        phase=phase,
        occurred_at=occurred_at,
        observed_at=occurred_at,
        quality=quality,
        source_type=SourceType.COLLECTOR,
        source_id="opcua-collector",
        batch_id="BATCH-20261211-001",
    )


# ---------------------------------------------------------------------------
# Test
# ---------------------------------------------------------------------------


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Data Quality Test ==="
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
    # Establish trusted HEATING state.
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 1: GOOD / HEATING ---"
    )

    good_heating = make_observation(
        phase="HEATING",
        quality=ObservationQuality.GOOD,
        occurred_at=base_time,
    )

    initial_result = machine.process(
        good_heating
    )

    state = machine.get_state(
        plant_id="PLANT-001",
        equipment_id="EQ-301",
    )

    check(
        initial_result.status
        == ProcessStatus.EVENT_COMMITTED,
        "Initial GOOD observation was committed.",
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
        "No pending transition exists.",
    )

    check(
        store.count() == 1,
        "Event Store contains one committed Event.",
    )

    initial_event_id = state.last_event_id
    initial_occurred_at = state.last_occurred_at
    initial_observed_at = state.last_observed_at

    # ------------------------------------------------------------------
    # STEP 2
    # BAD / FERMENTING
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 2: BAD / FERMENTING ---"
    )

    bad_fermenting = make_observation(
        phase="FERMENTING",
        quality=ObservationQuality.BAD,
        occurred_at=(
            base_time
            + timedelta(seconds=1)
        ),
    )

    bad_result = machine.process(
        bad_fermenting
    )

    check(
        bad_result.status
        == ProcessStatus.IGNORED_QUALITY,
        "BAD observation was ignored by the quality gate.",
    )

    check(
        state.confirmed_phase == "HEATING",
        "BAD observation did not change confirmed Phase.",
    )

    check(
        state.pending_transition is None,
        "BAD observation did not create a PendingTransition.",
    )

    check(
        state.last_event_id == initial_event_id,
        "BAD observation did not change last committed Event ID.",
    )

    check(
        state.last_occurred_at == initial_occurred_at,
        "BAD observation did not advance lastOccurredAt.",
    )

    check(
        state.last_observed_at == initial_observed_at,
        "BAD observation did not advance accepted lastObservedAt.",
    )

    check(
        store.count() == 1,
        "BAD observation did not create an Event.",
    )

    # ------------------------------------------------------------------
    # STEP 3
    # STALE / COOLING
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 3: STALE / COOLING ---"
    )

    stale_cooling = make_observation(
        phase="COOLING",
        quality=ObservationQuality.STALE,
        occurred_at=(
            base_time
            + timedelta(seconds=2)
        ),
    )

    stale_result = machine.process(
        stale_cooling
    )

    check(
        stale_result.status
        == ProcessStatus.IGNORED_QUALITY,
        "STALE observation was ignored by the quality gate.",
    )

    check(
        state.confirmed_phase == "HEATING",
        "STALE observation did not change confirmed Phase.",
    )

    check(
        state.pending_transition is None,
        "STALE observation did not create a PendingTransition.",
    )

    check(
        state.last_event_id == initial_event_id,
        "STALE observation did not change last committed Event ID.",
    )

    check(
        state.last_occurred_at == initial_occurred_at,
        "STALE observation did not advance lastOccurredAt.",
    )

    check(
        state.last_observed_at == initial_observed_at,
        "STALE observation did not advance accepted lastObservedAt.",
    )

    check(
        store.count() == 1,
        "STALE observation did not create an Event.",
    )

    # ------------------------------------------------------------------
    # STEP 4
    # UNKNOWN / DRAINING
    #
    # UNKNOWN is included because the runtime policy currently treats
    # all non-GOOD observations in the same way.
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 4: UNKNOWN / DRAINING ---"
    )

    unknown_draining = make_observation(
        phase="DRAINING",
        quality=ObservationQuality.UNKNOWN,
        occurred_at=(
            base_time
            + timedelta(seconds=3)
        ),
    )

    unknown_result = machine.process(
        unknown_draining
    )

    check(
        unknown_result.status
        == ProcessStatus.IGNORED_QUALITY,
        "UNKNOWN observation was ignored by the quality gate.",
    )

    check(
        state.confirmed_phase == "HEATING",
        "UNKNOWN observation did not change confirmed Phase.",
    )

    check(
        state.pending_transition is None,
        "UNKNOWN observation did not create a PendingTransition.",
    )

    check(
        state.last_event_id == initial_event_id,
        "UNKNOWN observation did not change last committed Event ID.",
    )

    check(
        state.last_occurred_at == initial_occurred_at,
        "UNKNOWN observation did not advance lastOccurredAt.",
    )

    check(
        state.last_observed_at == initial_observed_at,
        "UNKNOWN observation did not advance accepted lastObservedAt.",
    )

    check(
        store.count() == 1,
        "UNKNOWN observation did not create an Event.",
    )

    # ------------------------------------------------------------------
    # STEP 5
    # GOOD / FERMENTING
    #
    # This proves that rejected quality observations have not poisoned
    # the runtime baseline.
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 5: GOOD / FERMENTING ---"
    )

    good_fermenting = make_observation(
        phase="FERMENTING",
        quality=ObservationQuality.GOOD,
        occurred_at=(
            base_time
            + timedelta(seconds=4)
        ),
    )

    good_result = machine.process(
        good_fermenting
    )

    check(
        good_result.status
        == ProcessStatus.EVENT_COMMITTED,
        "GOOD FERMENTING transition was committed.",
    )

    check(
        good_result.event_type
        == "equipment.phase.changed",
        "GOOD observation created equipment.phase.changed.",
    )

    check(
        state.confirmed_phase == "FERMENTING",
        "Confirmed Phase advanced to FERMENTING.",
    )

    check(
        state.pending_transition is None,
        "No pending transition remains after successful commit.",
    )

    check(
        store.count() == 2,
        "Event Store contains exactly two committed Events.",
    )

    # ------------------------------------------------------------------
    # STEP 6
    # Verify Event History
    # ------------------------------------------------------------------

    print()
    print(
        "--- STEP 6: Event History ---"
    )

    events = store.all_events()

    check(
        len(events) == 2,
        "Exactly two Event History records exist.",
    )

    first_event = events[0]
    second_event = events[1]

    check(
        first_event["eventType"]
        == "equipment.phase.observed",
        "First Event is equipment.phase.observed.",
    )

    check(
        first_event["payload"]["currentPhase"]
        == "HEATING",
        "Initial committed Phase is HEATING.",
    )

    check(
        second_event["eventType"]
        == "equipment.phase.changed",
        "Second Event is equipment.phase.changed.",
    )

    check(
        second_event["payload"]["previousPhase"]
        == "HEATING",
        "Transition still starts from HEATING.",
    )

    check(
        second_event["payload"]["currentPhase"]
        == "FERMENTING",
        "Transition ends at FERMENTING.",
    )

    check(
        second_event["causationId"]
        == first_event["eventId"],
        "Changed Event causationId points to the "
        "last committed Phase Event.",
    )

    # ------------------------------------------------------------------
    # Final result
    # ------------------------------------------------------------------

    print()
    print(
        "=== Data Quality Test Summary ==="
    )

    print(
        f"BAD STATUS      = {bad_result.status.value}"
    )

    print(
        f"STALE STATUS    = {stale_result.status.value}"
    )

    print(
        f"UNKNOWN STATUS  = {unknown_result.status.value}"
    )

    print(
        f"GOOD STATUS     = {good_result.status.value}"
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