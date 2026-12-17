from __future__ import annotations

import base64
import json
import sqlite3
import sys
from collections import Counter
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
    ProvisioningStatus,
    StructureCompatibilityStatus,
    validate_existing_structure,
)
from basyx_http_client import UrllibBaSyxHttpClient
from basyx_operational_state_provisioner import (
    BaSyxOperationalStateProvisioner,
)
from basyx_phase_mapping import BaSyxPhaseIdentityResolver


# ============================================================================
# Factory AX Lab V2
# Controlled OperationalState Bulk Provisioning Runner
#
# Scope:
# - Read 15 Equipment identities from the durable Event Store in mode=ro.
# - Require exactly 1 compatible existing OperationalState and 14 missing.
# - Reconcile each Equipment independently with the verified Provisioner.
# - Require first pass: 14 CREATED + 1 NO_CHANGE.
# - Require second pass: 15 NO_CHANGE.
# - Never delete, repair, overwrite conflicts, or roll back prior successes.
# ============================================================================

BASE_URL = "http://localhost:8082"
EVENT_DATABASE_PATH = PROJECT_ROOT / "data" / "equipment_phase_events.db"
TIMEOUT_SECONDS = 5.0

PLANT_ID = "PLANT-001"
EXPECTED_EQUIPMENT_IDS = (
    "EQ-101",
    "EQ-102",
    "EQ-201",
    "EQ-202",
    "EQ-301",
    "EQ-302",
    "EQ-401",
    "EQ-402",
    "EQ-501",
    "EQ-502",
    "EQ-601",
    "EQ-602",
    "EQ-701",
    "EQ-702",
    "EQ-801",
)

EXPECTED_FIRST_PASS = {
    ProvisioningStatus.CREATED: 14,
    ProvisioningStatus.NO_CHANGE: 1,
    ProvisioningStatus.CONFLICT: 0,
    ProvisioningStatus.RETRYABLE_FAILURE: 0,
    ProvisioningStatus.PERMANENT_FAILURE: 0,
}

EXIT_SUCCESS = 0
EXIT_PREFLIGHT_BLOCKED = 2
EXIT_PROVISIONING_FAILURE = 3
EXIT_POSTFLIGHT_FAILURE = 4
EXIT_UNEXPECTED_FAILURE = 20


class BulkProvisioningError(RuntimeError):
    """Controlled bulk provisioning assertion failure."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise BulkProvisioningError(message)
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
            raise BulkProvisioningError("Stored Event must be a JSON object.")

        payload = event.get("payload")
        if not isinstance(payload, dict):
            raise BulkProvisioningError(
                "Stored Event payload must be an object."
            )

        plant_id = str(event["plantId"])
        process_id = str(payload["processId"])
        equipment_id = str(payload["equipmentId"])
        candidate = (plant_id, process_id)
        current = identities.get(equipment_id)

        if current is not None and current != candidate:
            raise BulkProvisioningError(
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


def print_result(
    *,
    equipment_id: str,
    status: ProvisioningStatus,
    detail: str,
) -> None:
    print(
        f"{equipment_id:8} | "
        f"{status.value:20} | "
        f"{detail}"
    )


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Controlled OperationalState Bulk Provisioning ==="
    )

    print()
    print("!!! CONTROLLED BASYX WRITE TEST !!!")
    print("This runner may create OperationalState for 14 Equipment.")
    print("It does not delete, repair conflicts, or write runtime Phase values.")

    print()
    print(f"BASE URL = {BASE_URL}")
    print(f"EVENT DB = {EVENT_DATABASE_PATH}")
    print(f"EXPECTED EQUIPMENT = {len(EXPECTED_EQUIPMENT_IDS)}")

    connection: sqlite3.Connection | None = None

    try:
        # ==================================================================
        # PHASE 1: Hard safety guard
        # ==================================================================

        print()
        print("=== PHASE 1: Hard safety guard ===")

        require(
            BASE_URL.rstrip("/") == "http://localhost:8082",
            "BaSyx target is the controlled local endpoint.",
        )
        require(
            EVENT_DATABASE_PATH.is_file(),
            "Durable Equipment Phase Event Store exists.",
        )

        connection = open_sqlite_readonly(EVENT_DATABASE_PATH)
        equipment_index = load_equipment_identity_index(connection)

        actual_equipment_ids = tuple(sorted(equipment_index))
        expected_equipment_ids = tuple(sorted(EXPECTED_EQUIPMENT_IDS))

        require(
            actual_equipment_ids == expected_equipment_ids,
            "Durable Event Store Equipment set exactly matches the controlled set.",
        )
        require(
            all(
                plant_id == PLANT_ID
                for plant_id, _ in equipment_index.values()
            ),
            "All controlled Equipment belong to PLANT-001.",
        )

        # ==================================================================
        # PHASE 2: GET-only preflight gate
        # ==================================================================

        print()
        print("=== PHASE 2: GET-only preflight gate ===")

        http_client = UrllibBaSyxHttpClient(
            timeout_seconds=TIMEOUT_SECONDS
        )
        identity_resolver = BaSyxPhaseIdentityResolver()

        preflight_existing: list[str] = []
        preflight_missing: list[str] = []
        preflight_blockers: list[tuple[str, str]] = []

        for equipment_id in EXPECTED_EQUIPMENT_IDS:
            plant_id, _ = equipment_index[equipment_id]
            identity = identity_resolver.resolve(
                plant_id=plant_id,
                equipment_id=equipment_id,
            )
            response = http_client.get(
                url=submodel_url(
                    BASE_URL,
                    identity.operational_state_submodel_id,
                )
            )

            if response.status_code == 404:
                preflight_missing.append(equipment_id)
                print(f"{equipment_id:8} | CREATE_CANDIDATE")
                continue

            if response.status_code < 200 or response.status_code >= 300:
                detail = f"HTTP {response.status_code}"
                preflight_blockers.append((equipment_id, detail))
                print(f"{equipment_id:8} | READ_FAILURE | {detail}")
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
                    preflight_existing.append(equipment_id)
                    print(f"{equipment_id:8} | EXISTING_COMPATIBLE")
                else:
                    preflight_blockers.append(
                        (equipment_id, compatibility.detail)
                    )
                    print(
                        f"{equipment_id:8} | STRUCTURE_CONFLICT | "
                        f"{compatibility.detail}"
                    )

            except Exception as error:
                detail = f"{type(error).__name__}: {error}"
                preflight_blockers.append((equipment_id, detail))
                print(
                    f"{equipment_id:8} | STRUCTURE_CONFLICT | {detail}"
                )

        require(
            not preflight_blockers,
            "Preflight contains no read or structure blockers.",
        )
        require(
            preflight_existing == ["EQ-101"],
            "EQ-101 is the only pre-existing compatible OperationalState.",
        )
        require(
            len(preflight_missing) == 14,
            "Exactly 14 Equipment are create candidates.",
        )

        # ==================================================================
        # PHASE 3: Controlled provisioning first pass
        # ==================================================================

        print()
        print("=== PHASE 3: Controlled provisioning first pass ===")
        print("EQUIPMENT | STATUS               | DETAIL")
        print("----------+----------------------+------------------------------")

        provisioner = BaSyxOperationalStateProvisioner(
            base_url=BASE_URL,
            http_client=http_client,
            identity_resolver=identity_resolver,
        )

        first_results = []

        for equipment_id in EXPECTED_EQUIPMENT_IDS:
            plant_id, _ = equipment_index[equipment_id]

            result = provisioner.provision(
                plant_id=plant_id,
                equipment_id=equipment_id,
            )
            first_results.append(result)

            print_result(
                equipment_id=equipment_id,
                status=result.status,
                detail=result.detail,
            )

        first_counts = Counter(result.status for result in first_results)

        print()
        print("=== FIRST PASS SUMMARY ===")
        for status in ProvisioningStatus:
            print(
                f"{status.value:20} = "
                f"{first_counts.get(status, 0)}"
            )

        first_pass_ok = all(
            first_counts.get(status, 0) == expected_count
            for status, expected_count in EXPECTED_FIRST_PASS.items()
        )

        if not first_pass_ok:
            print()
            print("RESULT = FIRST_PASS_FAILURE")
            print("No rollback was attempted.")
            return EXIT_PROVISIONING_FAILURE

        require(
            first_pass_ok,
            "First pass produced 14 CREATED and 1 NO_CHANGE with no failures.",
        )

        # ==================================================================
        # PHASE 4: Idempotency second pass
        # ==================================================================

        print()
        print("=== PHASE 4: Idempotency second pass ===")
        print("EQUIPMENT | STATUS               | DETAIL")
        print("----------+----------------------+------------------------------")

        second_results = []

        for equipment_id in EXPECTED_EQUIPMENT_IDS:
            plant_id, _ = equipment_index[equipment_id]

            result = provisioner.provision(
                plant_id=plant_id,
                equipment_id=equipment_id,
            )
            second_results.append(result)

            print_result(
                equipment_id=equipment_id,
                status=result.status,
                detail=result.detail,
            )

        second_counts = Counter(result.status for result in second_results)

        require(
            len(second_results) == len(EXPECTED_EQUIPMENT_IDS),
            "Second pass evaluated all 15 Equipment.",
        )
        require(
            second_counts.get(ProvisioningStatus.NO_CHANGE, 0) == 15,
            "Second pass returned NO_CHANGE for all 15 Equipment.",
        )
        require(
            sum(
                count
                for status, count in second_counts.items()
                if status != ProvisioningStatus.NO_CHANGE
            )
            == 0,
            "Second pass produced no create, conflict, or failure result.",
        )

        # ==================================================================
        # Final report
        # ==================================================================

        print()
        print("=== Controlled Bulk Provisioning Summary ===")
        print("PREFLIGHT BLOCKERS      = 0")
        print("FIRST PASS CREATED      = 14")
        print("FIRST PASS NO_CHANGE    = 1")
        print("FIRST PASS FAILURES     = 0")
        print("SECOND PASS NO_CHANGE   = 15")
        print("SECOND PASS SIDE EFFECT = NONE")
        print("RUNTIME PHASE VALUES    = NOT WRITTEN")
        print()
        print("RESULT = PASS")

        return EXIT_SUCCESS

    except BulkProvisioningError as error:
        print()
        print("RESULT = CONTROLLED_GATE_FAILURE")
        print(f"ERROR  = {error}")
        print("No rollback was attempted.")
        return EXIT_PREFLIGHT_BLOCKED

    except Exception as error:
        print()
        print("RESULT = UNEXPECTED_FAILURE")
        print(f"ERROR  = {type(error).__name__}: {error}")
        print("No rollback was attempted.")
        return EXIT_UNEXPECTED_FAILURE

    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
