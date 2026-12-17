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
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_phase_projector import (
    AASPhasePortPermanentError,
    AASPhasePortRetryableError,
    AASPhaseProjection,
)
from aas_provisioning_contracts import (
    DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC,
)
from basyx_adapter_contracts import (
    EquipmentIdentityContext,
    EquipmentIdentityResolutionError,
)
from basyx_http_client import (
    UrllibBaSyxHttpClient,
)
from basyx_phase_adapter import (
    BaSyxPhaseProjectionAdapter,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)


# ============================================================================
# Factory AX Lab V2
# Read-Only Equipment Phase Replay Planner
#
# Inputs
# ----------------------------------------------------------------------------
# - SQLite durable Equipment Phase Event Store
# - Real BaSyx EquipmentPhase resources
#
# Outputs
# ----------------------------------------------------------------------------
# - Equipment별 latest durable desired projection
# - 현재 BaSyx projection
# - replay classification
# - proposed write set
# - replay readiness decision
#
# Safety
# ----------------------------------------------------------------------------
# - SQLite is opened with URI mode=ro.
# - BaSyx requests use GET only.
# - No Provisioner invocation.
# - No Dispatcher invocation.
# - No Projector invocation.
# - No Adapter apply().
# - No POST / PUT / PATCH / DELETE.
# ============================================================================


# ============================================================================
# Configuration
# ============================================================================


BASE_URL = "http://localhost:8082"

EVENT_DATABASE_PATH = (
    PROJECT_ROOT
    / "data"
    / "equipment_phase_events.db"
)

EVENT_TABLE_NAME = "equipment_phase_events"

TIMEOUT_SECONDS = 5.0

EXPECTED_EQUIPMENT_COUNT = 15


# ============================================================================
# Replay classification
# ============================================================================


class ReplayAction(
    str,
    Enum,
):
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


# ============================================================================
# Result model
# ============================================================================


@dataclass(
    frozen=True,
    slots=True,
)
class EquipmentReplayPlan:
    plant_id: str
    process_id: str
    equipment_id: str

    desired: AASPhaseProjection
    current: AASPhaseProjection | None

    action: ReplayAction
    detail: str


# ============================================================================
# Read-only identity context resolver
# ============================================================================


class ReplayPlanIdentityContextResolver:
    """
    Resolve process identity only from the latest durable Event projections.

    The planner does not infer a process from BaSyx or naming conventions.
    """

    def __init__(
        self,
        *,
        desired_by_equipment: dict[
            str,
            AASPhaseProjection,
        ],
    ) -> None:
        self._desired_by_equipment = (
            dict(
                desired_by_equipment
            )
        )

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentIdentityContext:
        desired = (
            self._desired_by_equipment.get(
                equipment_id
            )
        )

        if desired is None:
            raise EquipmentIdentityResolutionError(
                "No latest durable projection exists for "
                f"Equipment {equipment_id}."
            )

        if desired.plant_id != plant_id:
            raise EquipmentIdentityResolutionError(
                "Requested Plant does not match the "
                "latest durable Event."
            )

        return EquipmentIdentityContext(
            plant_id=desired.plant_id,
            process_id=desired.process_id,
            equipment_id=desired.equipment_id,
        )


# ============================================================================
# Safety helpers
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


def assert_readonly_scope() -> None:
    require(
        BASE_URL.rstrip("/")
        == "http://localhost:8082",
        "BaSyx target is the controlled local endpoint.",
    )

    require(
        EVENT_DATABASE_PATH.is_file(),
        "Equipment Phase Event Store exists.",
    )


def open_sqlite_readonly(
    path: Path,
) -> sqlite3.Connection:
    """
    Open an existing SQLite database in strict read-only mode.

    The immutable flag is intentionally not used because the live database
    may use WAL. mode=ro prevents writes while allowing SQLite to read the
    current committed state.
    """
    uri = (
        path.resolve().as_uri()
        + "?mode=ro"
    )

    connection = sqlite3.connect(
        uri,
        uri=True,
    )

    connection.row_factory = (
        sqlite3.Row
    )

    return connection


# ============================================================================
# Parsing helpers
# ============================================================================


def parse_utc_timestamp(
    value: str,
) -> datetime:
    if not isinstance(
        value,
        str,
    ):
        raise ValueError(
            "Timestamp must be a string."
        )

    parsed = datetime.fromisoformat(
        value.replace(
            "Z",
            "+00:00",
        )
    )

    if (
        parsed.tzinfo is None
        or parsed.utcoffset() is None
        or parsed.utcoffset().total_seconds() != 0
    ):
        raise ValueError(
            "Timestamp must be timezone-aware UTC."
        )

    return parsed


def decode_event(
    row: sqlite3.Row,
) -> dict[str, Any]:
    event_id = str(
        row["event_id"]
    )

    try:
        event = json.loads(
            row["event_json"]
        )
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid event_json for {event_id}: {error}"
        ) from error

    if not isinstance(
        event,
        dict,
    ):
        raise ValueError(
            f"Event {event_id} is not a JSON object."
        )

    return event


def event_cursor(
    event: dict[str, Any],
) -> tuple[
    datetime,
    datetime,
    UUID,
]:
    return (
        parse_utc_timestamp(
            event["occurredAt"]
        ),
        parse_utc_timestamp(
            event["observedAt"]
        ),
        UUID(
            str(
                event["eventId"]
            )
        ),
    )


def projection_cursor(
    projection: AASPhaseProjection,
) -> tuple[
    datetime,
    datetime,
    UUID,
]:
    return (
        projection.occurred_at,
        projection.observed_at,
        projection.event_id,
    )


# ============================================================================
# Durable Event loading and audit
# ============================================================================


def load_durable_events(
    connection: sqlite3.Connection,
) -> list[
    dict[str, Any]
]:
    table = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE
            type = 'table'
            AND name = ?
        """,
        (
            EVENT_TABLE_NAME,
        ),
    ).fetchone()

    if table is None:
        raise RuntimeError(
            "Required Event Store table does not exist: "
            f"{EVENT_TABLE_NAME}"
        )

    rows = connection.execute(
        """
        SELECT
            event_id,
            event_type,
            event_version,
            plant_id,
            process_id,
            equipment_id,
            occurred_at,
            observed_at,
            committed_at,
            batch_id,
            content_hash,
            event_json
        FROM equipment_phase_events
        ORDER BY
            occurred_at ASC,
            observed_at ASC,
            event_id ASC
        """
    ).fetchall()

    events = [
        decode_event(
            row
        )
        for row in rows
    ]

    return events


def audit_durable_events(
    events: list[
        dict[str, Any]
    ],
) -> None:
    require(
        bool(events),
        "Durable Event Store is not empty.",
    )

    event_ids: list[
        str
    ] = []

    previous_by_equipment: dict[
        str,
        tuple[
            datetime,
            datetime,
            UUID,
        ],
    ] = {}

    equipment_ids: set[
        str
    ] = set()

    for event in events:
        event_id = str(
            event["eventId"]
        )

        payload = event.get(
            "payload"
        )

        if not isinstance(
            payload,
            dict,
        ):
            raise RuntimeError(
                f"Event {event_id} payload is not an object."
            )

        equipment_id = str(
            payload["equipmentId"]
        )

        cursor = event_cursor(
            event
        )

        if cursor[0] > cursor[1]:
            raise RuntimeError(
                f"Event {event_id} has occurredAt "
                "later than observedAt."
            )

        previous_cursor = (
            previous_by_equipment.get(
                equipment_id
            )
        )

        if (
            previous_cursor is not None
            and cursor < previous_cursor
        ):
            raise RuntimeError(
                "Per-Equipment replay order violation: "
                f"{equipment_id} / {event_id}"
            )

        previous_by_equipment[
            equipment_id
        ] = cursor

        equipment_ids.add(
            equipment_id
        )

        event_ids.append(
            event_id
        )

    duplicates = [
        event_id
        for (
            event_id,
            count,
        ) in Counter(
            event_ids
        ).items()
        if count > 1
    ]

    require(
        not duplicates,
        "Durable Event Store has no duplicate Event IDs.",
    )

    require(
        len(equipment_ids)
        == EXPECTED_EQUIPMENT_COUNT,
        (
            "Durable Event Store represents "
            f"{EXPECTED_EQUIPMENT_COUNT} Equipment."
        ),
    )


# ============================================================================
# Desired projection building
# ============================================================================


def latest_events_by_equipment(
    events: list[
        dict[str, Any]
    ],
) -> dict[
    str,
    dict[str, Any],
]:
    latest: dict[
        str,
        dict[str, Any],
    ] = {}

    for event in events:
        payload = event["payload"]

        equipment_id = str(
            payload["equipmentId"]
        )

        current = latest.get(
            equipment_id
        )

        if (
            current is None
            or event_cursor(event)
            > event_cursor(current)
        ):
            latest[
                equipment_id
            ] = event

    return latest


def build_desired_projection(
    event: dict[str, Any],
) -> AASPhaseProjection:
    payload = event.get(
        "payload"
    )

    source = event.get(
        "source"
    )

    if not isinstance(
        payload,
        dict,
    ):
        raise ValueError(
            "Event payload must be an object."
        )

    if not isinstance(
        source,
        dict,
    ):
        raise ValueError(
            "Event source must be an object."
        )

    previous_phase = payload.get(
        "previousPhase"
    )

    if previous_phase is not None:
        previous_phase = str(
            previous_phase
        )

    batch_id = payload.get(
        "batchId"
    )

    if batch_id is not None:
        batch_id = str(
            batch_id
        )

    return AASPhaseProjection(
        plant_id=str(
            event["plantId"]
        ),
        process_id=str(
            payload["processId"]
        ),
        equipment_id=str(
            payload["equipmentId"]
        ),
        current_phase=str(
            payload["currentPhase"]
        ),
        previous_phase=previous_phase,
        occurred_at=parse_utc_timestamp(
            str(
                event["occurredAt"]
            )
        ),
        observed_at=parse_utc_timestamp(
            str(
                event["observedAt"]
            )
        ),
        event_id=UUID(
            str(
                event["eventId"]
            )
        ),
        batch_id=batch_id,
        source_type=str(
            source["type"]
        ),
        source_id=str(
            source["id"]
        ),
    )


# ============================================================================
# BaSyx GET-only helpers
# ============================================================================


def encode_identifier_base64url(
    identifier: str,
) -> str:
    return (
        base64.urlsafe_b64encode(
            identifier.encode(
                "utf-8"
            )
        )
        .decode(
            "ascii"
        )
        .rstrip(
            "="
        )
    )


def equipment_phase_url(
    *,
    base_url: str,
    submodel_id: str,
) -> str:
    encoded = (
        encode_identifier_base64url(
            submodel_id
        )
    )

    return (
        f"{base_url.rstrip('/')}"
        f"/submodels/{encoded}"
        "/submodel-elements/EquipmentPhase"
    )


def expected_property_types() -> dict[
    str,
    str,
]:
    return {
        item.id_short: item.value_type
        for item in (
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
            .required_properties
        )
    }


def validate_equipment_phase_structure(
    body: Any,
) -> tuple[
    bool,
    str,
]:
    if not isinstance(
        body,
        dict,
    ):
        return (
            False,
            "EquipmentPhase body is not an object.",
        )

    if body.get(
        "idShort"
    ) != "EquipmentPhase":
        return (
            False,
            "EquipmentPhase idShort mismatch.",
        )

    if body.get(
        "modelType"
    ) != "SubmodelElementCollection":
        return (
            False,
            "EquipmentPhase modelType mismatch.",
        )

    raw_properties = body.get(
        "value"
    )

    if not isinstance(
        raw_properties,
        list,
    ):
        return (
            False,
            "EquipmentPhase value is not a list.",
        )

    actual: dict[
        str,
        str,
    ] = {}

    for item in raw_properties:
        if not isinstance(
            item,
            dict,
        ):
            return (
                False,
                "EquipmentPhase contains a non-object child.",
            )

        if item.get(
            "modelType"
        ) != "Property":
            return (
                False,
                "EquipmentPhase contains a non-Property child.",
            )

        id_short = item.get(
            "idShort"
        )

        value_type = item.get(
            "valueType"
        )

        if not isinstance(
            id_short,
            str,
        ):
            return (
                False,
                "EquipmentPhase Property has no valid idShort.",
            )

        if not isinstance(
            value_type,
            str,
        ):
            return (
                False,
                f"{id_short} has no valid valueType.",
            )

        if id_short in actual:
            return (
                False,
                f"Duplicate Property: {id_short}",
            )

        actual[
            id_short
        ] = value_type

    for (
        id_short,
        value_type,
    ) in expected_property_types().items():
        if id_short not in actual:
            return (
                False,
                f"Required Property missing: {id_short}",
            )

        if (
            actual[id_short]
            != value_type
        ):
            return (
                False,
                f"{id_short} valueType mismatch: "
                f"expected={value_type}, "
                f"actual={actual[id_short]}",
            )

    return (
        True,
        "EquipmentPhase structure matches the contract.",
    )


# ============================================================================
# Replay comparison
# ============================================================================


def compare_projections(
    *,
    desired: AASPhaseProjection,
    current: AASPhaseProjection | None,
) -> tuple[
    ReplayAction,
    str,
]:
    if current is None:
        return (
            ReplayAction.WOULD_INITIALIZE,
            "EquipmentPhase is structurally ready but has "
            "no initialized runtime projection.",
        )

    if current == desired:
        return (
            ReplayAction.ALREADY_CURRENT,
            "Current BaSyx projection exactly matches "
            "the latest durable Event.",
        )

    if (
        current.event_id
        == desired.event_id
    ):
        return (
            ReplayAction.PROJECTION_CONFLICT,
            "BaSyx and the durable Event use the same "
            "eventId but contain different projection data.",
        )

    current_cursor = (
        projection_cursor(
            current
        )
    )

    desired_cursor = (
        projection_cursor(
            desired
        )
    )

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
        "BaSyx and the desired projection share a cursor "
        "but contain different data.",
    )


# ============================================================================
# Output helpers
# ============================================================================


def printable_phase(
    projection: AASPhaseProjection | None,
) -> str:
    if projection is None:
        return "<none>"

    return projection.current_phase


def printable_event_id(
    projection: AASPhaseProjection | None,
) -> str:
    if projection is None:
        return "<none>"

    return str(
        projection.event_id
    )


def print_plan_item(
    item: EquipmentReplayPlan,
) -> None:
    print(
        f"{item.equipment_id:8} | "
        f"{item.desired.current_phase:12} | "
        f"{printable_phase(item.current):12} | "
        f"{item.action.value}"
    )


def print_write_set_item(
    item: EquipmentReplayPlan,
) -> None:
    desired = item.desired

    print()
    print(
        f"EQUIPMENT      = {item.equipment_id}"
    )
    print(
        f"PROCESS        = {item.process_id}"
    )
    print(
        f"ACTION         = {item.action.value}"
    )
    print(
        f"DESIRED EVENT  = {desired.event_id}"
    )
    print(
        f"PREVIOUS PHASE = {desired.previous_phase}"
    )
    print(
        f"CURRENT PHASE  = {desired.current_phase}"
    )
    print(
        f"OCCURRED AT    = {desired.occurred_at.isoformat()}"
    )
    print(
        f"OBSERVED AT    = {desired.observed_at.isoformat()}"
    )
    print(
        f"BATCH ID       = {desired.batch_id}"
    )
    print(
        "SOURCE         = "
        f"{desired.source_type} / {desired.source_id}"
    )
    print(
        f"CURRENT EVENT  = {printable_event_id(item.current)}"
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Read-Only Replay Planner ==="
    )

    print()
    print(
        "SAFETY:"
    )
    print(
        "  SQLITE MODE = READ ONLY"
    )
    print(
        "  BASYX HTTP  = GET ONLY"
    )
    print(
        "  DISPATCHER  = NOT INVOKED"
    )
    print(
        "  PROJECTOR   = NOT INVOKED"
    )
    print(
        "  PROVISIONER = NOT INVOKED"
    )
    print(
        "  WRITE OPS   = 0"
    )

    print()
    print(
        f"EVENT DB  = {EVENT_DATABASE_PATH}"
    )
    print(
        f"BASYX URL = {BASE_URL}"
    )

    connection: (
        sqlite3.Connection | None
    ) = None

    try:
        # ------------------------------------------------------------------
        # Phase 1: Safety
        # ------------------------------------------------------------------

        print()
        print(
            "=== PHASE 1: Safety guard ==="
        )

        assert_readonly_scope()

        # ------------------------------------------------------------------
        # Phase 2: Durable Event Store
        # ------------------------------------------------------------------

        print()
        print(
            "=== PHASE 2: Durable Event Store ==="
        )

        connection = open_sqlite_readonly(
            EVENT_DATABASE_PATH
        )

        events = load_durable_events(
            connection
        )

        audit_durable_events(
            events
        )

        latest_events = (
            latest_events_by_equipment(
                events
            )
        )

        desired_by_equipment = {
            equipment_id: (
                build_desired_projection(
                    event
                )
            )
            for (
                equipment_id,
                event,
            ) in latest_events.items()
        }

        require(
            len(
                desired_by_equipment
            )
            == EXPECTED_EQUIPMENT_COUNT,
            (
                "Latest durable projections were "
                "determined for all Equipment."
            ),
        )

        print()
        print(
            f"EVENTS READ       = {len(events)}"
        )
        print(
            "EQUIPMENT DESIRED = "
            f"{len(desired_by_equipment)}"
        )

        # ------------------------------------------------------------------
        # Phase 3: GET-only BaSyx stack
        # ------------------------------------------------------------------

        print()
        print(
            "=== PHASE 3: Build GET-only BaSyx stack ==="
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
            ReplayPlanIdentityContextResolver(
                desired_by_equipment=(
                    desired_by_equipment
                ),
            )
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

        require(
            True,
            "GET-only BaSyx dependencies were initialized.",
        )

        # ------------------------------------------------------------------
        # Phase 4: Plan each Equipment
        # ------------------------------------------------------------------

        print()
        print(
            "=== PHASE 4: Equipment replay classification ==="
        )

        plans: list[
            EquipmentReplayPlan
        ] = []

        for equipment_id in sorted(
            desired_by_equipment
        ):
            desired = (
                desired_by_equipment[
                    equipment_id
                ]
            )

            try:
                identity = (
                    identity_resolver.resolve(
                        plant_id=(
                            desired.plant_id
                        ),
                        equipment_id=(
                            desired.equipment_id
                        ),
                    )
                )

                url = equipment_phase_url(
                    base_url=BASE_URL,
                    submodel_id=(
                        identity
                        .operational_state_submodel_id
                    ),
                )

                response = (
                    http_client.get(
                        url=url
                    )
                )

            except Exception as error:
                plans.append(
                    EquipmentReplayPlan(
                        plant_id=desired.plant_id,
                        process_id=desired.process_id,
                        equipment_id=equipment_id,
                        desired=desired,
                        current=None,
                        action=(
                            ReplayAction.READ_FAILURE
                        ),
                        detail=(
                            "Unable to read EquipmentPhase: "
                            f"{type(error).__name__}: {error}"
                        ),
                    )
                )

                continue

            if response.status_code == 404:
                plans.append(
                    EquipmentReplayPlan(
                        plant_id=desired.plant_id,
                        process_id=desired.process_id,
                        equipment_id=equipment_id,
                        desired=desired,
                        current=None,
                        action=(
                            ReplayAction.NOT_PROVISIONED
                        ),
                        detail=(
                            "OperationalState or EquipmentPhase "
                            "does not exist."
                        ),
                    )
                )

                continue

            if not response.is_success:
                plans.append(
                    EquipmentReplayPlan(
                        plant_id=desired.plant_id,
                        process_id=desired.process_id,
                        equipment_id=equipment_id,
                        desired=desired,
                        current=None,
                        action=(
                            ReplayAction.READ_FAILURE
                        ),
                        detail=(
                            "BaSyx GET returned HTTP "
                            f"{response.status_code}."
                        ),
                    )
                )

                continue

            (
                structure_valid,
                structure_detail,
            ) = validate_equipment_phase_structure(
                response.body
            )

            if not structure_valid:
                plans.append(
                    EquipmentReplayPlan(
                        plant_id=desired.plant_id,
                        process_id=desired.process_id,
                        equipment_id=equipment_id,
                        desired=desired,
                        current=None,
                        action=(
                            ReplayAction.STRUCTURE_CONFLICT
                        ),
                        detail=structure_detail,
                    )
                )

                continue

            try:
                current = adapter.get_current(
                    plant_id=desired.plant_id,
                    equipment_id=equipment_id,
                )

                (
                    action,
                    detail,
                ) = compare_projections(
                    desired=desired,
                    current=current,
                )

            except AASPhasePortRetryableError as error:
                current = None
                action = ReplayAction.READ_FAILURE
                detail = (
                    "Retryable BaSyx read failure: "
                    f"{error}"
                )

            except AASPhasePortPermanentError as error:
                current = None
                action = (
                    ReplayAction.PROJECTION_CONFLICT
                )
                detail = (
                    "Current EquipmentPhase cannot be "
                    f"deserialized safely: {error}"
                )

            except Exception as error:
                current = None
                action = ReplayAction.READ_FAILURE
                detail = (
                    "Unexpected projection read failure: "
                    f"{type(error).__name__}: {error}"
                )

            plans.append(
                EquipmentReplayPlan(
                    plant_id=desired.plant_id,
                    process_id=desired.process_id,
                    equipment_id=equipment_id,
                    desired=desired,
                    current=current,
                    action=action,
                    detail=detail,
                )
            )

        # ------------------------------------------------------------------
        # Phase 5: Plan inventory
        # ------------------------------------------------------------------

        print()
        print(
            "=== REPLAY PLAN ==="
        )

        print(
            "EQUIPMENT | DESIRED      | CURRENT      | ACTION"
        )
        print(
            "----------+--------------+--------------+---------------------"
        )

        for item in plans:
            print_plan_item(
                item
            )

        counts = Counter(
            item.action
            for item in plans
        )

        print()
        print(
            "=== REPLAY PLAN SUMMARY ==="
        )

        print(
            f"TOTAL EQUIPMENT       = {len(plans)}"
        )

        for action in ReplayAction:
            print(
                f"{action.value:22} = "
                f"{counts.get(action, 0)}"
            )

        # ------------------------------------------------------------------
        # Phase 6: Detailed blockers
        # ------------------------------------------------------------------

        blockers = [
            item
            for item in plans
            if item.action
            in BLOCKING_REPLAY_ACTIONS
        ]

        if blockers:
            print()
            print(
                "=== REPLAY BLOCKERS ==="
            )

            for item in blockers:
                print(
                    f"{item.equipment_id} | "
                    f"{item.action.value} | "
                    f"{item.detail}"
                )

        # ------------------------------------------------------------------
        # Phase 7: Proposed write set
        # ------------------------------------------------------------------

        write_set = [
            item
            for item in plans
            if item.action
            in {
                ReplayAction.WOULD_INITIALIZE,
                ReplayAction.WOULD_UPDATE,
            }
        ]

        print()
        print(
            "=== PROPOSED WRITE SET ==="
        )

        print(
            f"WRITE TARGETS = {len(write_set)}"
        )

        if not write_set:
            print(
                "  <none>"
            )

        for item in write_set:
            print_write_set_item(
                item
            )

        # ------------------------------------------------------------------
        # Phase 8: Final readiness
        # ------------------------------------------------------------------

        replay_ready = (
            len(plans)
            == EXPECTED_EQUIPMENT_COUNT
            and not blockers
            and all(
                item.action
                in SAFE_REPLAY_ACTIONS
                for item in plans
            )
        )

        print()
        print(
            "=== READ-ONLY REPLAY DECISION ==="
        )

        print(
            "SQLITE WRITE OPERATIONS = 0"
        )
        print(
            "BASYX WRITE OPERATIONS  = 0"
        )
        print(
            "DISPATCH OPERATIONS     = 0"
        )

        print(
            "REPLAY READY = "
            + (
                "YES"
                if replay_ready
                else "NO"
            )
        )

        print()
        print(
            "RESULT = PASS"
        )

        # The planner itself succeeded even when replay is blocked.
        # A blocked plan is a valid, useful read-only result.
        return 0

    except Exception as error:
        print()
        print(
            "=== READ-ONLY REPLAY PLANNER FAILURE ==="
        )

        print(
            "ERROR = "
            f"{type(error).__name__}: {error}"
        )

        print()
        print(
            "SQLITE WRITE OPERATIONS = 0"
        )
        print(
            "BASYX WRITE OPERATIONS  = 0"
        )

        print(
            "RESULT = FAILURE"
        )

        return 1

    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(
        main()
    )