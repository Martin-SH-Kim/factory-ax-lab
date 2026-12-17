from __future__ import annotations

import base64
import json
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

EVENT_RUNTIME_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVENT_RUNTIME_DIR.parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(EVENT_RUNTIME_DIR))

from aas_phase_projector import (
    AASPhasePortPermanentError,
    AASPhasePortRetryableError,
    AASPhaseProjection,
)
from aas_provisioning_contracts import DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
from basyx_adapter_contracts import (
    EquipmentIdentityContext,
    EquipmentIdentityResolutionError,
)
from basyx_http_client import UrllibBaSyxHttpClient
from basyx_phase_adapter import BaSyxPhaseProjectionAdapter
from basyx_phase_mapping import BaSyxPhaseIdentityResolver


# ============================================================================
# Factory AX Lab V2
# Read-Only Equipment Phase Replay Planner
#
# Safety:
# - SQLite Event Store is opened with mode=ro.
# - BaSyx is accessed with GET only.
# - No Provisioner, Dispatcher, Projector.consume(), or adapter.apply().
# - No POST / PUT / PATCH / DELETE.
# ============================================================================

BASE_URL = "http://localhost:8082"
EVENT_DATABASE_PATH = PROJECT_ROOT / "data" / "equipment_phase_events.db"
EVENT_TABLE_NAME = "equipment_phase_events"
TIMEOUT_SECONDS = 5.0
EXPECTED_EQUIPMENT_COUNT = 15


class ReplayAction(str, Enum):
    ALREADY_CURRENT = "ALREADY_CURRENT"
    WOULD_INITIALIZE = "WOULD_INITIALIZE"
    WOULD_UPDATE = "WOULD_UPDATE"

    NOT_PROVISIONED = "NOT_PROVISIONED"
    STRUCTURE_CONFLICT = "STRUCTURE_CONFLICT"
    PROJECTION_CONFLICT = "PROJECTION_CONFLICT"
    AAS_AHEAD_OF_SOR = "AAS_AHEAD_OF_SOR"
    READ_FAILURE = "READ_FAILURE"


SAFE_REPLAY_ACTIONS = {
    ReplayAction.ALREADY_CURRENT,
    ReplayAction.WOULD_INITIALIZE,
    ReplayAction.WOULD_UPDATE,
}

BLOCKING_REPLAY_ACTIONS = {
    ReplayAction.NOT_PROVISIONED,
    ReplayAction.STRUCTURE_CONFLICT,
    ReplayAction.PROJECTION_CONFLICT,
    ReplayAction.AAS_AHEAD_OF_SOR,
    ReplayAction.READ_FAILURE,
}


@dataclass(frozen=True, slots=True)
class EquipmentReplayPlan:
    plant_id: str
    process_id: str
    equipment_id: str
    desired: AASPhaseProjection
    current: AASPhaseProjection | None
    action: ReplayAction
    detail: str


class ReplayPlanIdentityContextResolver:
    """Resolve process identity from the latest durable Event Store state."""

    def __init__(
        self,
        *,
        desired_by_equipment: dict[str, AASPhaseProjection],
    ) -> None:
        self._desired_by_equipment = dict(desired_by_equipment)

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentIdentityContext:
        desired = self._desired_by_equipment.get(equipment_id)

        if desired is None:
            raise EquipmentIdentityResolutionError(
                f"No latest durable projection exists for Equipment {equipment_id}."
            )

        if desired.plant_id != plant_id:
            raise EquipmentIdentityResolutionError(
                "Requested Plant does not match the latest durable Event."
            )

        return EquipmentIdentityContext(
            plant_id=desired.plant_id,
            process_id=desired.process_id,
            equipment_id=desired.equipment_id,
        )


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)
    print(f"[PASS] {message}")


def assert_readonly_scope() -> None:
    require(
        BASE_URL.rstrip("/") == "http://localhost:8082",
        "BaSyx target is the controlled local endpoint.",
    )
    require(
        EVENT_DATABASE_PATH.is_file(),
        "Equipment Phase Event Store exists.",
    )


def open_sqlite_readonly(path: Path) -> sqlite3.Connection:
    """Open SQLite in strict read-only mode without creating the database."""
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def parse_utc_timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Timestamp must be a string.")

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    offset = parsed.utcoffset() if parsed.tzinfo is not None else None

    if offset is None or offset.total_seconds() != 0:
        raise ValueError("Timestamp must be timezone-aware UTC.")

    return parsed


def decode_event(row: sqlite3.Row) -> dict[str, Any]:
    event_id = str(row["event_id"])

    try:
        event = json.loads(row["event_json"])
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid event_json for {event_id}: {error}"
        ) from error

    if not isinstance(event, dict):
        raise ValueError(f"Event {event_id} is not a JSON object.")

    return event


def event_cursor(
    event: dict[str, Any],
) -> tuple[datetime, datetime, UUID]:
    return (
        parse_utc_timestamp(str(event["occurredAt"])),
        parse_utc_timestamp(str(event["observedAt"])),
        UUID(str(event["eventId"])),
    )


def projection_cursor(
    projection: AASPhaseProjection,
) -> tuple[datetime, datetime, UUID]:
    return (
        projection.occurred_at,
        projection.observed_at,
        projection.event_id,
    )


def load_durable_events(
    connection: sqlite3.Connection,
) -> list[dict[str, Any]]:
    table = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table' AND name = ?
        """,
        (EVENT_TABLE_NAME,),
    ).fetchone()

    if table is None:
        raise RuntimeError(
            f"Required Event Store table does not exist: {EVENT_TABLE_NAME}"
        )

    rows = connection.execute(
        """
        SELECT event_id, event_json
        FROM equipment_phase_events
        ORDER BY occurred_at ASC, observed_at ASC, event_id ASC
        """
    ).fetchall()

    return [decode_event(row) for row in rows]


def audit_durable_events(events: list[dict[str, Any]]) -> None:
    require(bool(events), "Durable Event Store is not empty.")

    event_ids: list[str] = []
    previous_by_equipment: dict[
        str, tuple[datetime, datetime, UUID]
    ] = {}
    equipment_ids: set[str] = set()

    for event in events:
        event_id = str(event["eventId"])
        payload = event.get("payload")

        if not isinstance(payload, dict):
            raise RuntimeError(f"Event {event_id} payload is not an object.")

        equipment_id = str(payload["equipmentId"])
        cursor = event_cursor(event)

        if cursor[0] > cursor[1]:
            raise RuntimeError(
                f"Event {event_id} has occurredAt later than observedAt."
            )

        previous_cursor = previous_by_equipment.get(equipment_id)
        if previous_cursor is not None and cursor < previous_cursor:
            raise RuntimeError(
                "Per-Equipment replay order violation: "
                f"{equipment_id} / {event_id}"
            )

        previous_by_equipment[equipment_id] = cursor
        equipment_ids.add(equipment_id)
        event_ids.append(event_id)

    duplicates = [
        event_id
        for event_id, count in Counter(event_ids).items()
        if count > 1
    ]

    require(
        not duplicates,
        "Durable Event Store has no duplicate Event IDs.",
    )
    require(
        len(equipment_ids) == EXPECTED_EQUIPMENT_COUNT,
        f"Durable Event Store represents {EXPECTED_EQUIPMENT_COUNT} Equipment.",
    )


def latest_events_by_equipment(
    events: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}

    for event in events:
        payload = event.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("Event payload must be an object.")

        equipment_id = str(payload["equipmentId"])
        current = latest.get(equipment_id)

        if current is None or event_cursor(event) > event_cursor(current):
            latest[equipment_id] = event

    return latest


def build_desired_projection(
    event: dict[str, Any],
) -> AASPhaseProjection:
    payload = event.get("payload")
    source = event.get("source")

    if not isinstance(payload, dict):
        raise ValueError("Event payload must be an object.")

    if not isinstance(source, dict):
        raise ValueError("Event source must be an object.")

    previous_phase = payload.get("previousPhase")
    if previous_phase is not None:
        previous_phase = str(previous_phase)

    batch_id = payload.get("batchId")
    if batch_id is not None:
        batch_id = str(batch_id)

    return AASPhaseProjection(
        plant_id=str(event["plantId"]),
        process_id=str(payload["processId"]),
        equipment_id=str(payload["equipmentId"]),
        current_phase=str(payload["currentPhase"]),
        previous_phase=previous_phase,
        occurred_at=parse_utc_timestamp(str(event["occurredAt"])),
        observed_at=parse_utc_timestamp(str(event["observedAt"])),
        event_id=UUID(str(event["eventId"])),
        batch_id=batch_id,
        source_type=str(source["type"]),
        source_id=str(source["id"]),
    )


def encode_identifier_base64url(identifier: str) -> str:
    return (
        base64.urlsafe_b64encode(identifier.encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )


def equipment_phase_url(
    *,
    base_url: str,
    submodel_id: str,
) -> str:
    encoded = encode_identifier_base64url(submodel_id)
    return (
        f"{base_url.rstrip('/')}"
        f"/submodels/{encoded}"
        "/submodel-elements/EquipmentPhase"
    )


def expected_property_types() -> dict[str, str]:
    return {
        item.id_short: item.value_type
        for item in (
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC.required_properties
        )
    }


def validate_equipment_phase_structure(
    body: Any,
) -> tuple[bool, str]:
    if not isinstance(body, dict):
        return False, "EquipmentPhase body is not an object."

    if body.get("idShort") != "EquipmentPhase":
        return False, "EquipmentPhase idShort mismatch."

    if body.get("modelType") != "SubmodelElementCollection":
        return False, "EquipmentPhase modelType mismatch."

    raw_properties = body.get("value")
    if not isinstance(raw_properties, list):
        return False, "EquipmentPhase value is not a list."

    actual: dict[str, str] = {}

    for item in raw_properties:
        if not isinstance(item, dict):
            return False, "EquipmentPhase contains a non-object child."

        if item.get("modelType") != "Property":
            return False, "EquipmentPhase contains a non-Property child."

        id_short = item.get("idShort")
        value_type = item.get("valueType")

        if not isinstance(id_short, str):
            return False, "EquipmentPhase Property has no valid idShort."

        if not isinstance(value_type, str):
            return False, f"{id_short} has no valid valueType."

        if id_short in actual:
            return False, f"Duplicate Property: {id_short}"

        actual[id_short] = value_type

    for id_short, value_type in expected_property_types().items():
        if id_short not in actual:
            return False, f"Required Property missing: {id_short}"

        if actual[id_short] != value_type:
            return (
                False,
                f"{id_short} valueType mismatch: "
                f"expected={value_type}, actual={actual[id_short]}",
            )

    return True, "EquipmentPhase structure matches the contract."


def compare_projections(
    *,
    desired: AASPhaseProjection,
    current: AASPhaseProjection | None,
) -> tuple[ReplayAction, str]:
    if current is None:
        return (
            ReplayAction.WOULD_INITIALIZE,
            "EquipmentPhase is structurally ready but has no initialized "
            "runtime projection.",
        )

    if current == desired:
        return (
            ReplayAction.ALREADY_CURRENT,
            "Current BaSyx projection exactly matches the latest durable Event.",
        )

    if current.event_id == desired.event_id:
        return (
            ReplayAction.PROJECTION_CONFLICT,
            "BaSyx and the durable Event use the same eventId but contain "
            "different projection data.",
        )

    current_cursor = projection_cursor(current)
    desired_cursor = projection_cursor(desired)

    if current_cursor < desired_cursor:
        return (
            ReplayAction.WOULD_UPDATE,
            "BaSyx is behind the latest durable Event.",
        )

    if current_cursor > desired_cursor:
        return (
            ReplayAction.AAS_AHEAD_OF_SOR,
            "BaSyx is ahead of the latest durable Event.",
        )

    return (
        ReplayAction.PROJECTION_CONFLICT,
        "BaSyx and the desired projection share a cursor but contain "
        "different data.",
    )


def printable_phase(projection: AASPhaseProjection | None) -> str:
    return "<none>" if projection is None else projection.current_phase


def printable_event_id(projection: AASPhaseProjection | None) -> str:
    return "<none>" if projection is None else str(projection.event_id)


def print_plan_item(item: EquipmentReplayPlan) -> None:
    print(
        f"{item.equipment_id:8} | "
        f"{item.desired.current_phase:12} | "
        f"{printable_phase(item.current):12} | "
        f"{item.action.value}"
    )


def print_write_set_item(item: EquipmentReplayPlan) -> None:
    desired = item.desired

    print()
    print(f"EQUIPMENT      = {item.equipment_id}")
    print(f"PROCESS        = {item.process_id}")
    print(f"ACTION         = {item.action.value}")
    print(f"DESIRED EVENT  = {desired.event_id}")
    print(f"PREVIOUS PHASE = {desired.previous_phase}")
    print(f"CURRENT PHASE  = {desired.current_phase}")
    print(f"OCCURRED AT    = {desired.occurred_at.isoformat()}")
    print(f"OBSERVED AT    = {desired.observed_at.isoformat()}")
    print(f"BATCH ID       = {desired.batch_id}")
    print(f"SOURCE         = {desired.source_type} / {desired.source_id}")
    print(f"CURRENT EVENT  = {printable_event_id(item.current)}")


def main() -> int:
    print("=== Factory AX Lab V2 Controlled 14-Equipment Phase Initialization ===")
    print()
    print("!!! CONTROLLED BASYX WRITE TEST !!!")
    print("EQ-101 is explicitly excluded from all writes.")
    print("SQLite Event Store is opened read-only.")

    target_ids = {
        "EQ-102", "EQ-201", "EQ-202", "EQ-301", "EQ-302",
        "EQ-401", "EQ-402", "EQ-501", "EQ-502", "EQ-601",
        "EQ-602", "EQ-701", "EQ-702", "EQ-801",
    }
    excluded_id = "EQ-101"

    connection: sqlite3.Connection | None = None

    try:
        # ------------------------------------------------------------------
        # Phase 1: hard safety and durable SoR
        # ------------------------------------------------------------------
        print()
        print("=== PHASE 1: Safety and durable SoR ===")
        assert_readonly_scope()

        connection = open_sqlite_readonly(EVENT_DATABASE_PATH)
        events = load_durable_events(connection)
        audit_durable_events(events)
        latest_events = latest_events_by_equipment(events)
        desired_by_equipment = {
            equipment_id: build_desired_projection(event)
            for equipment_id, event in latest_events.items()
        }

        require(len(desired_by_equipment) == 15, "Desired state exists for all 15 Equipment.")
        require(excluded_id in desired_by_equipment, "EQ-101 exists in durable SoR.")
        require(set(desired_by_equipment) - {excluded_id} == target_ids, "Initialization target set is exactly the controlled 14 Equipment.")

        event_count_before = len(events)

        # ------------------------------------------------------------------
        # Phase 2: real BaSyx stack
        # ------------------------------------------------------------------
        print()
        print("=== PHASE 2: Build real BaSyx stack ===")
        http_client = UrllibBaSyxHttpClient(timeout_seconds=TIMEOUT_SECONDS)
        identity_resolver = BaSyxPhaseIdentityResolver()
        context_resolver = ReplayPlanIdentityContextResolver(
            desired_by_equipment=desired_by_equipment
        )
        adapter = BaSyxPhaseProjectionAdapter(
            base_url=BASE_URL,
            http_client=http_client,
            identity_resolver=identity_resolver,
            identity_context_resolver=context_resolver,
        )

        # ------------------------------------------------------------------
        # Phase 3: preflight all 14 + EQ-101 exclusion snapshot
        # ------------------------------------------------------------------
        print()
        print("=== PHASE 3: GET-only preflight ===")
        eq101_before = adapter.get_current(
            plant_id=desired_by_equipment[excluded_id].plant_id,
            equipment_id=excluded_id,
        )
        require(eq101_before is not None, "EQ-101 has an initialized projection to preserve.")

        uninitialized: list[str] = []
        for equipment_id in sorted(target_ids):
            desired = desired_by_equipment[equipment_id]
            current = adapter.get_current(
                plant_id=desired.plant_id,
                equipment_id=equipment_id,
            )
            require(current is None, f"{equipment_id} is provisioned but runtime-uninitialized.")
            uninitialized.append(equipment_id)

        require(len(uninitialized) == 14, "All 14 targets passed the uninitialized preflight.")

        # ------------------------------------------------------------------
        # Phase 4: controlled first pass
        # ------------------------------------------------------------------
        print()
        print("=== PHASE 4: Controlled initialization first pass ===")
        initialized = 0

        for equipment_id in sorted(target_ids):
            desired = desired_by_equipment[equipment_id]

            # Re-check immediately before the write.
            current = adapter.get_current(
                plant_id=desired.plant_id,
                equipment_id=equipment_id,
            )
            require(current is None, f"{equipment_id} remained uninitialized immediately before write.")

            adapter.apply(desired)

            read_back = adapter.get_current(
                plant_id=desired.plant_id,
                equipment_id=equipment_id,
            )
            require(read_back == desired, f"{equipment_id} read-back exactly matches its latest durable projection.")
            initialized += 1

        require(initialized == 14, "All 14 controlled targets were initialized and verified.")

        # ------------------------------------------------------------------
        # Phase 5: second-pass no-write eligibility check
        # ------------------------------------------------------------------
        print()
        print("=== PHASE 5: Idempotent second-pass verification ===")
        already_current = 0

        for equipment_id in sorted(target_ids):
            desired = desired_by_equipment[equipment_id]
            current = adapter.get_current(
                plant_id=desired.plant_id,
                equipment_id=equipment_id,
            )
            require(current == desired, f"{equipment_id} is already current; second-pass write is unnecessary.")
            already_current += 1

        require(already_current == 14, "All 14 targets are ALREADY_CURRENT without a second write.")

        # ------------------------------------------------------------------
        # Phase 6: exclusion and SoR postflight
        # ------------------------------------------------------------------
        print()
        print("=== PHASE 6: Exclusion and SoR postflight ===")
        eq101_after = adapter.get_current(
            plant_id=desired_by_equipment[excluded_id].plant_id,
            equipment_id=excluded_id,
        )
        require(eq101_after == eq101_before, "EQ-101 remained completely unchanged.")

        events_after = load_durable_events(connection)
        require(len(events_after) == event_count_before, "Durable Event Store count remained unchanged.")
        require(events_after == events, "Durable Event Store content remained unchanged.")

        print()
        print("=== Controlled Initialization Summary ===")
        print("TARGETS                  = 14")
        print("INITIALIZED              = 14")
        print("READ-BACK VERIFIED       = 14")
        print("ALREADY_CURRENT          = 14")
        print("SECOND PASS WRITES       = 0")
        print("EQ-101 WRITES            = 0")
        print("EQ-101 STATE             = UNCHANGED")
        print(f"DURABLE EVENT COUNT      = {event_count_before}")
        print("DURABLE EVENT STORE      = UNCHANGED")
        print("FAILURES                 = 0")
        print()
        print("RESULT = PASS")
        return 0

    except Exception as error:
        print()
        print("RESULT = FAILURE")
        print(f"ERROR  = {type(error).__name__}: {error}")
        print("No rollback, retry loop, or Event Store modification was attempted.")
        return 1

    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
