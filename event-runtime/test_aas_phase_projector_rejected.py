from __future__ import annotations

from typing import Any
from uuid import UUID

from aas_phase_projector import (
    AASPhaseProjection,
    AASPhaseProjector,
)
from consumer_contracts import (
    ConsumerStatus,
)


REJECTED_EVENT_ID = (
    "019b1f68-7f00-7000-8000-000000000201"
)

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

BATCH_ID = "BATCH-AAS-REJECTED-001"


class RecordingProjectionPort:
    """
    Test double that records every AAS read and write attempt.

    A rejected Phase Event must never reach either operation.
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


def build_rejected_event() -> dict[str, Any]:
    """
    Build a valid Equipment Phase Transition Rejected Event.

    The observed RAMPING Phase was rejected by policy and therefore
    must not become an AAS current-state projection.
    """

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
            "019b1f68-7f00-7000-8000-000000000200"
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


def test_rejected_event_is_skipped() -> None:
    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_rejected_event()
    )

    assert (
        result.status
        is ConsumerStatus.SKIPPED
    )

    assert (
        result.consumer_id
        == "aas-phase-projector"
    )

    assert (
        result.event_id
        == UUID(REJECTED_EVENT_ID)
    )

    assert (
        result.detail
        == (
            "Event type is outside AAS Phase "
            "Projector responsibility."
        )
    )


def test_rejected_event_performs_no_aas_read() -> None:
    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_rejected_event()
    )

    assert (
        result.status
        is ConsumerStatus.SKIPPED
    )

    assert port.get_current_calls == []


def test_rejected_event_performs_no_aas_write() -> None:
    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_rejected_event()
    )

    assert (
        result.status
        is ConsumerStatus.SKIPPED
    )

    assert port.apply_calls == []


def test_rejected_event_does_not_touch_projection_port() -> None:
    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    projector.consume(
        build_rejected_event()
    )

    assert port.get_current_calls == []
    assert port.apply_calls == []


def test_rejected_payload_is_not_interpreted_as_current_phase() -> None:
    """
    Guard against a future regression where:

        confirmedPhase or observedPhase

    is accidentally mapped to AAS currentPhase.

    A rejected Event must be skipped before projection mapping.
    """

    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    event = build_rejected_event()

    assert (
        "currentPhase"
        not in event["payload"]
    )

    result = projector.consume(
        event
    )

    assert (
        result.status
        is ConsumerStatus.SKIPPED
    )

    assert port.get_current_calls == []
    assert port.apply_calls == []


def test_rejected_event_with_valid_id_is_not_permanent_failure() -> None:
    """
    A rejected Event is outside this Consumer's responsibility.

    It is therefore a normal SKIPPED result rather than malformed
    supported-Event failure.
    """

    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_rejected_event()
    )

    assert (
        result.status
        is not ConsumerStatus.PERMANENT_FAILURE
    )

    assert (
        result.status
        is ConsumerStatus.SKIPPED
    )


def test_rejected_event_with_valid_id_is_not_retryable_failure() -> None:
    """
    No AAS infrastructure operation occurs for rejected Events, so
    downstream retry semantics must not be entered.
    """

    port = RecordingProjectionPort()

    projector = AASPhaseProjector(
        port=port
    )

    result = projector.consume(
        build_rejected_event()
    )

    assert (
        result.status
        is not ConsumerStatus.RETRYABLE_FAILURE
    )

    assert (
        result.status
        is ConsumerStatus.SKIPPED
    )