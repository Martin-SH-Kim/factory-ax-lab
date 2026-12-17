from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

import run_event_dispatcher as runner

from consumer_contracts import (
    ConsumerCheckpoint,
)

from event_dispatcher import (
    DispatchResult,
    DispatchStopReason,
)


# ============================================================================
# Constants
# ============================================================================

CONSUMER_ID = "aas-phase-projector"
STREAM_ID = "equipment-phase-events"

BASE_TIME = datetime(
    2026,
    12,
    15,
    0,
    0,
    0,
    tzinfo=UTC,
)


# ============================================================================
# Event helpers
# ============================================================================


def build_event(
    index: int,
) -> dict[str, Any]:
    """
    Build deterministic Event data suitable for Runner ordering and
    checkpoint filtering tests.

    These tests exercise Runner orchestration rather than Event V2
    business validation.
    """

    occurred_at = (
        BASE_TIME
        + timedelta(seconds=index)
    )

    observed_at = (
        occurred_at
        + timedelta(milliseconds=100)
    )

    event_id = UUID(
        f"019b1f68-{index:04x}-7000-8000-{index:012x}"
    )

    return {
        "eventId": str(event_id),
        "eventType": "equipment.phase.changed",
        "eventVersion": "v2",
        "occurredAt": (
            occurred_at
            .isoformat(
                timespec="microseconds"
            )
            .replace(
                "+00:00",
                "Z",
            )
        ),
        "observedAt": (
            observed_at
            .isoformat(
                timespec="microseconds"
            )
            .replace(
                "+00:00",
                "Z",
            )
        ),
        "plantId": "PLANT-001",
        "source": {
            "type": "SIMULATOR",
            "id": "runner-regression-test",
        },
        "correlationId": "BATCH-RUNNER-TEST",
        "causationId": None,
        "payload": {
            "processId": "PROC-101",
            "equipmentId": "EQ-101",
            "previousPhase": "INACTIVE",
            "currentPhase": "STARTING",
            "batchId": "BATCH-RUNNER-TEST",
        },
    }


def build_events(
    count: int,
    *,
    start: int = 1,
) -> list[dict[str, Any]]:
    return [
        build_event(index)
        for index in range(
            start,
            start + count,
        )
    ]


# ============================================================================
# Test doubles
# ============================================================================


class FakeEventStore:
    def __init__(
        self,
        events: list[dict[str, Any]],
    ) -> None:
        self._events = list(events)
        self.closed = False

    @property
    def database_path(self) -> Path:
        return Path(
            r"C:\fake\equipment_phase_events.db"
        )

    def all_events(
        self,
    ) -> list[dict[str, Any]]:
        return list(self._events)

    def count(self) -> int:
        return len(self._events)

    def verify_integrity(self) -> int:
        return len(self._events)

    def close(self) -> None:
        self.closed = True


class FakeCheckpointStore:
    def __init__(self) -> None:
        self.checkpoint: (
            ConsumerCheckpoint | None
        ) = None

        self.closed = False

    @property
    def database_path(self) -> Path:
        return Path(
            r"C:\fake\event_consumer_checkpoints.db"
        )

    def get(
        self,
        *,
        consumer_id: str,
        stream_id: str,
    ) -> ConsumerCheckpoint | None:
        assert consumer_id == CONSUMER_ID
        assert stream_id == STREAM_ID

        return self.checkpoint

    def set_checkpoint_from_event(
        self,
        event: dict[str, Any],
        *,
        processed_count: int,
        version: int,
    ) -> None:
        occurred_at = datetime.fromisoformat(
            event["occurredAt"].replace(
                "Z",
                "+00:00",
            )
        )

        observed_at = datetime.fromisoformat(
            event["observedAt"].replace(
                "Z",
                "+00:00",
            )
        )

        self.checkpoint = ConsumerCheckpoint(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            last_event_id=UUID(
                event["eventId"]
            ),
            last_occurred_at=occurred_at,
            last_observed_at=observed_at,
            checkpointed_at=datetime.now(UTC),
            processed_count=processed_count,
            version=version,
        )

    def close(self) -> None:
        self.closed = True


class FakeProjector:
    @property
    def consumer_id(self) -> str:
        return CONSUMER_ID


class FakeIdentityResolver:
    plant_id = "PLANT-001"
    equipment_count = 15


class RecordingDispatcher:
    """
    Successful Dispatcher test double.

    Runner batch-selection behavior is observable through calls.
    """

    def __init__(
        self,
        checkpoint_store: FakeCheckpointStore,
    ) -> None:
        self.checkpoint_store = (
            checkpoint_store
        )

        self.calls: list[
            list[dict[str, Any]]
        ] = []

    def dispatch(
        self,
        *,
        consumer,
        events: list[dict[str, Any]],
    ) -> DispatchResult:
        self.calls.append(
            list(events)
        )

        for event in events:
            current = (
                self.checkpoint_store
                .checkpoint
            )

            if current is None:
                processed_count = 1
                version = 1

            else:
                processed_count = (
                    current.processed_count
                    + 1
                )

                version = (
                    current.version + 1
                )

            self.checkpoint_store.set_checkpoint_from_event(
                event,
                processed_count=processed_count,
                version=version,
            )

        last_event_id = (
            events[-1]["eventId"]
            if events
            else (
                str(
                    self.checkpoint_store
                    .checkpoint
                    .last_event_id
                )
                if (
                    self.checkpoint_store
                    .checkpoint
                    is not None
                )
                else None
            )
        )

        return DispatchResult(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            events_available=len(events),
            events_attempted=len(events),
            events_succeeded=len(events),
            last_successful_event_id=(
                last_event_id
            ),
            stopped=False,
            stop_reason=(
                DispatchStopReason
                .END_OF_STREAM
            ),
            failed_event_id=None,
            detail=(
                "Synthetic successful dispatch."
            ),
        )


class RetryableDispatcher:
    def __init__(self) -> None:
        self.calls = 0

    def dispatch(
        self,
        *,
        consumer,
        events: list[dict[str, Any]],
    ) -> DispatchResult:
        self.calls += 1

        failed_event_id = (
            events[0]["eventId"]
            if events
            else None
        )

        return DispatchResult(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            events_available=len(events),
            events_attempted=(
                1 if events else 0
            ),
            events_succeeded=0,
            last_successful_event_id=None,
            stopped=True,
            stop_reason=(
                DispatchStopReason
                .RETRYABLE_FAILURE
            ),
            failed_event_id=(
                failed_event_id
            ),
            detail=(
                "Synthetic retryable failure."
            ),
        )


class PermanentFailureDispatcher:
    def dispatch(
        self,
        *,
        consumer,
        events: list[dict[str, Any]],
    ) -> DispatchResult:
        failed_event_id = (
            events[0]["eventId"]
            if events
            else None
        )

        return DispatchResult(
            consumer_id=CONSUMER_ID,
            stream_id=STREAM_ID,
            events_available=len(events),
            events_attempted=(
                1 if events else 0
            ),
            events_succeeded=0,
            last_successful_event_id=None,
            stopped=True,
            stop_reason=(
                DispatchStopReason
                .PERMANENT_FAILURE
            ),
            failed_event_id=(
                failed_event_id
            ),
            detail=(
                "Synthetic permanent failure."
            ),
        )


class InterruptingDispatcher:
    def dispatch(
        self,
        *,
        consumer,
        events: list[dict[str, Any]],
    ) -> DispatchResult:
        raise KeyboardInterrupt


# ============================================================================
# Runtime helper
# ============================================================================


def build_runtime(
    *,
    events: list[dict[str, Any]],
    dataset_batch_size: int = 100,
    checkpoint_store: (
        FakeCheckpointStore | None
    ) = None,
    dispatcher=None,
    once: bool = True,
) -> runner.DispatcherRuntime:
    event_store = FakeEventStore(
        events
    )

    store = (
        checkpoint_store
        if checkpoint_store is not None
        else FakeCheckpointStore()
    )

    selected_dispatcher = (
        dispatcher
        if dispatcher is not None
        else RecordingDispatcher(
            store
        )
    )

    config = runner.RunnerConfig(
        once=once,
        batch_size=dataset_batch_size,
        poll_interval_seconds=0.0,
        event_database_path=Path(
            r"C:\fake\equipment_phase_events.db"
        ),
        checkpoint_database_path=Path(
            r"C:\fake\event_consumer_checkpoints.db"
        ),
        plant_registry_path=Path(
            r"C:\fake\plant_registry.json"
        ),
        basyx_base_url=(
            "http://localhost:8082"
        ),
        http_timeout_seconds=5.0,
        stream_id=STREAM_ID,
        consumer_id=CONSUMER_ID,
    )

    return runner.DispatcherRuntime(
        config=config,
        event_store=event_store,
        checkpoint_store=store,
        projector=FakeProjector(),
        dispatcher=selected_dispatcher,
        identity_context_resolver=(
            FakeIdentityResolver()
        ),
    )


# ============================================================================
# select_cycle_events
# ============================================================================


def test_select_cycle_events_bounds_backlog() -> None:
    events = build_events(
        250
    )

    selected = (
        runner.select_cycle_events(
            events=events,
            checkpoint=None,
            batch_size=100,
        )
    )

    assert len(selected) == 100

    assert (
        selected[0]["eventId"]
        == events[0]["eventId"]
    )

    assert (
        selected[-1]["eventId"]
        == events[99]["eventId"]
    )


def test_select_cycle_events_starts_after_checkpoint() -> None:
    events = build_events(
        10
    )

    store = FakeCheckpointStore()

    store.set_checkpoint_from_event(
        events[4],
        processed_count=5,
        version=5,
    )

    selected = (
        runner.select_cycle_events(
            events=events,
            checkpoint=store.checkpoint,
            batch_size=100,
        )
    )

    assert len(selected) == 5

    assert (
        selected[0]["eventId"]
        == events[5]["eventId"]
    )

    assert (
        selected[-1]["eventId"]
        == events[9]["eventId"]
    )


def test_select_cycle_events_returns_empty_at_latest_checkpoint() -> None:
    events = build_events(
        10
    )

    store = FakeCheckpointStore()

    store.set_checkpoint_from_event(
        events[-1],
        processed_count=10,
        version=10,
    )

    selected = (
        runner.select_cycle_events(
            events=events,
            checkpoint=store.checkpoint,
            batch_size=100,
        )
    )

    assert selected == []


# ============================================================================
# One-shot
# ============================================================================


def test_run_once_processes_only_one_bounded_batch() -> None:
    checkpoint_store = (
        FakeCheckpointStore()
    )

    dispatcher = RecordingDispatcher(
        checkpoint_store
    )

    runtime = build_runtime(
        events=build_events(250),
        dataset_batch_size=100,
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=dispatcher,
        once=True,
    )

    exit_code = runner.run_once(
        runtime
    )

    assert (
        exit_code
        == runner.EXIT_SUCCESS
    )

    assert len(
        dispatcher.calls
    ) == 1

    assert len(
        dispatcher.calls[0]
    ) == 100

    assert (
        checkpoint_store
        .checkpoint
        is not None
    )

    assert (
        checkpoint_store
        .checkpoint
        .processed_count
        == 100
    )


def test_run_once_empty_backlog_is_success() -> None:
    checkpoint_store = (
        FakeCheckpointStore()
    )

    events = build_events(
        10
    )

    checkpoint_store.set_checkpoint_from_event(
        events[-1],
        processed_count=10,
        version=10,
    )

    dispatcher = RecordingDispatcher(
        checkpoint_store
    )

    runtime = build_runtime(
        events=events,
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=dispatcher,
        once=True,
    )

    exit_code = runner.run_once(
        runtime
    )

    assert (
        exit_code
        == runner.EXIT_SUCCESS
    )

    assert len(
        dispatcher.calls
    ) == 1

    assert (
        dispatcher.calls[0]
        == []
    )


def test_restart_uses_existing_checkpoint() -> None:
    checkpoint_store = (
        FakeCheckpointStore()
    )

    events = build_events(
        250
    )

    first_dispatcher = (
        RecordingDispatcher(
            checkpoint_store
        )
    )

    first_runtime = build_runtime(
        events=events,
        dataset_batch_size=100,
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=(
            first_dispatcher
        ),
    )

    first_exit = runner.run_once(
        first_runtime
    )

    assert (
        first_exit
        == runner.EXIT_SUCCESS
    )

    assert (
        checkpoint_store
        .checkpoint
        .processed_count
        == 100
    )

    second_dispatcher = (
        RecordingDispatcher(
            checkpoint_store
        )
    )

    second_runtime = build_runtime(
        events=events,
        dataset_batch_size=100,
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=(
            second_dispatcher
        ),
    )

    second_exit = runner.run_once(
        second_runtime
    )

    assert (
        second_exit
        == runner.EXIT_SUCCESS
    )

    assert len(
        second_dispatcher.calls
    ) == 1

    second_batch = (
        second_dispatcher.calls[0]
    )

    assert len(
        second_batch
    ) == 100

    assert (
        second_batch[0]["eventId"]
        == events[100]["eventId"]
    )

    assert (
        checkpoint_store
        .checkpoint
        .processed_count
        == 200
    )


# ============================================================================
# Continuous
# ============================================================================


def test_continuous_catchup_batches_are_100_100_50(
    monkeypatch,
) -> None:
    checkpoint_store = (
        FakeCheckpointStore()
    )

    dispatcher = RecordingDispatcher(
        checkpoint_store
    )

    runtime = build_runtime(
        events=build_events(250),
        dataset_batch_size=100,
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=dispatcher,
        once=False,
    )

    sleep_calls = 0

    def fake_sleep(
        seconds: float,
    ) -> None:
        nonlocal sleep_calls

        sleep_calls += 1

        # Cycles:
        # 1 = 100
        # 2 = 100
        # 3 = 50
        # Stop immediately after cycle 3.
        if sleep_calls >= 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(
        runner.time,
        "sleep",
        fake_sleep,
    )

    with pytest.raises(
        KeyboardInterrupt
    ):
        runner.run_continuous(
            runtime
        )

    batch_sizes = [
        len(call)
        for call in dispatcher.calls
    ]

    assert batch_sizes == [
        100,
        100,
        50,
    ]

    assert (
        checkpoint_store
        .checkpoint
        .processed_count
        == 250
    )


def test_continuous_empty_backlog_keeps_polling(
    monkeypatch,
) -> None:
    checkpoint_store = (
        FakeCheckpointStore()
    )

    events = build_events(
        5
    )

    checkpoint_store.set_checkpoint_from_event(
        events[-1],
        processed_count=5,
        version=5,
    )

    dispatcher = RecordingDispatcher(
        checkpoint_store
    )

    runtime = build_runtime(
        events=events,
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=dispatcher,
        once=False,
    )

    sleep_calls = 0

    def fake_sleep(
        seconds: float,
    ) -> None:
        nonlocal sleep_calls

        sleep_calls += 1

        if sleep_calls >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(
        runner.time,
        "sleep",
        fake_sleep,
    )

    with pytest.raises(
        KeyboardInterrupt
    ):
        runner.run_continuous(
            runtime
        )

    assert len(
        dispatcher.calls
    ) == 2

    assert all(
        call == []
        for call in dispatcher.calls
    )


# ============================================================================
# Failure semantics
# ============================================================================


def test_once_retryable_failure_returns_exit_1() -> None:
    runtime = build_runtime(
        events=build_events(1),
        dispatcher=(
            RetryableDispatcher()
        ),
        once=True,
    )

    exit_code = runner.run_once(
        runtime
    )

    assert (
        exit_code
        == runner.EXIT_DISPATCH_FAILURE
    )


def test_continuous_retryable_failure_retries_same_event(
    monkeypatch,
) -> None:
    checkpoint_store = (
        FakeCheckpointStore()
    )

    dispatcher = (
        RetryableDispatcher()
    )

    runtime = build_runtime(
        events=build_events(1),
        checkpoint_store=(
            checkpoint_store
        ),
        dispatcher=dispatcher,
        once=False,
    )

    sleep_calls = 0

    def fake_sleep(
        seconds: float,
    ) -> None:
        nonlocal sleep_calls

        sleep_calls += 1

        if sleep_calls >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(
        runner.time,
        "sleep",
        fake_sleep,
    )

    with pytest.raises(
        KeyboardInterrupt
    ):
        runner.run_continuous(
            runtime
        )

    assert dispatcher.calls == 2

    # Failure must not manufacture or advance a checkpoint.
    assert (
        checkpoint_store
        .checkpoint
        is None
    )


def test_permanent_failure_returns_exit_1() -> None:
    runtime = build_runtime(
        events=build_events(1),
        dispatcher=(
            PermanentFailureDispatcher()
        ),
        once=True,
    )

    exit_code = runner.run_once(
        runtime
    )

    assert (
        exit_code
        == runner.EXIT_DISPATCH_FAILURE
    )


def test_continuous_permanent_failure_exits_without_retry() -> None:
    runtime = build_runtime(
        events=build_events(1),
        dispatcher=(
            PermanentFailureDispatcher()
        ),
        once=False,
    )

    exit_code = (
        runner.run_continuous(
            runtime
        )
    )

    assert (
        exit_code
        == runner.EXIT_DISPATCH_FAILURE
    )


# ============================================================================
# main() exit behavior
# ============================================================================


def test_main_bootstrap_failure_returns_exit_2(
    monkeypatch,
) -> None:
    args = argparse.Namespace(
        once=True,
        batch_size=100,
        poll_interval=2.0,
        event_db=Path(
            r"C:\fake\events.db"
        ),
        checkpoint_db=Path(
            r"C:\fake\checkpoints.db"
        ),
        registry=Path(
            r"C:\fake\registry.json"
        ),
        basyx_url=(
            "http://localhost:8082"
        ),
        http_timeout=5.0,
        stream_id=STREAM_ID,
        consumer_id=CONSUMER_ID,
    )

    monkeypatch.setattr(
        runner,
        "parse_args",
        lambda argv=None: args,
    )

    monkeypatch.setattr(
        runner,
        "build_runtime",
        lambda config: (
            (_ for _ in ())
            .throw(
                runner.DispatcherBootstrapError(
                    "Synthetic bootstrap failure."
                )
            )
        ),
    )

    exit_code = runner.main(
        []
    )

    assert (
        exit_code
        == runner.EXIT_BOOTSTRAP_FAILURE
    )


def test_main_keyboard_interrupt_returns_130(
    monkeypatch,
) -> None:
    runtime = build_runtime(
        events=build_events(1),
        dispatcher=(
            InterruptingDispatcher()
        ),
        once=True,
    )

    args = argparse.Namespace(
        once=True,
        batch_size=100,
        poll_interval=2.0,
        event_db=Path(
            r"C:\fake\events.db"
        ),
        checkpoint_db=Path(
            r"C:\fake\checkpoints.db"
        ),
        registry=Path(
            r"C:\fake\registry.json"
        ),
        basyx_url=(
            "http://localhost:8082"
        ),
        http_timeout=5.0,
        stream_id=STREAM_ID,
        consumer_id=CONSUMER_ID,
    )

    monkeypatch.setattr(
        runner,
        "parse_args",
        lambda argv=None: args,
    )

    monkeypatch.setattr(
        runner,
        "build_runtime",
        lambda config: runtime,
    )

    monkeypatch.setattr(
        runner,
        "print_startup",
        lambda runtime: None,
    )

    exit_code = runner.main(
        []
    )

    assert (
        exit_code
        == runner.EXIT_INTERRUPTED
    )

    assert (
        runtime.event_store.closed
        is True
    )

    assert (
        runtime.checkpoint_store.closed
        is True
    )


# ============================================================================
# Resource lifecycle
# ============================================================================


def test_runtime_close_closes_owned_stores() -> None:
    runtime = build_runtime(
        events=[]
    )

    assert (
        runtime.event_store.closed
        is False
    )

    assert (
        runtime.checkpoint_store.closed
        is False
    )

    runtime.close()

    assert (
        runtime.event_store.closed
        is True
    )

    assert (
        runtime.checkpoint_store.closed
        is True
    )