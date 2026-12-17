from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from basyx_phase_mapping import (
    AASPhasePropertyMapping,
    BaSyxPhaseMapping,
    DEFAULT_BASYX_PHASE_MAPPING,
)


# ============================================================================
# Factory AX Lab V2
# OperationalState Provisioning Contracts
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Define provisioning outcomes.
# - Define immutable provisioning results.
# - Define the expected OperationalState / EquipmentPhase structure.
# - Define compatibility validation for an existing structure.
#
# This module does NOT:
# - perform HTTP
# - create or update BaSyx resources
# - consume Events
# - modify Runtime State
# - modify Consumer Checkpoints
# - overwrite conflicting AAS structures
# ============================================================================


# ============================================================================
# Exceptions
# ============================================================================


class ProvisioningContractError(ValueError):
    """
    Base contract validation error.
    """


# ============================================================================
# Validation helpers
# ============================================================================


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(
        value,
        str,
    ):
        raise ProvisioningContractError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise ProvisioningContractError(
            f"{field_name} must not be empty."
        )

    return normalized


# ============================================================================
# Provisioning Status
# ============================================================================


class ProvisioningStatus(
    str,
    Enum,
):
    """
    Result of reconciling one Equipment OperationalState structure.
    """

    CREATED = "CREATED"
    NO_CHANGE = "NO_CHANGE"
    CONFLICT = "CONFLICT"

    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"

    @property
    def is_success(
        self,
    ) -> bool:
        return self in {
            ProvisioningStatus.CREATED,
            ProvisioningStatus.NO_CHANGE,
        }

    @property
    def is_failure(
        self,
    ) -> bool:
        return not self.is_success

    @property
    def is_retryable(
        self,
    ) -> bool:
        return (
            self
            == ProvisioningStatus.RETRYABLE_FAILURE
        )


# ============================================================================
# Provisioning Result
# ============================================================================


@dataclass(
    frozen=True,
    slots=True,
)
class ProvisioningResult:
    """
    Provisioning outcome for one Equipment.

    A Result describes what happened.

    It does not itself modify any AAS resource.
    """

    plant_id: str
    equipment_id: str
    submodel_id: str

    status: ProvisioningStatus

    detail: str = ""

    def __post_init__(
        self,
    ) -> None:
        for field_name in (
            "plant_id",
            "equipment_id",
            "submodel_id",
        ):
            object.__setattr__(
                self,
                field_name,
                require_non_empty(
                    getattr(
                        self,
                        field_name,
                    ),
                    field_name,
                ),
            )

        if not isinstance(
            self.status,
            ProvisioningStatus,
        ):
            raise ProvisioningContractError(
                "status must be ProvisioningStatus."
            )

        if not isinstance(
            self.detail,
            str,
        ):
            raise ProvisioningContractError(
                "detail must be a string."
            )

    @property
    def resource_key(
        self,
    ) -> tuple[str, str]:
        return (
            self.plant_id,
            self.equipment_id,
        )


# ============================================================================
# Property Specification
# ============================================================================


@dataclass(
    frozen=True,
    slots=True,
)
class ProvisioningPropertySpec:
    """
    Required Property definition inside EquipmentPhase.

    nullable means the Property itself must exist but its value may be null.
    """

    id_short: str
    value_type: str
    nullable: bool

    def __post_init__(
        self,
    ) -> None:
        object.__setattr__(
            self,
            "id_short",
            require_non_empty(
                self.id_short,
                "id_short",
            ),
        )

        object.__setattr__(
            self,
            "value_type",
            require_non_empty(
                self.value_type,
                "value_type",
            ),
        )

        if not isinstance(
            self.nullable,
            bool,
        ):
            raise ProvisioningContractError(
                "nullable must be bool."
            )


# ============================================================================
# OperationalState Provisioning Specification
# ============================================================================


@dataclass(
    frozen=True,
    slots=True,
)
class OperationalStateProvisioningSpec:
    """
    Canonical V1 AAS structure expected by the runtime Phase Projector.

    Structure:

        OperationalState
        └── EquipmentPhase
            ├── CurrentPhase
            ├── PreviousPhase
            ├── PhaseOccurredAt
            ├── PhaseObservedAt
            ├── PhaseEventId
            ├── BatchId
            ├── PhaseSourceType
            └── PhaseSourceId
    """

    submodel_id_short: str
    phase_collection_id_short: str

    required_properties: tuple[
        ProvisioningPropertySpec,
        ...,
    ]

    allow_unknown_properties: bool = True

    def __post_init__(
        self,
    ) -> None:
        object.__setattr__(
            self,
            "submodel_id_short",
            require_non_empty(
                self.submodel_id_short,
                "submodel_id_short",
            ),
        )

        object.__setattr__(
            self,
            "phase_collection_id_short",
            require_non_empty(
                self.phase_collection_id_short,
                "phase_collection_id_short",
            ),
        )

        if not isinstance(
            self.required_properties,
            tuple,
        ):
            raise ProvisioningContractError(
                "required_properties must be a tuple."
            )

        seen: set[str] = set()

        for item in self.required_properties:
            if not isinstance(
                item,
                ProvisioningPropertySpec,
            ):
                raise ProvisioningContractError(
                    "required_properties must contain only "
                    "ProvisioningPropertySpec values."
                )

            if item.id_short in seen:
                raise ProvisioningContractError(
                    "Duplicate required Property idShort: "
                    f"{item.id_short}"
                )

            seen.add(
                item.id_short
            )

        if not self.required_properties:
            raise ProvisioningContractError(
                "required_properties must not be empty."
            )

        if not isinstance(
            self.allow_unknown_properties,
            bool,
        ):
            raise ProvisioningContractError(
                "allow_unknown_properties must be bool."
            )

    @property
    def required_property_map(
        self,
    ) -> Mapping[
        str,
        ProvisioningPropertySpec,
    ]:
        return {
            item.id_short: item
            for item in self.required_properties
        }


# ============================================================================
# Existing Structure Models
# ============================================================================


@dataclass(
    frozen=True,
    slots=True,
)
class ExistingProvisioningProperty:
    """
    Structural Property information read from an existing AAS.

    Runtime values are deliberately not part of this model.
    """

    id_short: str
    value_type: str

    def __post_init__(
        self,
    ) -> None:
        object.__setattr__(
            self,
            "id_short",
            require_non_empty(
                self.id_short,
                "id_short",
            ),
        )

        object.__setattr__(
            self,
            "value_type",
            require_non_empty(
                self.value_type,
                "value_type",
            ),
        )


@dataclass(
    frozen=True,
    slots=True,
)
class ExistingOperationalStateStructure:
    """
    Structural view of an existing OperationalState Submodel.

    The Provisioner compares this model with
    OperationalStateProvisioningSpec.

    Runtime Property values are intentionally excluded to prevent
    provisioning from treating legitimate runtime data as drift.
    """

    submodel_id_short: str
    phase_collection_id_short: str

    properties: tuple[
        ExistingProvisioningProperty,
        ...,
    ]

    def __post_init__(
        self,
    ) -> None:
        object.__setattr__(
            self,
            "submodel_id_short",
            require_non_empty(
                self.submodel_id_short,
                "submodel_id_short",
            ),
        )

        object.__setattr__(
            self,
            "phase_collection_id_short",
            require_non_empty(
                self.phase_collection_id_short,
                "phase_collection_id_short",
            ),
        )

        if not isinstance(
            self.properties,
            tuple,
        ):
            raise ProvisioningContractError(
                "properties must be a tuple."
            )

        seen: set[str] = set()

        for item in self.properties:
            if not isinstance(
                item,
                ExistingProvisioningProperty,
            ):
                raise ProvisioningContractError(
                    "properties must contain only "
                    "ExistingProvisioningProperty values."
                )

            if item.id_short in seen:
                raise ProvisioningContractError(
                    "Duplicate existing Property idShort: "
                    f"{item.id_short}"
                )

            seen.add(
                item.id_short
            )

    @property
    def property_map(
        self,
    ) -> Mapping[
        str,
        ExistingProvisioningProperty,
    ]:
        return {
            item.id_short: item
            for item in self.properties
        }


# ============================================================================
# Structure Compatibility
# ============================================================================


class StructureCompatibilityStatus(
    str,
    Enum,
):
    COMPATIBLE = "COMPATIBLE"
    CONFLICT = "CONFLICT"


@dataclass(
    frozen=True,
    slots=True,
)
class StructureCompatibilityResult:
    status: StructureCompatibilityStatus

    detail: str = ""

    def __post_init__(
        self,
    ) -> None:
        if not isinstance(
            self.status,
            StructureCompatibilityStatus,
        ):
            raise ProvisioningContractError(
                "status must be StructureCompatibilityStatus."
            )

        if not isinstance(
            self.detail,
            str,
        ):
            raise ProvisioningContractError(
                "detail must be a string."
            )

    @property
    def compatible(
        self,
    ) -> bool:
        return (
            self.status
            == StructureCompatibilityStatus.COMPATIBLE
        )


# ============================================================================
# Compatibility Validation
# ============================================================================


def validate_existing_structure(
    *,
    spec: OperationalStateProvisioningSpec,
    existing: ExistingOperationalStateStructure,
) -> StructureCompatibilityResult:
    """
    Compare the existing AAS structure against the provisioning contract.

    This function is read-only and deterministic.

    Runtime Property values are never inspected or changed.
    """
    if not isinstance(
        spec,
        OperationalStateProvisioningSpec,
    ):
        raise ProvisioningContractError(
            "spec must be OperationalStateProvisioningSpec."
        )

    if not isinstance(
        existing,
        ExistingOperationalStateStructure,
    ):
        raise ProvisioningContractError(
            "existing must be ExistingOperationalStateStructure."
        )

    if (
        existing.submodel_id_short
        != spec.submodel_id_short
    ):
        return StructureCompatibilityResult(
            status=(
                StructureCompatibilityStatus.CONFLICT
            ),
            detail=(
                "OperationalState Submodel idShort mismatch: "
                f"expected={spec.submodel_id_short}, "
                f"actual={existing.submodel_id_short}."
            ),
        )

    if (
        existing.phase_collection_id_short
        != spec.phase_collection_id_short
    ):
        return StructureCompatibilityResult(
            status=(
                StructureCompatibilityStatus.CONFLICT
            ),
            detail=(
                "EquipmentPhase collection idShort mismatch: "
                f"expected={spec.phase_collection_id_short}, "
                f"actual={existing.phase_collection_id_short}."
            ),
        )

    required = (
        spec.required_property_map
    )

    actual = (
        existing.property_map
    )

    for (
        id_short,
        required_property,
    ) in required.items():
        actual_property = actual.get(
            id_short
        )

        if actual_property is None:
            return StructureCompatibilityResult(
                status=(
                    StructureCompatibilityStatus.CONFLICT
                ),
                detail=(
                    "Required EquipmentPhase Property "
                    f"is missing: {id_short}"
                ),
            )

        if (
            actual_property.value_type
            != required_property.value_type
        ):
            return StructureCompatibilityResult(
                status=(
                    StructureCompatibilityStatus.CONFLICT
                ),
                detail=(
                    f"{id_short} valueType mismatch: "
                    f"expected={required_property.value_type}, "
                    f"actual={actual_property.value_type}."
                ),
            )

    if not spec.allow_unknown_properties:
        unknown = sorted(
            set(actual)
            - set(required)
        )

        if unknown:
            return StructureCompatibilityResult(
                status=(
                    StructureCompatibilityStatus.CONFLICT
                ),
                detail=(
                    "Unknown EquipmentPhase Properties "
                    "are not allowed: "
                    + ", ".join(
                        unknown
                    )
                ),
            )

    return StructureCompatibilityResult(
        status=(
            StructureCompatibilityStatus.COMPATIBLE
        ),
        detail=(
            "Existing OperationalState structure "
            "matches the provisioning contract."
        ),
    )


# ============================================================================
# Factory
# ============================================================================


def build_default_operational_state_spec(
    mapping: BaSyxPhaseMapping = (
        DEFAULT_BASYX_PHASE_MAPPING
    ),
) -> OperationalStateProvisioningSpec:
    """
    Build the V1 provisioning specification directly from the canonical
    BaSyx Phase mapping.

    Mapping remains the single source of truth for idShort names.
    """
    if not isinstance(
        mapping,
        BaSyxPhaseMapping,
    ):
        raise ProvisioningContractError(
            "mapping must be BaSyxPhaseMapping."
        )

    properties: AASPhasePropertyMapping = (
        mapping.properties
    )

    return OperationalStateProvisioningSpec(
        submodel_id_short=(
            mapping.operational_state_id_short
        ),
        phase_collection_id_short=(
            mapping.equipment_phase_id_short
        ),
        required_properties=(
            ProvisioningPropertySpec(
                id_short=properties.current_phase,
                value_type="xs:string",
                nullable=False,
            ),
            ProvisioningPropertySpec(
                id_short=properties.previous_phase,
                value_type="xs:string",
                nullable=True,
            ),
            ProvisioningPropertySpec(
                id_short=properties.occurred_at,
                value_type="xs:dateTime",
                nullable=False,
            ),
            ProvisioningPropertySpec(
                id_short=properties.observed_at,
                value_type="xs:dateTime",
                nullable=False,
            ),
            ProvisioningPropertySpec(
                id_short=properties.event_id,
                value_type="xs:string",
                nullable=False,
            ),
            ProvisioningPropertySpec(
                id_short=properties.batch_id,
                value_type="xs:string",
                nullable=True,
            ),
            ProvisioningPropertySpec(
                id_short=properties.source_type,
                value_type="xs:string",
                nullable=False,
            ),
            ProvisioningPropertySpec(
                id_short=properties.source_id,
                value_type="xs:string",
                nullable=False,
            ),
        ),
        allow_unknown_properties=True,
    )


DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC = (
    build_default_operational_state_spec()
)