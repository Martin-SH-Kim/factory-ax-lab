from __future__ import annotations

import base64
import json
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

EVENT_RUNTIME_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVENT_RUNTIME_DIR.parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(EVENT_RUNTIME_DIR))

from aas_provisioning_contracts import (
    DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC,
    ExistingOperationalStateStructure,
    ExistingProvisioningProperty,
    StructureCompatibilityStatus,
    validate_existing_structure,
)
from basyx_http_client import UrllibBaSyxHttpClient
from basyx_phase_mapping import BaSyxPhaseIdentityResolver


# ============================================================================
# Factory AX Lab V2
# Read-Only OperationalState Provisioning Planner
#
# Safety:
# - SQLite is opened with mode=ro.
# - BaSyx is accessed with GET only.
# - No Provisioner invocation.
# - No POST / PUT / PATCH / DELETE.
# ============================================================================

BASE_URL = "http://localhost:8082"
EVENT_DATABASE_PATH = PROJECT_ROOT / "data" / "equipment_phase_events.db"
TIMEOUT_SECONDS = 5.0
EXPECTED_EQUIPMENT_COUNT = 15


class ProvisioningPlanAction(str, Enum):
    EXISTING_COMPATIBLE = "EXISTING_COMPATIBLE"
    CREATE_CANDIDATE = "CREATE_CANDIDATE"
    STRUCTURE_CONFLICT = "STRUCTURE_CONFLICT"
    READ_FAILURE = "READ_FAILURE"


SAFE_ACTIONS = {
    ProvisioningPlanAction.EXISTING_COMPATIBLE,
    ProvisioningPlanAction.CREATE_CANDIDATE,
}

BLOCKING_ACTIONS = {
    ProvisioningPlanAction.STRUCTURE_CONFLICT,
    ProvisioningPlanAction.READ_FAILURE,
}


@dataclass(frozen=True, slots=True)
class EquipmentProvisioningPlan:
    plant_id: str
    process_id: str
    equipment_id: str
    submodel_id: str
    action: ProvisioningPlanAction
    detail: str


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)
    print(f"[PASS] {message}")


def open_sqlite_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"Event Store does not exist: {path}")

    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def load_equipment_identity_index(
    connection: sqlite3.Connection,
) -> dict[str, tuple[str, str]]:
    rows = connection.execute(
        """
        SELECT event_json
        FROM equipment_phase_events
        ORDER BY occurred_at ASC, observed_at ASC, event_id ASC
        """
    ).fetchall()

    identities: dict[str, tuple[str, str]] = {}

    for row in rows:
        event = json.loads(row["event_json"])
        if not isinstance(event, dict):
            raise RuntimeError("Stored Event must be a JSON object.")

        payload = event.get("payload")
        if not isinstance(payload, dict):
            raise RuntimeError("Stored Event payload must be an object.")

        plant_id = str(event["plantId"])
        process_id = str(payload["processId"])
        equipment_id = str(payload["equipmentId"])

        current = identities.get(equipment_id)
        candidate = (plant_id, process_id)

        if current is not None and current != candidate:
            raise RuntimeError(
                "Equipment identity changed across durable Events: "
                f"{equipment_id}: {current} -> {candidate}"
            )

        identities[equipment_id] = candidate

    return identities


def encode_identifier_base64url(identifier: str) -> str:
    return (
        base64.urlsafe_b64encode(identifier.encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )


def submodel_url(base_url: str, submodel_id: str) -> str:
    encoded = encode_identifier_base64url(submodel_id)
    return f"{base_url.rstrip('/')}/submodels/{encoded}"


def decode_existing_structure(body: Any) -> ExistingOperationalStateStructure:
    if not isinstance(body, dict):
        raise ValueError("OperationalState response body must be an object.")

    submodel_id_short = body.get("idShort")
    if not isinstance(submodel_id_short, str):
        raise ValueError("OperationalState has no valid idShort.")

    if body.get("modelType") != "Submodel":
        raise ValueError("OperationalState modelType must be Submodel.")

    elements = body.get("submodelElements")
    if not isinstance(elements, list):
        raise ValueError("OperationalState submodelElements must be a list.")

    phase_collection: dict[str, Any] | None = None

    for element in elements:
        if not isinstance(element, dict):
            raise ValueError("SubmodelElement must be an object.")

        if element.get("idShort") == "EquipmentPhase":
            if phase_collection is not None:
                raise ValueError("Duplicate EquipmentPhase collection.")
            phase_collection = element

    if phase_collection is None:
        return ExistingOperationalStateStructure(
            submodel_id_short=submodel_id_short,
            phase_collection_id_short="__MISSING_EQUIPMENT_PHASE__",
            properties=(),
        )

    phase_id_short = phase_collection.get("idShort")
    if not isinstance(phase_id_short, str):
        raise ValueError("EquipmentPhase has no valid idShort.")

    if phase_collection.get("modelType") != "SubmodelElementCollection":
        return ExistingOperationalStateStructure(
            submodel_id_short=submodel_id_short,
            phase_collection_id_short=phase_id_short,
            properties=(),
        )

    raw_properties = phase_collection.get("value")
    if not isinstance(raw_properties, list):
        raise ValueError("EquipmentPhase value must be a list.")

    properties: list[ExistingProvisioningProperty] = []

    for raw_property in raw_properties:
        if not isinstance(raw_property, dict):
            raise ValueError("EquipmentPhase child must be an object.")

        if raw_property.get("modelType") != "Property":
            raise ValueError("EquipmentPhase child must be Property.")

        id_short = raw_property.get("idShort")
        value_type = raw_property.get("valueType")

        if not isinstance(id_short, str):
            raise ValueError("Property has no valid idShort.")

        if not isinstance(value_type, str):
            raise ValueError(f"{id_short} has no valid valueType.")

        properties.append(
            ExistingProvisioningProperty(
                id_short=id_short,
                value_type=value_type,
            )
        )

    return ExistingOperationalStateStructure(
        submodel_id_short=submodel_id_short,
        phase_collection_id_short=phase_id_short,
        properties=tuple(properties),
    )


def print_plan(item: EquipmentProvisioningPlan) -> None:
    print(
        f"{item.equipment_id:8} | "
        f"{item.process_id:10} | "
        f"{item.action.value}"
    )


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "OperationalState Read-Only Provisioning Planner ==="
    )

    print()
    print("SAFETY:")
    print("  SQLITE MODE = READ ONLY")
    print("  BASYX HTTP  = GET ONLY")
    print("  PROVISIONER = NOT INVOKED")
    print("  WRITE OPS   = 0")

    print()
    print(f"EVENT DB  = {EVENT_DATABASE_PATH}")
    print(f"BASYX URL = {BASE_URL}")

    connection: sqlite3.Connection | None = None

    try:
        print()
        print("=== PHASE 1: Safety guard ===")

        require(
            BASE_URL.rstrip("/") == "http://localhost:8082",
            "BaSyx target is the controlled local endpoint.",
        )
        require(
            EVENT_DATABASE_PATH.is_file(),
            "Equipment Phase Event Store exists.",
        )

        print()
        print("=== PHASE 2: Equipment identity inventory ===")

        connection = open_sqlite_readonly(EVENT_DATABASE_PATH)
        equipment_index = load_equipment_identity_index(connection)

        require(
            len(equipment_index) == EXPECTED_EQUIPMENT_COUNT,
            f"Durable Event Store identifies {EXPECTED_EQUIPMENT_COUNT} Equipment.",
        )

        print(f"EQUIPMENT = {len(equipment_index)}")

        print()
        print("=== PHASE 3: GET-only BaSyx readiness ===")

        http_client = UrllibBaSyxHttpClient(
            timeout_seconds=TIMEOUT_SECONDS
        )
        identity_resolver = BaSyxPhaseIdentityResolver()

        plans: list[EquipmentProvisioningPlan] = []

        for equipment_id in sorted(equipment_index):
            plant_id, process_id = equipment_index[equipment_id]

            try:
                identity = identity_resolver.resolve(
                    plant_id=plant_id,
                    equipment_id=equipment_id,
                )

                url = submodel_url(
                    BASE_URL,
                    identity.operational_state_submodel_id,
                )

                response = http_client.get(url=url)

            except Exception as error:
                plans.append(
                    EquipmentProvisioningPlan(
                        plant_id=plant_id,
                        process_id=process_id,
                        equipment_id=equipment_id,
                        submodel_id=(
                            "urn:factory-ax-lab:submodel:"
                            f"{equipment_id}:operationalstate"
                        ),
                        action=ProvisioningPlanAction.READ_FAILURE,
                        detail=(
                            "Unable to read OperationalState: "
                            f"{type(error).__name__}: {error}"
                        ),
                    )
                )
                continue

            if response.status_code == 404:
                plans.append(
                    EquipmentProvisioningPlan(
                        plant_id=plant_id,
                        process_id=process_id,
                        equipment_id=equipment_id,
                        submodel_id=identity.operational_state_submodel_id,
                        action=ProvisioningPlanAction.CREATE_CANDIDATE,
                        detail="OperationalState does not exist.",
                    )
                )
                continue

            if response.status_code < 200 or response.status_code >= 300:
                plans.append(
                    EquipmentProvisioningPlan(
                        plant_id=plant_id,
                        process_id=process_id,
                        equipment_id=equipment_id,
                        submodel_id=identity.operational_state_submodel_id,
                        action=ProvisioningPlanAction.READ_FAILURE,
                        detail=(
                            f"BaSyx GET returned HTTP {response.status_code}."
                        ),
                    )
                )
                continue

            try:
                existing = decode_existing_structure(response.body)
                compatibility = validate_existing_structure(
                    spec=DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC,
                    existing=existing,
                )

                if (
                    compatibility.status
                    == StructureCompatibilityStatus.COMPATIBLE
                ):
                    action = ProvisioningPlanAction.EXISTING_COMPATIBLE
                    detail = (
                        "OperationalState exists and matches the "
                        "provisioning contract."
                    )
                else:
                    action = ProvisioningPlanAction.STRUCTURE_CONFLICT
                    detail = compatibility.detail

            except Exception as error:
                action = ProvisioningPlanAction.STRUCTURE_CONFLICT
                detail = (
                    "OperationalState cannot be validated safely: "
                    f"{type(error).__name__}: {error}"
                )

            plans.append(
                EquipmentProvisioningPlan(
                    plant_id=plant_id,
                    process_id=process_id,
                    equipment_id=equipment_id,
                    submodel_id=identity.operational_state_submodel_id,
                    action=action,
                    detail=detail,
                )
            )

        print()
        print("=== PROVISIONING PLAN ===")
        print("EQUIPMENT | PROCESS    | ACTION")
        print("----------+------------+----------------------")

        for item in plans:
            print_plan(item)

        counts = Counter(item.action for item in plans)

        print()
        print("=== PROVISIONING PLAN SUMMARY ===")
        print(f"TOTAL EQUIPMENT       = {len(plans)}")

        for action in ProvisioningPlanAction:
            print(
                f"{action.value:22} = "
                f"{counts.get(action, 0)}"
            )

        blockers = [
            item
            for item in plans
            if item.action in BLOCKING_ACTIONS
        ]

        if blockers:
            print()
            print("=== PROVISIONING BLOCKERS ===")
            for item in blockers:
                print(
                    f"{item.equipment_id} | "
                    f"{item.action.value} | "
                    f"{item.detail}"
                )

        create_candidates = [
            item
            for item in plans
            if item.action == ProvisioningPlanAction.CREATE_CANDIDATE
        ]

        print()
        print("=== PROPOSED CREATE SET ===")
        print(f"CREATE TARGETS = {len(create_candidates)}")

        if not create_candidates:
            print("  <none>")
        else:
            for item in create_candidates:
                print(
                    f"{item.equipment_id} | "
                    f"{item.process_id} | "
                    f"{item.submodel_id}"
                )

        provisioning_ready = (
            len(plans) == EXPECTED_EQUIPMENT_COUNT
            and not blockers
            and all(item.action in SAFE_ACTIONS for item in plans)
        )

        print()
        print("=== READ-ONLY PROVISIONING DECISION ===")
        print("SQLITE WRITE OPERATIONS = 0")
        print("BASYX WRITE OPERATIONS  = 0")
        print(
            "PROVISIONING READY = "
            + ("YES" if provisioning_ready else "NO")
        )

        print()
        print("RESULT = PASS")

        return 0

    except Exception as error:
        print()
        print("=== READ-ONLY PROVISIONING PLANNER FAILURE ===")
        print(
            "ERROR = "
            f"{type(error).__name__}: {error}"
        )
        print()
        print("SQLITE WRITE OPERATIONS = 0")
        print("BASYX WRITE OPERATIONS  = 0")
        print("RESULT = FAILURE")
        return 1

    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
