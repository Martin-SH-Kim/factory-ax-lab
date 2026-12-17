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
from aas_provisioning_contracts import (
    ProvisioningStatus,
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
from consumer_contracts import (
    ConsumerResult,
    ConsumerStatus,
)
from event_dispatcher import (
    DispatchStopReason,
    EquipmentPhaseEventDispatcher,
)
from sqlite_checkpoint_store import (
    CheckpointStoreError,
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
# Controlled EQ-101 Checkpoint Recovery E2E
#
# Recovery path under test
# ----------------------------------------------------------------------------
#
# Durable E3 Event
#       ↓
# Dispatcher
#       ↓
# AASPhaseProjector
#       ↓
# Real BaSyx write succeeds
#       ↓
# Checkpoint advance fails once
#       ↓
# Dispatcher stops without checkpoint
#       ↓
# Same E3 is redelivered
#       ↓
# Projector returns ALREADY_APPLIED
#       ↓
# Checkpoint advance succeeds
#       ↓
# Final dispatch sees no eligible Event
#
# This runner will:
# - create isolated recovery Event and Checkpoint databases
# - append exactly one E3 Event
# - write EQ-101 EquipmentPhase from FERMENTING to COOLING
# - inject exactly one checkpoint advance failure
# - verify redelivery and checkpoint catch-up
#
# This runner will not:
# - modify the previous successful Dispatcher E2E databases
# - modify production/runtime Event or Checkpoint databases
# - modify any Equipment other than EQ-101
# - delete or reset existing recovery databases
# - roll back BaSyx after an injected failure
# ============================================================================


# ============================================================================
# Controlled scope
# ============================================================================


BASE_URL = "http://localhost:8082"

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

CONSUMER_ID = (
    "aas-phase-projector-recovery-e2e"
)

STREAM_ID = (
    "equipment-phase-recovery-e2e"
)

TIMEOUT_SECONDS = 5.0


# ============================================================================
# Isolated recovery storage
# ============================================================================


EVENT_DATABASE_PATH = (
    EVENT_RUNTIME_DIR
    / "dispatcher_recovery_e2e_events.db"
)

CHECKPOINT_DATABASE_PATH = (
    EVENT_RUNTIME_DIR
    / "dispatcher_recovery_e2e_checkpoints.db"
)

EVENT_SCHEMA_PATH = (
    EVENT_RUNTIME_DIR
    / "schemas"
    / "event_v2.schema.json"
)


# ============================================================================
# E2 baseline
#
# This state was produced by dispatch_eq101_phase_e2e.py.
# Recovery E2E starts only when Real BaSyx matches this projection exactly.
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
# E3 recovery transition
#
# FERMENTING -> COOLING
# ============================================================================


E3_EVENT_ID = UUID(
    "019b1f68-8100-7000-8000-000000000103"
)

E3_OCCURRED_AT = datetime(
    2026,
    12,
    14,
    5,
    20,
    0,
    tzinfo=timezone.utc,
)

E3_OBSERVED_AT = (
    E3_OCCURRED_AT
    + timedelta(
        milliseconds=100
    )
)

E3_PREVIOUS_PHASE = "FERMENTING"
E3_CURRENT_PHASE = "COOLING"

E3_BATCH_ID = "BATCH-E2E-001"

E3_SOURCE_TYPE = "SIMULATOR"
E3_SOURCE_ID = "dispatcher-recovery-e2e"


# ============================================================================
# Exit codes
# ============================================================================


EXIT_SUCCESS = 0

EXIT_EXISTING_STATE = 3
EXIT_ASSERTION_FAILURE = 7
EXIT_UNEXPECTED_FAILURE = 20


# ============================================================================
# Errors
# ============================================================================


class RecoveryE2EError(
    RuntimeError
):
    """
    Controlled Recovery E2E assertion failure.
    """


# ============================================================================
# Controlled Equipment Identity Context Resolver
# ============================================================================


class ControlledEQ101IdentityContextResolver:
    """
    Exact identity resolver for the one-Equipment Recovery E2E test.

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
# One-shot checkpoint failure wrapper
# ============================================================================


class FailAdvanceCheckpointStore:
    """
    Delegate checkpoint reads to a real SQLite Store.

    The next armed advance fails before the real SQLite advance is called.
    The failure is one-shot. Subsequent advance calls are delegated normally.
    """

    def __init__(
        self,
        delegate: SQLiteConsumerCheckpointStore,
    ) -> None:
        if delegate is None:
            raise ValueError(
                "delegate must not be None."
            )

        self._delegate = delegate
        self._fail_next = False

        self.get_calls = 0
        self.advance_calls = 0
        self.injected_failures = 0
        self.delegated_advances = 0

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
        self.get_calls += 1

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
        self.advance_calls += 1

        if self._fail_next:
            self._fail_next = False
            self.injected_failures += 1

            raise CheckpointStoreError(
                "Injected checkpoint advance failure."
            )

        self.delegated_advances += 1

        return self._delegate.advance(
            consumer_id=consumer_id,
            stream_id=stream_id,
            event=event,
            expected_version=expected_version,
        )


# ============================================================================
# Recording Consumer
# ============================================================================


class RecordingConsumer:
    """
    Transparent EventConsumer wrapper.

    It records ConsumerResult values while preserving the original consumer
    identity and behavior. This allows the Recovery E2E to verify that the
    second delivery used the ALREADY_APPLIED path.
    """

    def __init__(
        self,
        delegate: AASPhaseProjector,
    ) -> None:
        if delegate is None:
            raise ValueError(
                "delegate must not be None."
            )

        self._delegate = delegate

        self.results: list[
            ConsumerResult
        ] = []

        self.received_event_ids: list[
            str
        ] = []

    @property
    def consumer_id(
        self,
    ) -> str:
        return self._delegate.consumer_id

    def consume(
        self,
        event: dict[str, Any],
    ) -> ConsumerResult:
        event_id = str(
            event.get(
                "eventId",
                "",
            )
        )

        self.received_event_ids.append(
            event_id
        )

        result = self._delegate.consume(
            event
        )

        self.results.append(
            result
        )

        return result


# ============================================================================
# Utility helpers
# ============================================================================


def require(
    condition: bool,
    message: str,
) -> None:
    if not condition:
        raise RecoveryE2EError(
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
        f"  consumer_id              = {result.consumer_id}"
    )
    print(
        f"  stream_id                = {result.stream_id}"
    )
    print(
        f"  events_available         = {result.events_available}"
    )
    print(
        f"  events_attempted         = {result.events_attempted}"
    )
    print(
        f"  events_succeeded         = {result.events_succeeded}"
    )
    print(
        "  last_successful_event_id = "
        f"{result.last_successful_event_id}"
    )
    print(
        f"  stopped                  = {result.stopped}"
    )
    print(
        f"  stop_reason              = {result.stop_reason}"
    )
    print(
        f"  failed_event_id          = {result.failed_event_id}"
    )
    print(
        f"  detail                   = {result.detail}"
    )


def assert_clean_recovery_storage() -> None:
    existing: list[
        Path
    ] = []

    for path in (
        EVENT_DATABASE_PATH,
        CHECKPOINT_DATABASE_PATH,
    ):
        candidates = (
            path,
            Path(
                str(path)
                + "-wal"
            ),
            Path(
                str(path)
                + "-shm"
            ),
        )

        for candidate in candidates:
            if candidate.exists():
                existing.append(
                    candidate
                )

    if existing:
        formatted = "\n".join(
            f"  - {path}"
            for path in existing
        )

        raise FileExistsError(
            "Existing Recovery E2E state was found. "
            "Automatic deletion is forbidden.\n"
            f"{formatted}"
        )


# ============================================================================
# Controlled Event and expected Projections
# ============================================================================


def build_e3_event() -> dict[str, Any]:
    return {
        "eventId": str(
            E3_EVENT_ID
        ),
        "eventType": (
            "equipment.phase.changed"
        ),
        "eventVersion": "v2",
        "occurredAt": to_rfc3339(
            E3_OCCURRED_AT
        ),
        "observedAt": to_rfc3339(
            E3_OBSERVED_AT
        ),
        "plantId": PLANT_ID,
        "source": {
            "type": E3_SOURCE_TYPE,
            "id": E3_SOURCE_ID,
        },
        "correlationId": E3_BATCH_ID,
        "causationId": str(
            E2_EVENT_ID
        ),
        "payload": {
            "processId": PROCESS_ID,
            "equipmentId": EQUIPMENT_ID,
            "previousPhase": (
                E3_PREVIOUS_PHASE
            ),
            "currentPhase": (
                E3_CURRENT_PHASE
            ),
            "batchId": E3_BATCH_ID,
        },
    }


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


def expected_e3_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase=E3_CURRENT_PHASE,
        previous_phase=E3_PREVIOUS_PHASE,
        occurred_at=E3_OCCURRED_AT,
        observed_at=E3_OBSERVED_AT,
        event_id=E3_EVENT_ID,
        batch_id=E3_BATCH_ID,
        source_type=E3_SOURCE_TYPE,
        source_id=E3_SOURCE_ID,
    )


# ============================================================================
# Controlled scope guard
# ============================================================================


def assert_controlled_scope() -> None:
    if BASE_URL.rstrip(
        "/"
    ) != "http://localhost:8082":
        raise RecoveryE2EError(
            "Unexpected BaSyx base URL."
        )

    if PLANT_ID != "PLANT-001":
        raise RecoveryE2EError(
            "Unexpected Plant."
        )

    if PROCESS_ID != "PROC-101":
        raise RecoveryE2EError(
            "Unexpected Process."
        )

    if EQUIPMENT_ID != "EQ-101":
        raise RecoveryE2EError(
            "Unexpected Equipment."
        )

    if CONSUMER_ID != (
        "aas-phase-projector-recovery-e2e"
    ):
        raise RecoveryE2EError(
            "Unexpected Consumer ID."
        )

    if STREAM_ID != (
        "equipment-phase-recovery-e2e"
    ):
        raise RecoveryE2EError(
            "Unexpected Stream ID."
        )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Controlled EQ-101 Checkpoint Recovery E2E ==="
    )

    print()
    print(
        "!!! CONTROLLED FAILURE-INJECTION TEST !!!"
    )

    print(
        "This runner writes E3 to EQ-101, injects one "
        "checkpoint advance failure, and verifies "
        "redelivery recovery."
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
        f"E3 EVENT ID   = {E3_EVENT_ID}"
    )

    event_store: (
        SQLiteEquipmentPhaseEventStore
        | None
    ) = None

    try:
        # ==================================================================
        # PHASE 1
        # Safety and isolation guards
        # ==================================================================

        print()
        print(
            "=== PHASE 1: Safety and isolation guards ==="
        )

        assert_controlled_scope()
        assert_clean_recovery_storage()

        require(
            True,
            "Controlled EQ-101 Recovery scope is valid.",
        )

        require(
            True,
            "No existing Recovery E2E database state was found.",
        )

        # ==================================================================
        # PHASE 2
        # Real BaSyx E2 baseline
        # ==================================================================

        print()
        print(
            "=== PHASE 2: Real BaSyx E2 baseline ==="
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
            provisioning_result.status
            == ProvisioningStatus.NO_CHANGE,
            (
                "OperationalState provisioning "
                "preflight returned NO_CHANGE."
            ),
        )

        live_e2 = adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        print_projection(
            title="LIVE E2 BASELINE:",
            projection=live_e2,
        )

        require(
            live_e2 is not None,
            "Real BaSyx has an initialized E2 projection.",
        )

        require(
            live_e2
            == expected_e2_projection(),
            (
                "Real BaSyx exactly matches the "
                "required E2 baseline."
            ),
        )

        print(
            "E2 BASELINE VALIDATION = PASS"
        )

        # ==================================================================
        # PHASE 3
        # Build and fully validate E3
        # ==================================================================

        print()
        print(
            "=== PHASE 3: Build and validate E3 ==="
        )

        e3 = build_e3_event()

        e2_cursor = (
            E2_OCCURRED_AT,
            E2_OBSERVED_AT,
            E2_EVENT_ID,
        )

        e3_cursor = event_cursor(
            e3
        )

        require(
            e3_cursor > e2_cursor,
            "E3 replay cursor is strictly after E2.",
        )

        require(
            EVENT_SCHEMA_PATH.is_file(),
            "Event V2 schema exists.",
        )

        schema = load_json(
            EVENT_SCHEMA_PATH
        )

        (
            schema_errors,
            business_errors,
        ) = validate_event(
            event=e3,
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
            "E3 passed Event V2 schema validation.",
        )

        require(
            not business_errors,
            "E3 passed Event V2 business validation.",
        )

        print(
            f"E3 TYPE       = {e3['eventType']}"
        )
        print(
            f"E3 EVENT ID   = {e3['eventId']}"
        )
        print(
            "E3 TRANSITION = "
            f"{e3['payload']['previousPhase']} "
            "-> "
            f"{e3['payload']['currentPhase']}"
        )

        print(
            "E3 EVENT VALIDATION = PASS"
        )

        # ==================================================================
        # PHASE 4
        # Isolated stores and durable E3
        # ==================================================================

        print()
        print(
            "=== PHASE 4: Durable E3 append ==="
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

        event_store.append(
            e3
        )

        stored_e3 = event_store.get(
            E3_EVENT_ID
        )

        all_events = (
            event_store.all_events()
        )

        require(
            event_store.count() == 1,
            "Recovery Event Store contains one Event.",
        )

        require(
            stored_e3 == e3,
            "Stored E3 exactly matches the validated Event.",
        )

        require(
            all_events == [e3],
            "Recovery replay stream contains only E3.",
        )

        checkpoint_before = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        require(
            checkpoint_before is None,
            "Recovery Consumer has no initial checkpoint.",
        )

        print(
            "E3 EVENT DURABILITY = PASS"
        )

        # ==================================================================
        # PHASE 5
        # Assemble fault-injected recovery stack
        # ==================================================================

        print()
        print(
            "=== PHASE 5: Assemble recovery stack ==="
        )

        projector = (
            AASPhaseProjector(
                port=adapter,
                consumer_id=CONSUMER_ID,
            )
        )

        recording_consumer = (
            RecordingConsumer(
                projector
            )
        )

        fault_checkpoint_store = (
            FailAdvanceCheckpointStore(
                checkpoint_store
            )
        )

        dispatcher = (
            EquipmentPhaseEventDispatcher(
                stream_id=STREAM_ID,
                checkpoint_store=(
                    fault_checkpoint_store
                ),
            )
        )

        require(
            recording_consumer.consumer_id
            == CONSUMER_ID,
            "Recording Consumer preserves the Projector consumer ID.",
        )

        require(
            dispatcher.stream_id
            == STREAM_ID,
            "Dispatcher uses the Recovery E2E stream ID.",
        )

        # ==================================================================
        # PHASE 6
        # Arm one checkpoint failure and dispatch E3
        # ==================================================================

        print()
        print(
            "=== PHASE 6: Dispatch #1 with checkpoint failure ==="
        )

        fault_checkpoint_store.fail_next_advance()

        first_result = dispatcher.dispatch(
            consumer=recording_consumer,
            events=event_store.all_events(),
        )

        print_dispatch_result(
            title="FIRST DISPATCH RESULT:",
            result=first_result,
        )

        require(
            recording_consumer.received_event_ids
            == [
                str(E3_EVENT_ID)
            ],
            "First dispatch delivered E3 exactly once.",
        )

        require(
            len(
                recording_consumer.results
            )
            == 1,
            "First dispatch produced one ConsumerResult.",
        )

        require(
            recording_consumer.results[0].status
            == ConsumerStatus.SUCCESS,
            (
                "First E3 delivery succeeded at "
                "the Projector layer."
            ),
        )

        require(
            first_result.events_available
            == 1,
            "First dispatch found one eligible Event.",
        )

        require(
            first_result.events_attempted
            == 1,
            "First dispatch attempted E3.",
        )

        require(
            first_result.events_succeeded
            == 0,
            (
                "E3 was not counted as durably completed "
                "because checkpoint commit failed."
            ),
        )

        require(
            first_result.stopped is True,
            "Dispatcher stopped after checkpoint failure.",
        )

        require(
            first_result.stop_reason
            == DispatchStopReason.CHECKPOINT_FAILURE,
            (
                "First dispatch stop reason is "
                "CHECKPOINT_FAILURE."
            ),
        )

        require(
            fault_checkpoint_store.advance_calls
            == 1,
            "Checkpoint advance was attempted once.",
        )

        require(
            fault_checkpoint_store.injected_failures
            == 1,
            "Exactly one checkpoint failure was injected.",
        )

        require(
            fault_checkpoint_store.delegated_advances
            == 0,
            (
                "Failed checkpoint advance did not "
                "reach the SQLite delegate."
            ),
        )

        print(
            "CHECKPOINT FAILURE INJECTED = PASS"
        )

        # ==================================================================
        # PHASE 7
        # Verify the intentional failure window
        # ==================================================================

        print()
        print(
            "=== PHASE 7: Failure-window verification ==="
        )

        basyx_after_failure = (
            adapter.get_current(
                plant_id=PLANT_ID,
                equipment_id=EQUIPMENT_ID,
            )
        )

        checkpoint_after_failure = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        print_projection(
            title="BASYX AFTER CHECKPOINT FAILURE:",
            projection=(
                basyx_after_failure
            ),
        )

        print_checkpoint(
            title="CHECKPOINT AFTER INJECTED FAILURE:",
            checkpoint=(
                checkpoint_after_failure
            ),
        )

        require(
            basyx_after_failure
            == expected_e3_projection(),
            (
                "Real BaSyx contains E3 despite "
                "checkpoint failure."
            ),
        )

        require(
            checkpoint_after_failure is None,
            (
                "SQLite checkpoint remains absent "
                "after injected failure."
            ),
        )

        require(
            event_store.count() == 1,
            "Durable E3 remains in the Event Store.",
        )

        print()
        print(
            "FAILURE WINDOW:"
        )
        print(
            "  EVENT DURABLE        = YES"
        )
        print(
            "  BASYX APPLIED        = YES"
        )
        print(
            "  CHECKPOINT COMMITTED = NO"
        )

        # ==================================================================
        # PHASE 8
        # Redeliver E3
        # ==================================================================

        print()
        print(
            "=== PHASE 8: Dispatch #2 recovery redelivery ==="
        )

        second_result = (
            dispatcher.dispatch(
                consumer=recording_consumer,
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
            recording_consumer.received_event_ids
            == [
                str(E3_EVENT_ID),
                str(E3_EVENT_ID),
            ],
            "E3 was redelivered exactly once.",
        )

        require(
            len(
                recording_consumer.results
            )
            == 2,
            "Two ConsumerResult values were recorded.",
        )

        require(
            recording_consumer.results[1].status
            == ConsumerStatus.ALREADY_APPLIED,
            (
                "Redelivered E3 used the "
                "ALREADY_APPLIED Projector path."
            ),
        )

        require(
            second_result.events_available
            == 1,
            (
                "E3 remained eligible before "
                "checkpoint catch-up."
            ),
        )

        require(
            second_result.events_attempted
            == 1,
            "Recovery dispatch attempted E3 once.",
        )

        require(
            second_result.events_succeeded
            == 1,
            (
                "ALREADY_APPLIED E3 advanced "
                "the checkpoint successfully."
            ),
        )

        require(
            second_result.last_successful_event_id
            == str(E3_EVENT_ID),
            (
                "Recovery dispatch recorded E3 as "
                "the last successful Event."
            ),
        )

        require(
            second_result.stopped is False,
            "Recovery dispatch completed normally.",
        )

        require(
            second_result.failed_event_id
            is None,
            "Recovery dispatch has no failed Event.",
        )

        require(
            fault_checkpoint_store.advance_calls
            == 2,
            (
                "Checkpoint advance was attempted "
                "once per E3 delivery."
            ),
        )

        require(
            fault_checkpoint_store.injected_failures
            == 1,
            "Only the first checkpoint advance failed.",
        )

        require(
            fault_checkpoint_store.delegated_advances
            == 1,
            (
                "The recovery checkpoint advance "
                "reached the SQLite delegate."
            ),
        )

        print(
            "REDELIVERY = PASS"
        )
        print(
            "ALREADY_APPLIED PATH = PASS"
        )

        # ==================================================================
        # PHASE 9
        # Verify checkpoint catch-up and BaSyx stability
        # ==================================================================

        print()
        print(
            "=== PHASE 9: Recovery verification ==="
        )

        basyx_after_recovery = (
            adapter.get_current(
                plant_id=PLANT_ID,
                equipment_id=EQUIPMENT_ID,
            )
        )

        checkpoint_after_recovery = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        print_projection(
            title="BASYX AFTER RECOVERY:",
            projection=(
                basyx_after_recovery
            ),
        )

        print_checkpoint(
            title="CHECKPOINT AFTER RECOVERY:",
            checkpoint=(
                checkpoint_after_recovery
            ),
        )

        require(
            basyx_after_recovery
            == basyx_after_failure,
            (
                "E3 redelivery left the BaSyx "
                "projection unchanged."
            ),
        )

        require(
            checkpoint_after_recovery
            is not None,
            "Checkpoint exists after recovery.",
        )

        require(
            checkpoint_after_recovery.last_event_id
            == E3_EVENT_ID,
            "Recovered checkpoint points to E3.",
        )

        require(
            checkpoint_after_recovery.last_occurred_at
            == E3_OCCURRED_AT,
            "Recovered checkpoint occurredAt matches E3.",
        )

        require(
            checkpoint_after_recovery.last_observed_at
            == E3_OBSERVED_AT,
            "Recovered checkpoint observedAt matches E3.",
        )

        require(
            checkpoint_after_recovery.processed_count
            == 1,
            (
                "Recovered checkpoint processed_count "
                "is one."
            ),
        )

        require(
            checkpoint_after_recovery.version
            == 1,
            "Recovered checkpoint version is one.",
        )

        print(
            "CHECKPOINT CATCH-UP = PASS"
        )
        print(
            "BASYX DUPLICATE SIDE EFFECT = NONE"
        )

        # ==================================================================
        # PHASE 10
        # Final replay filter
        # ==================================================================

        print()
        print(
            "=== PHASE 10: Dispatch #3 final replay filter ==="
        )

        third_result = (
            dispatcher.dispatch(
                consumer=recording_consumer,
                events=(
                    event_store.all_events()
                ),
            )
        )

        print_dispatch_result(
            title="THIRD DISPATCH RESULT:",
            result=third_result,
        )

        require(
            third_result.events_available
            == 0,
            "Recovered checkpoint filtered E3.",
        )

        require(
            third_result.events_attempted
            == 0,
            "Final dispatch attempted no Events.",
        )

        require(
            third_result.events_succeeded
            == 0,
            "Final dispatch recorded no new successes.",
        )

        require(
            third_result.stopped is False,
            "Final dispatch reached end of stream normally.",
        )

        require(
            third_result.stop_reason
            == DispatchStopReason.END_OF_STREAM,
            (
                "Final dispatch stop reason is "
                "END_OF_STREAM."
            ),
        )

        require(
            len(
                recording_consumer.results
            )
            == 2,
            (
                "Final replay filter prevented a "
                "third Projector invocation."
            ),
        )

        final_basyx = adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        final_checkpoint = (
            checkpoint_store.get(
                consumer_id=CONSUMER_ID,
                stream_id=STREAM_ID,
            )
        )

        require(
            final_basyx
            == basyx_after_recovery,
            (
                "Final replay filter left BaSyx "
                "unchanged."
            ),
        )

        require(
            final_checkpoint
            == checkpoint_after_recovery,
            (
                "Final replay filter left the "
                "checkpoint unchanged."
            ),
        )

        require(
            event_store.count() == 1,
            "Recovery Event Store still contains one Event.",
        )

        print(
            "FINAL REPLAY FILTER = PASS"
        )

        # ==================================================================
        # Final report
        # ==================================================================

        print()
        print(
            "=== EQ-101 Checkpoint Recovery E2E Summary ==="
        )

        print(
            "E2 BASELINE VALIDATION       = PASS"
        )
        print(
            "E3 EVENT VALIDATION          = PASS"
        )
        print(
            "E3 EVENT DURABILITY          = PASS"
        )
        print(
            "FIRST DELIVERY               = CONSUMER SUCCESS"
        )
        print(
            "CHECKPOINT FAILURE INJECTED  = PASS"
        )
        print(
            "EVENT DURABLE AFTER FAILURE  = YES"
        )
        print(
            "BASYX APPLIED AFTER FAILURE  = YES"
        )
        print(
            "CHECKPOINT AFTER FAILURE     = NONE"
        )
        print(
            "REDELIVERY                   = PASS"
        )
        print(
            "ALREADY_APPLIED PATH         = PASS"
        )
        print(
            "CHECKPOINT CATCH-UP          = PASS"
        )
        print(
            "BASYX DUPLICATE SIDE EFFECT  = NONE"
        )
        print(
            "FINAL REPLAY FILTER          = PASS"
        )

        print()
        print(
            "Recovery E2E artifacts were preserved:"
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
            "RESULT = EXISTING_RECOVERY_E2E_STATE"
        )
        print(
            f"ERROR  = {error}"
        )

        return EXIT_EXISTING_STATE

    except RecoveryE2EError as error:
        print()
        print(
            "RESULT = RECOVERY_E2E_ASSERTION_FAILURE"
        )
        print(
            f"ERROR  = {error}"
        )

        print()
        print(
            "No rollback or automatic database "
            "cleanup was attempted."
        )

        return EXIT_ASSERTION_FAILURE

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
            "No rollback or automatic database "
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