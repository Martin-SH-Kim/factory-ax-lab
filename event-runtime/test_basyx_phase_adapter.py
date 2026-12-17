from __future__ import annotations

import base64
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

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
from basyx_adapter_contracts import (
    BaSyxHttpResponse,
    EquipmentIdentityContext,
    EquipmentIdentityResolutionError,
)
from basyx_phase_adapter import (
    BaSyxPhaseProjectionAdapter,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)
from basyx_phase_serialization import (
    serialize_phase_projection,
)


# ============================================================================
# Constants
# ============================================================================


BASE_URL = "http://localhost:8081"

PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

EVENT_ID = UUID(
    "019b1f68-7f00-7000-8000-000000000001"
)

BASE_TIME = datetime(
    2026,
    12,
    14,
    1,
    40,
    12,
    tzinfo=timezone.utc,
)


# ============================================================================
# Projection / AAS Normal JSON builders
# ============================================================================


def build_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase="FERMENTING",
        previous_phase="HEATING",
        occurred_at=BASE_TIME,
        observed_at=(
            BASE_TIME
            + timedelta(milliseconds=100)
        ),
        event_id=EVENT_ID,
        batch_id="BATCH-001",
        source_type="OPCUA",
        source_id=(
            "ns=2;s=EquipmentContext."
            "EQ-101.OperatingPhase"
        ),
    )


def build_normal_equipment_phase_body(
    projection: AASPhaseProjection,
) -> dict[str, Any]:
    """
    Build the AAS Normal JSON representation used by BaSyx.

    EquipmentPhase
      -> SubmodelElementCollection
         -> value[]
            -> Property
    """
    value_set = serialize_phase_projection(
        projection
    )

    return {
        "idShort": "EquipmentPhase",
        "modelType": "SubmodelElementCollection",
        "value": [
            {
                "idShort": item.id_short,
                "modelType": "Property",
                "valueType": item.value_type,
                "value": item.value,
            }
            for item in value_set.properties
        ],
    }


def remove_property(
    body: dict[str, Any],
    *,
    id_short: str,
) -> dict[str, Any]:
    body["value"] = [
        item
        for item in body["value"]
        if item["idShort"] != id_short
    ]

    return body


def remove_property_value_key(
    body: dict[str, Any],
    *,
    id_short: str,
) -> dict[str, Any]:
    for item in body["value"]:
        if item["idShort"] == id_short:
            item.pop(
                "value",
                None,
            )

    return body


def set_property_value_none(
    body: dict[str, Any],
    *,
    id_short: str,
) -> dict[str, Any]:
    for item in body["value"]:
        if item["idShort"] == id_short:
            item["value"] = None

    return body


# ============================================================================
# Fake Equipment Identity Context Resolver
# ============================================================================


class FakeIdentityContextResolver:
    def __init__(
        self,
    ) -> None:
        self.calls: list[
            tuple[str, str]
        ] = []

        self.error: Exception | None = None

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentIdentityContext:
        self.calls.append(
            (
                plant_id,
                equipment_id,
            )
        )

        if self.error is not None:
            raise self.error

        return EquipmentIdentityContext(
            plant_id=plant_id,
            process_id=PROCESS_ID,
            equipment_id=equipment_id,
        )


# ============================================================================
# Fake BaSyx HTTP Client
# ============================================================================


class FakeBaSyxHttpClient:
    def __init__(
        self,
    ) -> None:
        self.get_calls: list[str] = []

        self.put_calls: list[
            tuple[str, Any]
        ] = []

        self.post_calls: list[
            tuple[str, Any]
        ] = []

        self.get_responses: list[
            BaSyxHttpResponse
        ] = []

        self.put_responses: list[
            BaSyxHttpResponse
        ] = []

        self.post_responses: list[
            BaSyxHttpResponse
        ] = []

        self.get_error: Exception | None = None
        self.put_error: Exception | None = None
        self.post_error: Exception | None = None

    def get(
        self,
        *,
        url: str,
        headers=None,
    ) -> BaSyxHttpResponse:
        self.get_calls.append(
            url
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


# ============================================================================
# Adapter factory
# ============================================================================


def build_adapter(
    *,
    http_client: FakeBaSyxHttpClient | None = None,
    identity_context_resolver: (
        FakeIdentityContextResolver | None
    ) = None,
    base_url: str = BASE_URL,
) -> tuple[
    BaSyxPhaseProjectionAdapter,
    FakeBaSyxHttpClient,
    FakeIdentityContextResolver,
]:
    client = (
        http_client
        if http_client is not None
        else FakeBaSyxHttpClient()
    )

    context_resolver = (
        identity_context_resolver
        if identity_context_resolver is not None
        else FakeIdentityContextResolver()
    )

    adapter = BaSyxPhaseProjectionAdapter(
        base_url=base_url,
        http_client=client,
        identity_resolver=(
            BaSyxPhaseIdentityResolver()
        ),
        identity_context_resolver=(
            context_resolver
        ),
    )

    return (
        adapter,
        client,
        context_resolver,
    )


# ============================================================================
# GET CURRENT
# ============================================================================


def test_get_current_complete_projection() -> None:
    expected = build_projection()

    adapter, client, context_resolver = (
        build_adapter()
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_normal_equipment_phase_body(
                    expected
                )
            ),
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual == expected

    assert context_resolver.calls == [
        (
            PLANT_ID,
            EQUIPMENT_ID,
        )
    ]

    assert len(client.get_calls) == 1


def test_get_current_missing_equipment_phase_returns_none() -> None:
    adapter, client, context_resolver = (
        build_adapter()
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=404,
            body=None,
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual is None
    assert context_resolver.calls == []


def test_get_current_incomplete_projection_is_permanent_failure() -> None:
    body = remove_property(
        build_normal_equipment_phase_body(
            build_projection()
        ),
        id_short="PhaseEventId",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_get_current_malformed_response_is_permanent_failure() -> None:
    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "unexpected": True,
            },
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_get_current_identity_resolution_failure_is_permanent() -> None:
    resolver = FakeIdentityContextResolver()

    resolver.error = (
        EquipmentIdentityResolutionError(
            "Registry identity unavailable."
        )
    )

    adapter, client, _ = build_adapter(
        identity_context_resolver=resolver
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=(
                build_normal_equipment_phase_body(
                    build_projection()
                )
            ),
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


# ============================================================================
# APPLY
# ============================================================================


def test_apply_existing_equipment_phase_uses_put() -> None:
    projection = build_projection()

    adapter, client, _ = build_adapter()

    # apply() only needs existence information from this GET.
    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "idShort": "EquipmentPhase",
                "modelType": "SubmodelElementCollection",
            },
        )
    )

    client.put_responses.append(
        BaSyxHttpResponse(
            status_code=204,
            body=None,
        )
    )

    adapter.apply(
        projection
    )

    assert len(client.get_calls) == 1
    assert len(client.put_calls) == 1
    assert len(client.post_calls) == 0

    _, body = client.put_calls[0]

    assert body["idShort"] == "EquipmentPhase"

    assert (
        body["modelType"]
        == "SubmodelElementCollection"
    )

    assert len(
        body["value"]
    ) == 8

    current = body["value"][0]

    assert (
        current["idShort"]
        == "CurrentPhase"
    )

    assert (
        current["modelType"]
        == "Property"
    )

    assert (
        current["valueType"]
        == "xs:string"
    )

    assert (
        current["value"]
        == "FERMENTING"
    )


def test_apply_missing_equipment_phase_uses_post() -> None:
    projection = build_projection()

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=404,
            body=None,
        )
    )

    client.post_responses.append(
        BaSyxHttpResponse(
            status_code=201,
            body=None,
        )
    )

    adapter.apply(
        projection
    )

    assert len(client.get_calls) == 1
    assert len(client.post_calls) == 1
    assert len(client.put_calls) == 0

    _, body = client.post_calls[0]

    assert body["idShort"] == "EquipmentPhase"

    assert (
        body["modelType"]
        == "SubmodelElementCollection"
    )

    assert len(
        body["value"]
    ) == 8

    for item in body["value"]:
        assert item["modelType"] == "Property"
        assert "idShort" in item
        assert "valueType" in item
        assert "value" in item


def test_apply_is_deterministic() -> None:
    projection = build_projection()

    adapter_a, client_a, _ = (
        build_adapter()
    )

    adapter_b, client_b, _ = (
        build_adapter()
    )

    for client in (
        client_a,
        client_b,
    ):
        client.get_responses.append(
            BaSyxHttpResponse(
                status_code=200,
                body={
                    "idShort": "EquipmentPhase",
                    "modelType": (
                        "SubmodelElementCollection"
                    ),
                },
            )
        )

        client.put_responses.append(
            BaSyxHttpResponse(
                status_code=204,
                body=None,
            )
        )

    adapter_a.apply(
        projection
    )

    adapter_b.apply(
        projection
    )

    assert (
        client_a.put_calls[0][1]
        == client_b.put_calls[0][1]
    )


# ============================================================================
# TRANSPORT / HTTP ERROR CLASSIFICATION
# ============================================================================


def test_transport_read_exception_is_retryable() -> None:
    adapter, client, _ = build_adapter()

    client.get_error = TimeoutError(
        "Injected timeout."
    )

    with pytest.raises(
        AASPhasePortRetryableError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_transport_write_exception_is_retryable() -> None:
    projection = build_projection()

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "idShort": "EquipmentPhase",
                "modelType": (
                    "SubmodelElementCollection"
                ),
            },
        )
    )

    client.put_error = ConnectionError(
        "Injected connection failure."
    )

    with pytest.raises(
        AASPhasePortRetryableError
    ):
        adapter.apply(
            projection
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
def test_server_failure_is_retryable(
    status_code: int,
) -> None:
    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=status_code,
            body=None,
        )
    )

    with pytest.raises(
        AASPhasePortRetryableError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_unexpected_client_error_is_permanent() -> None:
    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=400,
            body={
                "message": "bad request",
            },
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


# ============================================================================
# URL / RESOURCE IDENTITY
# ============================================================================


def test_resource_urls_are_deterministic() -> None:
    projection = build_projection()

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "idShort": "EquipmentPhase",
                "modelType": (
                    "SubmodelElementCollection"
                ),
            },
        )
    )

    client.put_responses.append(
        BaSyxHttpResponse(
            status_code=204,
            body=None,
        )
    )

    adapter.apply(
        projection
    )

    assert len(client.get_calls) == 1
    assert len(client.put_calls) == 1

    get_url = client.get_calls[0]
    put_url = client.put_calls[0][0]

    assert get_url == put_url
    assert get_url.startswith(BASE_URL)
    assert "EquipmentPhase" in get_url


def test_base_url_trailing_slash_does_not_change_resource_url() -> None:
    projection = build_projection()

    resolver_a = FakeIdentityContextResolver()
    resolver_b = FakeIdentityContextResolver()

    client_a = FakeBaSyxHttpClient()
    client_b = FakeBaSyxHttpClient()

    adapter_a = BaSyxPhaseProjectionAdapter(
        base_url=BASE_URL,
        http_client=client_a,
        identity_resolver=(
            BaSyxPhaseIdentityResolver()
        ),
        identity_context_resolver=(
            resolver_a
        ),
    )

    adapter_b = BaSyxPhaseProjectionAdapter(
        base_url=(
            BASE_URL
            + "/"
        ),
        http_client=client_b,
        identity_resolver=(
            BaSyxPhaseIdentityResolver()
        ),
        identity_context_resolver=(
            resolver_b
        ),
    )

    for client in (
        client_a,
        client_b,
    ):
        client.get_responses.append(
            BaSyxHttpResponse(
                status_code=200,
                body={
                    "idShort": "EquipmentPhase",
                    "modelType": (
                        "SubmodelElementCollection"
                    ),
                },
            )
        )

        client.put_responses.append(
            BaSyxHttpResponse(
                status_code=204,
                body=None,
            )
        )

    adapter_a.apply(
        projection
    )

    adapter_b.apply(
        projection
    )

    assert (
        client_a.get_calls[0]
        == client_b.get_calls[0]
    )

    assert (
        client_a.put_calls[0][0]
        == client_b.put_calls[0][0]
    )


def test_submodel_identifier_uses_unpadded_base64url() -> None:
    projection = build_projection()

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body={
                "idShort": "EquipmentPhase",
                "modelType": (
                    "SubmodelElementCollection"
                ),
            },
        )
    )

    client.put_responses.append(
        BaSyxHttpResponse(
            status_code=204,
            body=None,
        )
    )

    adapter.apply(
        projection
    )

    expected_identifier = (
        "urn:factory-ax-lab:"
        "submodel:EQ-101:operationalstate"
    )

    expected_encoded = (
        base64.urlsafe_b64encode(
            expected_identifier.encode(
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

    expected_url = (
        f"{BASE_URL}"
        f"/submodels/{expected_encoded}"
        "/submodel-elements/EquipmentPhase"
    )

    assert (
        client.get_calls[0]
        == expected_url
    )

    assert (
        client.put_calls[0][0]
        == expected_url
    )

    assert "%" not in expected_encoded
    assert "=" not in expected_encoded


# ============================================================================
# FORWARD COMPATIBILITY
# ============================================================================


def test_get_current_tolerates_unknown_extra_property() -> None:
    expected = build_projection()

    body = (
        build_normal_equipment_phase_body(
            expected
        )
    )

    body["value"].append(
        {
            "idShort": "FutureExtension",
            "modelType": "Property",
            "valueType": "xs:string",
            "value": "future-value",
        }
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual == expected


# ============================================================================
# ADDITIONAL CONTRACT GUARDS
# ============================================================================


def test_get_current_wrong_collection_id_short_is_permanent() -> None:
    body = (
        build_normal_equipment_phase_body(
            build_projection()
        )
    )

    body["idShort"] = "WrongCollection"

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_get_current_wrong_collection_model_type_is_permanent() -> None:
    body = (
        build_normal_equipment_phase_body(
            build_projection()
        )
    )

    body["modelType"] = "Property"

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_get_current_non_property_child_is_permanent() -> None:
    body = (
        build_normal_equipment_phase_body(
            build_projection()
        )
    )

    body["value"][0][
        "modelType"
    ] = "Range"

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_invalid_http_client_response_is_permanent() -> None:
    class InvalidHttpClient:
        def get(
            self,
            *,
            url: str,
            headers=None,
        ):
            return {
                "status_code": 200,
            }

        def put(
            self,
            *,
            url: str,
            json_body: Any,
            headers=None,
        ):
            raise AssertionError(
                "PUT should not be called."
            )

        def post(
            self,
            *,
            url: str,
            json_body: Any,
            headers=None,
        ):
            raise AssertionError(
                "POST should not be called."
            )

    adapter = BaSyxPhaseProjectionAdapter(
        base_url=BASE_URL,
        http_client=InvalidHttpClient(),
        identity_resolver=(
            BaSyxPhaseIdentityResolver()
        ),
        identity_context_resolver=(
            FakeIdentityContextResolver()
        ),
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


# ============================================================================
# MISSING RUNTIME VALUE CONTRACT
# ============================================================================


def test_missing_current_phase_value_is_permanent_failure() -> None:
    body = remove_property_value_key(
        build_normal_equipment_phase_body(
            build_projection()
        ),
        id_short="CurrentPhase",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ) as exc_info:
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

    assert (
        "CurrentPhase"
        in str(exc_info.value)
    )


def test_missing_phase_event_id_value_is_permanent_failure() -> None:
    body = remove_property_value_key(
        build_normal_equipment_phase_body(
            build_projection()
        ),
        id_short="PhaseEventId",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ) as exc_info:
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

    assert (
        "PhaseEventId"
        in str(exc_info.value)
    )


def test_missing_occurred_at_value_is_permanent_failure() -> None:
    body = remove_property_value_key(
        build_normal_equipment_phase_body(
            build_projection()
        ),
        id_short="PhaseOccurredAt",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ) as exc_info:
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

    assert (
        "PhaseOccurredAt"
        in str(exc_info.value)
    )


def test_explicit_none_current_phase_is_permanent_failure() -> None:
    body = set_property_value_none(
        build_normal_equipment_phase_body(
            build_projection()
        ),
        id_short="CurrentPhase",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )


def test_nullable_previous_phase_missing_value_is_allowed() -> None:
    projection = build_projection()

    body = remove_property_value_key(
        build_normal_equipment_phase_body(
            projection
        ),
        id_short="PreviousPhase",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual is not None
    assert actual.previous_phase is None

    assert (
        actual.current_phase
        == projection.current_phase
    )

    assert (
        actual.event_id
        == projection.event_id
    )


def test_nullable_batch_id_missing_value_is_allowed() -> None:
    projection = build_projection()

    body = remove_property_value_key(
        build_normal_equipment_phase_body(
            projection
        ),
        id_short="BatchId",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual is not None
    assert actual.batch_id is None

    assert (
        actual.event_id
        == projection.event_id
    )


def test_missing_property_itself_remains_permanent_failure() -> None:
    body = remove_property(
        build_normal_equipment_phase_body(
            build_projection()
        ),
        id_short="PreviousPhase",
    )

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ) as exc_info:
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

    assert (
        "PreviousPhase"
        in str(exc_info.value)
    )

def test_fully_uninitialized_projection_returns_none() -> None:
    """
    Provisioning has created all eight Property structures, but no runtime
    Phase Event has ever been projected.

    All Property value keys are therefore absent.

    This represents:
        provisioned structure + no runtime projection yet

    get_current() must return None so the first Phase Event can initialize
    the runtime projection.
    """
    body = build_normal_equipment_phase_body(
        build_projection()
    )

    for item in body["value"]:
        item.pop(
            "value",
            None,
        )

    adapter, client, context_resolver = (
        build_adapter()
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual is None

    # No identity context is required because there is no runtime
    # projection to reconstruct yet.
    assert context_resolver.calls == []


def test_complete_runtime_projection_still_returns_projection() -> None:
    """
    Once all required runtime values exist, normal deserialization behavior
    remains unchanged.
    """
    expected = build_projection()

    body = build_normal_equipment_phase_body(
        expected
    )

    adapter, client, context_resolver = (
        build_adapter()
    )

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    actual = adapter.get_current(
        plant_id=PLANT_ID,
        equipment_id=EQUIPMENT_ID,
    )

    assert actual == expected

    assert context_resolver.calls == [
        (
            PLANT_ID,
            EQUIPMENT_ID,
        )
    ]


def test_partially_initialized_projection_is_permanent_failure() -> None:
    """
    A partially written runtime projection must never be mistaken for a
    pristine provisioned structure.

    CurrentPhase has been written, proving runtime initialization started,
    while other non-nullable runtime fields remain absent.

    This state is inconsistent and must remain a permanent failure.
    """
    body = build_normal_equipment_phase_body(
        build_projection()
    )

    # Begin from the exact post-provisioning state:
    # eight Properties exist but none has a runtime value.
    for item in body["value"]:
        item.pop(
            "value",
            None,
        )

    # Simulate an interrupted / incomplete runtime write.
    for item in body["value"]:
        if item["idShort"] == "CurrentPhase":
            item["value"] = "HEATING"
            break

    adapter, client, _ = build_adapter()

    client.get_responses.append(
        BaSyxHttpResponse(
            status_code=200,
            body=body,
        )
    )

    with pytest.raises(
        AASPhasePortPermanentError
    ):
        adapter.get_current(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )