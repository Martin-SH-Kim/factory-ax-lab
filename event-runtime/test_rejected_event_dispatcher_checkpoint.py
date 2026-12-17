from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from aas_phase_projector import (
    AASPhaseProjection,
    AASPhaseProjector,
)

from consumer_contracts import (
    ConsumerCheckpoint,
)

from event_dispatcher import (
    DispatchStopReason,
    EquipmentPhaseEventDispatcher,
)


STREAM_ID = "equipment-phase-events"

REJECTED_EVENT_ID = (
    "019b1f68-7f00-7000-8000-000000000301"
)

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

BATCH_ID = "BATCH-DISPATCH-REJECTED-001"


def parse_timestamp(
    value: str,
) -> datetime:
    normalized = value

    if normalized.endswith("Z"):
        normalized = (
            normalized[:-1]
            + "+00:00"
        )

    return datetime.fromisoformat(
        normalized
    ).astimezone(UTC)


class RecordingProjectionPort:
    """
    AAS test double.

    Rejected Events must never reach either AAS operation.
    """

    def __init__(self) -> None:
        self.get_current_calls: list[
            tuple[str, str]
        ] = []

        self.apply_calls: list[
            AASPhaseProjection
        ] = []

    def get_current(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> AASPhaseProjection | None:
        self.get_current_calls.append(
            (
                plant_id,
                equipment_id,
            )
        )

        return None

    def apply(
        self,
        projection: AASPhaseProjection,
    ) -> None:
        self.apply_calls.append(
            projection
        )


class InMemoryCheckpointStore:
    """
    Minimal CheckpointStore test double.

    It follows the ConsumerCheckpoint contract required by the
    Dispatcher and records every durable checkpoint advance.
    """

    def __init__(self) -> None:
        self._checkpoints: dict[
            tuple[str, str],
            ConsumerCheckpoint,
        ] = {}

        self.advance_calls: list[
            dict[str, Any]
        ] = []

    def get(
        self,
        *,
        consumer_id: str,
        stream_id: str,
    ) -> ConsumerCheckpoint | None:
        return self._checkpoints.get(
            (
                consumer_id,
                stream_id,
            )
        )

    def advance(
        self,
        *,
        consumer_id: str,
        stream_id: str,
        event: dict[str, Any],
        expected_version: int | None,
    ) -> ConsumerCheckpoint:
        key = (
            consumer_id,
            stream_id,
        )

        current = self._checkpoints.get(
            key
        )

        if current is None:
            if expected_version is not None:
                raise RuntimeError(
                    "Initial checkpoint advance "
                    "requires expected_version=None."
                )

            version = 1
            processed_count = 1

        else:
            if (
                expected_version
                != current.version
            ):
                raise RuntimeError(
                    "Checkpoint version mismatch."
                )

            version = (
                current.version + 1
            )

            processed_count = (
                current.processed_count + 1
            )

        event_id = event["eventId"]

        occurred_at = parse_timestamp(
            event["occurredAt"]
        )

        observed_at = parse_timestamp(
            event["observedAt"]
        )

        checkpoint = ConsumerCheckpoint(
            consumer_id=consumer_id,
            stream_id=stream_id,
            last_event_id=event_id,
            last_occurred_at=occurred_at,
            last_observed_at=observed_at,
            checkpointed_at=datetime.now(
                UTC
            ),
            processed_count=processed_count,
            version=version,
        )

        self._checkpoints[
            key
        ] = checkpoint

        self.advance_calls.append(
            {
                "consumer_id": consumer_id,
                "stream_id": stream_id,
                "event_id": event_id,
                "expected_version": (
                    expected_version
                ),
                "new_version": version,
            }
        )

        return checkpoint


def build_rejected_event() -> dict[str, Any]:
    return {
        "eventId": REJECTED_EVENT_ID,
        "eventType": (
            "equipment.phase.transition.rejected"
        ),
        "eventVersion": "v2",
        "occurredAt": (
            "2026-12-15T00:00:02.000000Z"
        ),
        "observedAt": (
            "2026-12-15T00:00:02.100000Z"
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": BATCH_ID,
        "causationId": (
            "019b1f68-7f00-7000-8000-000000000300"
        ),
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "confirmedPhase": "STABLE",
            "observedPhase": "RAMPING",
            "batchId": BATCH_ID,
            "transitionPolicy": {
                "policyId": "EPTP-STANDARD",
                "policyVersion": "1.0.0",
                "decision": "DENY",
                "reasonCode": (
                    "UNDEFINED_TRANSITION"
                ),
                "detail": (
                    "Transition rejected by "
                    "Equipment Phase policy."
                ),
                "explicitRule": False,
            },
        },
    }


def build_system():
    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    checkpoint_store = (
        InMemoryCheckpointStore()
    )

    dispatcher = (
        EquipmentPhaseEventDispatcher(
            stream_id=STREAM_ID,
            checkpoint_store=checkpoint_store,
        )
    )

    return (
        port,
        projector,
        checkpoint_store,
        dispatcher,
    )


def test_rejected_event_skipped_and_checkpoint_advances() -> None:
    (
        port,
        projector,
        checkpoint_store,
        dispatcher,
    ) = build_system()

    event = build_rejected_event()

    result = dispatcher.dispatch(
        consumer=projector,
        events=[event],
    )

    assert result.stopped is False

    assert (
        result.stop_reason
        is DispatchStopReason.END_OF_STREAM
    )

    assert result.events_available == 1
    assert result.events_attempted == 1
    assert result.events_succeeded == 1

    assert (
        result.last_successful_event_id
        == REJECTED_EVENT_ID
    )

    assert result.failed_event_id is None

    checkpoint = checkpoint_store.get(
        consumer_id=projector.consumer_id,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        str(checkpoint.last_event_id)
        == REJECTED_EVENT_ID
    )

    assert checkpoint.processed_count == 1
    assert checkpoint.version == 1

    assert len(
        checkpoint_store.advance_calls
    ) == 1

    assert port.get_current_calls == []
    assert port.apply_calls == []


def test_rejected_event_checkpoint_cursor_matches_event() -> None:
    (
        _port,
        projector,
        checkpoint_store,
        dispatcher,
    ) = build_system()

    event = build_rejected_event()

    dispatcher.dispatch(
        consumer=projector,
        events=[event],
    )

    checkpoint = checkpoint_store.get(
        consumer_id=projector.consumer_id,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        checkpoint.last_occurred_at
        == parse_timestamp(
            event["occurredAt"]
        )
    )

    assert (
        checkpoint.last_observed_at
        == parse_timestamp(
            event["observedAt"]
        )
    )

    assert (
        str(checkpoint.last_event_id)
        == event["eventId"]
    )


def test_rejected_event_is_not_redelivered_after_checkpoint() -> None:
    (
        port,
        projector,
        checkpoint_store,
        dispatcher,
    ) = build_system()

    event = build_rejected_event()

    first = dispatcher.dispatch(
        consumer=projector,
        events=[event],
    )

    assert first.events_attempted == 1
    assert first.events_succeeded == 1

    assert len(
        checkpoint_store.advance_calls
    ) == 1

    second = dispatcher.dispatch(
        consumer=projector,
        events=[event],
    )

    assert second.stopped is False

    assert (
        second.stop_reason
        is DispatchStopReason.END_OF_STREAM
    )

    assert second.events_available == 0
    assert second.events_attempted == 0
    assert second.events_succeeded == 0

    assert (
        second.last_successful_event_id
        == REJECTED_EVENT_ID
    )

    # No additional checkpoint write.
    assert len(
        checkpoint_store.advance_calls
    ) == 1

    # Neither initial delivery nor replay filtering may touch AAS.
    assert port.get_current_calls == []
    assert port.apply_calls == []


def test_rejected_event_counts_as_successful_delivery() -> None:
    (
        _port,
        projector,
        _checkpoint_store,
        dispatcher,
    ) = build_system()

    result = dispatcher.dispatch(
        consumer=projector,
        events=[
            build_rejected_event()
        ],
    )

    assert result.events_available == 1
    assert result.events_attempted == 1

    # SKIPPED is explicitly part of the Dispatcher success family.
    assert result.events_succeeded == 1

    assert result.stopped is False

    assert (
        result.stop_reason
        is DispatchStopReason.END_OF_STREAM
    )


def test_rejected_event_does_not_stop_consumer_stream() -> None:
    (
        _port,
        projector,
        _checkpoint_store,
        dispatcher,
    ) = build_system()

    result = dispatcher.dispatch(
        consumer=projector,
        events=[
            build_rejected_event()
        ],
    )

    assert result.stopped is False
    assert result.failed_event_id is None

    assert (
        result.stop_reason
        is not DispatchStopReason.RETRYABLE_FAILURE
    )

    assert (
        result.stop_reason
        is not DispatchStopReason.PERMANENT_FAILURE
    )

    assert (
        result.stop_reason
        is not DispatchStopReason.CONSUMER_EXCEPTION
    )

    assert (
        result.stop_reason
        is not DispatchStopReason.CONSUMER_CONTRACT_FAILURE
    )

    assert (
        result.stop_reason
        is not DispatchStopReason.CHECKPOINT_FAILURE
    )


def test_checkpoint_identity_is_consumer_and_stream_specific() -> None:
    (
        _port,
        projector,
        checkpoint_store,
        dispatcher,
    ) = build_system()

    dispatcher.dispatch(
        consumer=projector,
        events=[
            build_rejected_event()
        ],
    )

    checkpoint = checkpoint_store.get(
        consumer_id=projector.consumer_id,
        stream_id=STREAM_ID,
    )

    assert checkpoint is not None

    assert (
        checkpoint.consumer_id
        == projector.consumer_id
    )

    assert (
        checkpoint.stream_id
        == STREAM_ID
    )

    assert checkpoint.checkpoint_key == (
        projector.consumer_id,
        STREAM_ID,
    )