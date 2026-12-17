from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from aas_phase_projector import (
    AASPhaseProjection,
)
from basyx_phase_mapping import (
    AASPhasePropertyMapping,
    DEFAULT_PHASE_PROPERTY_MAPPING,
)


# ============================================================================
# Factory AX Lab V2
# BaSyx Equipment Phase Serialization Contract
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Serialize AASPhaseProjection into typed AAS-facing Property values.
# - Deserialize a complete EquipmentPhase value set.
# - Preserve UTC timestamps and UUID identity.
# - Preserve None for nullable values.
# - Reject incomplete or ambiguous projections.
#
# This module does NOT:
# - perform HTTP
# - know BaSyx REST endpoint paths
# - update AAS
# - update Event checkpoints
# - own Event history
# ============================================================================


XSD_STRING = "xs:string"
XSD_DATETIME = "xs:dateTime"


# ============================================================================
# Exceptions
# ============================================================================


class BaSyxPhaseSerializationError(ValueError):
    """
    Base error for Equipment Phase serialization failures.
    """


class IncompletePhaseProjectionError(
    BaSyxPhaseSerializationError
):
    """
    Required EquipmentPhase Property is missing.
    """


class DuplicatePhasePropertyError(
    BaSyxPhaseSerializationError
):
    """
    Input contains the same required idShort more than once.
    """


class InvalidPhasePropertyValueError(
    BaSyxPhaseSerializationError
):
    """
    Input Property exists but its value or valueType violates the contract.
    """


# ============================================================================
# Generic validation helpers
# ============================================================================


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise InvalidPhasePropertyValueError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise InvalidPhasePropertyValueError(
            f"{field_name} must not be empty."
        )

    return normalized


def optional_non_empty(
    value: Any,
    field_name: str,
) -> str | None:
    if value is None:
        return None

    return require_non_empty(
        value,
        field_name,
    )


def normalize_utc_datetime(
    value: datetime,
    field_name: str,
) -> datetime:
    if not isinstance(
        value,
        datetime,
    ):
        raise InvalidPhasePropertyValueError(
            f"{field_name} must be datetime."
        )

    if value.tzinfo is None:
        raise InvalidPhasePropertyValueError(
            f"{field_name} must be timezone-aware."
        )

    return value.astimezone(
        timezone.utc
    )


def to_rfc3339(
    value: datetime,
    field_name: str,
) -> str:
    normalized = normalize_utc_datetime(
        value,
        field_name,
    )

    return (
        normalized
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def parse_rfc3339(
    value: Any,
    field_name: str,
) -> datetime:
    if not isinstance(
        value,
        str,
    ):
        raise InvalidPhasePropertyValueError(
            f"{field_name} must contain an RFC 3339 string."
        )

    normalized = value.strip()

    if not normalized:
        raise InvalidPhasePropertyValueError(
            f"{field_name} must not be empty."
        )

    if normalized.endswith("Z"):
        normalized = (
            normalized[:-1]
            + "+00:00"
        )

    try:
        parsed = datetime.fromisoformat(
            normalized
        )

    except ValueError as error:
        raise InvalidPhasePropertyValueError(
            f"{field_name} must contain valid RFC 3339."
        ) from error

    if parsed.tzinfo is None:
        raise InvalidPhasePropertyValueError(
            f"{field_name} must contain timezone information."
        )

    return parsed.astimezone(
        timezone.utc
    )


def parse_uuid(
    value: Any,
    field_name: str,
) -> UUID:
    if isinstance(
        value,
        UUID,
    ):
        return value

    if not isinstance(
        value,
        str,
    ):
        raise InvalidPhasePropertyValueError(
            f"{field_name} must contain a UUID string."
        )

    try:
        return UUID(
            value
        )

    except ValueError as error:
        raise InvalidPhasePropertyValueError(
            f"{field_name} must contain a valid UUID."
        ) from error


# ============================================================================
# Serialized Property
# ============================================================================


@dataclass(frozen=True, slots=True)
class SerializedAASProperty:
    """
    Transport-neutral typed AAS Property representation.

    This is intentionally not a BaSyx HTTP JSON envelope.
    """

    id_short: str
    value_type: str
    value: str | None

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

        if (
            self.value is not None
            and not isinstance(
                self.value,
                str,
            )
        ):
            raise InvalidPhasePropertyValueError(
                "Serialized Property value must be "
                "string or None."
            )


# ============================================================================
# Serialized Value Set
# ============================================================================


@dataclass(frozen=True, slots=True)
class BaSyxPhaseValueSet:
    """
    Immutable EquipmentPhase Property value collection.

    Additional unknown Properties are permitted.

    Duplicate idShort values are forbidden because they create ambiguous
    current-state meaning.
    """

    properties: tuple[
        SerializedAASProperty,
        ...,
    ]

    def __post_init__(
        self,
    ) -> None:
        if not isinstance(
            self.properties,
            tuple,
        ):
            raise BaSyxPhaseSerializationError(
                "properties must be a tuple."
            )

        seen: set[str] = set()

        for item in self.properties:
            if not isinstance(
                item,
                SerializedAASProperty,
            ):
                raise BaSyxPhaseSerializationError(
                    "Every value-set item must be "
                    "SerializedAASProperty."
                )

            if item.id_short in seen:
                raise DuplicatePhasePropertyError(
                    "Duplicate Property idShort: "
                    f"{item.id_short}"
                )

            seen.add(
                item.id_short
            )

    def get(
        self,
        id_short: str,
    ) -> SerializedAASProperty | None:
        normalized = require_non_empty(
            id_short,
            "id_short",
        )

        for item in self.properties:
            if item.id_short == normalized:
                return item

        return None

    def require(
        self,
        id_short: str,
    ) -> SerializedAASProperty:
        item = self.get(
            id_short
        )

        if item is None:
            raise IncompletePhaseProjectionError(
                "Required EquipmentPhase Property "
                f"is missing: {id_short}"
            )

        return item

    def as_dict(
        self,
    ) -> dict[
        str,
        SerializedAASProperty,
    ]:
        return {
            item.id_short: item
            for item in self.properties
        }


# ============================================================================
# Expected value types
# ============================================================================


def expected_value_types(
    mapping: AASPhasePropertyMapping,
) -> dict[str, str]:
    """
    Return idShort -> logical AAS valueType.
    """
    return {
        mapping.current_phase: XSD_STRING,
        mapping.previous_phase: XSD_STRING,
        mapping.occurred_at: XSD_DATETIME,
        mapping.observed_at: XSD_DATETIME,
        mapping.event_id: XSD_STRING,
        mapping.batch_id: XSD_STRING,
        mapping.source_type: XSD_STRING,
        mapping.source_id: XSD_STRING,
    }


def validate_property_type(
    item: SerializedAASProperty,
    expected_type: str,
) -> None:
    if item.value_type != expected_type:
        raise InvalidPhasePropertyValueError(
            f"{item.id_short} valueType mismatch: "
            f"expected={expected_type}, "
            f"actual={item.value_type}."
        )


# ============================================================================
# Serialization
# ============================================================================


def serialize_phase_projection(
    projection: AASPhaseProjection,
    mapping: AASPhasePropertyMapping = (
        DEFAULT_PHASE_PROPERTY_MAPPING
    ),
) -> BaSyxPhaseValueSet:
    """
    Serialize one canonical AASPhaseProjection.

    Output order is deterministic.
    """
    if not isinstance(
        projection,
        AASPhaseProjection,
    ):
        raise BaSyxPhaseSerializationError(
            "projection must be AASPhaseProjection."
        )

    if not isinstance(
        mapping,
        AASPhasePropertyMapping,
    ):
        raise BaSyxPhaseSerializationError(
            "mapping must be AASPhasePropertyMapping."
        )

    occurred_at = normalize_utc_datetime(
        projection.occurred_at,
        "occurred_at",
    )

    observed_at = normalize_utc_datetime(
        projection.observed_at,
        "observed_at",
    )

    if occurred_at > observed_at:
        raise InvalidPhasePropertyValueError(
            "occurred_at must not be later than observed_at."
        )

    properties = (
        SerializedAASProperty(
            id_short=mapping.current_phase,
            value_type=XSD_STRING,
            value=require_non_empty(
                projection.current_phase,
                "current_phase",
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.previous_phase,
            value_type=XSD_STRING,
            value=optional_non_empty(
                projection.previous_phase,
                "previous_phase",
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.occurred_at,
            value_type=XSD_DATETIME,
            value=to_rfc3339(
                occurred_at,
                "occurred_at",
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.observed_at,
            value_type=XSD_DATETIME,
            value=to_rfc3339(
                observed_at,
                "observed_at",
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.event_id,
            value_type=XSD_STRING,
            value=str(
                projection.event_id
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.batch_id,
            value_type=XSD_STRING,
            value=optional_non_empty(
                projection.batch_id,
                "batch_id",
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.source_type,
            value_type=XSD_STRING,
            value=require_non_empty(
                projection.source_type,
                "source_type",
            ),
        ),
        SerializedAASProperty(
            id_short=mapping.source_id,
            value_type=XSD_STRING,
            value=require_non_empty(
                projection.source_id,
                "source_id",
            ),
        ),
    )

    return BaSyxPhaseValueSet(
        properties=properties
    )


# ============================================================================
# Deserialization helpers
# ============================================================================


def read_required_string(
    value_set: BaSyxPhaseValueSet,
    id_short: str,
    expected_type: str,
) -> str:
    item = value_set.require(
        id_short
    )

    validate_property_type(
        item,
        expected_type,
    )

    if item.value is None:
        raise InvalidPhasePropertyValueError(
            f"{id_short} must not be null."
        )

    return require_non_empty(
        item.value,
        id_short,
    )


def read_optional_string(
    value_set: BaSyxPhaseValueSet,
    id_short: str,
    expected_type: str,
) -> str | None:
    item = value_set.require(
        id_short
    )

    validate_property_type(
        item,
        expected_type,
    )

    return optional_non_empty(
        item.value,
        id_short,
    )


# ============================================================================
# Deserialization
# ============================================================================


def deserialize_phase_projection(
    *,
    plant_id: str,
    process_id: str,
    equipment_id: str,
    value_set: BaSyxPhaseValueSet,
    mapping: AASPhasePropertyMapping = (
        DEFAULT_PHASE_PROPERTY_MAPPING
    ),
) -> AASPhaseProjection:
    """
    Deserialize the complete EquipmentPhase Property set.

    Identity fields are supplied externally because the V1 current-state
    Property set deliberately does not duplicate Plant/Process/Equipment
    identity inside EquipmentPhase.
    """
    normalized_plant_id = require_non_empty(
        plant_id,
        "plant_id",
    )

    normalized_process_id = require_non_empty(
        process_id,
        "process_id",
    )

    normalized_equipment_id = require_non_empty(
        equipment_id,
        "equipment_id",
    )

    if not isinstance(
        value_set,
        BaSyxPhaseValueSet,
    ):
        raise BaSyxPhaseSerializationError(
            "value_set must be BaSyxPhaseValueSet."
        )

    if not isinstance(
        mapping,
        AASPhasePropertyMapping,
    ):
        raise BaSyxPhaseSerializationError(
            "mapping must be AASPhasePropertyMapping."
        )

    expected_types = expected_value_types(
        mapping
    )

    current_phase = read_required_string(
        value_set,
        mapping.current_phase,
        expected_types[
            mapping.current_phase
        ],
    )

    previous_phase = read_optional_string(
        value_set,
        mapping.previous_phase,
        expected_types[
            mapping.previous_phase
        ],
    )

    occurred_property = value_set.require(
        mapping.occurred_at
    )

    validate_property_type(
        occurred_property,
        expected_types[
            mapping.occurred_at
        ],
    )

    if occurred_property.value is None:
        raise InvalidPhasePropertyValueError(
            f"{mapping.occurred_at} must not be null."
        )

    occurred_at = parse_rfc3339(
        occurred_property.value,
        mapping.occurred_at,
    )

    observed_property = value_set.require(
        mapping.observed_at
    )

    validate_property_type(
        observed_property,
        expected_types[
            mapping.observed_at
        ],
    )

    if observed_property.value is None:
        raise InvalidPhasePropertyValueError(
            f"{mapping.observed_at} must not be null."
        )

    observed_at = parse_rfc3339(
        observed_property.value,
        mapping.observed_at,
    )

    if occurred_at > observed_at:
        raise InvalidPhasePropertyValueError(
            "PhaseOccurredAt must not be later "
            "than PhaseObservedAt."
        )

    event_id_value = read_required_string(
        value_set,
        mapping.event_id,
        expected_types[
            mapping.event_id
        ],
    )

    event_id = parse_uuid(
        event_id_value,
        mapping.event_id,
    )

    batch_id = read_optional_string(
        value_set,
        mapping.batch_id,
        expected_types[
            mapping.batch_id
        ],
    )

    source_type = read_required_string(
        value_set,
        mapping.source_type,
        expected_types[
            mapping.source_type
        ],
    )

    source_id = read_required_string(
        value_set,
        mapping.source_id,
        expected_types[
            mapping.source_id
        ],
    )

    return AASPhaseProjection(
        plant_id=normalized_plant_id,
        process_id=normalized_process_id,
        equipment_id=normalized_equipment_id,
        current_phase=current_phase,
        previous_phase=previous_phase,
        occurred_at=occurred_at,
        observed_at=observed_at,
        event_id=event_id,
        batch_id=batch_id,
        source_type=source_type,
        source_id=source_id,
    )