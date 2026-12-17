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
    AASPhaseProjection,
    AASPhaseProjector,
)
from basyx_adapter_contracts import (
    EquipmentIdentityContext,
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
from event_dispatcher import (
    DispatchStopReason,
    EquipmentPhaseEventDispatcher,
)
from sqlite_checkpoint_store import (
    SQLiteConsumerCheckpointStore,
)
from sqlite_event_store import (
    SQLiteEquipmentPhaseEventStore,
)
from validate_event import (
    load_json,
    validate_event,
)


# ============================================================================
# Factory AX Lab V2
# Controlled EQ-101 Dispatcher E2E Runner
#
# Real path under test
# ----------------------------------------------------------------------------
#
# Isolated SQLite Event Store
#         ↓
# EquipmentPhaseEventDispatcher
#         ↓
# AASPhaseProjector
#         ↓
# BaSyxPhaseProjectionAdapter
#         ↓
# UrllibBaSyxHttpClient
#         ↓
# Real BaSyx :8082 / EQ-101
#         ↓
# Isolated SQLite Consumer Checkpoint
#
# Scope
# ----------------------------------------------------------------------------
# - One Equipment: EQ-101
# - One Event: HEATING -> FERMENTING
# - One real BaSyx projection write
# - One isolated Event Store database
# - One isolated Checkpoint database
#
# This runner does NOT:
# - use the production Event Store
# - use the production Checkpoint Store
# - run the Collector
# - run the State Machine
# - provision other Equipment
# - delete or reset existing E2E databases
# - roll back BaSyx after a failure
# ============================================================================


# ============================================================================
# Controlled scope
# ============================================================================


BASE_URL = "http://localhost:8082"

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

CONSUMER_ID = (
    "aas-phase-projector-dispatcher-e2e"
)

STREAM_ID = (
    "equipment-phase-dispatcher-e2e"
)

TIMEOUT_SECONDS = 5.0


# ============================================================================
# Isolated durable storage
# ============================================================================


EVENT_DATABASE_PATH = (
    EVENT_RUNTIME_DIR
    / "dispatcher_e2e_events.db"
)

CHECKPOINT_DATABASE_PATH = (
    EVENT_RUNTIME_DIR
    / "dispatcher_e2e_checkpoints.db"
)

EVENT_SCHEMA_PATH = (
    EVENT_RUNTIME_DIR
    / "schemas"
    / "event_v2.schema.json"
)


# ============================================================================
# E1 baseline
#
# This is the runtime projection created by project_eq101_phase_e2e.py.
# The Dispatcher E2E may proceed only when live BaSyx exactly matches E1.
# ============================================================================


E1_EVENT_ID = UUID(
    "019b1f68-7f00-7000-8000-000000000101"
)

E1_OCCURRED_AT = datetime(
    2026,
    12,
    14,
    5,
    0,
    0,
    tzinfo=timezone.utc,
)

E1_OBSERVED_AT = (
    E1_OCCURRED_AT
    + timedelta(
        milliseconds=100
    )
)

E1_CURRENT_PHASE = "HEATING"

E1_BATCH_ID = "BATCH-E2E-001"

E1_SOURCE_TYPE = "TEST"
E1_SOURCE_ID = "factory-ax-e2e"


# ============================================================================
# E2 controlled transition
#
# HEATING -> FERMENTING
# ============================================================================


E2_EVENT_ID = UUID(
    "019b1f68-8000-7000-8000-000000000102"
)

E2_OCCURRED_AT = datetime(
    2026,
    12,
    14,
    5,
    10,
    0,
    tzinfo=timezone.utc,
)

E2_OBSERVED_AT = (
    E2_OCCURRED_AT
    + timedelta(
        milliseconds=100
    )
)

E2_PREVIOUS_PHASE = "HEATING"
E2_CURRENT_PHASE = "FERMENTING"

E2_BATCH_ID = "BATCH-E2E-001"

E2_SOURCE_TYPE = "SIMULATOR"
E2_SOURCE_ID = "dispatcher-e2e"


# ============================================================================
# Exit codes
# ============================================================================


EXIT_SUCCESS = 0

EXIT_SAFETY_FAILURE = 2
EXIT_EXISTING_STATE = 3
EXIT_BASELINE_MISMATCH = 4
EXIT_EVENT_VALIDATION_FAILURE = 5
EXIT_DURABILITY_FAILURE = 6
EXIT_DISPATCH_FAILURE = 7
EXIT_BASYX_VERIFICATION_FAILURE = 8
EXIT_CHECKPOINT_FAILURE = 9
EXIT_REPLAY_FILTER_FAILURE = 10
EXIT_UNEXPECTED_FAILURE = 20


# ============================================================================
# Assertion error
# ============================================================================


class DispatcherE2EError(RuntimeError):
    pass


# ============================================================================
# Identity resolver
# ============================================================================


class ControlledEQ101IdentityContextResolver:
    """
    Controlled Equipment context resolver for this one-EQ test.

    Production Plant Registry integration remains outside this runner.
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
# Utility helpers
# ============================================================================


def require(
    condition: bool,
    message: str,
) -> None:
    if not condition:
        raise DispatcherE2EError(
            message
        )

    print(
        f"[PASS] {message}"
    )


def to_rfc3339(
    value: datetime,
) -> str:
    return (
        value
        .astimezone(
            timezone.utc
        )
        .isoformat(
            timespec="microseconds"
        )
        .replace(
            "+00:00",
            "Z",
        )
    )


def event_cursor(
    event: dict[str, Any],
) -> tuple[
    datetime,
    datetime,
    UUID,
]:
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

    event_id = UUID(
        event["eventId"]
    )

    return (
        occurred_at,
        observed_at,
        event_id,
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


def print_checkpoint(
    *,
    title: str,
    checkpoint: Any,
) -> None:
    print()
    print(
        title
    )

    if checkpoint is None:
        print(
            "  <none>"
        )
        return

    print(
        f"  consumer_id      = {checkpoint.consumer_id}"
    )
    print(
        f"  stream_id        = {checkpoint.stream_id}"
    )
    print(
        f"  last_event_id    = {checkpoint.last_event_id}"
    )
    print(
        f"  last_occurred_at = {checkpoint.last_occurred_at}"
    )
    print(
        f"  last_observed_at = {checkpoint.last_observed_at}"
    )
    print(
        f"  processed_count  = {checkpoint.processed_count}"
    )
    print(
        f"  version          = {checkpoint.version}"
    )


def print_dispatch_result(
    *,
    title: str,
    result: Any,
) -> None:
    print()
    print(
        title
    )

    print(
        f"  consumer_id             = {result.consumer_id}"
    )
    print(
        f"  stream_id               = {result.stream_id}"
    )
    print(
        f"  events_available        = {result.events_available}"
    )
    print(
        f"  events_attempted        = {result.events_attempted}"
    )
    print(
        f"  events_succeeded        = {result.events_succeeded}"
    )
    print(
        "  last_successful_event_id = "
        f"{result.last_successful_event_id}"
    )
    print(
        f"  stopped                 = {result.stopped}"
    )
    print(
        f"  stop_reason             = {result.stop_reason}"
    )
    print(
        f"  failed_event_id         = {result.failed_event_id}"
    )
    print(
        f"  detail                  = {result.detail}"
    )


# ============================================================================
# Controlled Event
# ============================================================================


def build_e2_event() -> dict[str, Any]:
    """
    Build one canonical Event V2 transition.

    The Event is fully validated before durable append.
    """
    return {
        "eventId": str(
            E2_EVENT_ID
        ),
        "eventType": (
            "equipment.phase.changed"
        ),
        "eventVersion": "v2",
        "occurredAt": to_rfc3339(
            E2_OCCURRED_AT
        ),
        "observedAt": to_rfc3339(
            E2_OBSERVED_AT
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": E2_SOURCE_TYPE,
            "id": E2_SOURCE_ID,
        },
        "correlationId": E2_BATCH_ID,
        "causationId": str(
            E1_EVENT_ID
        ),
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "previousPhase": (
                E2_PREVIOUS_PHASE
            ),
            "currentPhase": (
                E2_CURRENT_PHASE
            ),
            "batchId": E2_BATCH_ID,
        },
    }


def expected_e1_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase=E1_CURRENT_PHASE,
        previous_phase=None,
        occurred_at=E1_OCCURRED_AT,
        observed_at=E1_OBSERVED_AT,
        event_id=E1_EVENT_ID,
        batch_id=E1_BATCH_ID,
        source_type=E1_SOURCE_TYPE,
        source_id=E1_SOURCE_ID,
    )


def expected_e2_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase=E2_CURRENT_PHASE,
        previous_phase=E2_PREVIOUS_PHASE,
        occurred_at=E2_OCCURRED_AT,
        observed_at=E2_OBSERVED_AT,
        event_id=E2_EVENT_ID,
        batch_id=E2_BATCH_ID,
        source_type=E2_SOURCE_TYPE,
        source_id=E2_SOURCE_ID,
    )


# ============================================================================
# Phase 1: Safety guard
# ============================================================================


def assert_controlled_scope() -> None:
    if BASE_URL.rstrip(
        "/"
    ) != "http://localhost:8082":
        raise DispatcherE2EError(
            "Unexpected BaSyx base URL."
        )

    if PLANT_ID != "PLANT-001":
        raise DispatcherE2EError(
            "Unexpected Plant."
        )

    if PROCESS_ID != "PROC-101":
        raise DispatcherE2EError(
            "Unexpected Process."
        )

    if EQUIPMENT_ID != "EQ-101":
        raise DispatcherE2EError(
            "Unexpected Equipment."
        )

    if CONSUMER_ID != (
        "aas-phase-projector-dispatcher-e2e"
    ):
        raise DispatcherE2EError(
            "Unexpected Consumer ID."
        )

    if STREAM_ID != (
        "equipment-phase-dispatcher-e2e"
    ):
        raise DispatcherE2EError(
            "Unexpected Stream ID."
        )


# ============================================================================
# Phase 2: Storage isolation guard
# ============================================================================


def assert_clean_e2e_storage() -> None:
    existing: list[
        Path
    ] = []

    for path in (
        EVENT_DATABASE_PATH,
        CHECKPOINT_DATABASE_PATH,
    ):
        if path.exists():
            existing.append(
                path
            )

        wal_path = Path(
            str(path)
            + "-wal"
        )

        shm_path = Path(
            str(path)
            + "-shm"
        )

        if wal_path.exists():
            existing.append(
                wal_path
            )

        if shm_path.exists():
            existing.append(
                shm_path
            )

    if existing:
        formatted = "\n".join(
            f"  - {path}"
            for path in existing
        )

        raise FileExistsError(
            "Existing Dispatcher E2E state was found. "
            "Automatic deletion is forbidden.\n"
            f"{formatted}"
        )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Controlled EQ-101 Dispatcher E2E ==="
    )

    print()
    print(
        "!!! CONTROLLED DURABLE WRITE TEST !!!"
    )

    print(
        "This runner writes one isolated Event, "
        "updates EQ-101 EquipmentPhase, and creates "
        "one isolated Consumer checkpoint."
    )

    print()
    print(
        f"BASE URL      = {BASE_URL}"
    )
    print(
        f"PLANT         = {PLANT_ID}"
    )
    print(
        f"PROCESS       = {PROCESS_ID}"
    )
    print(
        f"EQUIPMENT     = {EQUIPMENT_ID}"
    )
    print(
        f"CONSUMER      = {CONSUMER_ID}"
    )
    print(
        f"STREAM        = {STREAM_ID}"
    )
    print(
        f"EVENT DB      = {EVENT_DATABASE_PATH}"
    )
    print(
        f"CHECKPOINT DB = {CHECKPOINT_DATABASE_PATH}"
    )
    print(
        f"E2 EVENT ID   = {E2_EVENT_ID}"
    )

    event_store: (
        SQLiteEquipmentPhaseEventStore
        | None
    ) = None

    try:
        # ==================================================================
        # PHASE 1
        # Safety guard
        # ==================================================================

        print()
        print(
            "=== PHASE 1: Safety guard ==="
        )

        assert_controlled_scope()

        require(
            True,
            "Controlled EQ-101 scope is valid.",
        )

        # ==================================================================
        # PHASE 2
        # Storage isolation guard
        # ==================================================================

        print()
        print(
            "=== PHASE 2: Storage isolation guard ==="
        )

        assert_clean_e2e_storage()

        require(
            True,
            "No existing Dispatcher E2E database state was found.",
        )

        # ==================================================================
        # PHASE 3
        # Assemble read-only BaSyx stack for preflight
        # ==================================================================

        print()
        print(
            "=== PHASE 3: Real BaSyx baseline preflight ==="
        )

        http_client = (
            UrllibBaSyxHttpClient(
                timeout_seconds=(
                    TIMEOUT_SECONDS
                )
            )
        )

        identity_resolver = (
            BaSyxPhaseIdentityResolver()
        )

        context_resolver = (
            ControlledEQ101IdentityContextResolver()
        )

        adapter = (
            BaSyxPhaseProjectionAdapter(
                base_url=BASE_URL,
                http_client=http_client,
                identity_resolver=(
                    identity_resolver
                ),
                identity_context_resolver=(
                    context_resolver
                ),
            )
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

        require(
            provisioning_result.status.value
            == "NO_CHANGE",
            (
                "OperationalState provisioning "
                "preflight returned NO_CHANGE."
            ),
        )

        live_e1 = adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        print_projection(
            title="LIVE E1 BASELINE:",
            projection=live_e1,
        )

        require(
            live_e1 is not None,
            "Live BaSyx contains an initialized E1 projection.",
        )

        require(
            live_e1
            == expected_e1_projection(),
            (
                "Live BaSyx projection exactly matches "
                "the required E1 baseline."
            ),
        )

        print(
            "BASELINE VALIDATION = PASS"
        )

        # ==================================================================
        # PHASE 4
        # Build E2 and validate cursor monotonicity
        # ==================================================================

        print()
        print(
            "=== PHASE 4: Build controlled E2 ==="
        )

        e2 = build_e2_event()

        e1_cursor = (
            E1_OCCURRED_AT,
            E1_OBSERVED_AT,
            E1_EVENT_ID,
        )

        e2_cursor_value = event_cursor(
            e2
        )

        require(
            e2_cursor_value
            > e1_cursor,
            "E2 replay cursor is strictly after E1.",
        )

        print(
            f"E2 TYPE       = {e2['eventType']}"
        )
        print(
            f"E2 EVENT ID   = {e2['eventId']}"
        )
        print(
            "E2 TRANSITION = "
            f"{e2['payload']['previousPhase']} "
            "-> "
            f"{e2['payload']['currentPhase']}"
        )
        print(
            f"E2 OCCURRED   = {e2['occurredAt']}"
        )
        print(
            f"E2 OBSERVED   = {e2['observedAt']}"
        )

        # ==================================================================
        # PHASE 5
        # Full Event V2 validation
        # ==================================================================

        print()
        print(
            "=== PHASE 5: Full Event V2 validation ==="
        )

        require(
            EVENT_SCHEMA_PATH.is_file(),
            (
                "Event V2 schema exists at the "
                "expected path."
            ),
        )

        schema = load_json(
            EVENT_SCHEMA_PATH
        )

        (
            schema_errors,
            business_errors,
        ) = validate_event(
            event=e2,
            schema=schema,
        )

        if schema_errors:
            print()
            print(
                "SCHEMA ERRORS:"
            )

            for error in schema_errors:
                print(
                    f"  - {error}"
                )

        if business_errors:
            print()
            print(
                "BUSINESS ERRORS:"
            )

            for error in business_errors:
                print(
                    f"  - {error}"
                )

        require(
            not schema_errors,
            "E2 passed Event V2 schema validation.",
        )

        require(
            not business_errors,
            "E2 passed Event V2 business validation.",
        )

        print(
            "EVENT V2 VALIDATION = PASS"
        )

        # ==================================================================
        # PHASE 6
        # Initialize isolated durable stores
        # ==================================================================

        print()
        print(
            "=== PHASE 6: Initialize isolated stores ==="
        )

        event_store = (
            SQLiteEquipmentPhaseEventStore(
                database_path=(
                    EVENT_DATABASE_PATH
                )
            )
        )

        checkpoint_store = (
            SQLiteConsumerCheckpointStore(
                database_path=(
                    CHECKPOINT_DATABASE_PATH
                )
            )
        )

        require(
            event_store.database_path
            == EVENT_DATABASE_PATH.resolve(),
            "Event Store uses the isolated E2E database.",
        )

        require(
            checkpoint_store.database_path
            == CHECKPOINT_DATABASE_PATH.resolve(),
            "Checkpoint Store uses the isolated E2E database.",
        )

        # ==================================================================
        # PHASE 7
        # Durable Event append
        # ==================================================================

        print()
        print(
            "=== PHASE 7: Durable E2 append ==="
        )

        event_store.append(
            e2
        )

        stored_event = event_store.get(
            E2_EVENT_ID
        )

        all_events = (
            event_store.all_events()
        )

        require(
            event_store.count() == 1,
            "Event Store contains exactly one logical Event.",
        )

        require(
            stored_event is not None,
            "E2 can be read by eventId.",
        )

        require(
            stored_event == e2,
            "Stored E2 exactly matches the validated Event.",
        )

        require(
            len(all_events) == 1,
            "Replay stream contains exactly one Event.",
        )

        require(
            all_events[0] == e2,
            "Replay stream returns E2 unchanged.",
        )

        print(
            "EVENT STORE DURABILITY = PASS"
        )

        # ==================================================================
        # PHASE 8
        # Initial Checkpoint
        # ==================================================================

        print()
        print(
            "=== PHASE 8: Initial checkpoint ==="
        )

        before_checkpoint = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        print_checkpoint(
            title="CHECKPOINT BEFORE DISPATCH:",
            checkpoint=before_checkpoint,
        )

        require(
            before_checkpoint is None,
            "E2E Consumer has no existing checkpoint.",
        )

        # ==================================================================
        # PHASE 9
        # Assemble real delivery stack
        # ==================================================================

        print()
        print(
            "=== PHASE 9: Assemble delivery stack ==="
        )

        projector = (
            AASPhaseProjector(
                port=adapter,
                consumer_id=CONSUMER_ID,
            )
        )

        dispatcher = (
            EquipmentPhaseEventDispatcher(
                stream_id=STREAM_ID,
                checkpoint_store=(
                    checkpoint_store
                ),
            )
        )

        require(
            projector.consumer_id
            == CONSUMER_ID,
            "Projector uses the isolated E2E Consumer ID.",
        )

        require(
            dispatcher.stream_id
            == STREAM_ID,
            "Dispatcher uses the isolated E2E Stream ID.",
        )

        # ==================================================================
        # PHASE 10
        # First dispatch
        # ==================================================================

        print()
        print(
            "=== PHASE 10: Dispatch #1 ==="
        )

        first_result = dispatcher.dispatch(
            consumer=projector,
            events=event_store.all_events(),
        )

        print_dispatch_result(
            title="FIRST DISPATCH RESULT:",
            result=first_result,
        )

        require(
            first_result.events_available
            == 1,
            "First dispatch had one eligible Event.",
        )

        require(
            first_result.events_attempted
            == 1,
            "First dispatch attempted one Event.",
        )

        require(
            first_result.events_succeeded
            == 1,
            "First dispatch successfully handled one Event.",
        )

        require(
            first_result.last_successful_event_id
            == str(E2_EVENT_ID),
            (
                "First dispatch recorded E2 as the "
                "last successful Event."
            ),
        )

        require(
            first_result.stopped is False,
            "First dispatch completed without stopping.",
        )

        require(
            first_result.failed_event_id
            is None,
            "First dispatch has no failed Event.",
        )

        print(
            "DISPATCH DELIVERY = PASS"
        )

        # ==================================================================
        # PHASE 11
        # Real BaSyx read-back
        # ==================================================================

        print()
        print(
            "=== PHASE 11: Real BaSyx verification ==="
        )

        live_e2 = adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        print_projection(
            title="LIVE E2 PROJECTION:",
            projection=live_e2,
        )

        require(
            live_e2 is not None,
            "Real BaSyx contains the E2 projection.",
        )

        require(
            live_e2
            == expected_e2_projection(),
            (
                "Real BaSyx projection exactly "
                "matches E2."
            ),
        )

        print(
            "REAL BASYX PROJECTION = PASS"
        )

        # ==================================================================
        # PHASE 12
        # Durable checkpoint verification
        # ==================================================================

        print()
        print(
            "=== PHASE 12: Durable checkpoint verification ==="
        )

        after_checkpoint = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        print_checkpoint(
            title="CHECKPOINT AFTER FIRST DISPATCH:",
            checkpoint=after_checkpoint,
        )

        require(
            after_checkpoint is not None,
            "Checkpoint exists after successful delivery.",
        )

        require(
            after_checkpoint.last_event_id
            == E2_EVENT_ID,
            "Checkpoint last_event_id matches E2.",
        )

        require(
            after_checkpoint.last_occurred_at
            == E2_OCCURRED_AT,
            "Checkpoint occurredAt matches E2.",
        )

        require(
            after_checkpoint.last_observed_at
            == E2_OBSERVED_AT,
            "Checkpoint observedAt matches E2.",
        )

        require(
            after_checkpoint.processed_count
            == 1,
            "Checkpoint processed_count is one.",
        )

        require(
            after_checkpoint.version
            == 1,
            "Initial durable checkpoint version is one.",
        )

        print(
            "CHECKPOINT AFTER SUCCESS = PASS"
        )

        # ==================================================================
        # PHASE 13
        # Capture snapshots before second dispatch
        # ==================================================================

        print()
        print(
            "=== PHASE 13: Capture replay-filter snapshots ==="
        )

        basyx_before_second = (
            adapter.get_current(
                plant_id=PLANT_ID,
                equipment_id=EQUIPMENT_ID,
            )
        )

        checkpoint_before_second = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        event_count_before_second = (
            event_store.count()
        )

        require(
            basyx_before_second
            == expected_e2_projection(),
            "BaSyx snapshot matches E2.",
        )

        require(
            checkpoint_before_second
            == after_checkpoint,
            "Checkpoint snapshot is stable.",
        )

        require(
            event_count_before_second == 1,
            "Event Store snapshot contains one Event.",
        )

        # ==================================================================
        # PHASE 14
        # Second dispatch
        # ==================================================================

        print()
        print(
            "=== PHASE 14: Dispatch #2 ==="
        )

        second_result = (
            dispatcher.dispatch(
                consumer=projector,
                events=(
                    event_store.all_events()
                ),
            )
        )

        print_dispatch_result(
            title="SECOND DISPATCH RESULT:",
            result=second_result,
        )

        require(
            second_result.events_available
            == 0,
            (
                "Checkpoint filtered all previously "
                "handled Events."
            ),
        )

        require(
            second_result.events_attempted
            == 0,
            "Second dispatch attempted no Events.",
        )

        require(
            second_result.events_succeeded
            == 0,
            "Second dispatch recorded no new successes.",
        )

        require(
            second_result.stopped is False,
            "Second dispatch reached end of stream normally.",
        )

        require(
            second_result.stop_reason
            == DispatchStopReason.END_OF_STREAM,
            (
                "Second dispatch stop reason is "
                "END_OF_STREAM."
            ),
        )

        require(
            second_result.failed_event_id
            is None,
            "Second dispatch has no failed Event.",
        )

        # ==================================================================
        # PHASE 15
        # No-side-effect verification
        # ==================================================================

        print()
        print(
            "=== PHASE 15: No-side-effect verification ==="
        )

        basyx_after_second = (
            adapter.get_current(
                plant_id=PLANT_ID,
                equipment_id=EQUIPMENT_ID,
            )
        )

        checkpoint_after_second = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        event_count_after_second = (
            event_store.count()
        )

        require(
            basyx_after_second
            == basyx_before_second,
            (
                "Second dispatch left the BaSyx "
                "projection unchanged."
            ),
        )

        require(
            checkpoint_after_second
            == checkpoint_before_second,
            (
                "Second dispatch left the checkpoint "
                "unchanged."
            ),
        )

        require(
            event_count_after_second
            == event_count_before_second,
            (
                "Second dispatch left the Event Store "
                "unchanged."
            ),
        )

        require(
            checkpoint_after_second.version
            == 1,
            "Checkpoint version remains one.",
        )

        require(
            checkpoint_after_second.processed_count
            == 1,
            "Checkpoint processed_count remains one.",
        )

        print(
            "CHECKPOINT REPLAY FILTER = PASS"
        )

        # ==================================================================
        # PHASE 16
        # Final report
        # ==================================================================

        print()
        print(
            "=== EQ-101 Dispatcher E2E Summary ==="
        )

        print(
            "BASELINE VALIDATION         = PASS"
        )
        print(
            "EVENT V2 VALIDATION         = PASS"
        )
        print(
            "EVENT STORE DURABILITY      = PASS"
        )
        print(
            "DISPATCH DELIVERY           = PASS"
        )
        print(
            "REAL BASYX PROJECTION       = PASS"
        )
        print(
            "CHECKPOINT AFTER SUCCESS    = PASS"
        )
        print(
            "CHECKPOINT REPLAY FILTER    = PASS"
        )
        print(
            "SECOND DISPATCH SIDE EFFECT = NONE"
        )

        print()
        print(
            "E2E artifacts were preserved:"
        )
        print(
            f"  EVENT DB      = {EVENT_DATABASE_PATH}"
        )
        print(
            f"  CHECKPOINT DB = {CHECKPOINT_DATABASE_PATH}"
        )

        print()
        print(
            "RESULT = PASS"
        )

        return EXIT_SUCCESS

    except FileExistsError as error:
        print()
        print(
            "RESULT = EXISTING_E2E_STATE"
        )
        print(
            f"ERROR  = {error}"
        )

        return EXIT_EXISTING_STATE

    except DispatcherE2EError as error:
        print()
        print(
            "RESULT = E2E_ASSERTION_FAILURE"
        )
        print(
            f"ERROR  = {error}"
        )

        return EXIT_DISPATCH_FAILURE

    except Exception as error:
        print()
        print(
            "RESULT = UNEXPECTED_FAILURE"
        )
        print(
            "ERROR  = "
            f"{type(error).__name__}: {error}"
        )

        print()
        print(
            "No automatic rollback or E2E database "
            "cleanup was attempted."
        )

        return EXIT_UNEXPECTED_FAILURE

    finally:
        if event_store is not None:
            try:
                event_store.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(
        main()
    )