from __future__ import annotations

import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_phase_projector import (
    AASPhasePortPermanentError,
    AASPhasePortRetryableError,
    AASPhaseProjection,
    AASPhaseProjector,
    CONSUMER_ID,
    projection_from_event,
)
from consumer_contracts import (
    ConsumerStatus,
)


BASE_TIME = datetime(
    2026,
    12,
    14,
    0,
    0,
    0,
    tzinfo=timezone.utc,
)


# ============================================================================
# Assertion helpers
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
# Event builders
# ============================================================================


def to_rfc3339(
    value: datetime,
) -> str:
    return (
        value
        .astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def event_id(
    sequence: int,
) -> str:
    return (
        "019b1f68-7f00-7000-8000-"
        f"{sequence:012d}"
    )


def build_observed_event(
    *,
    sequence: int = 1,
    phase: str = "HEATING",
) -> dict[str, Any]:
    occurred_at = (
        BASE_TIME
        + timedelta(seconds=sequence * 10)
    )

    observed_at = (
        occurred_at
        + timedelta(milliseconds=100)
    )

    return {
        "eventId": event_id(sequence),
        "eventType": "equipment.phase.observed",
        "eventVersion": "v2",
        "occurredAt": to_rfc3339(
            occurred_at
        ),
        "observedAt": to_rfc3339(
            observed_at
        ),
        "plantId": "PLANT-001",
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": "BATCH-PROJECTOR-001",
        "causationId": None,
        "payload": {
            "processId": "PROC-101",
            "equipmentId": "EQ-101",
            "currentPhase": phase,
            "batchId": "BATCH-PROJECTOR-001",
        },
    }


def build_changed_event(
    *,
    sequence: int = 2,
    previous_phase: str = "HEATING",
    current_phase: str = "FERMENTING",
) -> dict[str, Any]:
    occurred_at = (
        BASE_TIME
        + timedelta(seconds=sequence * 10)
    )

    observed_at = (
        occurred_at
        + timedelta(milliseconds=100)
    )

    return {
        "eventId": event_id(sequence),
        "eventType": "equipment.phase.changed",
        "eventVersion": "v2",
        "occurredAt": to_rfc3339(
            occurred_at
        ),
        "observedAt": to_rfc3339(
            observed_at
        ),
        "plantId": "PLANT-001",
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": "BATCH-PROJECTOR-001",
        "causationId": event_id(
            sequence - 1
        ),
        "payload": {
            "processId": "PROC-101",
            "equipmentId": "EQ-101",
            "previousPhase": previous_phase,
            "currentPhase": current_phase,
            "batchId": "BATCH-PROJECTOR-001",
            "reason": {
                "type": "NORMAL",
                "detail": (
                    "Equipment Phase transition detected"
                ),
            },
        },
    }


# ============================================================================
# Fake AAS Projection Port
# ============================================================================


class FakeAASPhaseProjectionPort:
    """
    In-memory fake for Projector contract tests.

    No BaSyx or HTTP dependency is involved.
    """

    def __init__(
        self,
    ) -> None:
        self.current: dict[
            tuple[str, str],
            AASPhaseProjection,
        ] = {}

        self.get_calls: list[
            tuple[str, str]
        ] = []

        self.apply_calls: list[
            AASPhaseProjection
        ] = []

        self.get_error: Exception | None = None
        self.apply_error: Exception | None = None

    def get_current(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> AASPhaseProjection | None:
        self.get_calls.append(
            (
                plant_id,
                equipment_id,
            )
        )

        if self.get_error is not None:
            raise self.get_error

        return self.current.get(
            (
                plant_id,
                equipment_id,
            )
        )

    def apply(
        self,
        projection: AASPhaseProjection,
    ) -> None:
        self.apply_calls.append(
            projection
        )

        if self.apply_error is not None:
            raise self.apply_error

        self.current[
            projection.projection_key
        ] = projection


# ============================================================================
# TEST 1
# Initial observed Event -> SUCCESS
# ============================================================================


def test_initial_observed_event() -> None:
    print()
    print(
        "--- TEST 1: Initial observed Event ---"
    )

    port = FakeAASPhaseProjectionPort()
    projector = AASPhaseProjector(
        port=port
    )

    event = build_observed_event()

    result = projector.consume(
        event
    )

    assert_equal(
        projector.consumer_id,
        CONSUMER_ID,
        "Projector exposes stable consumer_id.",
    )

    assert_equal(
        result.status,
        ConsumerStatus.SUCCESS,
        "Initial observed Event returns SUCCESS.",
    )

    assert_equal(
        len(port.apply_calls),
        1,
        "Initial Event applies one projection.",
    )

    applied = port.apply_calls[0]

    assert_equal(
        applied.current_phase,
        "HEATING",
        "Initial projection contains CurrentPhase.",
    )

    assert_equal(
        applied.previous_phase,
        None,
        "Initial projection has no PreviousPhase.",
    )

    assert_equal(
        str(applied.event_id),
        event["eventId"],
        "Projection preserves Phase Event identity.",
    )

    assert_equal(
        applied.batch_id,
        "BATCH-PROJECTOR-001",
        "Projection preserves BatchId.",
    )

    assert_equal(
        applied.source_type,
        "OPCUA",
        "Projection preserves source type.",
    )


# ============================================================================
# TEST 2
# Same Event redelivery -> ALREADY_APPLIED
# ============================================================================


def test_same_event_is_already_applied() -> None:
    print()
    print(
        "--- TEST 2: Same Event redelivery ---"
    )

    port = FakeAASPhaseProjectionPort()
    projector = AASPhaseProjector(
        port=port
    )

    event = build_observed_event()

    first = projector.consume(
        event
    )

    assert_equal(
        first.status,
        ConsumerStatus.SUCCESS,
        "First delivery succeeds.",
    )

    before_apply_count = len(
        port.apply_calls
    )

    second = projector.consume(
        event
    )

    assert_equal(
        second.status,
        ConsumerStatus.ALREADY_APPLIED,
        "Same Event returns ALREADY_APPLIED.",
    )

    assert_equal(
        len(port.apply_calls),
        before_apply_count,
        "ALREADY_APPLIED does not write AAS again.",
    )


# ============================================================================
# TEST 3
# New changed Event -> SUCCESS
# ============================================================================


def test_new_changed_event() -> None:
    print()
    print(
        "--- TEST 3: New changed Event ---"
    )

    port = FakeAASPhaseProjectionPort()
    projector = AASPhaseProjector(
        port=port
    )

    initial = build_observed_event(
        sequence=1,
        phase="HEATING",
    )

    changed = build_changed_event(
        sequence=2,
        previous_phase="HEATING",
        current_phase="FERMENTING",
    )

    assert_equal(
        projector.consume(initial).status,
        ConsumerStatus.SUCCESS,
        "Initial projection succeeds.",
    )

    result = projector.consume(
        changed
    )

    assert_equal(
        result.status,
        ConsumerStatus.SUCCESS,
        "New changed Event returns SUCCESS.",
    )

    assert_equal(
        len(port.apply_calls),
        2,
        "Changed Event applies a new projection.",
    )

    current = port.current[
        (
            "PLANT-001",
            "EQ-101",
        )
    ]

    assert_equal(
        current.previous_phase,
        "HEATING",
        "Changed projection preserves previous Phase.",
    )

    assert_equal(
        current.current_phase,
        "FERMENTING",
        "Changed projection updates current Phase.",
    )

    assert_equal(
        str(current.event_id),
        changed["eventId"],
        "Changed projection carries changed Event ID.",
    )


# ============================================================================
# TEST 4
# AAS already contains newer projection -> SKIPPED
# ============================================================================


def test_older_event_is_skipped() -> None:
    print()
    print(
        "--- TEST 4: Older Event ---"
    )

    port = FakeAASPhaseProjectionPort()
    projector = AASPhaseProjector(
        port=port
    )

    newer_event = build_changed_event(
        sequence=3,
        previous_phase="FERMENTING",
        current_phase="COOLING",
    )

    older_event = build_changed_event(
        sequence=2,
        previous_phase="HEATING",
        current_phase="FERMENTING",
    )

    newer_projection = (
        projection_from_event(
            newer_event
        )
    )

    port.current[
        newer_projection.projection_key
    ] = newer_projection

    result = projector.consume(
        older_event
    )

    assert_equal(
        result.status,
        ConsumerStatus.SKIPPED,
        "Older Event is SKIPPED.",
    )

    assert_equal(
        len(port.apply_calls),
        0,
        "Older Event does not overwrite newer AAS state.",
    )

    current = port.current[
        (
            "PLANT-001",
            "EQ-101",
        )
    ]

    assert_equal(
        current.current_phase,
        "COOLING",
        "Newer AAS projection remains unchanged.",
    )


# ============================================================================
# TEST 5
# Retryable read failure
# ============================================================================


def test_retryable_read_failure() -> None:
    print()
    print(
        "--- TEST 5: Retryable AAS read failure ---"
    )

    port = FakeAASPhaseProjectionPort()

    port.get_error = (
        AASPhasePortRetryableError(
            "BaSyx temporarily unavailable."
        )
    )

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_observed_event()
    )

    assert_equal(
        result.status,
        ConsumerStatus.RETRYABLE_FAILURE,
        "Retryable read failure returns RETRYABLE_FAILURE.",
    )

    assert_equal(
        result.error_code,
        "AAS_READ_RETRYABLE",
        "Retryable read failure has stable error code.",
    )

    assert_equal(
        len(port.apply_calls),
        0,
        "Read failure does not attempt projection write.",
    )


# ============================================================================
# TEST 6
# Retryable write failure
# ============================================================================


def test_retryable_write_failure() -> None:
    print()
    print(
        "--- TEST 6: Retryable AAS write failure ---"
    )

    port = FakeAASPhaseProjectionPort()

    port.apply_error = (
        AASPhasePortRetryableError(
            "BaSyx write temporarily unavailable."
        )
    )

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_observed_event()
    )

    assert_equal(
        result.status,
        ConsumerStatus.RETRYABLE_FAILURE,
        "Retryable write failure returns RETRYABLE_FAILURE.",
    )

    assert_equal(
        result.error_code,
        "AAS_WRITE_RETRYABLE",
        "Retryable write failure has stable error code.",
    )


# ============================================================================
# TEST 7
# Permanent Port failure
# ============================================================================


def test_permanent_write_failure() -> None:
    print()
    print(
        "--- TEST 7: Permanent AAS write failure ---"
    )

    port = FakeAASPhaseProjectionPort()

    port.apply_error = (
        AASPhasePortPermanentError(
            "Projection permanently rejected."
        )
    )

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_observed_event()
    )

    assert_equal(
        result.status,
        ConsumerStatus.PERMANENT_FAILURE,
        "Permanent write failure returns PERMANENT_FAILURE.",
    )

    assert_equal(
        result.error_code,
        "AAS_WRITE_PERMANENT",
        "Permanent write failure has stable error code.",
    )


# ============================================================================
# TEST 8
# Malformed supported Event -> PERMANENT_FAILURE
# ============================================================================


def test_malformed_supported_event() -> None:
    print()
    print(
        "--- TEST 8: Malformed supported Event ---"
    )

    port = FakeAASPhaseProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    event = build_observed_event()

    del event["payload"][
        "currentPhase"
    ]

    result = projector.consume(
        event
    )

    assert_equal(
        result.status,
        ConsumerStatus.PERMANENT_FAILURE,
        "Malformed supported Event returns PERMANENT_FAILURE.",
    )

    assert_equal(
        result.error_code,
        "INVALID_PHASE_EVENT",
        "Malformed Event has stable error code.",
    )

    assert_equal(
        len(port.apply_calls),
        0,
        "Malformed Event does not reach AAS apply.",
    )


# ============================================================================
# TEST 9
# Unrelated Event -> SKIPPED
# ============================================================================


def test_unrelated_event_is_skipped() -> None:
    print()
    print(
        "--- TEST 9: Unrelated Event ---"
    )

    port = FakeAASPhaseProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    event = build_observed_event()

    event[
        "eventType"
    ] = "analytics.condition.detected"

    result = projector.consume(
        event
    )

    assert_equal(
        result.status,
        ConsumerStatus.SKIPPED,
        "Unrelated Event is SKIPPED.",
    )

    assert_equal(
        len(port.get_calls),
        0,
        "Unrelated Event does not read AAS.",
    )

    assert_equal(
        len(port.apply_calls),
        0,
        "Unrelated Event does not write AAS.",
    )


# ============================================================================
# TEST 10
# Identity mismatch -> PERMANENT_FAILURE
# ============================================================================


def test_current_projection_identity_mismatch() -> None:
    print()
    print(
        "--- TEST 10: Projection identity mismatch ---"
    )

    port = FakeAASPhaseProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    event = build_observed_event()

    desired = projection_from_event(
        event
    )

    wrong_projection = AASPhaseProjection(
        plant_id="PLANT-999",
        process_id=desired.process_id,
        equipment_id=desired.equipment_id,
        current_phase=desired.current_phase,
        previous_phase=desired.previous_phase,
        occurred_at=desired.occurred_at,
        observed_at=desired.observed_at,
        event_id=desired.event_id,
        batch_id=desired.batch_id,
        source_type=desired.source_type,
        source_id=desired.source_id,
    )

    # Fake intentionally returns the wrong identity for the
    # requested PLANT-001 / EQ-101 projection.
    port.current[
        (
            "PLANT-001",
            "EQ-101",
        )
    ] = wrong_projection

    result = projector.consume(
        event
    )

    assert_equal(
        result.status,
        ConsumerStatus.PERMANENT_FAILURE,
        "Projection identity mismatch is PERMANENT_FAILURE.",
    )

    assert_equal(
        result.error_code,
        "AAS_IDENTITY_MISMATCH",
        "Identity mismatch has stable error code.",
    )

    assert_equal(
        len(port.apply_calls),
        0,
        "Identity mismatch does not update AAS.",
    )


# ============================================================================
# TEST 11
# Full projection mapping
# ============================================================================


def test_projection_mapping() -> None:
    print()
    print(
        "--- TEST 11: Event to projection mapping ---"
    )

    event = build_changed_event(
        sequence=2,
        previous_phase="HEATING",
        current_phase="FERMENTING",
    )

    projection = projection_from_event(
        event
    )

    assert_equal(
        projection.plant_id,
        "PLANT-001",
        "Projection maps plantId.",
    )

    assert_equal(
        projection.process_id,
        "PROC-101",
        "Projection maps processId.",
    )

    assert_equal(
        projection.equipment_id,
        "EQ-101",
        "Projection maps equipmentId.",
    )

    assert_equal(
        projection.previous_phase,
        "HEATING",
        "Projection maps previousPhase.",
    )

    assert_equal(
        projection.current_phase,
        "FERMENTING",
        "Projection maps currentPhase.",
    )

    assert_equal(
        projection.batch_id,
        "BATCH-PROJECTOR-001",
        "Projection maps batchId.",
    )

    assert_equal(
        projection.source_type,
        "OPCUA",
        "Projection maps source.type.",
    )

    assert_equal(
        projection.source_id,
        (
            "ns=2;s=EquipmentContext."
            "EQ-101.OperatingPhase"
        ),
        "Projection maps source.id.",
    )


# ============================================================================
# TEST 12
# Checkpoint-failure replay semantic:
# apply succeeded, same Event redelivered -> ALREADY_APPLIED
# ============================================================================


def test_redelivery_after_projection_success() -> None:
    print()
    print(
        "--- TEST 12: Redelivery after projection success ---"
    )

    port = FakeAASPhaseProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    event = build_observed_event()

    first = projector.consume(
        event
    )

    assert_equal(
        first.status,
        ConsumerStatus.SUCCESS,
        "Initial delivery applies projection.",
    )

    assert_equal(
        len(port.apply_calls),
        1,
        "Initial delivery performs one AAS write.",
    )

    # Simulates:
    #
    # projection SUCCESS
    # -> checkpoint write failed outside Projector
    # -> Dispatcher redelivers identical durable Event.

    second = projector.consume(
        event
    )

    assert_equal(
        second.status,
        ConsumerStatus.ALREADY_APPLIED,
        "Redelivery after projection success is ALREADY_APPLIED.",
    )

    assert_equal(
        len(port.apply_calls),
        1,
        "Redelivery does not duplicate the AAS write.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "AAS Phase Projector Self-Test ==="
    )

    test_initial_observed_event()
    test_same_event_is_already_applied()
    test_new_changed_event()

    test_older_event_is_skipped()

    test_retryable_read_failure()
    test_retryable_write_failure()
    test_permanent_write_failure()

    test_malformed_supported_event()
    test_unrelated_event_is_skipped()

    test_current_projection_identity_mismatch()

    test_projection_mapping()

    test_redelivery_after_projection_success()

    print()
    print(
        "=== AAS Phase Projector Test Summary ==="
    )

    print(
        "INITIAL OBSERVED             = PASS"
    )
    print(
        "ALREADY APPLIED              = PASS"
    )
    print(
        "CHANGED EVENT                = PASS"
    )
    print(
        "OLDER EVENT SKIP             = PASS"
    )
    print(
        "RETRYABLE READ               = PASS"
    )
    print(
        "RETRYABLE WRITE              = PASS"
    )
    print(
        "PERMANENT PORT FAILURE       = PASS"
    )
    print(
        "MALFORMED EVENT              = PASS"
    )
    print(
        "UNRELATED EVENT              = PASS"
    )
    print(
        "IDENTITY MISMATCH            = PASS"
    )
    print(
        "PROJECTION MAPPING           = PASS"
    )
    print(
        "IDEMPOTENT REDELIVERY        = PASS"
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