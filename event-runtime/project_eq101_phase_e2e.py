from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_phase_projector import (
    AASPhaseProjector,
    AASPhaseProjection,
)
from aas_provisioning_contracts import (
    ProvisioningStatus,
)
from basyx_http_client import (
    UrllibBaSyxHttpClient,
)
from basyx_operational_state_provisioner import (
    BaSyxOperationalStateProvisioner,
)
from basyx_phase_adapter import (
    BaSyxPhaseProjectionAdapter,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)
from basyx_adapter_contracts import (
    EquipmentIdentityContext,
)
from consumer_contracts import (
    ConsumerStatus,
)


# ============================================================================
# Factory AX Lab V2
# Controlled EQ-101 AAS Phase Projection E2E Runner
#
# Scope
# ----------------------------------------------------------------------------
# Target:
#   Plant     = PLANT-001
#   Process   = PROC-101
#   Equipment = EQ-101
#
# Real external dependency:
#   BaSyx = http://localhost:8082
#
# This runner WILL:
#   - GET OperationalState / EquipmentPhase
#   - PUT EquipmentPhase runtime values
#   - GET EquipmentPhase for read-back verification
#   - redeliver the same Event to verify idempotency
#
# This runner WILL NOT:
#   - write to the Event Store
#   - write to the Consumer Checkpoint Store
#   - invoke Event Dispatcher
#   - invoke the State Machine
#   - modify any other Equipment
#   - modify any other EQ-101 Submodel
#   - provision another Equipment
#
# Expected lifecycle:
#
#   Provisioning preflight
#       -> NO_CHANGE
#
#   controlled equipment.phase.observed
#       -> AASPhaseProjector
#       -> BaSyxPhaseProjectionAdapter
#       -> EquipmentPhase PUT
#       -> SUCCESS
#
#   read-back
#       -> exact projection match
#
#   identical Event redelivery
#       -> ALREADY_APPLIED
#
#   second read-back
#       -> state unchanged
# ============================================================================


# ============================================================================
# Fixed controlled scope
# ============================================================================


BASE_URL = "http://localhost:8082"

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

CONSUMER_ID = "aas-phase-projector"

TIMEOUT_SECONDS = 5.0

BATCH_ID = "BATCH-E2E-001"

SOURCE_TYPE = "TEST"
SOURCE_ID = "factory-ax-e2e"

CURRENT_PHASE = "HEATING"

# Fixed UUID keeps the controlled test reproducible.
EVENT_ID = UUID(
    "019b1f68-7f00-7000-8000-000000000101"
)

# Fixed UTC timestamps keep read-back comparison deterministic.
OCCURRED_AT = datetime(
    2026,
    12,
    14,
    5,
    0,
    0,
    tzinfo=timezone.utc,
)

OBSERVED_AT = (
    OCCURRED_AT
    + timedelta(
        milliseconds=100
    )
)


# ============================================================================
# Safety guard
# ============================================================================


def assert_controlled_scope() -> None:
    """
    Prevent accidental use of this runner against another resource.
    """
    if BASE_URL.rstrip("/") != "http://localhost:8082":
        raise RuntimeError(
            "Safety guard rejected unexpected BaSyx base URL."
        )

    if PLANT_ID != "PLANT-001":
        raise RuntimeError(
            "Safety guard rejected unexpected Plant."
        )

    if PROCESS_ID != "PROC-101":
        raise RuntimeError(
            "Safety guard rejected unexpected Process."
        )

    if EQUIPMENT_ID != "EQ-101":
        raise RuntimeError(
            "Safety guard rejected unexpected Equipment."
        )

    if CONSUMER_ID != "aas-phase-projector":
        raise RuntimeError(
            "Safety guard rejected unexpected Consumer."
        )


# ============================================================================
# Identity Context Resolver
# ============================================================================


class ControlledEQ101IdentityContextResolver:
    """
    Controlled resolver for this one-EQ integration test.

    Production Plant Registry integration is deliberately outside this
    runner. No fuzzy lookup or inference is performed.
    """

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentIdentityContext:
        if plant_id != PLANT_ID:
            raise ValueError(
                "Unexpected plant_id."
            )

        if equipment_id != EQUIPMENT_ID:
            raise ValueError(
                "Unexpected equipment_id."
            )

        return EquipmentIdentityContext(
            plant_id=PLANT_ID,
            process_id=PROCESS_ID,
            equipment_id=EQUIPMENT_ID,
        )


# ============================================================================
# Event
# ============================================================================


def to_rfc3339(
    value: datetime,
) -> str:
    return (
        value
        .astimezone(timezone.utc)
        .isoformat(
            timespec="microseconds"
        )
        .replace(
            "+00:00",
            "Z",
        )
    )


def build_controlled_event() -> dict[str, Any]:
    """
    Create exactly one deterministic initial Phase observation.

    This Event is NOT persisted to the Event Store.
    """
    return {
        "eventId": str(
            EVENT_ID
        ),
        "eventType": (
            "equipment.phase.observed"
        ),
        "eventVersion": "v2",
        "occurredAt": to_rfc3339(
            OCCURRED_AT
        ),
        "observedAt": to_rfc3339(
            OBSERVED_AT
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": SOURCE_TYPE,
            "id": SOURCE_ID,
        },
        "correlationId": BATCH_ID,
        "causationId": None,
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "currentPhase": CURRENT_PHASE,
            "batchId": BATCH_ID,
        },
    }


def expected_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase=CURRENT_PHASE,
        previous_phase=None,
        occurred_at=OCCURRED_AT,
        observed_at=OBSERVED_AT,
        event_id=EVENT_ID,
        batch_id=BATCH_ID,
        source_type=SOURCE_TYPE,
        source_id=SOURCE_ID,
    )


# ============================================================================
# Assertion helpers
# ============================================================================


def require(
    condition: bool,
    message: str,
) -> None:
    if not condition:
        raise RuntimeError(
            message
        )

    print(
        f"[PASS] {message}"
    )


def print_projection(
    *,
    title: str,
    projection: AASPhaseProjection | None,
) -> None:
    print()
    print(
        title
    )

    if projection is None:
        print(
            "  <none>"
        )
        return

    print(
        f"  plant_id       = {projection.plant_id}"
    )
    print(
        f"  process_id     = {projection.process_id}"
    )
    print(
        f"  equipment_id   = {projection.equipment_id}"
    )
    print(
        f"  current_phase  = {projection.current_phase}"
    )
    print(
        f"  previous_phase = {projection.previous_phase}"
    )
    print(
        f"  occurred_at    = {projection.occurred_at.isoformat()}"
    )
    print(
        f"  observed_at    = {projection.observed_at.isoformat()}"
    )
    print(
        f"  event_id       = {projection.event_id}"
    )
    print(
        f"  batch_id       = {projection.batch_id}"
    )
    print(
        f"  source_type    = {projection.source_type}"
    )
    print(
        f"  source_id      = {projection.source_id}"
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Controlled EQ-101 Phase Projection E2E ==="
    )

    print()
    print(
        "!!! CONTROLLED RUNTIME WRITE TEST !!!"
    )

    print(
        "This runner may update EQ-101 "
        "OperationalState/EquipmentPhase only."
    )

    print()
    print(
        f"BASE URL  = {BASE_URL}"
    )
    print(
        f"PLANT     = {PLANT_ID}"
    )
    print(
        f"PROCESS   = {PROCESS_ID}"
    )
    print(
        f"EQUIPMENT = {EQUIPMENT_ID}"
    )
    print(
        f"EVENT ID  = {EVENT_ID}"
    )

    assert_controlled_scope()

    # ----------------------------------------------------------------------
    # Shared infrastructure
    # ----------------------------------------------------------------------

    http_client = UrllibBaSyxHttpClient(
        timeout_seconds=TIMEOUT_SECONDS
    )

    identity_resolver = (
        BaSyxPhaseIdentityResolver()
    )

    context_resolver = (
        ControlledEQ101IdentityContextResolver()
    )

    # ----------------------------------------------------------------------
    # STEP 1
    # Provisioning preflight
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 1: Provisioning preflight ==="
    )

    provisioner = (
        BaSyxOperationalStateProvisioner(
            base_url=BASE_URL,
            http_client=http_client,
            identity_resolver=(
                identity_resolver
            ),
        )
    )

    provisioning_result = (
        provisioner.provision(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )
    )

    print(
        "PROVISIONING STATUS = "
        f"{provisioning_result.status.value}"
    )

    print(
        "PROVISIONING DETAIL = "
        f"{provisioning_result.detail}"
    )

    require(
        provisioning_result.status
        == ProvisioningStatus.NO_CHANGE,
        (
            "OperationalState already exists "
            "and matches provisioning contract."
        ),
    )

    # ----------------------------------------------------------------------
    # STEP 2
    # Build real BaSyx Phase Adapter.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 2: Build runtime projection stack ==="
    )

    adapter = BaSyxPhaseProjectionAdapter(
        base_url=BASE_URL,
        http_client=http_client,
        identity_resolver=(
            identity_resolver
        ),
        identity_context_resolver=(
            context_resolver
        ),
    )

    projector = AASPhaseProjector(
        port=adapter,
        consumer_id=CONSUMER_ID,
    )

    require(
        projector.consumer_id
        == CONSUMER_ID,
        "Projector consumer identity is correct.",
    )

    # ----------------------------------------------------------------------
    # STEP 3
    # Before snapshot.
    #
    # The provisioned Phase structure may not yet contain a complete
    # runtime projection. get_current() therefore may reject structurally
    # empty runtime data depending on the live BaSyx representation.
    #
    # We intentionally do not require a pre-existing runtime Projection.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 3: Pre-write snapshot ==="
    )

    try:
        before = adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        print_projection(
            title="BEFORE:",
            projection=before,
        )

    except Exception as error:
        before = None

        print(
            "No complete runtime projection is "
            "available before the first Event."
        )

        print(
            "PRE-WRITE READ = "
            f"{type(error).__name__}: {error}"
        )

    # ----------------------------------------------------------------------
    # STEP 4
    # Controlled Event.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 4: Controlled Event ==="
    )

    event = build_controlled_event()

    print(
        f"TYPE          = {event['eventType']}"
    )
    print(
        f"EVENT ID      = {event['eventId']}"
    )
    print(
        f"CURRENT PHASE = {event['payload']['currentPhase']}"
    )
    print(
        f"OCCURRED AT   = {event['occurredAt']}"
    )
    print(
        f"OBSERVED AT   = {event['observedAt']}"
    )

    # ----------------------------------------------------------------------
    # STEP 5
    # First projection.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 5: First projection ==="
    )

    first_result = projector.consume(
        event
    )

    print(
        f"STATUS = {first_result.status.value}"
    )

    print(
        f"DETAIL = {first_result.detail}"
    )

    if first_result.error_code:
        print(
            f"ERROR  = {first_result.error_code}"
        )

    require(
        first_result.status
        == ConsumerStatus.SUCCESS,
        (
            "First controlled Phase Event "
            "projected successfully."
        ),
    )

    # ----------------------------------------------------------------------
    # STEP 6
    # Read-back verification.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 6: BaSyx read-back ==="
    )

    after_first = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    print_projection(
        title="AFTER FIRST PROJECTION:",
        projection=after_first,
    )

    require(
        after_first is not None,
        "BaSyx contains a complete Phase projection.",
    )

    expected = expected_projection()

    require(
        after_first == expected,
        (
            "Read-back projection exactly matches "
            "the controlled Event."
        ),
    )

    require(
        after_first.current_phase
        == CURRENT_PHASE,
        "CurrentPhase matches controlled Event.",
    )

    require(
        after_first.previous_phase is None,
        "Initial observed Event has no PreviousPhase.",
    )

    require(
        after_first.event_id
        == EVENT_ID,
        "PhaseEventId matches controlled Event.",
    )

    require(
        after_first.batch_id
        == BATCH_ID,
        "BatchId matches controlled Event.",
    )

    require(
        after_first.source_type
        == SOURCE_TYPE,
        "PhaseSourceType matches controlled Event.",
    )

    require(
        after_first.source_id
        == SOURCE_ID,
        "PhaseSourceId matches controlled Event.",
    )

    require(
        after_first.occurred_at
        == OCCURRED_AT,
        "PhaseOccurredAt matches controlled Event.",
    )

    require(
        after_first.observed_at
        == OBSERVED_AT,
        "PhaseObservedAt matches controlled Event.",
    )

    # ----------------------------------------------------------------------
    # STEP 7
    # Identical Event redelivery.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 7: Identical Event redelivery ==="
    )

    second_result = projector.consume(
        event
    )

    print(
        f"STATUS = {second_result.status.value}"
    )

    print(
        f"DETAIL = {second_result.detail}"
    )

    require(
        second_result.status
        == ConsumerStatus.ALREADY_APPLIED,
        (
            "Identical Event redelivery is "
            "recognized as ALREADY_APPLIED."
        ),
    )

    # ----------------------------------------------------------------------
    # STEP 8
    # Final read-back.
    # ----------------------------------------------------------------------

    print()
    print(
        "=== STEP 8: Final read-back ==="
    )

    after_redelivery = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    print_projection(
        title="AFTER REDELIVERY:",
        projection=after_redelivery,
    )

    require(
        after_redelivery
        == after_first,
        (
            "Identical Event redelivery leaves "
            "BaSyx projection unchanged."
        ),
    )

    # ----------------------------------------------------------------------
    # Final result
    # ----------------------------------------------------------------------

    print()
    print(
        "=== EQ-101 Phase Projection E2E Summary ==="
    )

    print(
        "PROVISIONING PREFLIGHT = PASS"
    )
    print(
        "FIRST PROJECTION       = PASS"
    )
    print(
        "REAL BASYX READ-BACK   = PASS"
    )
    print(
        "FIELD MAPPING          = PASS"
    )
    print(
        "IDEMPOTENT REDELIVERY  = PASS"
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