from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from consumer_contracts import (
    CheckpointContractError,
    ConsumerCheckpoint,
    ConsumerContractError,
    ConsumerResult,
    ConsumerStatus,
    should_advance_checkpoint,
    should_stop_consumer_stream,
)


# ============================================================================
# Constants
# ============================================================================


CONSUMER_ID = "aas-phase-projector"
STREAM_ID = "equipment-phase"

EVENT_ID = UUID(
    "019b1f68-7f00-7000-8000-000000000001"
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
        f"EXPECTED EXCEPTION = {exception_type.__name__}"
    )


# ============================================================================
# Builders
# ============================================================================


def build_result(
    status: ConsumerStatus,
) -> ConsumerResult:
    return ConsumerResult(
        consumer_id=CONSUMER_ID,
        event_id=EVENT_ID,
        status=status,
        detail="Contract test result.",
    )


def build_checkpoint() -> ConsumerCheckpoint:
    return ConsumerCheckpoint(
        consumer_id=CONSUMER_ID,
        stream_id=STREAM_ID,
        last_event_id=EVENT_ID,
        last_occurred_at=BASE_TIME,
        last_observed_at=(
            BASE_TIME
            + timedelta(milliseconds=100)
        ),
        checkpointed_at=(
            BASE_TIME
            + timedelta(milliseconds=200)
        ),
        processed_count=1,
        version=1,
    )


# ============================================================================
# TEST 1
# SUCCESS advances checkpoint.
# ============================================================================


def test_success() -> None:
    print()
    print(
        "--- TEST 1: SUCCESS ---"
    )

    result = build_result(
        ConsumerStatus.SUCCESS
    )

    assert_true(
        result.status.is_success,
        "SUCCESS belongs to success family.",
    )

    assert_true(
        result.advances_checkpoint,
        "SUCCESS advances checkpoint.",
    )

    assert_equal(
        should_advance_checkpoint(result),
        True,
        "Dispatcher policy advances SUCCESS.",
    )

    assert_equal(
        should_stop_consumer_stream(result),
        False,
        "SUCCESS does not stop Consumer stream.",
    )


# ============================================================================
# TEST 2
# ALREADY_APPLIED advances checkpoint.
# ============================================================================


def test_already_applied() -> None:
    print()
    print(
        "--- TEST 2: ALREADY_APPLIED ---"
    )

    result = build_result(
        ConsumerStatus.ALREADY_APPLIED
    )

    assert_true(
        result.status.is_success,
        "ALREADY_APPLIED belongs to success family.",
    )

    assert_true(
        result.advances_checkpoint,
        "ALREADY_APPLIED advances checkpoint.",
    )

    assert_equal(
        should_stop_consumer_stream(result),
        False,
        "ALREADY_APPLIED does not stop Consumer stream.",
    )


# ============================================================================
# TEST 3
# SKIPPED is successful delivery semantics.
# ============================================================================


def test_skipped() -> None:
    print()
    print(
        "--- TEST 3: SKIPPED ---"
    )

    result = build_result(
        ConsumerStatus.SKIPPED
    )

    assert_true(
        result.status.is_success,
        "SKIPPED belongs to success family.",
    )

    assert_true(
        result.advances_checkpoint,
        "SKIPPED advances checkpoint.",
    )

    assert_equal(
        should_stop_consumer_stream(result),
        False,
        "SKIPPED does not stop Consumer stream.",
    )


# ============================================================================
# TEST 4
# RETRYABLE_FAILURE keeps checkpoint and stops ordered stream.
# ============================================================================


def test_retryable_failure() -> None:
    print()
    print(
        "--- TEST 4: RETRYABLE_FAILURE ---"
    )

    result = build_result(
        ConsumerStatus.RETRYABLE_FAILURE
    )

    assert_true(
        result.status.is_failure,
        "RETRYABLE_FAILURE belongs to failure family.",
    )

    assert_true(
        result.status.is_retryable,
        "RETRYABLE_FAILURE is retryable.",
    )

    assert_equal(
        should_advance_checkpoint(result),
        False,
        "RETRYABLE_FAILURE does not advance checkpoint.",
    )

    assert_equal(
        should_stop_consumer_stream(result),
        True,
        "RETRYABLE_FAILURE stops ordered Consumer stream.",
    )


# ============================================================================
# TEST 5
# PERMANENT_FAILURE keeps checkpoint and stops ordered stream.
# ============================================================================


def test_permanent_failure() -> None:
    print()
    print(
        "--- TEST 5: PERMANENT_FAILURE ---"
    )

    result = build_result(
        ConsumerStatus.PERMANENT_FAILURE
    )

    assert_true(
        result.status.is_failure,
        "PERMANENT_FAILURE belongs to failure family.",
    )

    assert_equal(
        result.status.is_retryable,
        False,
        "PERMANENT_FAILURE is not automatically retryable.",
    )

    assert_equal(
        should_advance_checkpoint(result),
        False,
        "PERMANENT_FAILURE does not advance checkpoint.",
    )

    assert_equal(
        should_stop_consumer_stream(result),
        True,
        "PERMANENT_FAILURE stops ordered Consumer stream.",
    )


# ============================================================================
# TEST 6
# Populated Checkpoint exposes deterministic replay cursor.
# ============================================================================


def test_checkpoint_cursor() -> None:
    print()
    print(
        "--- TEST 6: Populated checkpoint ---"
    )

    checkpoint = build_checkpoint()

    assert_equal(
        checkpoint.checkpoint_key,
        (
            CONSUMER_ID,
            STREAM_ID,
        ),
        "Checkpoint identity is consumer_id + stream_id.",
    )

    assert_true(
        checkpoint.has_cursor,
        "Populated Checkpoint reports cursor availability.",
    )

    assert_equal(
        checkpoint.replay_cursor,
        (
            BASE_TIME,
            BASE_TIME
            + timedelta(milliseconds=100),
            EVENT_ID,
        ),
        "Replay cursor is occurredAt + observedAt + eventId.",
    )

    assert_equal(
        checkpoint.processed_count,
        1,
        "Processed count is preserved.",
    )

    assert_equal(
        checkpoint.version,
        1,
        "Checkpoint version is preserved.",
    )


# ============================================================================
# TEST 7
# Empty Checkpoint is valid bootstrap state.
# ============================================================================


def test_empty_checkpoint() -> None:
    print()
    print(
        "--- TEST 7: Empty checkpoint ---"
    )

    checkpoint = ConsumerCheckpoint(
        consumer_id=CONSUMER_ID,
        stream_id=STREAM_ID,
        last_event_id=None,
        last_occurred_at=None,
        last_observed_at=None,
        checkpointed_at=BASE_TIME,
        processed_count=0,
        version=0,
    )

    assert_equal(
        checkpoint.has_cursor,
        False,
        "Empty Checkpoint has no replay cursor.",
    )

    assert_equal(
        checkpoint.replay_cursor,
        None,
        "Empty Checkpoint replay cursor is None.",
    )

    assert_equal(
        checkpoint.processed_count,
        0,
        "Empty Checkpoint processed_count is zero.",
    )


# ============================================================================
# TEST 8
# Partial cursor is forbidden.
# ============================================================================


def test_partial_cursor_rejected() -> None:
    print()
    print(
        "--- TEST 8: Partial cursor rejection ---"
    )

    def action() -> None:
        ConsumerCheckpoint(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            last_event_id=EVENT_ID,
            last_occurred_at=None,
            last_observed_at=None,
            checkpointed_at=BASE_TIME,
            processed_count=0,
            version=0,
        )

    assert_raises(
        CheckpointContractError,
        action,
        "Partial Checkpoint cursor is rejected.",
    )


# ============================================================================
# TEST 9
# occurredAt later than observedAt is forbidden.
# ============================================================================


def test_invalid_time_order_rejected() -> None:
    print()
    print(
        "--- TEST 9: Invalid cursor time ordering ---"
    )

    def action() -> None:
        ConsumerCheckpoint(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            last_event_id=EVENT_ID,
            last_occurred_at=(
                BASE_TIME
                + timedelta(seconds=10)
            ),
            last_observed_at=BASE_TIME,
            checkpointed_at=(
                BASE_TIME
                + timedelta(seconds=11)
            ),
            processed_count=1,
            version=1,
        )

    assert_raises(
        CheckpointContractError,
        action,
        "Checkpoint rejects occurredAt later than observedAt.",
    )


# ============================================================================
# TEST 10
# Empty cursor cannot claim processed Events.
# ============================================================================


def test_empty_cursor_processed_count_rejected() -> None:
    print()
    print(
        "--- TEST 10: Empty cursor / processed count ---"
    )

    def action() -> None:
        ConsumerCheckpoint(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            last_event_id=None,
            last_occurred_at=None,
            last_observed_at=None,
            checkpointed_at=BASE_TIME,
            processed_count=1,
            version=0,
        )

    assert_raises(
        CheckpointContractError,
        action,
        "Empty cursor cannot have processed_count greater than zero.",
    )


# ============================================================================
# TEST 11
# Negative counters are forbidden.
# ============================================================================


def test_negative_values_rejected() -> None:
    print()
    print(
        "--- TEST 11: Negative value rejection ---"
    )

    def negative_processed_count() -> None:
        ConsumerCheckpoint(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            last_event_id=None,
            last_occurred_at=None,
            last_observed_at=None,
            checkpointed_at=BASE_TIME,
            processed_count=-1,
            version=0,
        )

    assert_raises(
        CheckpointContractError,
        negative_processed_count,
        "Negative processed_count is rejected.",
    )

    def negative_version() -> None:
        ConsumerCheckpoint(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            last_event_id=None,
            last_occurred_at=None,
            last_observed_at=None,
            checkpointed_at=BASE_TIME,
            processed_count=0,
            version=-1,
        )

    assert_raises(
        CheckpointContractError,
        negative_version,
        "Negative version is rejected.",
    )


# ============================================================================
# TEST 12
# ConsumerResult validates identity and status.
# ============================================================================


def test_consumer_result_validation() -> None:
    print()
    print(
        "--- TEST 12: ConsumerResult validation ---"
    )

    def empty_consumer_id() -> None:
        ConsumerResult(
            consumer_id="",
            event_id=EVENT_ID,
            status=ConsumerStatus.SUCCESS,
        )

    assert_raises(
        ConsumerContractError,
        empty_consumer_id,
        "ConsumerResult rejects empty consumer_id.",
    )

    def invalid_event_id() -> None:
        ConsumerResult(
            consumer_id=CONSUMER_ID,
            event_id="not-a-uuid",
            status=ConsumerStatus.SUCCESS,
        )

    assert_raises(
        ConsumerContractError,
        invalid_event_id,
        "ConsumerResult rejects invalid event_id.",
    )

    def invalid_status() -> None:
        ConsumerResult(
            consumer_id=CONSUMER_ID,
            event_id=EVENT_ID,
            status="SUCCESS",
        )

    assert_raises(
        ConsumerContractError,
        invalid_status,
        "ConsumerResult rejects raw string status.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Consumer Contracts Self-Test ==="
    )

    test_success()
    test_already_applied()
    test_skipped()

    test_retryable_failure()
    test_permanent_failure()

    test_checkpoint_cursor()
    test_empty_checkpoint()

    test_partial_cursor_rejected()
    test_invalid_time_order_rejected()
    test_empty_cursor_processed_count_rejected()
    test_negative_values_rejected()

    test_consumer_result_validation()

    print()
    print(
        "=== Consumer Contracts Test Summary ==="
    )

    print(
        "SUCCESS semantics             = PASS"
    )
    print(
        "ALREADY_APPLIED semantics     = PASS"
    )
    print(
        "SKIPPED semantics             = PASS"
    )
    print(
        "RETRYABLE_FAILURE semantics   = PASS"
    )
    print(
        "PERMANENT_FAILURE semantics   = PASS"
    )
    print(
        "Checkpoint replay cursor      = PASS"
    )
    print(
        "Empty checkpoint bootstrap    = PASS"
    )
    print(
        "Partial cursor rejection      = PASS"
    )
    print(
        "Timestamp ordering            = PASS"
    )
    print(
        "Counter/version validation    = PASS"
    )
    print(
        "ConsumerResult validation     = PASS"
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