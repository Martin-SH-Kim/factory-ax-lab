from __future__ import annotations

from typing import Any
import base64
from urllib.parse import quote

from aas_phase_projector import (
    AASPhasePortPermanentError,
    AASPhasePortRetryableError,
    AASPhaseProjection,
)
from basyx_adapter_contracts import (
    BaSyxHttpClient,
    BaSyxHttpResponse,
    EquipmentIdentityContextResolver,
    EquipmentIdentityResolutionError,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
    BaSyxPhaseMapping,
    BaSyxPhaseResourceIdentity,
    DEFAULT_BASYX_PHASE_MAPPING,
)
from basyx_phase_serialization import (
    BaSyxPhaseSerializationError,
    BaSyxPhaseValueSet,
    SerializedAASProperty,
    deserialize_phase_projection,
    serialize_phase_projection,
)


# ============================================================================
# Factory AX Lab V2
# BaSyx Equipment Phase Projection Adapter
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Implement AASPhaseProjectionPort.
# - Resolve deterministic BaSyx resource identities.
# - Translate between AASPhaseProjection and BaSyx-facing JSON.
# - Read the current EquipmentPhase projection.
# - Create or replace the complete EquipmentPhase projection.
# - Classify transport/API failures as retryable or permanent.
#
# This module does NOT:
# - consume Events directly
# - generate ConsumerResult
# - update Consumer Checkpoints
# - own Equipment Phase history
# - implement HTTP transport
# - provision Equipment AAS or OperationalState Submodel
# ============================================================================


# ============================================================================
# Constants
# ============================================================================


RETRYABLE_STATUS_CODES = {
    408,
    425,
    429,
    500,
    502,
    503,
    504,
}


# ============================================================================
# Adapter-local validation
# ============================================================================


class BaSyxPhaseAdapterValidationError(
    ValueError
):
    """
    Invalid Adapter construction or argument.
    """

def encode_identifier_base64url(
    identifier: str,
) -> str:
    """
    Encode an AAS identifier as unpadded Base64URL.

    BaSyx expects Submodel identifiers in this path parameter form.
    """
    normalized = require_non_empty(
        identifier,
        "identifier",
    )

    encoded = base64.urlsafe_b64encode(
        normalized.encode(
            "utf-8"
        )
    ).decode(
        "ascii"
    )

    return encoded.rstrip(
        "="
    )

def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(
        value,
        str,
    ):
        raise BaSyxPhaseAdapterValidationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise BaSyxPhaseAdapterValidationError(
            f"{field_name} must not be empty."
        )

    return normalized


# ============================================================================
# BaSyx Phase Projection Adapter
# ============================================================================


class BaSyxPhaseProjectionAdapter:
    """
    BaSyx-backed implementation of AASPhaseProjectionPort.

    Resource behavior
    -----------------
    get_current():
        GET EquipmentPhase
        200 -> deserialize complete projection
        404 -> None

    apply():
        GET EquipmentPhase
        200 -> PUT complete desired projection
        404 -> POST complete desired projection

    OperationalState provisioning remains outside this Adapter.
    """

    def __init__(
        self,
        *,
        base_url: str,
        http_client: BaSyxHttpClient,
        identity_resolver: BaSyxPhaseIdentityResolver,
        identity_context_resolver: EquipmentIdentityContextResolver,
        mapping: BaSyxPhaseMapping = DEFAULT_BASYX_PHASE_MAPPING,
    ) -> None:
        normalized_base_url = require_non_empty(
            base_url,
            "base_url",
        ).rstrip("/")

        if http_client is None:
            raise BaSyxPhaseAdapterValidationError(
                "http_client must not be None."
            )

        if not isinstance(
            identity_resolver,
            BaSyxPhaseIdentityResolver,
        ):
            raise BaSyxPhaseAdapterValidationError(
                "identity_resolver must be "
                "BaSyxPhaseIdentityResolver."
            )

        if identity_context_resolver is None:
            raise BaSyxPhaseAdapterValidationError(
                "identity_context_resolver must not be None."
            )

        if not isinstance(
            mapping,
            BaSyxPhaseMapping,
        ):
            raise BaSyxPhaseAdapterValidationError(
                "mapping must be BaSyxPhaseMapping."
            )

        self._base_url = normalized_base_url
        self._http_client = http_client
        self._identity_resolver = identity_resolver
        self._identity_context_resolver = (
            identity_context_resolver
        )
        self._mapping = mapping

    # ======================================================================
    # Public properties
    # ======================================================================

    @property
    def base_url(
        self,
    ) -> str:
        return self._base_url

    @property
    def mapping(
        self,
    ) -> BaSyxPhaseMapping:
        return self._mapping

    # ======================================================================
    # AASPhaseProjectionPort implementation
    # ======================================================================

    def get_current(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> AASPhaseProjection | None:
        """
        Read and deserialize the current EquipmentPhase projection.

        A missing EquipmentPhase is a valid bootstrap state and returns None.
        """
        identity = self._resolve_resource_identity(
            plant_id=plant_id,
            equipment_id=equipment_id,
        )

        url = self._equipment_phase_url(
            identity
        )

        response = self._safe_get(
            url=url,
            operation="read EquipmentPhase projection",
        )

        if response.status_code == 404:
            return None

        self._require_success_response(
            response=response,
            operation="read EquipmentPhase projection",
        )

        value_set = self._decode_value_set_response(
            response.body
        )

        # A fully provisioned EquipmentPhase may exist before the first
        # runtime Phase Event has been projected.
        #
        # All eight Properties exist structurally, but BaSyx omits their
        # value fields. The decoder represents those missing values as None.
        #
        # Fully uninitialized:
        #     every Property value is None
        #     -> no current runtime projection
        #     -> return None
        #
        # Partially initialized:
        #     some values exist and some required values are None
        #     -> continue to deserialization
        #     -> serialization contract rejects the inconsistent state
        if all(
            item.value is None
            for item in value_set.properties
        ):
            return None

        try:
            identity_context = (
                self._identity_context_resolver.resolve(
                    plant_id=identity.plant_id,
                    equipment_id=identity.equipment_id,
                )
            )

        except EquipmentIdentityResolutionError as error:
            raise AASPhasePortPermanentError(
                "Unable to resolve current Equipment "
                f"identity context: {error}"
            ) from error

        except Exception as error:
            raise AASPhasePortPermanentError(
                "Unexpected Equipment identity resolution "
                f"failure: {type(error).__name__}: {error}"
            ) from error

        if (
            identity_context.plant_id
            != identity.plant_id
        ):
            raise AASPhasePortPermanentError(
                "Resolved identity context plant_id does "
                "not match requested Plant."
            )

        if (
            identity_context.equipment_id
            != identity.equipment_id
        ):
            raise AASPhasePortPermanentError(
                "Resolved identity context equipment_id does "
                "not match requested Equipment."
            )

        try:
            return deserialize_phase_projection(
                plant_id=identity_context.plant_id,
                process_id=identity_context.process_id,
                equipment_id=identity_context.equipment_id,
                value_set=value_set,
                mapping=self._mapping.properties,
            )

        except BaSyxPhaseSerializationError as error:
            raise AASPhasePortPermanentError(
                "Current EquipmentPhase representation "
                f"violates the serialization contract: {error}"
            ) from error

        except Exception as error:
            raise AASPhasePortPermanentError(
                "Unable to deserialize current EquipmentPhase "
                f"projection: {type(error).__name__}: {error}"
            ) from error

    def apply(
        self,
        projection: AASPhaseProjection,
    ) -> None:
        """
        Create or replace the complete EquipmentPhase projection.

        The generated request body is deterministic and safe to reapply.
        """
        if not isinstance(
            projection,
            AASPhaseProjection,
        ):
            raise AASPhasePortPermanentError(
                "projection must be AASPhaseProjection."
            )

        identity = self._resolve_resource_identity(
            plant_id=projection.plant_id,
            equipment_id=projection.equipment_id,
        )

        url = self._equipment_phase_url(
            identity
        )

        value_set = self._serialize_projection(
            projection
        )

        json_body = self._encode_value_set_request(
            value_set
        )

        existence_response = self._safe_get(
            url=url,
            operation="inspect EquipmentPhase projection",
        )

        if existence_response.status_code == 404:
            create_response = self._safe_post(
                url=url,
                json_body=json_body,
                operation="create EquipmentPhase projection",
            )

            self._require_success_response(
                response=create_response,
                operation="create EquipmentPhase projection",
            )

            return

        self._require_success_response(
            response=existence_response,
            operation="inspect EquipmentPhase projection",
        )

        update_response = self._safe_put(
            url=url,
            json_body=json_body,
            operation="replace EquipmentPhase projection",
        )

        self._require_success_response(
            response=update_response,
            operation="replace EquipmentPhase projection",
        )

    # ======================================================================
    # Identity and URL resolution
    # ======================================================================

    def _resolve_resource_identity(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> BaSyxPhaseResourceIdentity:
        try:
            return self._identity_resolver.resolve(
                plant_id=require_non_empty(
                    plant_id,
                    "plant_id",
                ),
                equipment_id=require_non_empty(
                    equipment_id,
                    "equipment_id",
                ),
            )

        except Exception as error:
            raise AASPhasePortPermanentError(
                "Unable to resolve deterministic BaSyx "
                f"resource identity: {type(error).__name__}: {error}"
            ) from error

    def _equipment_phase_url(
        self,
        identity: BaSyxPhaseResourceIdentity,
    ) -> str:
        """
        Build deterministic SubmodelElement resource URL.

        The Submodel identifier is encoded as unpadded Base64URL.
        The idShortPath remains URL percent-encoded.
        """
        encoded_submodel_id = (
            encode_identifier_base64url(
                identity.operational_state_submodel_id
            )
        )

        encoded_phase_path = quote(
            identity.equipment_phase_id_short,
            safe="",
        )

        return (
            f"{self._base_url}"
            f"/submodels/{encoded_submodel_id}"
            f"/submodel-elements/{encoded_phase_path}"
        )
    # ======================================================================
    # Serialization
    # ======================================================================

    def _serialize_projection(
        self,
        projection: AASPhaseProjection,
    ) -> BaSyxPhaseValueSet:
        try:
            return serialize_phase_projection(
                projection,
                self._mapping.properties,
            )

        except BaSyxPhaseSerializationError as error:
            raise AASPhasePortPermanentError(
                "Unable to serialize desired EquipmentPhase "
                f"projection: {error}"
            ) from error

        except Exception as error:
            raise AASPhasePortPermanentError(
                "Unexpected EquipmentPhase serialization "
                f"failure: {type(error).__name__}: {error}"
            ) from error

    def _encode_value_set_request(
        self,
        value_set: BaSyxPhaseValueSet,
    ) -> dict[str, Any]:
        """
        Encode the transport-neutral Phase value set as an AAS
        SubmodelElementCollection Normal JSON representation.

        EquipmentPhase
            -> SubmodelElementCollection
                -> value[]
                    -> Property
        """
        return {
            "idShort": (
                self._mapping
                .equipment_phase_id_short
            ),
            "modelType": (
                "SubmodelElementCollection"
            ),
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

    def _decode_value_set_response(
        self,
        body: Any,
    ) -> BaSyxPhaseValueSet:
        """
        Decode an AAS SubmodelElementCollection Normal JSON representation
        into the transport-neutral BaSyxPhaseValueSet.

        Expected shape:

            {
                "idShort": "EquipmentPhase",
                "modelType": "SubmodelElementCollection",
                "value": [
                    {
                        "idShort": "CurrentPhase",
                        "modelType": "Property",
                        "valueType": "xs:string",
                        "value": "HEATING"
                    },
                    ...
                ]
            }

        Additional Property elements are preserved and later handled by the
        serialization contract's forward-compatibility policy.
        """
        if not isinstance(
            body,
            dict,
        ):
            raise AASPhasePortPermanentError(
                "EquipmentPhase response body must be an object."
            )

        # ------------------------------------------------------------------
        # Collection identity
        # ------------------------------------------------------------------

        id_short = body.get(
            "idShort"
        )

        if (
            id_short
            != self._mapping.equipment_phase_id_short
        ):
            raise AASPhasePortPermanentError(
                "EquipmentPhase response idShort mismatch: "
                f"expected="
                f"{self._mapping.equipment_phase_id_short}, "
                f"actual={id_short!r}."
            )

        # ------------------------------------------------------------------
        # Collection model type
        # ------------------------------------------------------------------

        model_type = body.get(
            "modelType"
        )

        if (
            model_type
            != "SubmodelElementCollection"
        ):
            raise AASPhasePortPermanentError(
                "EquipmentPhase response modelType mismatch: "
                "expected=SubmodelElementCollection, "
                f"actual={model_type!r}."
            )

        # ------------------------------------------------------------------
        # Collection children
        # ------------------------------------------------------------------

        raw_properties = body.get(
            "value"
        )

        if not isinstance(
            raw_properties,
            list,
        ):
            raise AASPhasePortPermanentError(
                "EquipmentPhase response value must be a list."
            )

        decoded: list[
            SerializedAASProperty
        ] = []

        try:
            for (
                index,
                raw_item,
            ) in enumerate(
                raw_properties
            ):
                if not isinstance(
                    raw_item,
                    dict,
                ):
                    raise AASPhasePortPermanentError(
                        "EquipmentPhase child at index "
                        f"{index} must be an object."
                    )

                # ----------------------------------------------------------
                # Each child in the V1 Phase projection must be Property.
                # ----------------------------------------------------------

                child_model_type = (
                    raw_item.get(
                        "modelType"
                    )
                )

                if (
                    child_model_type
                    != "Property"
                ):
                    raise AASPhasePortPermanentError(
                        "EquipmentPhase child at index "
                        f"{index} must have "
                        "modelType=Property, "
                        f"actual={child_model_type!r}."
                    )

                # ----------------------------------------------------------
                # Required structural fields
                # ----------------------------------------------------------

                if "idShort" not in raw_item:
                    raise AASPhasePortPermanentError(
                        "EquipmentPhase Property at index "
                        f"{index} has no idShort."
                    )

                if "valueType" not in raw_item:
                    raise AASPhasePortPermanentError(
                        "EquipmentPhase Property at index "
                        f"{index} has no valueType."
                    )

                # ----------------------------------------------------------
                # Runtime value
                #
                # A provisioned Property may exist before the first runtime
                # Phase Event and therefore may not yet contain a value key.
                #
                # Treat missing value as None rather than treating the AAS
                # structure itself as malformed.
                #
                # The serialization layer remains responsible for deciding
                # whether a specific Phase field may actually be None.
                # ----------------------------------------------------------

                value = raw_item.get(
                    "value"
                )

                decoded.append(
                    SerializedAASProperty(
                        id_short=(
                            raw_item["idShort"]
                        ),
                        value_type=(
                            raw_item["valueType"]
                        ),
                        value=value,
                    )
                )

            return BaSyxPhaseValueSet(
                properties=tuple(
                    decoded
                )
            )

        except AASPhasePortPermanentError:
            raise

        except BaSyxPhaseSerializationError as error:
            raise AASPhasePortPermanentError(
                "EquipmentPhase response violates "
                f"serialization contract: {error}"
            ) from error

        except Exception as error:
            raise AASPhasePortPermanentError(
                "Unable to decode EquipmentPhase response: "
                f"{type(error).__name__}: {error}"
            ) from error


    # ======================================================================
    # HTTP boundary
    # ======================================================================

    def _safe_get(
        self,
        *,
        url: str,
        operation: str,
    ) -> BaSyxHttpResponse:
        try:
            response = self._http_client.get(
                url=url
            )

        except Exception as error:
            raise AASPhasePortRetryableError(
                f"HTTP GET failed while attempting to "
                f"{operation}: {type(error).__name__}: {error}"
            ) from error

        return self._require_http_response(
            response,
            operation,
        )

    def _safe_put(
        self,
        *,
        url: str,
        json_body: Any,
        operation: str,
    ) -> BaSyxHttpResponse:
        try:
            response = self._http_client.put(
                url=url,
                json_body=json_body,
            )

        except Exception as error:
            raise AASPhasePortRetryableError(
                f"HTTP PUT failed while attempting to "
                f"{operation}: {type(error).__name__}: {error}"
            ) from error

        return self._require_http_response(
            response,
            operation,
        )

    def _safe_post(
        self,
        *,
        url: str,
        json_body: Any,
        operation: str,
    ) -> BaSyxHttpResponse:
        try:
            response = self._http_client.post(
                url=url,
                json_body=json_body,
            )

        except Exception as error:
            raise AASPhasePortRetryableError(
                f"HTTP POST failed while attempting to "
                f"{operation}: {type(error).__name__}: {error}"
            ) from error

        return self._require_http_response(
            response,
            operation,
        )

    @staticmethod
    def _require_http_response(
        response: Any,
        operation: str,
    ) -> BaSyxHttpResponse:
        if not isinstance(
            response,
            BaSyxHttpResponse,
        ):
            raise AASPhasePortPermanentError(
                f"HTTP client returned invalid response "
                f"while attempting to {operation}."
            )

        return response

    @staticmethod
    def _require_success_response(
        *,
        response: BaSyxHttpResponse,
        operation: str,
    ) -> None:
        if response.is_success:
            return

        status_code = response.status_code

        detail = (
            f"BaSyx HTTP {status_code} while "
            f"attempting to {operation}."
        )

        if (
            status_code
            in RETRYABLE_STATUS_CODES
            or 500 <= status_code < 600
        ):
            raise AASPhasePortRetryableError(
                detail
            )

        raise AASPhasePortPermanentError(
            detail
        )