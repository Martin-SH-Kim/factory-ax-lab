from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from sqlite_checkpoint_store import (
    CheckpointConflictError,
    CheckpointRegressionError,
    SQLiteConsumerCheckpointStore,
)


# ============================================================================
# Constants
# ============================================================================


CONSUMER_A = "aas-phase-projector"
CONSUMER_B = "analytics-phase-consumer"

STREAM_PHASE = "equipment-phase"
STREAM_QUALITY = "data-quality"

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


def assert_raises(
    exception_type,
    action,
    message: str,
) -> None:
    try:
        action()

    except exception_type as error:
        print(
            f"[PASS] {message}"
        )
        print(
            f"       ERROR = {error}"
        )
        return

    raise AssertionError(
        f"{message}\n"
        f"EXPECTED EXCEPTION = "
        f"{exception_type.__name__}"
    )


# ============================================================================
# Event builder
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


def build_event(
    *,
    sequence: int,
    occurred_at: datetime,
    observed_at: datetime | None = None,
) -> dict:
    if observed_at is None:
        observed_at = (
            occurred_at
            + timedelta(milliseconds=100)
        )

    # UUID strings only need to be valid and deterministically unique
    # for this Checkpoint Store contract test.
    event_id = (
        "019b1f68-7f00-7000-8000-"
        f"{sequence:012d}"
    )

    return {
        "eventId": event_id,
        "eventType": "equipment.phase.changed",
        "eventVersion": "v2",
        "occurredAt": to_rfc3339(
            occurred_at
        ),
        "observedAt": to_rfc3339(
            observed_at
        ),
        "plantId": "PLANT-001",
        "payload": {
            "processId": "PROC-101",
            "equipmentId": "EQ-101",
            "previousPhase": "HEATING",
            "currentPhase": "FERMENTING",
        },
    }


# ============================================================================
# TEST 1
# Unknown Consumer + Stream returns None.
# ============================================================================


def test_initial_get(
    store: SQLiteConsumerCheckpointStore,
) -> None:
    print()
    print(
        "--- TEST 1: Initial get ---"
    )

    checkpoint = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_equal(
        checkpoint,
        None,
        "Unknown Consumer checkpoint returns None.",
    )

    assert_equal(
        store.count(),
        0,
        "Fresh Store contains zero checkpoints.",
    )


# ============================================================================
# TEST 2
# First Event creates version 1.
# ============================================================================


def test_first_advance(
    store: SQLiteConsumerCheckpointStore,
    event_1: dict,
) -> None:
    print()
    print(
        "--- TEST 2: First advance ---"
    )

    checkpoint = store.advance(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
        event=event_1,
        expected_version=None,
    )

    assert_equal(
        checkpoint.consumer_id,
        CONSUMER_A,
        "First checkpoint preserves consumer_id.",
    )

    assert_equal(
        checkpoint.stream_id,
        STREAM_PHASE,
        "First checkpoint preserves stream_id.",
    )

    assert_equal(
        str(checkpoint.last_event_id),
        event_1["eventId"],
        "First checkpoint points to Event 1.",
    )

    assert_equal(
        checkpoint.processed_count,
        1,
        "First checkpoint processed_count is 1.",
    )

    assert_equal(
        checkpoint.version,
        1,
        "First checkpoint version is 1.",
    )

    assert_equal(
        store.count(),
        1,
        "First advance created one checkpoint row.",
    )

    reread = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        reread is not None,
        "First checkpoint can be read back.",
    )

    assert_equal(
        reread.version,
        1,
        "Read-back checkpoint has version 1.",
    )


# ============================================================================
# TEST 3
# Second Event advances cursor and counters.
# ============================================================================


def test_second_advance(
    store: SQLiteConsumerCheckpointStore,
    event_2: dict,
) -> None:
    print()
    print(
        "--- TEST 3: Second advance ---"
    )

    checkpoint = store.advance(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
        event=event_2,
        expected_version=1,
    )

    assert_equal(
        str(checkpoint.last_event_id),
        event_2["eventId"],
        "Second advance points to Event 2.",
    )

    assert_equal(
        checkpoint.processed_count,
        2,
        "Second advance increments processed_count.",
    )

    assert_equal(
        checkpoint.version,
        2,
        "Second advance increments version.",
    )

    assert_equal(
        store.count(),
        1,
        "Second advance updates existing checkpoint row.",
    )


# ============================================================================
# TEST 4
# Stale expected_version is rejected and state remains unchanged.
# ============================================================================


def test_stale_version_rejected(
    store: SQLiteConsumerCheckpointStore,
    event_3: dict,
) -> None:
    print()
    print(
        "--- TEST 4: Stale version rejection ---"
    )

    before = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        before is not None,
        "Checkpoint exists before stale-version test.",
    )

    def action() -> None:
        store.advance(
            consumer_id=CONSUMER_A,
            stream_id=STREAM_PHASE,
            event=event_3,
            expected_version=1,
        )

    assert_raises(
        CheckpointConflictError,
        action,
        "Stale expected_version is rejected.",
    )

    after = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        after is not None,
        "Checkpoint remains readable after version conflict.",
    )

    assert_equal(
        after.version,
        before.version,
        "Version conflict did not modify checkpoint version.",
    )

    assert_equal(
        after.processed_count,
        before.processed_count,
        "Version conflict did not modify processed_count.",
    )

    assert_equal(
        after.last_event_id,
        before.last_event_id,
        "Version conflict did not move replay cursor.",
    )


# ============================================================================
# TEST 5
# Existing checkpoint requires expected_version.
# ============================================================================


def test_missing_expected_version_rejected(
    store: SQLiteConsumerCheckpointStore,
    event_3: dict,
) -> None:
    print()
    print(
        "--- TEST 5: Missing expected version ---"
    )

    def action() -> None:
        store.advance(
            consumer_id=CONSUMER_A,
            stream_id=STREAM_PHASE,
            event=event_3,
            expected_version=None,
        )

    assert_raises(
        CheckpointConflictError,
        action,
        "Existing checkpoint requires expected_version.",
    )


# ============================================================================
# TEST 6
# Duplicate cursor is rejected.
# ============================================================================


def test_duplicate_cursor_rejected(
    store: SQLiteConsumerCheckpointStore,
    event_2: dict,
) -> None:
    print()
    print(
        "--- TEST 6: Duplicate cursor rejection ---"
    )

    def action() -> None:
        store.advance(
            consumer_id=CONSUMER_A,
            stream_id=STREAM_PHASE,
            event=event_2,
            expected_version=2,
        )

    assert_raises(
        CheckpointRegressionError,
        action,
        "Duplicate Event cursor cannot be advanced twice.",
    )

    checkpoint = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        checkpoint is not None,
        "Checkpoint remains readable after duplicate rejection.",
    )

    assert_equal(
        checkpoint.version,
        2,
        "Duplicate rejection did not increment version.",
    )

    assert_equal(
        checkpoint.processed_count,
        2,
        "Duplicate rejection did not increment processed_count.",
    )


# ============================================================================
# TEST 7
# Older cursor is rejected.
# ============================================================================


def test_cursor_regression_rejected(
    store: SQLiteConsumerCheckpointStore,
    older_event: dict,
) -> None:
    print()
    print(
        "--- TEST 7: Cursor regression rejection ---"
    )

    before = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        before is not None,
        "Checkpoint exists before regression test.",
    )

    def action() -> None:
        store.advance(
            consumer_id=CONSUMER_A,
            stream_id=STREAM_PHASE,
            event=older_event,
            expected_version=2,
        )

    assert_raises(
        CheckpointRegressionError,
        action,
        "Older Event cannot move checkpoint backward.",
    )

    after = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_equal(
        after.replay_cursor,
        before.replay_cursor,
        "Regression failure preserved existing replay cursor.",
    )


# ============================================================================
# TEST 8
# Different Consumer gets independent checkpoint.
# ============================================================================


def test_consumer_isolation(
    store: SQLiteConsumerCheckpointStore,
    event_1: dict,
) -> None:
    print()
    print(
        "--- TEST 8: Consumer isolation ---"
    )

    checkpoint = store.advance(
        consumer_id=CONSUMER_B,
        stream_id=STREAM_PHASE,
        event=event_1,
        expected_version=0,
    )

    assert_equal(
        checkpoint.version,
        1,
        "Second Consumer starts at version 1.",
    )

    assert_equal(
        checkpoint.processed_count,
        1,
        "Second Consumer has independent processed_count.",
    )

    consumer_a = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        consumer_a is not None,
        "Original Consumer checkpoint still exists.",
    )

    assert_equal(
        consumer_a.version,
        2,
        "Second Consumer did not change first Consumer version.",
    )

    assert_equal(
        store.count(),
        2,
        "Two Consumers produce two checkpoint rows.",
    )


# ============================================================================
# TEST 9
# Same Consumer on another stream is independent.
# ============================================================================


def test_stream_isolation(
    store: SQLiteConsumerCheckpointStore,
    event_1: dict,
) -> None:
    print()
    print(
        "--- TEST 9: Stream isolation ---"
    )

    checkpoint = store.advance(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_QUALITY,
        event=event_1,
        expected_version=None,
    )

    assert_equal(
        checkpoint.version,
        1,
        "Second stream starts at version 1.",
    )

    phase_checkpoint = store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        phase_checkpoint is not None,
        "Original stream checkpoint still exists.",
    )

    assert_equal(
        phase_checkpoint.version,
        2,
        "Second stream did not modify original stream.",
    )

    assert_equal(
        store.count(),
        3,
        "Consumer + stream identity produces independent rows.",
    )


# ============================================================================
# TEST 10
# Successful third advance after failed attempts still works.
# ============================================================================


def test_third_advance(
    store: SQLiteConsumerCheckpointStore,
    event_3: dict,
) -> None:
    print()
    print(
        "--- TEST 10: Third valid advance ---"
    )

    checkpoint = store.advance(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
        event=event_3,
        expected_version=2,
    )

    assert_equal(
        checkpoint.version,
        3,
        "Third valid advance sets version 3.",
    )

    assert_equal(
        checkpoint.processed_count,
        3,
        "Third valid advance sets processed_count 3.",
    )

    assert_equal(
        str(checkpoint.last_event_id),
        event_3["eventId"],
        "Third valid advance points to Event 3.",
    )


# ============================================================================
# TEST 11
# Close/reopen preserves all independent checkpoints.
# ============================================================================


def test_reopen_durability(
    database_path: Path,
) -> None:
    print()
    print(
        "--- TEST 11: Reopen durability ---"
    )

    reopened = (
        SQLiteConsumerCheckpointStore(
            database_path
        )
    )

    assert_equal(
        reopened.count(),
        3,
        "Reopened Store retained all checkpoint rows.",
    )

    consumer_a_phase = reopened.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        consumer_a_phase is not None,
        "Primary checkpoint survived reopen.",
    )

    assert_equal(
        consumer_a_phase.version,
        3,
        "Primary checkpoint version survived reopen.",
    )

    assert_equal(
        consumer_a_phase.processed_count,
        3,
        "Primary processed_count survived reopen.",
    )

    consumer_b_phase = reopened.get(
        consumer_id=CONSUMER_B,
        stream_id=STREAM_PHASE,
    )

    assert_true(
        consumer_b_phase is not None,
        "Second Consumer checkpoint survived reopen.",
    )

    assert_equal(
        consumer_b_phase.version,
        1,
        "Second Consumer version remained independent.",
    )

    consumer_a_quality = reopened.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_QUALITY,
    )

    assert_true(
        consumer_a_quality is not None,
        "Second Stream checkpoint survived reopen.",
    )

    assert_equal(
        consumer_a_quality.version,
        1,
        "Second Stream version remained independent.",
    )

    all_checkpoints = (
        reopened.all_checkpoints()
    )

    assert_equal(
        len(all_checkpoints),
        3,
        "all_checkpoints returned all durable rows.",
    )

    assert_equal(
        [
            checkpoint.checkpoint_key
            for checkpoint in all_checkpoints
        ],
        [
            (
                CONSUMER_A,
                STREAM_QUALITY,
            ),
            (
                CONSUMER_A,
                STREAM_PHASE,
            ),
            (
                CONSUMER_B,
                STREAM_PHASE,
            ),
        ],
        "all_checkpoints uses deterministic identity order.",
    )

    reopened.close()


# ============================================================================
# Test driver
# ============================================================================


def run_tests(
    database_path: Path,
) -> None:
    store = (
        SQLiteConsumerCheckpointStore(
            database_path
        )
    )

    event_1 = build_event(
        sequence=1,
        occurred_at=(
            BASE_TIME
            + timedelta(seconds=10)
        ),
    )

    event_2 = build_event(
        sequence=2,
        occurred_at=(
            BASE_TIME
            + timedelta(seconds=20)
        ),
    )

    event_3 = build_event(
        sequence=3,
        occurred_at=(
            BASE_TIME
            + timedelta(seconds=30)
        ),
    )

    older_event = build_event(
        sequence=999,
        occurred_at=(
            BASE_TIME
            + timedelta(seconds=5)
        ),
    )

    test_initial_get(
        store
    )

    test_first_advance(
        store,
        event_1,
    )

    test_second_advance(
        store,
        event_2,
    )

    test_stale_version_rejected(
        store,
        event_3,
    )

    test_missing_expected_version_rejected(
        store,
        event_3,
    )

    test_duplicate_cursor_rejected(
        store,
        event_2,
    )

    test_cursor_regression_rejected(
        store,
        older_event,
    )

    test_consumer_isolation(
        store,
        event_1,
    )

    test_stream_isolation(
        store,
        event_1,
    )

    test_third_advance(
        store,
        event_3,
    )

    store.close()

    test_reopen_durability(
        database_path
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "SQLite Consumer Checkpoint Store Test ==="
    )

    with tempfile.TemporaryDirectory(
        prefix="factory-ax-checkpoint-"
    ) as temp_dir:
        database_path = (
            Path(temp_dir)
            / "consumer_checkpoints_test.db"
        )

        print(
            f"TEST DB = {database_path}"
        )

        run_tests(
            database_path
        )

    print()
    print(
        "=== SQLite Checkpoint Store Test Summary ==="
    )

    print(
        "INITIAL GET             = PASS"
    )
    print(
        "FIRST ADVANCE           = PASS"
    )
    print(
        "SECOND ADVANCE          = PASS"
    )
    print(
        "STALE VERSION           = PASS"
    )
    print(
        "MISSING VERSION         = PASS"
    )
    print(
        "DUPLICATE CURSOR        = PASS"
    )
    print(
        "CURSOR REGRESSION       = PASS"
    )
    print(
        "CONSUMER ISOLATION      = PASS"
    )
    print(
        "STREAM ISOLATION        = PASS"
    )
    print(
        "VALID ADVANCE AFTER ERR = PASS"
    )
    print(
        "REOPEN DURABILITY       = PASS"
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