from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from consumer_contracts import (
    ConsumerResult,
    ConsumerStatus,
)
from sqlite_checkpoint_store import (
    CheckpointStoreError,
    SQLiteConsumerCheckpointStore,
)

# Contract-first import.
#
# event_dispatcher.py will be implemented after these tests define
# the required V1 public contract.
from event_dispatcher import (
    DispatchStopReason,
    EquipmentPhaseEventDispatcher,
)


# ============================================================================
# Constants
# ============================================================================


STREAM_ID = "equipment-phase"

CONSUMER_A = "aas-phase-projector"
CONSUMER_B = "analytics-phase-consumer"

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
# Event helpers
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
    sequence: int,
) -> dict[str, Any]:
    occurred_at = (
        BASE_TIME
        + timedelta(seconds=sequence * 10)
    )

    observed_at = (
        occurred_at
        + timedelta(milliseconds=100)
    )

    event_id = (
        "019b1f68-7f00-7000-8000-"
        f"{sequence:012d}"
    )

    previous_phase = (
        "HEATING"
        if sequence == 1
        else f"PHASE-{sequence - 1}"
    )

    current_phase = (
        f"PHASE-{sequence}"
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
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": "BATCH-DISPATCH-TEST-001",
        "causationId": None,
        "payload": {
            "processId": "PROC-101",
            "equipmentId": "EQ-101",
            "previousPhase": previous_phase,
            "currentPhase": current_phase,
            "batchId": "BATCH-DISPATCH-TEST-001",
        },
    }


@pytest.fixture
def events() -> list[dict[str, Any]]:
    return [
        build_event(1),
        build_event(2),
        build_event(3),
        build_event(4),
    ]


@pytest.fixture
def checkpoint_store(
    tmp_path: Path,
) -> SQLiteConsumerCheckpointStore:
    database_path = (
        tmp_path
        / "dispatcher_checkpoints.db"
    )

    return SQLiteConsumerCheckpointStore(
        database_path
    )


# ============================================================================
# Test Consumers
# ============================================================================


class ScriptedConsumer:
    """
    Consumer with deterministic per-Event outcomes.

    Unspecified Events default to SUCCESS.
    """

    def __init__(
        self,
        *,
        consumer_id: str,
        outcomes: dict[str, ConsumerStatus] | None = None,
    ) -> None:
        self._consumer_id = consumer_id
        self._outcomes = outcomes or {}

        self.received_event_ids: list[str] = []

    @property
    def consumer_id(
        self,
    ) -> str:
        return self._consumer_id

    def consume(
        self,
        event: dict[str, Any],
    ) -> ConsumerResult:
        event_id = event["eventId"]

        self.received_event_ids.append(
            event_id
        )

        status = self._outcomes.get(
            event_id,
            ConsumerStatus.SUCCESS,
        )

        return ConsumerResult(
            consumer_id=self.consumer_id,
            event_id=event_id,
            status=status,
            detail=(
                f"Scripted result: {status.value}"
            ),
        )


class RaisingConsumer:
    """
    Consumer that raises on one configured Event.
    """

    def __init__(
        self,
        *,
        consumer_id: str,
        raise_event_id: str,
    ) -> None:
        self._consumer_id = consumer_id
        self._raise_event_id = raise_event_id

        self.received_event_ids: list[str] = []

    @property
    def consumer_id(
        self,
    ) -> str:
        return self._consumer_id

    def consume(
        self,
        event: dict[str, Any],
    ) -> ConsumerResult:
        event_id = event["eventId"]

        self.received_event_ids.append(
            event_id
        )

        if event_id == self._raise_event_id:
            raise RuntimeError(
                "Injected downstream failure."
            )

        return ConsumerResult(
            consumer_id=self.consumer_id,
            event_id=event_id,
            status=ConsumerStatus.SUCCESS,
        )


class FailAdvanceCheckpointStore:
    """
    Checkpoint wrapper that can inject one advance failure.
    """

    def __init__(
        self,
        delegate: SQLiteConsumerCheckpointStore,
    ) -> None:
        self._delegate = delegate
        self._fail_next = False

    def fail_next_advance(
        self,
    ) -> None:
        self._fail_next = True

    def get(
        self,
        *,
        consumer_id: str,
        stream_id: str,
    ):
        return self._delegate.get(
            consumer_id=consumer_id,
            stream_id=stream_id,
        )

    def advance(
        self,
        *,
        consumer_id: str,
        stream_id: str,
        event: dict[str, Any],
        expected_version: int | None,
    ):
        if self._fail_next:
            self._fail_next = False

            raise CheckpointStoreError(
                "Injected checkpoint advance failure."
            )

        return self._delegate.advance(
            consumer_id=consumer_id,
            stream_id=stream_id,
            event=event,
            expected_version=expected_version,
        )


# ============================================================================
# Dispatcher factory
# ============================================================================


def build_dispatcher(
    checkpoint_store,
) -> EquipmentPhaseEventDispatcher:
    return EquipmentPhaseEventDispatcher(
        stream_id=STREAM_ID,
        checkpoint_store=checkpoint_store,
    )


# ============================================================================
# GROUP A
# Success semantics
# ============================================================================


@pytest.mark.parametrize(
    "status",
    [
        ConsumerStatus.SUCCESS,
        ConsumerStatus.ALREADY_APPLIED,
        ConsumerStatus.SKIPPED,
    ],
)
def test_success_family_advances_checkpoint(
    checkpoint_store,
    events,
    status,
) -> None:
    """
    All success-family results advance Consumer progress.
    """
    event = events[0]

    consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
        outcomes={
            event["eventId"]: status,
        },
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=[
            event
        ],
    )

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        str(checkpoint.last_event_id)
        == event["eventId"]
    )

    assert checkpoint.processed_count == 1
    assert checkpoint.version == 1

    assert result.events_available == 1
    assert result.events_attempted == 1
    assert result.events_succeeded == 1

    assert result.stopped is False
    assert result.stop_reason == DispatchStopReason.END_OF_STREAM

    assert result.failed_event_id is None
    assert (
        result.last_successful_event_id
        == event["eventId"]
    )


def test_full_backlog_success_advances_to_last_event(
    checkpoint_store,
    events,
) -> None:
    """
    Entire successful backlog is delivered in order.
    """
    consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=events,
    )

    assert consumer.received_event_ids == [
        event["eventId"]
        for event in events
    ]

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        str(checkpoint.last_event_id)
        == events[-1]["eventId"]
    )

    assert checkpoint.processed_count == 4
    assert checkpoint.version == 4

    assert result.events_available == 4
    assert result.events_attempted == 4
    assert result.events_succeeded == 4
    assert result.stopped is False

    assert result.stop_reason == DispatchStopReason.END_OF_STREAM


# ============================================================================
# GROUP B
# Consumer failures
# ============================================================================


@pytest.mark.parametrize(
    "failure_status, expected_reason",
    [
        (
            ConsumerStatus.RETRYABLE_FAILURE,
            DispatchStopReason.RETRYABLE_FAILURE,
        ),
        (
            ConsumerStatus.PERMANENT_FAILURE,
            DispatchStopReason.PERMANENT_FAILURE,
        ),
    ],
)
def test_consumer_failure_stops_ordered_stream(
    checkpoint_store,
    events,
    failure_status,
    expected_reason,
) -> None:
    """
    E1/E2 succeed, E3 fails, E4 must not be delivered.
    """
    failing_event = events[2]

    consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
        outcomes={
            failing_event["eventId"]: failure_status,
        },
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=events,
    )

    assert consumer.received_event_ids == [
        events[0]["eventId"],
        events[1]["eventId"],
        events[2]["eventId"],
    ]

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        str(checkpoint.last_event_id)
        == events[1]["eventId"]
    )

    assert checkpoint.processed_count == 2
    assert checkpoint.version == 2

    assert result.events_available == 4
    assert result.events_attempted == 3
    assert result.events_succeeded == 2

    assert result.stopped is True
    assert result.stop_reason == expected_reason

    assert (
        result.failed_event_id
        == failing_event["eventId"]
    )

    assert (
        result.last_successful_event_id
        == events[1]["eventId"]
    )


def test_consumer_exception_keeps_checkpoint(
    checkpoint_store,
    events,
) -> None:
    """
    Unhandled Consumer exception behaves as non-success.

    E3 raises and E4 is not delivered.
    """
    consumer = RaisingConsumer(
        consumer_id=CONSUMER_A,
        raise_event_id=events[2]["eventId"],
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=events,
    )

    assert consumer.received_event_ids == [
        events[0]["eventId"],
        events[1]["eventId"],
        events[2]["eventId"],
    ]

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        str(checkpoint.last_event_id)
        == events[1]["eventId"]
    )

    assert checkpoint.processed_count == 2
    assert checkpoint.version == 2

    assert result.stopped is True

    assert (
        result.stop_reason
        == DispatchStopReason.CONSUMER_EXCEPTION
    )

    assert (
        result.failed_event_id
        == events[2]["eventId"]
    )


# ============================================================================
# GROUP C
# Existing checkpoints / replay
# ============================================================================


def test_existing_checkpoint_skips_already_processed_events(
    checkpoint_store,
    events,
) -> None:
    """
    Existing E2 checkpoint means Dispatcher starts from E3.
    """
    checkpoint_store.advance(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
        event=events[0],
        expected_version=None,
    )

    checkpoint_store.advance(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
        event=events[1],
        expected_version=1,
    )

    consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=events,
    )

    assert consumer.received_event_ids == [
        events[2]["eventId"],
        events[3]["eventId"],
    ]

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        str(checkpoint.last_event_id)
        == events[3]["eventId"]
    )

    assert checkpoint.processed_count == 4
    assert checkpoint.version == 4

    # All four source Events were supplied, but only the two
    # after the persisted cursor were eligible for delivery.
    assert result.events_available == 2
    assert result.events_attempted == 2
    assert result.events_succeeded == 2


def test_checkpoint_failure_stops_before_next_event(
    checkpoint_store,
    events,
) -> None:
    """
    Consumer can succeed while checkpoint persistence fails.

    Dispatcher must not proceed to E2.
    """
    fault_store = FailAdvanceCheckpointStore(
        checkpoint_store
    )

    fault_store.fail_next_advance()

    consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
    )

    dispatcher = build_dispatcher(
        fault_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=events[:2],
    )

    assert consumer.received_event_ids == [
        events[0]["eventId"],
    ]

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is None

    assert result.events_available == 2
    assert result.events_attempted == 1

    # Consumer succeeded, but delivery is not considered safely completed
    # because durable progress could not be committed.
    assert result.events_succeeded == 0

    assert result.stopped is True

    assert (
        result.stop_reason
        == DispatchStopReason.CHECKPOINT_FAILURE
    )

    assert (
        result.failed_event_id
        == events[0]["eventId"]
    )

    assert result.last_successful_event_id is None


def test_restart_replays_from_first_uncheckpointed_event(
    tmp_path,
    events,
) -> None:
    """
    First process:
        E1 SUCCESS
        E2 SUCCESS
        E3 RETRYABLE_FAILURE

    Restart:
        E1/E2 skipped
        E3 retried successfully
        E4 processed

    Final checkpoint must be E4.
    """
    database_path = (
        tmp_path
        / "restart-checkpoints.db"
    )

    first_store = (
        SQLiteConsumerCheckpointStore(
            database_path
        )
    )

    first_consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
        outcomes={
            events[2]["eventId"]:
            ConsumerStatus.RETRYABLE_FAILURE,
        },
    )

    first_dispatcher = build_dispatcher(
        first_store
    )

    first_result = first_dispatcher.dispatch(
        consumer=first_consumer,
        events=events,
    )

    assert first_result.stopped is True

    first_checkpoint = first_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert first_checkpoint is not None

    assert (
        str(first_checkpoint.last_event_id)
        == events[1]["eventId"]
    )

    first_store.close()

    # ------------------------------------------------------------
    # Simulated process restart.
    # ------------------------------------------------------------

    restarted_store = (
        SQLiteConsumerCheckpointStore(
            database_path
        )
    )

    restarted_consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
    )

    restarted_dispatcher = (
        build_dispatcher(
            restarted_store
        )
    )

    restart_result = restarted_dispatcher.dispatch(
        consumer=restarted_consumer,
        events=events,
    )

    assert restarted_consumer.received_event_ids == [
        events[2]["eventId"],
        events[3]["eventId"],
    ]

    final_checkpoint = restarted_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert final_checkpoint is not None

    assert (
        str(final_checkpoint.last_event_id)
        == events[3]["eventId"]
    )

    assert final_checkpoint.processed_count == 4
    assert final_checkpoint.version == 4

    assert restart_result.stopped is False
    assert (
        restart_result.stop_reason
        == DispatchStopReason.END_OF_STREAM
    )


# ============================================================================
# GROUP D
# Consumer isolation
# ============================================================================


def test_consumer_failure_does_not_block_other_consumer(
    checkpoint_store,
    events,
) -> None:
    """
    Consumer A fails at E2.

    Consumer B independently processes E1..E4.
    """
    consumer_a = ScriptedConsumer(
        consumer_id=CONSUMER_A,
        outcomes={
            events[1]["eventId"]:
            ConsumerStatus.RETRYABLE_FAILURE,
        },
    )

    consumer_b = ScriptedConsumer(
        consumer_id=CONSUMER_B,
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result_a = dispatcher.dispatch(
        consumer=consumer_a,
        events=events,
    )

    result_b = dispatcher.dispatch(
        consumer=consumer_b,
        events=events,
    )

    assert result_a.stopped is True
    assert result_b.stopped is False

    assert consumer_a.received_event_ids == [
        events[0]["eventId"],
        events[1]["eventId"],
    ]

    assert consumer_b.received_event_ids == [
        event["eventId"]
        for event in events
    ]

    checkpoint_a = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    checkpoint_b = checkpoint_store.get(
        consumer_id=CONSUMER_B,
        stream_id=STREAM_ID,
    )

    assert checkpoint_a is not None
    assert checkpoint_b is not None

    assert (
        str(checkpoint_a.last_event_id)
        == events[0]["eventId"]
    )

    assert checkpoint_a.processed_count == 1

    assert (
        str(checkpoint_b.last_event_id)
        == events[3]["eventId"]
    )

    assert checkpoint_b.processed_count == 4


# ============================================================================
# Additional result-contract assertions
# ============================================================================


def test_empty_event_list_returns_end_of_stream(
    checkpoint_store,
) -> None:
    consumer = ScriptedConsumer(
        consumer_id=CONSUMER_A,
    )

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=[],
    )

    assert consumer.received_event_ids == []

    assert result.events_available == 0
    assert result.events_attempted == 0
    assert result.events_succeeded == 0

    assert result.stopped is False

    assert (
        result.stop_reason
        == DispatchStopReason.END_OF_STREAM
    )

    assert result.failed_event_id is None
    assert result.last_successful_event_id is None


def test_consumer_result_event_id_must_match_delivered_event(
    checkpoint_store,
    events,
) -> None:
    """
    This test requires Dispatcher to reject a ConsumerResult whose event_id
    does not identify the Event that was actually delivered.
    """

    class WrongEventIdConsumer:
        @property
        def consumer_id(
            self,
        ) -> str:
            return CONSUMER_A

        def consume(
            self,
            event: dict[str, Any],
        ) -> ConsumerResult:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=events[3]["eventId"],
                status=ConsumerStatus.SUCCESS,
            )

    consumer = WrongEventIdConsumer()

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=[
            events[0]
        ],
    )

    checkpoint = checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    )

    assert checkpoint is None

    assert result.stopped is True

    assert (
        result.stop_reason
        == DispatchStopReason.CONSUMER_CONTRACT_FAILURE
    )

    assert (
        result.failed_event_id
        == events[0]["eventId"]
    )


def test_consumer_result_consumer_id_must_match_consumer(
    checkpoint_store,
    events,
) -> None:
    """
    ConsumerResult cannot claim another Consumer identity.
    """

    class WrongConsumerIdConsumer:
        @property
        def consumer_id(
            self,
        ) -> str:
            return CONSUMER_A

        def consume(
            self,
            event: dict[str, Any],
        ) -> ConsumerResult:
            return ConsumerResult(
                consumer_id=CONSUMER_B,
                event_id=event["eventId"],
                status=ConsumerStatus.SUCCESS,
            )

    consumer = WrongConsumerIdConsumer()

    dispatcher = build_dispatcher(
        checkpoint_store
    )

    result = dispatcher.dispatch(
        consumer=consumer,
        events=[
            events[0]
        ],
    )

    assert checkpoint_store.get(
        consumer_id=CONSUMER_A,
        stream_id=STREAM_ID,
    ) is None

    assert result.stopped is True

    assert (
        result.stop_reason
        == DispatchStopReason.CONSUMER_CONTRACT_FAILURE
    )


# ============================================================================
# Intended V1 public contract summary
# ============================================================================

# Required event_dispatcher.py API:
#
# class DispatchStopReason(str, Enum):
#     END_OF_STREAM
#     RETRYABLE_FAILURE
#     PERMANENT_FAILURE
#     CONSUMER_EXCEPTION
#     CONSUMER_CONTRACT_FAILURE
#     CHECKPOINT_FAILURE
#
#
# @dataclass(frozen=True, slots=True)
# class DispatchResult:
#     consumer_id: str
#     stream_id: str
#     events_available: int
#     events_attempted: int
#     events_succeeded: int
#     last_successful_event_id: str | None
#     stopped: bool
#     stop_reason: DispatchStopReason
#     failed_event_id: str | None
#     detail: str
#
#
# class EquipmentPhaseEventDispatcher:
#
#     def __init__(
#         self,
#         *,
#         stream_id: str,
#         checkpoint_store: CheckpointStore,
#     ) -> None:
#         ...
#
#     def dispatch(
#         self,
#         *,
#         consumer: EventConsumer,
#         events: list[dict[str, Any]],
#     ) -> DispatchResult:
#         ...