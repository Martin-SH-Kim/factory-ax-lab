from __future__ import annotations

import base64
from typing import Any

from aas_provisioning_contracts import (
    DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC,
    ExistingOperationalStateStructure,
    ExistingProvisioningProperty,
    OperationalStateProvisioningSpec,
    ProvisioningResult,
    ProvisioningStatus,
    StructureCompatibilityStatus,
    validate_existing_structure,
)
from basyx_adapter_contracts import (
    BaSyxHttpClient,
    BaSyxHttpResponse,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
    BaSyxPhaseResourceIdentity,
)


# ============================================================================
# Factory AX Lab V2
# BaSyx OperationalState Provisioner
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Resolve deterministic OperationalState Submodel identity.
# - Read the existing OperationalState structure.
# - Return NO_CHANGE when the existing structure is compatible.
# - Return CONFLICT without modifying an incompatible structure.
# - Create a missing OperationalState Submodel.
# - Verify newly created structure through mandatory read-back.
# - Classify transport and HTTP failures.
#
# This module does NOT:
# - consume Equipment Phase Events
# - write runtime Phase values
# - update Consumer Checkpoints
# - repair or overwrite conflicting Submodels
# - delete AAS resources
# - provision unrelated Equipment Submodels
#
# Provisioning lifecycle:
#
#   GET OperationalState
#       |
#       +-- 200 --> validate
#       |             |
#       |             +-- compatible --> NO_CHANGE
#       |             |
#       |             +-- mismatch ----> CONFLICT
#       |
#       +-- 404 --> POST /submodels
#                       |
#                       +-- success --> GET read-back
#                                          |
#                                          +-- compatible --> CREATED
#                                          |
#                                          +-- mismatch --> PERMANENT_FAILURE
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
# Validation
# ============================================================================


class BaSyxProvisionerValidationError(
    ValueError
):
    """
    Invalid Provisioner construction or argument.
    """


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(
        value,
        str,
    ):
        raise BaSyxProvisionerValidationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise BaSyxProvisionerValidationError(
            f"{field_name} must not be empty."
        )

    return normalized


def encode_identifier_base64url(
    identifier: str,
) -> str:
    """
    Encode an AAS identifier as unpadded Base64URL.

    The running Factory AX Lab BaSyx environment requires Submodel
    identifiers in this representation when used as URL path parameters.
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


# ============================================================================
# Provisioner
# ============================================================================


class BaSyxOperationalStateProvisioner:
    """
    Reconciles one Equipment OperationalState Submodel at a time.

    Existing compatible structures are preserved.

    Existing incompatible structures are never modified automatically.

    A missing OperationalState Submodel is created and then verified
    through a mandatory read-back.
    """

    def __init__(
        self,
        *,
        base_url: str,
        http_client: BaSyxHttpClient,
        identity_resolver: BaSyxPhaseIdentityResolver,
        spec: OperationalStateProvisioningSpec = (
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
    ) -> None:
        normalized_base_url = require_non_empty(
            base_url,
            "base_url",
        ).rstrip("/")

        if http_client is None:
            raise BaSyxProvisionerValidationError(
                "http_client must not be None."
            )

        if not isinstance(
            identity_resolver,
            BaSyxPhaseIdentityResolver,
        ):
            raise BaSyxProvisionerValidationError(
                "identity_resolver must be "
                "BaSyxPhaseIdentityResolver."
            )

        if not isinstance(
            spec,
            OperationalStateProvisioningSpec,
        ):
            raise BaSyxProvisionerValidationError(
                "spec must be "
                "OperationalStateProvisioningSpec."
            )

        self._base_url = normalized_base_url
        self._http_client = http_client
        self._identity_resolver = (
            identity_resolver
        )
        self._spec = spec

    # ======================================================================
    # Public properties
    # ======================================================================

    @property
    def base_url(
        self,
    ) -> str:
        return self._base_url

    @property
    def spec(
        self,
    ) -> OperationalStateProvisioningSpec:
        return self._spec

    # ======================================================================
    # Public provisioning operation
    # ======================================================================

    def provision(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> ProvisioningResult:
        """
        Reconcile one Equipment OperationalState Submodel.

        The method returns a local ProvisioningResult instead of raising
        expected provisioning outcomes. This allows callers to provision
        multiple Equipment independently without a global transaction.
        """
        normalized_plant_id: str
        normalized_equipment_id: str

        try:
            normalized_plant_id = (
                require_non_empty(
                    plant_id,
                    "plant_id",
                )
            )

            normalized_equipment_id = (
                require_non_empty(
                    equipment_id,
                    "equipment_id",
                )
            )

        except Exception as error:
            return self._fallback_result(
                plant_id=plant_id,
                equipment_id=equipment_id,
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=(
                    "Invalid provisioning identity: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        try:
            identity = (
                self._identity_resolver.resolve(
                    plant_id=normalized_plant_id,
                    equipment_id=(
                        normalized_equipment_id
                    ),
                )
            )

        except Exception as error:
            return self._result_without_identity(
                plant_id=normalized_plant_id,
                equipment_id=(
                    normalized_equipment_id
                ),
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=(
                    "Unable to resolve deterministic "
                    "BaSyx resource identity: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        submodel_url = (
            self._submodel_url(
                identity
            )
        )

        # ------------------------------------------------------------------
        # Initial read
        # ------------------------------------------------------------------

        try:
            response = self._http_client.get(
                url=submodel_url,
            )

        except Exception as error:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .RETRYABLE_FAILURE
                ),
                detail=(
                    "OperationalState read failed: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        invalid_response = (
            self._validate_http_response(
                response
            )
        )

        if invalid_response is not None:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=invalid_response,
            )

        # ------------------------------------------------------------------
        # Existing Submodel
        # ------------------------------------------------------------------

        if response.status_code == 200:
            return self._evaluate_existing(
                identity=identity,
                body=response.body,
                compatible_status=(
                    ProvisioningStatus.NO_CHANGE
                ),
                incompatible_status=(
                    ProvisioningStatus.CONFLICT
                ),
                compatible_detail=(
                    "OperationalState structure "
                    "already exists and is compatible."
                ),
            )

        # ------------------------------------------------------------------
        # Missing Submodel
        # ------------------------------------------------------------------

        if response.status_code == 404:
            return self._create_and_verify(
                identity=identity
            )

        # ------------------------------------------------------------------
        # Other HTTP response
        # ------------------------------------------------------------------

        return self._http_failure_result(
            identity=identity,
            response=response,
            operation=(
                "read OperationalState Submodel"
            ),
        )

    # ======================================================================
    # Existing structure evaluation
    # ======================================================================

    def _evaluate_existing(
        self,
        *,
        identity: BaSyxPhaseResourceIdentity,
        body: Any,
        compatible_status: ProvisioningStatus,
        incompatible_status: ProvisioningStatus,
        compatible_detail: str,
    ) -> ProvisioningResult:
        try:
            existing = (
                self._decode_existing_structure(
                    body
                )
            )

        except Exception as error:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=(
                    "Unable to decode existing "
                    "OperationalState structure: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        try:
            compatibility = (
                validate_existing_structure(
                    spec=self._spec,
                    existing=existing,
                )
            )

        except Exception as error:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=(
                    "OperationalState structure "
                    "validation failed: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        if (
            compatibility.status
            == StructureCompatibilityStatus.COMPATIBLE
        ):
            return self._result(
                identity=identity,
                status=compatible_status,
                detail=compatible_detail,
            )

        return self._result(
            identity=identity,
            status=incompatible_status,
            detail=compatibility.detail,
        )

    # ======================================================================
    # Creation
    # ======================================================================

    def _create_and_verify(
        self,
        *,
        identity: BaSyxPhaseResourceIdentity,
    ) -> ProvisioningResult:
        create_url = (
            self._submodel_collection_url()
        )

        create_body = (
            self._build_submodel_body(
                identity
            )
        )

        try:
            response = self._http_client.post(
                url=create_url,
                json_body=create_body,
            )

        except Exception as error:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .RETRYABLE_FAILURE
                ),
                detail=(
                    "OperationalState creation failed: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        invalid_response = (
            self._validate_http_response(
                response
            )
        )

        if invalid_response is not None:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=invalid_response,
            )

        if not response.is_success:
            return self._http_failure_result(
                identity=identity,
                response=response,
                operation=(
                    "create OperationalState Submodel"
                ),
            )

        # ------------------------------------------------------------------
        # Mandatory read-back verification
        # ------------------------------------------------------------------

        submodel_url = self._submodel_url(
            identity
        )

        try:
            verification_response = (
                self._http_client.get(
                    url=submodel_url,
                )
            )

        except Exception as error:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .RETRYABLE_FAILURE
                ),
                detail=(
                    "OperationalState was submitted, "
                    "but read-back verification failed: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        invalid_verification = (
            self._validate_http_response(
                verification_response
            )
        )

        if invalid_verification is not None:
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .PERMANENT_FAILURE
                ),
                detail=invalid_verification,
            )

        if not verification_response.is_success:
            return self._http_failure_result(
                identity=identity,
                response=verification_response,
                operation=(
                    "verify created OperationalState "
                    "Submodel"
                ),
            )

        return self._evaluate_existing(
            identity=identity,
            body=verification_response.body,
            compatible_status=(
                ProvisioningStatus.CREATED
            ),
            incompatible_status=(
                ProvisioningStatus.PERMANENT_FAILURE
            ),
            compatible_detail=(
                "OperationalState Submodel was "
                "created and verified successfully."
            ),
        )

    # ======================================================================
    # Structural decoding
    # ======================================================================

    def _decode_existing_structure(
        self,
        body: Any,
    ) -> ExistingOperationalStateStructure:
        if not isinstance(
            body,
            dict,
        ):
            raise ValueError(
                "Submodel response body must be an object."
            )

        submodel_id_short = body.get(
            "idShort"
        )

        if not isinstance(
            submodel_id_short,
            str,
        ):
            raise ValueError(
                "Submodel response has no valid idShort."
            )

        model_type = body.get(
            "modelType"
        )

        if model_type != "Submodel":
            raise ValueError(
                "OperationalState response modelType "
                f"must be Submodel, actual={model_type!r}."
            )

        raw_elements = body.get(
            "submodelElements"
        )

        if not isinstance(
            raw_elements,
            list,
        ):
            raise ValueError(
                "OperationalState response "
                "submodelElements must be a list."
            )

        phase_collection: dict[
            str,
            Any,
        ] | None = None

        for raw_element in raw_elements:
            if not isinstance(
                raw_element,
                dict,
            ):
                raise ValueError(
                    "Every SubmodelElement must be an object."
                )

            if (
                raw_element.get("idShort")
                == self._spec.phase_collection_id_short
            ):
                if phase_collection is not None:
                    raise ValueError(
                        "Duplicate EquipmentPhase collection."
                    )

                phase_collection = (
                    raw_element
                )

        # Existing Submodel without EquipmentPhase is a structural conflict,
        # not a malformed transport response. Represent the missing
        # collection with an empty idShort sentinel that the compatibility
        # validator can reject deterministically.
        if phase_collection is None:
            return ExistingOperationalStateStructure(
                submodel_id_short=(
                    submodel_id_short
                ),
                phase_collection_id_short=(
                    "__MISSING_EQUIPMENT_PHASE__"
                ),
                properties=(),
            )

        collection_model_type = (
            phase_collection.get(
                "modelType"
            )
        )

        if (
            collection_model_type
            != "SubmodelElementCollection"
        ):
            return ExistingOperationalStateStructure(
                submodel_id_short=(
                    submodel_id_short
                ),
                phase_collection_id_short=(
                    str(
                        phase_collection.get(
                            "idShort",
                            "",
                        )
                    )
                ),
                properties=(),
            )

        phase_collection_id_short = (
            phase_collection.get(
                "idShort"
            )
        )

        if not isinstance(
            phase_collection_id_short,
            str,
        ):
            raise ValueError(
                "EquipmentPhase collection has "
                "no valid idShort."
            )

        raw_properties = (
            phase_collection.get(
                "value"
            )
        )

        if not isinstance(
            raw_properties,
            list,
        ):
            raise ValueError(
                "EquipmentPhase value must be a list."
            )

        properties: list[
            ExistingProvisioningProperty
        ] = []

        for raw_property in raw_properties:
            if not isinstance(
                raw_property,
                dict,
            ):
                raise ValueError(
                    "Every EquipmentPhase child "
                    "must be an object."
                )

            property_id_short = (
                raw_property.get(
                    "idShort"
                )
            )

            if not isinstance(
                property_id_short,
                str,
            ):
                raise ValueError(
                    "EquipmentPhase Property has "
                    "no valid idShort."
                )

            property_model_type = (
                raw_property.get(
                    "modelType"
                )
            )

            if (
                property_model_type
                != "Property"
            ):
                raise ValueError(
                    f"{property_id_short} modelType "
                    "must be Property."
                )

            value_type = raw_property.get(
                "valueType"
            )

            if not isinstance(
                value_type,
                str,
            ):
                raise ValueError(
                    f"{property_id_short} has no "
                    "valid valueType."
                )

            properties.append(
                ExistingProvisioningProperty(
                    id_short=property_id_short,
                    value_type=value_type,
                )
            )

        return ExistingOperationalStateStructure(
            submodel_id_short=(
                submodel_id_short
            ),
            phase_collection_id_short=(
                phase_collection_id_short
            ),
            properties=tuple(
                properties
            ),
        )

    # ======================================================================
    # Creation payload
    # ======================================================================

    def _build_submodel_body(
        self,
        identity: BaSyxPhaseResourceIdentity,
    ) -> dict[str, Any]:
        """
        Build the canonical OperationalState structure.

        Runtime Phase values are deliberately omitted.

        The first durable Phase Event and AASPhaseProjector own runtime
        values. Provisioning owns structure only.
        """
        properties = [
            self._build_property_body(
                id_short=item.id_short,
                value_type=item.value_type,
            )
            for item in self._spec.required_properties
        ]

        return {
            "id": (
                identity
                .operational_state_submodel_id
            ),
            "idShort": (
                self._spec
                .submodel_id_short
            ),
            "kind": "Instance",
            "modelType": "Submodel",
            "submodelElements": [
                {
                    "idShort": (
                        self._spec
                        .phase_collection_id_short
                    ),
                    "modelType": (
                        "SubmodelElementCollection"
                    ),
                    "value": properties,
                }
            ],
        }

    @staticmethod
    def _build_property_body(
        *,
        id_short: str,
        value_type: str,
    ) -> dict[str, Any]:
        """
        Build one structural Property without inventing a runtime value.
        """
        return {
            "idShort": id_short,
            "modelType": "Property",
            "valueType": value_type,
        }

    # ======================================================================
    # URL construction
    # ======================================================================

    def _submodel_collection_url(
        self,
    ) -> str:
        return (
            f"{self._base_url}"
            "/submodels"
        )

    def _submodel_url(
        self,
        identity: BaSyxPhaseResourceIdentity,
    ) -> str:
        encoded = encode_identifier_base64url(
            identity.operational_state_submodel_id
        )

        return (
            f"{self._base_url}"
            f"/submodels/{encoded}"
        )

    # ======================================================================
    # HTTP classification
    # ======================================================================

    @staticmethod
    def _validate_http_response(
        response: Any,
    ) -> str | None:
        if not isinstance(
            response,
            BaSyxHttpResponse,
        ):
            return (
                "HTTP client returned an invalid "
                "response object."
            )

        return None

    def _http_failure_result(
        self,
        *,
        identity: BaSyxPhaseResourceIdentity,
        response: BaSyxHttpResponse,
        operation: str,
    ) -> ProvisioningResult:
        status_code = (
            response.status_code
        )

        detail = (
            f"BaSyx HTTP {status_code} while "
            f"attempting to {operation}."
        )

        if (
            status_code
            in RETRYABLE_STATUS_CODES
            or 500 <= status_code < 600
        ):
            return self._result(
                identity=identity,
                status=(
                    ProvisioningStatus
                    .RETRYABLE_FAILURE
                ),
                detail=detail,
            )

        return self._result(
            identity=identity,
            status=(
                ProvisioningStatus
                .PERMANENT_FAILURE
            ),
            detail=detail,
        )

    # ======================================================================
    # Result construction
    # ======================================================================

    @staticmethod
    def _result(
        *,
        identity: BaSyxPhaseResourceIdentity,
        status: ProvisioningStatus,
        detail: str,
    ) -> ProvisioningResult:
        return ProvisioningResult(
            plant_id=identity.plant_id,
            equipment_id=(
                identity.equipment_id
            ),
            submodel_id=(
                identity
                .operational_state_submodel_id
            ),
            status=status,
            detail=detail,
        )

    @staticmethod
    def _result_without_identity(
        *,
        plant_id: str,
        equipment_id: str,
        status: ProvisioningStatus,
        detail: str,
    ) -> ProvisioningResult:
        return ProvisioningResult(
            plant_id=plant_id,
            equipment_id=equipment_id,
            submodel_id=(
                "urn:factory-ax-lab:"
                "submodel:"
                f"{equipment_id}:operationalstate"
            ),
            status=status,
            detail=detail,
        )

    @staticmethod
    def _fallback_result(
        *,
        plant_id: Any,
        equipment_id: Any,
        status: ProvisioningStatus,
        detail: str,
    ) -> ProvisioningResult:
        safe_plant_id = (
            plant_id.strip()
            if (
                isinstance(
                    plant_id,
                    str,
                )
                and plant_id.strip()
            )
            else "INVALID-PLANT"
        )

        safe_equipment_id = (
            equipment_id.strip()
            if (
                isinstance(
                    equipment_id,
                    str,
                )
                and equipment_id.strip()
            )
            else "INVALID-EQUIPMENT"
        )

        return ProvisioningResult(
            plant_id=safe_plant_id,
            equipment_id=(
                safe_equipment_id
            ),
            submodel_id=(
                "urn:factory-ax-lab:"
                "submodel:"
                f"{safe_equipment_id}:"
                "operationalstate"
            ),
            status=status,
            detail=detail,
        )