from __future__ import annotations

import sys
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from aas_provisioning_contracts import (
    DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC,
    ExistingOperationalStateStructure,
    ExistingProvisioningProperty,
    OperationalStateProvisioningSpec,
    ProvisioningContractError,
    ProvisioningPropertySpec,
    ProvisioningResult,
    ProvisioningStatus,
    StructureCompatibilityStatus,
    build_default_operational_state_spec,
    validate_existing_structure,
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
# Builders
# ============================================================================


def build_existing_structure(
    *,
    submodel_id_short: str = "OperationalState",
    phase_collection_id_short: str = "EquipmentPhase",
    include_unknown: bool = False,
) -> ExistingOperationalStateStructure:
    properties = [
        ExistingProvisioningProperty(
            id_short="CurrentPhase",
            value_type="xs:string",
        ),
        ExistingProvisioningProperty(
            id_short="PreviousPhase",
            value_type="xs:string",
        ),
        ExistingProvisioningProperty(
            id_short="PhaseOccurredAt",
            value_type="xs:dateTime",
        ),
        ExistingProvisioningProperty(
            id_short="PhaseObservedAt",
            value_type="xs:dateTime",
        ),
        ExistingProvisioningProperty(
            id_short="PhaseEventId",
            value_type="xs:string",
        ),
        ExistingProvisioningProperty(
            id_short="BatchId",
            value_type="xs:string",
        ),
        ExistingProvisioningProperty(
            id_short="PhaseSourceType",
            value_type="xs:string",
        ),
        ExistingProvisioningProperty(
            id_short="PhaseSourceId",
            value_type="xs:string",
        ),
    ]

    if include_unknown:
        properties.append(
            ExistingProvisioningProperty(
                id_short="FutureExtension",
                value_type="xs:string",
            )
        )

    return ExistingOperationalStateStructure(
        submodel_id_short=submodel_id_short,
        phase_collection_id_short=(
            phase_collection_id_short
        ),
        properties=tuple(
            properties
        ),
    )


# ============================================================================
# TEST 1
# ProvisioningStatus semantics
# ============================================================================


def test_provisioning_status_semantics() -> None:
    print()
    print(
        "--- TEST 1: ProvisioningStatus semantics ---"
    )

    assert_true(
        ProvisioningStatus.CREATED.is_success,
        "CREATED belongs to success family.",
    )

    assert_true(
        ProvisioningStatus.NO_CHANGE.is_success,
        "NO_CHANGE belongs to success family.",
    )

    assert_true(
        ProvisioningStatus.CONFLICT.is_failure,
        "CONFLICT belongs to failure family.",
    )

    assert_true(
        ProvisioningStatus.RETRYABLE_FAILURE.is_failure,
        "RETRYABLE_FAILURE belongs to failure family.",
    )

    assert_true(
        ProvisioningStatus.PERMANENT_FAILURE.is_failure,
        "PERMANENT_FAILURE belongs to failure family.",
    )

    assert_true(
        ProvisioningStatus.RETRYABLE_FAILURE.is_retryable,
        "RETRYABLE_FAILURE is retryable.",
    )

    assert_equal(
        ProvisioningStatus.PERMANENT_FAILURE.is_retryable,
        False,
        "PERMANENT_FAILURE is not retryable.",
    )


# ============================================================================
# TEST 2
# ProvisioningResult
# ============================================================================


def test_provisioning_result() -> None:
    print()
    print(
        "--- TEST 2: ProvisioningResult ---"
    )

    result = ProvisioningResult(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
        submodel_id=(
            "urn:factory-ax-lab:"
            "submodel:EQ-101:operationalstate"
        ),
        status=ProvisioningStatus.CREATED,
        detail="OperationalState created.",
    )

    assert_equal(
        result.resource_key,
        (
            "PLANT-001",
            "EQ-101",
        ),
        "Provisioning Result retains canonical resource context.",
    )

    assert_equal(
        result.status,
        ProvisioningStatus.CREATED,
        "Provisioning Result preserves status.",
    )


# ============================================================================
# TEST 3
# Default specification
# ============================================================================


def test_default_specification() -> None:
    print()
    print(
        "--- TEST 3: Default provisioning specification ---"
    )

    spec = build_default_operational_state_spec()

    assert_equal(
        spec.submodel_id_short,
        "OperationalState",
        "Default Submodel idShort is OperationalState.",
    )

    assert_equal(
        spec.phase_collection_id_short,
        "EquipmentPhase",
        "Default Phase collection is EquipmentPhase.",
    )

    assert_equal(
        len(spec.required_properties),
        8,
        "Default specification has eight required Properties.",
    )

    assert_equal(
        len(spec.required_property_map),
        8,
        "Required Property map contains eight unique entries.",
    )

    assert_equal(
        spec.allow_unknown_properties,
        True,
        "Unknown extension Properties are allowed by default.",
    )


# ============================================================================
# TEST 4
# Required Property type / nullable contract
# ============================================================================


def test_required_property_contract() -> None:
    print()
    print(
        "--- TEST 4: Required Property contract ---"
    )

    spec = (
        DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
    )

    properties = (
        spec.required_property_map
    )

    assert_equal(
        properties["CurrentPhase"].value_type,
        "xs:string",
        "CurrentPhase is xs:string.",
    )

    assert_equal(
        properties["CurrentPhase"].nullable,
        False,
        "CurrentPhase is structurally non-nullable.",
    )

    assert_equal(
        properties["PreviousPhase"].nullable,
        True,
        "PreviousPhase is nullable.",
    )

    assert_equal(
        properties["BatchId"].nullable,
        True,
        "BatchId is nullable.",
    )

    assert_equal(
        properties["PhaseOccurredAt"].value_type,
        "xs:dateTime",
        "PhaseOccurredAt is xs:dateTime.",
    )

    assert_equal(
        properties["PhaseObservedAt"].value_type,
        "xs:dateTime",
        "PhaseObservedAt is xs:dateTime.",
    )


# ============================================================================
# TEST 5
# Exact existing structure
# ============================================================================


def test_exact_structure_is_compatible() -> None:
    print()
    print(
        "--- TEST 5: Exact structure compatibility ---"
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=build_existing_structure(),
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.COMPATIBLE,
        "Exact OperationalState structure is compatible.",
    )

    assert_equal(
        result.compatible,
        True,
        "Compatible result exposes compatible=True.",
    )


# ============================================================================
# TEST 6
# Values are deliberately absent from structural validation
# ============================================================================


def test_existing_structure_contains_no_runtime_values() -> None:
    print()
    print(
        "--- TEST 6: Runtime value isolation ---"
    )

    existing = build_existing_structure()

    phase_event = (
        existing.property_map[
            "PhaseEventId"
        ]
    )

    assert_equal(
        hasattr(
            phase_event,
            "value",
        ),
        False,
        "Structural Property contains no runtime value.",
    )

    assert_equal(
        hasattr(
            phase_event,
            "event_id",
        ),
        False,
        "Structural validation contains no Event identity.",
    )


# ============================================================================
# TEST 7
# Submodel idShort conflict
# ============================================================================


def test_wrong_submodel_id_short_is_conflict() -> None:
    print()
    print(
        "--- TEST 7: Wrong Submodel idShort ---"
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=build_existing_structure(
            submodel_id_short="WrongState",
        ),
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.CONFLICT,
        "Wrong Submodel idShort is CONFLICT.",
    )

    assert_true(
        "idShort mismatch"
        in result.detail,
        "Conflict detail explains Submodel idShort mismatch.",
    )


# ============================================================================
# TEST 8
# EquipmentPhase idShort conflict
# ============================================================================


def test_wrong_phase_collection_id_short_is_conflict() -> None:
    print()
    print(
        "--- TEST 8: Wrong EquipmentPhase idShort ---"
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=build_existing_structure(
            phase_collection_id_short=(
                "WrongPhase"
            ),
        ),
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.CONFLICT,
        "Wrong EquipmentPhase idShort is CONFLICT.",
    )


# ============================================================================
# TEST 9
# Missing required Property
# ============================================================================


def test_missing_required_property_is_conflict() -> None:
    print()
    print(
        "--- TEST 9: Missing required Property ---"
    )

    existing = build_existing_structure()

    properties = tuple(
        item
        for item in existing.properties
        if item.id_short != "PhaseEventId"
    )

    incomplete = ExistingOperationalStateStructure(
        submodel_id_short=(
            existing.submodel_id_short
        ),
        phase_collection_id_short=(
            existing.phase_collection_id_short
        ),
        properties=properties,
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=incomplete,
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.CONFLICT,
        "Missing PhaseEventId is CONFLICT.",
    )

    assert_true(
        "PhaseEventId"
        in result.detail,
        "Conflict identifies missing Property.",
    )


# ============================================================================
# TEST 10
# Missing nullable Property is still conflict
# ============================================================================


def test_missing_nullable_property_is_conflict() -> None:
    print()
    print(
        "--- TEST 10: Missing nullable Property ---"
    )

    existing = build_existing_structure()

    properties = tuple(
        item
        for item in existing.properties
        if item.id_short != "PreviousPhase"
    )

    incomplete = ExistingOperationalStateStructure(
        submodel_id_short=(
            existing.submodel_id_short
        ),
        phase_collection_id_short=(
            existing.phase_collection_id_short
        ),
        properties=properties,
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=incomplete,
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.CONFLICT,
        (
            "Nullable Property must still exist "
            "structurally."
        ),
    )


# ============================================================================
# TEST 11
# Property valueType mismatch
# ============================================================================


def test_wrong_property_type_is_conflict() -> None:
    print()
    print(
        "--- TEST 11: Property type conflict ---"
    )

    existing = build_existing_structure()

    properties = []

    for item in existing.properties:
        if item.id_short == "PhaseOccurredAt":
            properties.append(
                ExistingProvisioningProperty(
                    id_short=(
                        item.id_short
                    ),
                    value_type="xs:string",
                )
            )

        else:
            properties.append(
                item
            )

    invalid = ExistingOperationalStateStructure(
        submodel_id_short=(
            existing.submodel_id_short
        ),
        phase_collection_id_short=(
            existing.phase_collection_id_short
        ),
        properties=tuple(
            properties
        ),
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=invalid,
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.CONFLICT,
        "Wrong Property valueType is CONFLICT.",
    )

    assert_true(
        "valueType mismatch"
        in result.detail,
        "Conflict detail identifies valueType mismatch.",
    )


# ============================================================================
# TEST 12
# Unknown extension Property is allowed
# ============================================================================


def test_unknown_property_is_compatible_by_default() -> None:
    print()
    print(
        "--- TEST 12: Unknown extension Property ---"
    )

    result = validate_existing_structure(
        spec=(
            DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
        ),
        existing=build_existing_structure(
            include_unknown=True
        ),
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.COMPATIBLE,
        "Unknown extra Property is compatible by default.",
    )


# ============================================================================
# TEST 13
# Unknown Property may be forbidden by explicit policy
# ============================================================================


def test_unknown_property_rejected_when_policy_disallows_it() -> None:
    print()
    print(
        "--- TEST 13: Strict unknown Property policy ---"
    )

    default = (
        DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC
    )

    strict = OperationalStateProvisioningSpec(
        submodel_id_short=(
            default.submodel_id_short
        ),
        phase_collection_id_short=(
            default.phase_collection_id_short
        ),
        required_properties=(
            default.required_properties
        ),
        allow_unknown_properties=False,
    )

    result = validate_existing_structure(
        spec=strict,
        existing=build_existing_structure(
            include_unknown=True
        ),
    )

    assert_equal(
        result.status,
        StructureCompatibilityStatus.CONFLICT,
        "Unknown Property conflicts under strict policy.",
    )

    assert_true(
        "FutureExtension"
        in result.detail,
        "Strict conflict identifies unknown Property.",
    )


# ============================================================================
# TEST 14
# Duplicate required Property is rejected at model boundary
# ============================================================================


def test_duplicate_required_property_rejected() -> None:
    print()
    print(
        "--- TEST 14: Duplicate required Property ---"
    )

    duplicate = ProvisioningPropertySpec(
        id_short="CurrentPhase",
        value_type="xs:string",
        nullable=False,
    )

    def action() -> None:
        OperationalStateProvisioningSpec(
            submodel_id_short="OperationalState",
            phase_collection_id_short="EquipmentPhase",
            required_properties=(
                duplicate,
                duplicate,
            ),
        )

    assert_raises(
        ProvisioningContractError,
        action,
        "Duplicate required Property idShort is rejected.",
    )


# ============================================================================
# TEST 15
# Duplicate existing Property is rejected at model boundary
# ============================================================================


def test_duplicate_existing_property_rejected() -> None:
    print()
    print(
        "--- TEST 15: Duplicate existing Property ---"
    )

    duplicate = ExistingProvisioningProperty(
        id_short="CurrentPhase",
        value_type="xs:string",
    )

    def action() -> None:
        ExistingOperationalStateStructure(
            submodel_id_short="OperationalState",
            phase_collection_id_short="EquipmentPhase",
            properties=(
                duplicate,
                duplicate,
            ),
        )

    assert_raises(
        ProvisioningContractError,
        action,
        "Duplicate existing Property idShort is rejected.",
    )


# ============================================================================
# TEST 16
# Empty required Property set is invalid
# ============================================================================


def test_empty_required_property_set_rejected() -> None:
    print()
    print(
        "--- TEST 16: Empty required Property set ---"
    )

    def action() -> None:
        OperationalStateProvisioningSpec(
            submodel_id_short="OperationalState",
            phase_collection_id_short="EquipmentPhase",
            required_properties=(),
        )

    assert_raises(
        ProvisioningContractError,
        action,
        "Provisioning spec requires at least one Property.",
    )


# ============================================================================
# TEST 17
# Invalid Result status is rejected
# ============================================================================


def test_invalid_provisioning_result_status_rejected() -> None:
    print()
    print(
        "--- TEST 17: Invalid ProvisioningResult status ---"
    )

    def action() -> None:
        ProvisioningResult(
            plant_id="PLANT-001",
            equipment_id="EQ-101",
            submodel_id=(
                "urn:factory-ax-lab:"
                "submodel:EQ-101:operationalstate"
            ),
            status="CREATED",
        )

    assert_raises(
        ProvisioningContractError,
        action,
        "Raw string Provisioning status is rejected.",
    )


# ============================================================================
# TEST 18
# Default exported specification remains aligned
# ============================================================================


def test_default_exported_specification() -> None:
    print()
    print(
        "--- TEST 18: Default exported specification ---"
    )

    assert_equal(
        DEFAULT_OPERATIONAL_STATE_PROVISIONING_SPEC,
        build_default_operational_state_spec(),
        "Default exported spec matches canonical factory.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "AAS Provisioning Contracts Self-Test ==="
    )

    test_provisioning_status_semantics()
    test_provisioning_result()

    test_default_specification()
    test_required_property_contract()

    test_exact_structure_is_compatible()
    test_existing_structure_contains_no_runtime_values()

    test_wrong_submodel_id_short_is_conflict()
    test_wrong_phase_collection_id_short_is_conflict()

    test_missing_required_property_is_conflict()
    test_missing_nullable_property_is_conflict()

    test_wrong_property_type_is_conflict()

    test_unknown_property_is_compatible_by_default()
    test_unknown_property_rejected_when_policy_disallows_it()

    test_duplicate_required_property_rejected()
    test_duplicate_existing_property_rejected()

    test_empty_required_property_set_rejected()

    test_invalid_provisioning_result_status_rejected()

    test_default_exported_specification()

    print()
    print(
        "=== AAS Provisioning Contract Test Summary ==="
    )

    print(
        "STATUS SEMANTICS          = PASS"
    )
    print(
        "PROVISIONING RESULT       = PASS"
    )
    print(
        "DEFAULT SPEC              = PASS"
    )
    print(
        "PROPERTY CONTRACT         = PASS"
    )
    print(
        "EXACT COMPATIBILITY       = PASS"
    )
    print(
        "RUNTIME VALUE ISOLATION   = PASS"
    )
    print(
        "SUBMODEL CONFLICT         = PASS"
    )
    print(
        "COLLECTION CONFLICT       = PASS"
    )
    print(
        "MISSING PROPERTY          = PASS"
    )
    print(
        "NULLABLE PRESENCE         = PASS"
    )
    print(
        "PROPERTY TYPE CONFLICT    = PASS"
    )
    print(
        "UNKNOWN EXTENSION         = PASS"
    )
    print(
        "STRICT UNKNOWN POLICY     = PASS"
    )
    print(
        "DUPLICATE SPEC GUARD      = PASS"
    )
    print(
        "DUPLICATE EXISTING GUARD  = PASS"
    )
    print(
        "EMPTY SPEC GUARD          = PASS"
    )
    print(
        "RESULT STATUS VALIDATION  = PASS"
    )
    print(
        "DEFAULT EXPORT            = PASS"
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