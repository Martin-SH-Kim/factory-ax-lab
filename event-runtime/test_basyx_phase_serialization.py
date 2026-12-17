from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_phase_projector import (
    AASPhaseProjection,
)
from basyx_phase_mapping import (
    AASPhasePropertyMapping,
    DEFAULT_PHASE_PROPERTY_MAPPING,
)
from basyx_phase_serialization import (
    BaSyxPhaseValueSet,
    DuplicatePhasePropertyError,
    IncompletePhaseProjectionError,
    InvalidPhasePropertyValueError,
    SerializedAASProperty,
    XSD_DATETIME,
    XSD_STRING,
    deserialize_phase_projection,
    expected_value_types,
    serialize_phase_projection,
)


# ============================================================================
# Constants
# ============================================================================


PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"

EVENT_ID_INITIAL = UUID(
    "019b1f68-7f00-7000-8000-000000000001"
)

EVENT_ID_CHANGED = UUID(
    "019b1f68-7f00-7000-8000-000000000002"
)

BASE_TIME = datetime(
    2026,
    12,
    14,
    1,
    40,
    12,
    123456,
    tzinfo=timezone.utc,
)


# ============================================================================
# Assertion helpers
# ============================================================================


def assert_equal(
    actual,
    expected,
    message: str,
) -> None:
    if actual != expected:
        raise AssertionError(
            f"{message}\n"
            f"EXPECTED = {expected!r}\n"
            f"ACTUAL   = {actual!r}"
        )

    print(
        f"[PASS] {message}"
    )


def assert_true(
    condition: bool,
    message: str,
) -> None:
    if not condition:
        raise AssertionError(
            message
        )

    print(
        f"[PASS] {message}"
    )


def assert_raises(
    exception_type,
    action,
    message: str,
) -> None:
    try:
        action()

    except exception_type as error:
        print(
            f"[PASS] {message}"
        )
        print(
            f"       ERROR = {error}"
        )
        return

    raise AssertionError(
        f"{message}\n"
        f"EXPECTED EXCEPTION = "
        f"{exception_type.__name__}"
    )


# ============================================================================
# Projection builders
# ============================================================================


def build_initial_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase="HEATING",
        previous_phase=None,
        occurred_at=BASE_TIME,
        observed_at=(
            BASE_TIME
            + timedelta(milliseconds=100)
        ),
        event_id=EVENT_ID_INITIAL,
        batch_id="BATCH-001",
        source_type="OPCUA",
        source_id=(
            "ns=2;s=EquipmentContext."
            "EQ-101.OperatingPhase"
        ),
    )


def build_changed_projection() -> AASPhaseProjection:
    return AASPhaseProjection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        current_phase="FERMENTING",
        previous_phase="HEATING",
        occurred_at=(
            BASE_TIME
            + timedelta(seconds=10)
        ),
        observed_at=(
            BASE_TIME
            + timedelta(
                seconds=10,
                milliseconds=100,
            )
        ),
        event_id=EVENT_ID_CHANGED,
        batch_id="BATCH-001",
        source_type="OPCUA",
        source_id=(
            "ns=2;s=EquipmentContext."
            "EQ-101.OperatingPhase"
        ),
    )


def deserialize(
    value_set: BaSyxPhaseValueSet,
) -> AASPhaseProjection:
    return deserialize_phase_projection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        value_set=value_set,
    )


# ============================================================================
# TEST 1
# Initial projection complete round-trip.
# ============================================================================


def test_initial_projection_round_trip() -> None:
    print()
    print(
        "--- TEST 1: Initial projection round-trip ---"
    )

    original = build_initial_projection()

    value_set = serialize_phase_projection(
        original
    )

    restored = deserialize(
        value_set
    )

    assert_equal(
        restored,
        original,
        "Initial projection survives serialization round-trip.",
    )

    assert_equal(
        restored.previous_phase,
        None,
        "Initial PreviousPhase remains None.",
    )


# ============================================================================
# TEST 2
# Changed projection complete round-trip.
# ============================================================================


def test_changed_projection_round_trip() -> None:
    print()
    print(
        "--- TEST 2: Changed projection round-trip ---"
    )

    original = build_changed_projection()

    restored = deserialize(
        serialize_phase_projection(
            original
        )
    )

    assert_equal(
        restored,
        original,
        "Changed projection survives serialization round-trip.",
    )

    assert_equal(
        restored.previous_phase,
        "HEATING",
        "PreviousPhase survives round-trip.",
    )

    assert_equal(
        restored.current_phase,
        "FERMENTING",
        "CurrentPhase survives round-trip.",
    )


# ============================================================================
# TEST 3
# Nullable BatchId remains None.
# ============================================================================


def test_nullable_batch_id() -> None:
    print()
    print(
        "--- TEST 3: Nullable BatchId ---"
    )

    original = build_initial_projection()

    without_batch = AASPhaseProjection(
        plant_id=original.plant_id,
        process_id=original.process_id,
        equipment_id=original.equipment_id,
        current_phase=original.current_phase,
        previous_phase=original.previous_phase,
        occurred_at=original.occurred_at,
        observed_at=original.observed_at,
        event_id=original.event_id,
        batch_id=None,
        source_type=original.source_type,
        source_id=original.source_id,
    )

    value_set = serialize_phase_projection(
        without_batch
    )

    batch_property = value_set.require(
        DEFAULT_PHASE_PROPERTY_MAPPING.batch_id
    )

    assert_equal(
        batch_property.value,
        None,
        "BatchId serializes None as null semantic value.",
    )

    restored = deserialize(
        value_set
    )

    assert_equal(
        restored.batch_id,
        None,
        "BatchId None survives round-trip.",
    )


# ============================================================================
# TEST 4
# Deterministic eight-Property serialization.
# ============================================================================


def test_deterministic_property_set() -> None:
    print()
    print(
        "--- TEST 4: Deterministic Property set ---"
    )

    value_set = serialize_phase_projection(
        build_changed_projection()
    )

    assert_equal(
        len(value_set.properties),
        8,
        "Serialized projection contains exactly eight V1 Properties.",
    )

    assert_equal(
        tuple(
            item.id_short
            for item in value_set.properties
        ),
        DEFAULT_PHASE_PROPERTY_MAPPING.all_id_shorts,
        "Property order follows the mapping contract.",
    )


# ============================================================================
# TEST 5
# Timestamp encoding is UTC RFC 3339.
# ============================================================================


def test_timestamp_serialization() -> None:
    print()
    print(
        "--- TEST 5: UTC RFC 3339 timestamps ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    occurred = value_set.require(
        DEFAULT_PHASE_PROPERTY_MAPPING.occurred_at
    )

    observed = value_set.require(
        DEFAULT_PHASE_PROPERTY_MAPPING.observed_at
    )

    assert_equal(
        occurred.value,
        "2026-12-14T01:40:12.123456Z",
        "PhaseOccurredAt uses UTC RFC 3339.",
    )

    assert_equal(
        observed.value,
        "2026-12-14T01:40:12.223456Z",
        "PhaseObservedAt uses UTC RFC 3339.",
    )

    assert_equal(
        occurred.value_type,
        XSD_DATETIME,
        "PhaseOccurredAt uses xs:dateTime.",
    )

    assert_equal(
        observed.value_type,
        XSD_DATETIME,
        "PhaseObservedAt uses xs:dateTime.",
    )


# ============================================================================
# TEST 6
# UUID is serialized canonically.
# ============================================================================


def test_uuid_serialization() -> None:
    print()
    print(
        "--- TEST 6: UUID serialization ---"
    )

    projection = build_initial_projection()

    value_set = serialize_phase_projection(
        projection
    )

    event_property = value_set.require(
        DEFAULT_PHASE_PROPERTY_MAPPING.event_id
    )

    assert_equal(
        event_property.value,
        str(EVENT_ID_INITIAL),
        "PhaseEventId uses canonical UUID string.",
    )

    assert_equal(
        event_property.value_type,
        XSD_STRING,
        "PhaseEventId uses xs:string.",
    )


# ============================================================================
# TEST 7
# Missing required Property is rejected.
# ============================================================================


def test_missing_property_rejected() -> None:
    print()
    print(
        "--- TEST 7: Missing Property ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    filtered = tuple(
        item
        for item in value_set.properties
        if (
            item.id_short
            != DEFAULT_PHASE_PROPERTY_MAPPING.event_id
        )
    )

    incomplete = BaSyxPhaseValueSet(
        properties=filtered
    )

    def action() -> None:
        deserialize(
            incomplete
        )

    assert_raises(
        IncompletePhaseProjectionError,
        action,
        "Missing PhaseEventId is rejected.",
    )


# ============================================================================
# TEST 8
# Nullable Property itself must still exist.
# ============================================================================


def test_missing_nullable_property_rejected() -> None:
    print()
    print(
        "--- TEST 8: Missing nullable Property ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    filtered = tuple(
        item
        for item in value_set.properties
        if (
            item.id_short
            != DEFAULT_PHASE_PROPERTY_MAPPING.previous_phase
        )
    )

    incomplete = BaSyxPhaseValueSet(
        properties=filtered
    )

    def action() -> None:
        deserialize(
            incomplete
        )

    assert_raises(
        IncompletePhaseProjectionError,
        action,
        "Missing PreviousPhase Property is rejected even when nullable.",
    )


# ============================================================================
# TEST 9
# Duplicate idShort is rejected.
# ============================================================================


def test_duplicate_property_rejected() -> None:
    print()
    print(
        "--- TEST 9: Duplicate Property ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    duplicate = value_set.properties[0]

    def action() -> None:
        BaSyxPhaseValueSet(
            properties=(
                *value_set.properties,
                duplicate,
            )
        )

    assert_raises(
        DuplicatePhasePropertyError,
        action,
        "Duplicate idShort is rejected.",
    )


# ============================================================================
# TEST 10
# Wrong valueType is rejected.
# ============================================================================


def test_wrong_value_type_rejected() -> None:
    print()
    print(
        "--- TEST 10: Wrong valueType ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    changed_properties = []

    for item in value_set.properties:
        if (
            item.id_short
            == DEFAULT_PHASE_PROPERTY_MAPPING.occurred_at
        ):
            changed_properties.append(
                SerializedAASProperty(
                    id_short=item.id_short,
                    value_type=XSD_STRING,
                    value=item.value,
                )
            )
        else:
            changed_properties.append(
                item
            )

    invalid = BaSyxPhaseValueSet(
        properties=tuple(
            changed_properties
        )
    )

    def action() -> None:
        deserialize(
            invalid
        )

    assert_raises(
        InvalidPhasePropertyValueError,
        action,
        "PhaseOccurredAt with wrong valueType is rejected.",
    )


# ============================================================================
# TEST 11
# Invalid UUID is rejected.
# ============================================================================


def test_invalid_uuid_rejected() -> None:
    print()
    print(
        "--- TEST 11: Invalid UUID ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    changed_properties = []

    for item in value_set.properties:
        if (
            item.id_short
            == DEFAULT_PHASE_PROPERTY_MAPPING.event_id
        ):
            changed_properties.append(
                SerializedAASProperty(
                    id_short=item.id_short,
                    value_type=item.value_type,
                    value="not-a-uuid",
                )
            )
        else:
            changed_properties.append(
                item
            )

    invalid = BaSyxPhaseValueSet(
        properties=tuple(
            changed_properties
        )
    )

    def action() -> None:
        deserialize(
            invalid
        )

    assert_raises(
        InvalidPhasePropertyValueError,
        action,
        "Invalid PhaseEventId UUID is rejected.",
    )


# ============================================================================
# TEST 12
# Timestamp ordering is preserved during deserialize.
# ============================================================================


def test_invalid_timestamp_order_rejected() -> None:
    print()
    print(
        "--- TEST 12: Invalid timestamp order ---"
    )

    value_set = serialize_phase_projection(
        build_initial_projection()
    )

    changed_properties = []

    for item in value_set.properties:
        if (
            item.id_short
            == DEFAULT_PHASE_PROPERTY_MAPPING.occurred_at
        ):
            changed_properties.append(
                SerializedAASProperty(
                    id_short=item.id_short,
                    value_type=item.value_type,
                    value=(
                        "2026-12-14T01:40:20.000000Z"
                    ),
                )
            )

        elif (
            item.id_short
            == DEFAULT_PHASE_PROPERTY_MAPPING.observed_at
        ):
            changed_properties.append(
                SerializedAASProperty(
                    id_short=item.id_short,
                    value_type=item.value_type,
                    value=(
                        "2026-12-14T01:40:10.000000Z"
                    ),
                )
            )

        else:
            changed_properties.append(
                item
            )

    invalid = BaSyxPhaseValueSet(
        properties=tuple(
            changed_properties
        )
    )

    def action() -> None:
        deserialize(
            invalid
        )

    assert_raises(
        InvalidPhasePropertyValueError,
        action,
        "PhaseOccurredAt later than PhaseObservedAt is rejected.",
    )


# ============================================================================
# TEST 13
# Unknown additional Property is tolerated.
# ============================================================================


def test_unknown_property_is_tolerated() -> None:
    print()
    print(
        "--- TEST 13: Unknown additional Property ---"
    )

    original = build_changed_projection()

    value_set = serialize_phase_projection(
        original
    )

    extended = BaSyxPhaseValueSet(
        properties=(
            *value_set.properties,
            SerializedAASProperty(
                id_short="FutureExtension",
                value_type=XSD_STRING,
                value="future-value",
            ),
        )
    )

    restored = deserialize(
        extended
    )

    assert_equal(
        restored,
        original,
        "Unknown additional Property does not break V1 deserialization.",
    )


# ============================================================================
# TEST 14
# Custom mapping round-trip.
# ============================================================================


def test_custom_mapping_round_trip() -> None:
    print()
    print(
        "--- TEST 14: Custom mapping round-trip ---"
    )

    mapping = AASPhasePropertyMapping(
        current_phase="PhaseNow",
        previous_phase="PhaseBefore",
        occurred_at="Occurred",
        observed_at="Observed",
        event_id="EventIdentity",
        batch_id="BatchIdentity",
        source_type="SourceType",
        source_id="SourceIdentity",
    )

    original = build_changed_projection()

    value_set = serialize_phase_projection(
        original,
        mapping,
    )

    restored = deserialize_phase_projection(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        value_set=value_set,
        mapping=mapping,
    )

    assert_equal(
        restored,
        original,
        "Custom mapping preserves round-trip semantics.",
    )

    assert_true(
        value_set.get("PhaseNow") is not None,
        "Custom CurrentPhase idShort is used.",
    )

    assert_true(
        value_set.get("CurrentPhase") is None,
        "Default CurrentPhase idShort is not silently mixed in.",
    )


# ============================================================================
# TEST 15
# Expected value type map is complete.
# ============================================================================


def test_expected_value_type_contract() -> None:
    print()
    print(
        "--- TEST 15: Expected value types ---"
    )

    mapping = DEFAULT_PHASE_PROPERTY_MAPPING

    value_types = expected_value_types(
        mapping
    )

    assert_equal(
        len(value_types),
        8,
        "Value type contract contains eight V1 Properties.",
    )

    assert_equal(
        value_types[mapping.current_phase],
        XSD_STRING,
        "CurrentPhase valueType is xs:string.",
    )

    assert_equal(
        value_types[mapping.occurred_at],
        XSD_DATETIME,
        "PhaseOccurredAt valueType is xs:dateTime.",
    )

    assert_equal(
        value_types[mapping.observed_at],
        XSD_DATETIME,
        "PhaseObservedAt valueType is xs:dateTime.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "BaSyx Phase Serialization Self-Test ==="
    )

    test_initial_projection_round_trip()
    test_changed_projection_round_trip()

    test_nullable_batch_id()
    test_deterministic_property_set()

    test_timestamp_serialization()
    test_uuid_serialization()

    test_missing_property_rejected()
    test_missing_nullable_property_rejected()

    test_duplicate_property_rejected()
    test_wrong_value_type_rejected()

    test_invalid_uuid_rejected()
    test_invalid_timestamp_order_rejected()

    test_unknown_property_is_tolerated()
    test_custom_mapping_round_trip()

    test_expected_value_type_contract()

    print()
    print(
        "=== BaSyx Phase Serialization Test Summary ==="
    )

    print(
        "INITIAL ROUND-TRIP        = PASS"
    )
    print(
        "CHANGED ROUND-TRIP        = PASS"
    )
    print(
        "NULLABLE VALUES           = PASS"
    )
    print(
        "PROPERTY SET              = PASS"
    )
    print(
        "UTC RFC3339               = PASS"
    )
    print(
        "UUID SERIALIZATION        = PASS"
    )
    print(
        "MISSING PROPERTY          = PASS"
    )
    print(
        "NULLABLE PROPERTY PRESENCE= PASS"
    )
    print(
        "DUPLICATE PROPERTY        = PASS"
    )
    print(
        "VALUE TYPE VALIDATION     = PASS"
    )
    print(
        "UUID VALIDATION           = PASS"
    )
    print(
        "TIMESTAMP ORDER           = PASS"
    )
    print(
        "UNKNOWN PROPERTY          = PASS"
    )
    print(
        "CUSTOM MAPPING            = PASS"
    )
    print(
        "VALUE TYPE CONTRACT       = PASS"
    )

    print()
    print(
        "RESULT = PASS"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )