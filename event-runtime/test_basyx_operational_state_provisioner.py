from __future__ import annotations

import base64
import sys
from pathlib import Path
from typing import Any

import pytest


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_provisioning_contracts import (
    ProvisioningStatus,
)
from basyx_adapter_contracts import (
    BaSyxHttpResponse,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)

# Contract-first import.
#
# This implementation intentionally does not exist yet.
# These tests define the required Provisioner behavior first.
from basyx_operational_state_provisioner import (
    BaSyxOperationalStateProvisioner,
)


# ============================================================================
# Constants
# ============================================================================


BASE_URL = "http://localhost:8082"

PLANT_ID = "PLANT-001"
EQUIPMENT_ID = "EQ-101"

SUBMODEL_ID = (
    "urn:factory-ax-lab:"
    "submodel:EQ-101:operationalstate"
)


# ============================================================================
# Helpers
# ============================================================================


def encode_identifier(
    value: str,
) -> str:
    return (
        base64.urlsafe_b64encode(
            value.encode(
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


def expected_submodel_url() -> str:
    return (
        f"{BASE_URL}"
        f"/submodels/"
        f"{encode_identifier(SUBMODEL_ID)}"
    )


def build_property(
    *,
    id_short: str,
    value_type: str,
    value: Any = None,
) -> dict[str, Any]:
    return {
        "idShort": id_short,
        "modelType": "Property",
        "valueType": value_type,
        "value": value,
    }


def build_operational_state_body(
    *,
    submodel_id_short: str = "OperationalState",
    phase_collection_id_short: str = "EquipmentPhase",
    include_unknown: bool = False,
) -> dict[str, Any]:
    properties = [
        build_property(
            id_short="CurrentPhase",
            value_type="xs:string",
        ),
        build_property(
            id_short="PreviousPhase",
            value_type="xs:string",
        ),
        build_property(
            id_short="PhaseOccurredAt",
            value_type="xs:dateTime",
        ),
        build_property(
            id_short="PhaseObservedAt",
            value_type="xs:dateTime",
        ),
        build_property(
            id_short="PhaseEventId",
            value_type="xs:string",
        ),
        build_property(
            id_short="BatchId",
            value_type="xs:string",
        ),
        build_property(
            id_short="PhaseSourceType",
            value_type="xs:string",
        ),
        build_property(
            id_short="PhaseSourceId",
            value_type="xs:string",
        ),
    ]

    if include_unknown:
        properties.append(
            build_property(
                id_short="FutureExtension",
                value_type="xs:string",
            )
        )

    return {
        "id": SUBMODEL_ID,
        "idShort": submodel_id_short,
        "kind": "Instance",
        "modelType": "Submodel",
        "submodelElements": [
            {
                "idShort": phase_collection_id_short,
                "modelType": (
                    "SubmodelElementCollection"
                ),
                "value": properties,
            }
        ],
    }


def remove_phase_property(
    body: dict[str, Any],
    id_short: str,
) -> dict[str, Any]:
    collection = body[
        "submodelElements"
    ][0]

    collection["value"] = [
        item
        for item in collection["value"]
        if item["idShort"] != id_short
    ]

    return body


def change_phase_property_type(
    body: dict[str, Any],
    *,
    id_short: str,
    value_type: str,
) -> dict[str, Any]:
    collection = body[
        "submodelElements"
    ][0]

    for item in collection["value"]:
        if item["idShort"] == id_short:
            item["valueType"] = value_type

    return body


# ============================================================================
# Fake HTTP Client
# ============================================================================


class FakeBaSyxHttpClient:
    def __init__(
        self,
    ) -> None:
        self.get_calls: list[
            tuple[
                str,
                Any,
            ]
        ] = []

        self.post_calls: list[
            tuple[
                str,
                Any,
                Any,
            ]
        ] = []

        self.put_calls: list[
            tuple[
                str,
                Any,
                Any,
            ]
        ] = []

        self.get_responses: list[
            BaSyxHttpResponse
        ] = []

        self.post_responses: list[
            BaSyxHttpResponse
        ] = []

        self.put_responses: list[
            BaSyxHttpResponse
        ] = []

        self.get_error: Exception | None = None
        self.post_error: Exception | None = None
        self.put_error: Exception | None = None

    def get(
        self,
        *,
        url: str,
        headers=None,
    ) -> BaSyxHttpResponse:
        self.get_calls.append(
            (
                url,
                headers,
            )
        )

        if self.get_error is not None:
            raise self.get_error

        if not self.get_responses:
            raise AssertionError(
                "Unexpected GET without configured response."
            )

        return self.get_responses.pop(
            0
        )

    def post(
        self,
        *,
        url: str,
        json_body: Any,
        headers=None,
    ) -> BaSyxHttpResponse:
        self.post_calls.append(
            (
                url,
                json_body,
                headers,
            )
        )

        if self.post_error is not None:
            raise self.post_error

        if not self.post_responses:
            raise AssertionError(
                "Unexpected POST without configured response."
            )

        return self.post_responses.pop(
            0
        )

    def put(
        self,
        *,
        url: str,
        json_body: Any,
        headers=None,
    ) -> BaSyxHttpResponse:
        self.put_calls.append(
            (
                url,
                json_body,
                headers,
            )
        )

        if self.put_error is not None:
            raise self.put_error

        if not self.put_responses:
            raise AssertionError(
                "Unexpected PUT without configured response."
            )

        return self.put_responses.pop(
            0
        )


# ============================================================================
# Provisioner factory
# ============================================================================


def build_provisioner(
    client: FakeBaSyxHttpClient,
) -> BaSyxOperationalStateProvisioner:
    return BaSyxOperationalStateProvisioner(
        base_url=BASE_URL,
        http_client=client,
        identity_resolver=(
            BaSyxPhaseIdentityResolver()
        ),
    )


# ============================================================================
# GROUP A
# Existing compatible structure
# ============================================================================


def test_existing_compatible_structure_returns_no_change() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_operational_state_body()
            ),
        )
    )

    provisioner = build_provisioner(
        client
    )

    result = provisioner.provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.NO_CHANGE
    )

    assert result.plant_id == PLANT_ID
    assert result.equipment_id == EQUIPMENT_ID
    assert result.submodel_id == SUBMODEL_ID

    assert len(client.get_calls) == 1
    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0


def test_unknown_extension_remains_no_change() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_operational_state_body(
                    include_unknown=True
                )
            ),
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.NO_CHANGE
    )

    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0


# ============================================================================
# GROUP B
# Conflict detection
# ============================================================================


def test_wrong_submodel_id_short_returns_conflict() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_operational_state_body(
                    submodel_id_short="WrongState"
                )
            ),
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.CONFLICT
    )

    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0


def test_missing_equipment_phase_returns_conflict() -> None:
    client = FakeBaSyxHttpClient()

    body = build_operational_state_body()

    body[
        "submodelElements"
    ] = []

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.CONFLICT
    )

    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0


def test_missing_required_property_returns_conflict() -> None:
    client = FakeBaSyxHttpClient()

    body = remove_phase_property(
        build_operational_state_body(),
        "PhaseEventId",
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.CONFLICT
    )

    assert "PhaseEventId" in result.detail

    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0


def test_wrong_property_type_returns_conflict() -> None:
    client = FakeBaSyxHttpClient()

    body = change_phase_property_type(
        build_operational_state_body(),
        id_short="PhaseOccurredAt",
        value_type="xs:string",
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.CONFLICT
    )

    assert "valueType" in result.detail

    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0


# ============================================================================
# GROUP C
# Creation
# ============================================================================


def test_missing_submodel_is_created_and_verified() -> None:
    client = FakeBaSyxHttpClient()

    # Initial read: missing.
    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=404,
            body=None,
        )
    )

    # Create.
    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
            body=None,
        )
    )

    # Mandatory read-back verification.
    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_operational_state_body()
            ),
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.CREATED
    )

    assert len(client.get_calls) == 2
    assert len(client.post_calls) == 1

    assert len(client.put_calls) == 0


def test_create_uses_submodel_collection_endpoint() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.extend(
        [
            BaSyxHttpResponse(
                status_code=404,
                body=None,
            ),
            BaSyxHttpResponse(
                status_code=200,
                body=(
                    build_operational_state_body()
                ),
            ),
        ]
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
            body=None,
        )
    )

    build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert len(client.post_calls) == 1

    post_url = client.post_calls[
        0
    ][0]

    assert post_url == (
        f"{BASE_URL}/submodels"
    )


def test_created_body_uses_expected_identity() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.extend(
        [
            BaSyxHttpResponse(
                status_code=404,
            ),
            BaSyxHttpResponse(
                status_code=200,
                body=(
                    build_operational_state_body()
                ),
            ),
        ]
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
        )
    )

    build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    body = client.post_calls[
        0
    ][1]

    assert body["id"] == SUBMODEL_ID

    assert (
        body["idShort"]
        == "OperationalState"
    )

    assert body["kind"] == "Instance"

    assert (
        body["modelType"]
        == "Submodel"
    )


def test_created_body_contains_equipment_phase_collection() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.extend(
        [
            BaSyxHttpResponse(
                status_code=404,
            ),
            BaSyxHttpResponse(
                status_code=200,
                body=(
                    build_operational_state_body()
                ),
            ),
        ]
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
        )
    )

    build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    body = client.post_calls[
        0
    ][1]

    assert len(
        body["submodelElements"]
    ) == 1

    collection = body[
        "submodelElements"
    ][0]

    assert (
        collection["idShort"]
        == "EquipmentPhase"
    )

    assert (
        collection["modelType"]
        == "SubmodelElementCollection"
    )

    assert len(
        collection["value"]
    ) == 8


def test_create_always_performs_read_back_verification() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=404,
        )
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
        )
    )

    # Read-back intentionally malformed.
    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "id": SUBMODEL_ID,
                "idShort": "OperationalState",
                "kind": "Instance",
                "modelType": "Submodel",
                "submodelElements": [],
            },
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert len(client.get_calls) == 2

    assert (
        result.status
        == ProvisioningStatus.PERMANENT_FAILURE
    )


# ============================================================================
# GROUP D
# Idempotency
# ============================================================================


def test_created_then_existing_is_no_change() -> None:
    """
    First provisioning:
        missing -> create -> verify -> CREATED

    Second provisioning:
        existing compatible -> NO_CHANGE
    """
    client = FakeBaSyxHttpClient()

    client.get_responses.extend(
        [
            BaSyxHttpResponse(
                status_code=404,
            ),
            BaSyxHttpResponse(
                status_code=200,
                body=(
                    build_operational_state_body()
                ),
            ),
            BaSyxHttpResponse(
                status_code=200,
                body=(
                    build_operational_state_body()
                ),
            ),
        ]
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
        )
    )

    provisioner = build_provisioner(
        client
    )

    first = provisioner.provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    second = provisioner.provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        first.status
        == ProvisioningStatus.CREATED
    )

    assert (
        second.status
        == ProvisioningStatus.NO_CHANGE
    )

    assert len(client.post_calls) == 1


# ============================================================================
# GROUP E
# Failure classification
# ============================================================================


def test_initial_read_transport_failure_is_retryable() -> None:
    client = FakeBaSyxHttpClient()

    client.get_error = TimeoutError(
        "Injected timeout."
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.RETRYABLE_FAILURE
    )


@pytest.mark.parametrize(
    "status_code",
    [
        500,
        502,
        503,
        504,
    ],
)
def test_initial_read_server_failure_is_retryable(
    status_code: int,
) -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=status_code,
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.RETRYABLE_FAILURE
    )


def test_create_transport_failure_is_retryable() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=404,
        )
    )

    client.post_error = ConnectionError(
        "Injected create failure."
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.RETRYABLE_FAILURE
    )


def test_create_server_failure_is_retryable() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=404,
        )
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=503,
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.RETRYABLE_FAILURE
    )


def test_client_error_is_permanent_failure() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=400,
            body={
                "error": "bad request",
            },
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.PERMANENT_FAILURE
    )


def test_malformed_existing_response_is_permanent_failure() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "unexpected": True,
            },
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.PERMANENT_FAILURE
    )


# ============================================================================
# GROUP F
# Resource addressing
# ============================================================================


def test_submodel_read_uses_unpadded_base64url() -> None:
    client = FakeBaSyxHttpClient()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_operational_state_body()
            ),
        )
    )

    build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert len(client.get_calls) == 1

    url = client.get_calls[
        0
    ][0]

    assert (
        url
        == expected_submodel_url()
    )

    encoded = encode_identifier(
        SUBMODEL_ID
    )

    assert "%" not in encoded
    assert "=" not in encoded


# ============================================================================
# GROUP G
# Per-Equipment isolation
# ============================================================================


def test_conflict_does_not_require_global_rollback() -> None:
    """
    Provisioner is intentionally one-Equipment-at-a-time.

    EQ-101 conflict returns a local Result rather than raising a global
    transaction exception. A caller can therefore continue with EQ-102.
    """
    client = FakeBaSyxHttpClient()

    body = remove_phase_property(
        build_operational_state_body(),
        "PhaseEventId",
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    result = build_provisioner(
        client
    ).provision(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert (
        result.status
        == ProvisioningStatus.CONFLICT
    )

    # Contract: local reconciliation result, no destructive write.
    assert len(client.post_calls) == 0
    assert len(client.put_calls) == 0