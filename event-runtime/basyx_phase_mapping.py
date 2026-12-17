from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


# ============================================================================
# Factory AX Lab V2
# BaSyx Equipment Phase Mapping Contracts
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Define deterministic Equipment AAS/Submodel identities.
# - Define OperationalState / EquipmentPhase idShort mappings.
# - Define Phase Projection Property mappings.
#
# This module does NOT:
# - perform HTTP calls
# - read/write BaSyx
# - contain Event history
# - update Consumer checkpoints
# - decide Phase transitions
# ============================================================================


class BaSyxPhaseMappingError(ValueError):
    """
    Raised when BaSyx Phase mapping configuration is invalid.
    """


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise BaSyxPhaseMappingError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise BaSyxPhaseMappingError(
            f"{field_name} must not be empty."
        )

    return normalized


# ============================================================================
# Property Mapping
# ============================================================================


@dataclass(frozen=True, slots=True)
class AASPhasePropertyMapping:
    """
    Stable idShort mapping for EquipmentPhase projection fields.
    """

    current_phase: str = "CurrentPhase"
    previous_phase: str = "PreviousPhase"

    occurred_at: str = "PhaseOccurredAt"
    observed_at: str = "PhaseObservedAt"

    event_id: str = "PhaseEventId"
    batch_id: str = "BatchId"

    source_type: str = "PhaseSourceType"
    source_id: str = "PhaseSourceId"

    def __post_init__(
        self,
    ) -> None:
        values = {
            "current_phase": self.current_phase,
            "previous_phase": self.previous_phase,
            "occurred_at": self.occurred_at,
            "observed_at": self.observed_at,
            "event_id": self.event_id,
            "batch_id": self.batch_id,
            "source_type": self.source_type,
            "source_id": self.source_id,
        }

        normalized: dict[str, str] = {}

        for (
            field_name,
            value,
        ) in values.items():
            normalized[
                field_name
            ] = require_non_empty(
                value,
                field_name,
            )

        id_shorts = list(
            normalized.values()
        )

        if (
            len(id_shorts)
            != len(set(id_shorts))
        ):
            raise BaSyxPhaseMappingError(
                "EquipmentPhase Property idShort values "
                "must be unique."
            )

        for (
            field_name,
            value,
        ) in normalized.items():
            object.__setattr__(
                self,
                field_name,
                value,
            )

    @property
    def all_id_shorts(
        self,
    ) -> tuple[str, ...]:
        return (
            self.current_phase,
            self.previous_phase,
            self.occurred_at,
            self.observed_at,
            self.event_id,
            self.batch_id,
            self.source_type,
            self.source_id,
        )

    def as_projection_map(
        self,
    ) -> Mapping[str, str]:
        """
        Map AASPhaseProjection field name -> AAS Property idShort.
        """
        return {
            "current_phase": self.current_phase,
            "previous_phase": self.previous_phase,
            "occurred_at": self.occurred_at,
            "observed_at": self.observed_at,
            "event_id": self.event_id,
            "batch_id": self.batch_id,
            "source_type": self.source_type,
            "source_id": self.source_id,
        }


# ============================================================================
# Structural Mapping
# ============================================================================


@dataclass(frozen=True, slots=True)
class BaSyxPhaseMapping:
    """
    Structural mapping of the current Equipment Phase projection.

    Logical AAS structure:

        Equipment AAS
        └── OperationalState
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

    operational_state_id_short: str = (
        "OperationalState"
    )

    equipment_phase_id_short: str = (
        "EquipmentPhase"
    )

    properties: AASPhasePropertyMapping = (
        AASPhasePropertyMapping()
    )

    def __post_init__(
        self,
    ) -> None:
        object.__setattr__(
            self,
            "operational_state_id_short",
            require_non_empty(
                self.operational_state_id_short,
                "operational_state_id_short",
            ),
        )

        object.__setattr__(
            self,
            "equipment_phase_id_short",
            require_non_empty(
                self.equipment_phase_id_short,
                "equipment_phase_id_short",
            ),
        )

        if not isinstance(
            self.properties,
            AASPhasePropertyMapping,
        ):
            raise BaSyxPhaseMappingError(
                "properties must be "
                "AASPhasePropertyMapping."
            )

    @property
    def equipment_phase_path(
        self,
    ) -> str:
        """
        Logical idShort path within the Submodel.
        """
        return self.equipment_phase_id_short


# ============================================================================
# Deterministic Resource Identity
# ============================================================================


@dataclass(frozen=True, slots=True)
class BaSyxPhaseResourceIdentity:
    """
    Fully resolved BaSyx resource identity for one Equipment.

    These identifiers must remain stable across Collector/Consumer restarts.
    """

    plant_id: str
    equipment_id: str

    aas_id: str
    operational_state_submodel_id: str

    operational_state_id_short: str
    equipment_phase_id_short: str

    def __post_init__(
        self,
    ) -> None:
        for field_name in (
            "plant_id",
            "equipment_id",
            "aas_id",
            "operational_state_submodel_id",
            "operational_state_id_short",
            "equipment_phase_id_short",
        ):
            value = require_non_empty(
                getattr(
                    self,
                    field_name,
                ),
                field_name,
            )

            object.__setattr__(
                self,
                field_name,
                value,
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
# Deterministic Resolver
# ============================================================================


@dataclass(frozen=True, slots=True)
class BaSyxPhaseIdentityResolver:
    """
    Deterministic Factory AX Lab identifier resolver.

    Current Factory AX Lab Submodel naming convention:

        urn:factory-ax-lab:submodel:{equipment_id}:{submodel-name}

    plant_id remains part of the canonical resource context, but the
    existing BaSyx Submodel naming convention does not duplicate Plant ID
    inside each Submodel identifier.

    Display names, descriptions, or fuzzy matching are never used.
    """

    aas_id_template: str = (
        "urn:factory-ax-lab:aas:{equipment_id}"
    )

    operational_state_submodel_id_template: str = (
        "urn:factory-ax-lab:submodel:"
        "{equipment_id}:operationalstate"
    )

    mapping: BaSyxPhaseMapping = (
        BaSyxPhaseMapping()
    )

    def __post_init__(
        self,
    ) -> None:
        aas_template = require_non_empty(
            self.aas_id_template,
            "aas_id_template",
        )

        submodel_template = require_non_empty(
            self.operational_state_submodel_id_template,
            "operational_state_submodel_id_template",
        )

        # Factory AX Lab resource identifiers must always be
        # equipment-specific.
        #
        # plant_id is intentionally NOT required in the identifier
        # template because existing BaSyx resources use the established
        # factory-ax-lab Equipment naming convention.
        for (
            field_name,
            template,
        ) in (
            (
                "aas_id_template",
                aas_template,
            ),
            (
                "operational_state_submodel_id_template",
                submodel_template,
            ),
        ):
            if "{equipment_id}" not in template:
                raise BaSyxPhaseMappingError(
                    f"{field_name} must contain "
                    "{equipment_id}."
                )

        if not isinstance(
            self.mapping,
            BaSyxPhaseMapping,
        ):
            raise BaSyxPhaseMappingError(
                "mapping must be BaSyxPhaseMapping."
            )

        object.__setattr__(
            self,
            "aas_id_template",
            aas_template,
        )

        object.__setattr__(
            self,
            "operational_state_submodel_id_template",
            submodel_template,
        )

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> BaSyxPhaseResourceIdentity:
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

        format_values = {
            "plant_id": normalized_plant_id,
            "equipment_id": normalized_equipment_id,
        }

        try:
            aas_id = (
                self.aas_id_template.format(
                    **format_values
                )
            )

            submodel_id = (
                self
                .operational_state_submodel_id_template
                .format(
                    **format_values
                )
            )

        except (
            KeyError,
            ValueError,
        ) as error:
            raise BaSyxPhaseMappingError(
                "Unable to resolve BaSyx resource "
                "identifier templates."
            ) from error

        return BaSyxPhaseResourceIdentity(
            plant_id=normalized_plant_id,
            equipment_id=normalized_equipment_id,
            aas_id=aas_id,
            operational_state_submodel_id=(
                submodel_id
            ),
            operational_state_id_short=(
                self.mapping
                .operational_state_id_short
            ),
            equipment_phase_id_short=(
                self.mapping
                .equipment_phase_id_short
            ),
        )


# ============================================================================
# Default contract
# ============================================================================


DEFAULT_PHASE_PROPERTY_MAPPING = (
    AASPhasePropertyMapping()
)

DEFAULT_BASYX_PHASE_MAPPING = (
    BaSyxPhaseMapping(
        properties=(
            DEFAULT_PHASE_PROPERTY_MAPPING
        )
    )
)

DEFAULT_BASYX_PHASE_IDENTITY_RESOLVER = (
    BaSyxPhaseIdentityResolver(
        mapping=(
            DEFAULT_BASYX_PHASE_MAPPING
        )
    )
)