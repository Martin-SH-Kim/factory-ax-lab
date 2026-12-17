from __future__ import annotations

import sys
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from basyx_phase_mapping import (
    AASPhasePropertyMapping,
    BaSyxPhaseIdentityResolver,
    BaSyxPhaseMapping,
    BaSyxPhaseMappingError,
    BaSyxPhaseResourceIdentity,
    DEFAULT_BASYX_PHASE_IDENTITY_RESOLVER,
    DEFAULT_BASYX_PHASE_MAPPING,
    DEFAULT_PHASE_PROPERTY_MAPPING,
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
# TEST 1
# Default Property mapping
# ============================================================================


def test_default_property_mapping() -> None:
    print()
    print(
        "--- TEST 1: Default Property mapping ---"
    )

    mapping = AASPhasePropertyMapping()

    assert_equal(
        mapping.current_phase,
        "CurrentPhase",
        "current_phase maps to CurrentPhase.",
    )

    assert_equal(
        mapping.previous_phase,
        "PreviousPhase",
        "previous_phase maps to PreviousPhase.",
    )

    assert_equal(
        mapping.occurred_at,
        "PhaseOccurredAt",
        "occurred_at maps to PhaseOccurredAt.",
    )

    assert_equal(
        mapping.observed_at,
        "PhaseObservedAt",
        "observed_at maps to PhaseObservedAt.",
    )

    assert_equal(
        mapping.event_id,
        "PhaseEventId",
        "event_id maps to PhaseEventId.",
    )

    assert_equal(
        mapping.batch_id,
        "BatchId",
        "batch_id maps to BatchId.",
    )

    assert_equal(
        mapping.source_type,
        "PhaseSourceType",
        "source_type maps to PhaseSourceType.",
    )

    assert_equal(
        mapping.source_id,
        "PhaseSourceId",
        "source_id maps to PhaseSourceId.",
    )

    assert_equal(
        len(mapping.all_id_shorts),
        8,
        "Default mapping contains exactly eight idShort values.",
    )

    assert_equal(
        len(set(mapping.all_id_shorts)),
        8,
        "Default idShort values are unique.",
    )


# ============================================================================
# TEST 2
# Projection field map
# ============================================================================


def test_projection_map() -> None:
    print()
    print(
        "--- TEST 2: Projection field map ---"
    )

    mapping = AASPhasePropertyMapping()

    projection_map = dict(
        mapping.as_projection_map()
    )

    assert_equal(
        projection_map,
        {
            "current_phase": "CurrentPhase",
            "previous_phase": "PreviousPhase",
            "occurred_at": "PhaseOccurredAt",
            "observed_at": "PhaseObservedAt",
            "event_id": "PhaseEventId",
            "batch_id": "BatchId",
            "source_type": "PhaseSourceType",
            "source_id": "PhaseSourceId",
        },
        "Projection field map is deterministic.",
    )


# ============================================================================
# TEST 3
# Duplicate Property idShort rejection
# ============================================================================


def test_duplicate_property_id_short_rejected() -> None:
    print()
    print(
        "--- TEST 3: Duplicate Property idShort ---"
    )

    def action() -> None:
        AASPhasePropertyMapping(
            current_phase="Phase",
            previous_phase="Phase",
        )

    assert_raises(
        BaSyxPhaseMappingError,
        action,
        "Duplicate Property idShort values are rejected.",
    )


# ============================================================================
# TEST 4
# Empty Property idShort rejection
# ============================================================================


def test_empty_property_id_short_rejected() -> None:
    print()
    print(
        "--- TEST 4: Empty Property idShort ---"
    )

    def action() -> None:
        AASPhasePropertyMapping(
            event_id="   ",
        )

    assert_raises(
        BaSyxPhaseMappingError,
        action,
        "Empty Property idShort is rejected.",
    )


# ============================================================================
# TEST 5
# Structural mapping
# ============================================================================


def test_structural_mapping() -> None:
    print()
    print(
        "--- TEST 5: Structural mapping ---"
    )

    mapping = BaSyxPhaseMapping()

    assert_equal(
        mapping.operational_state_id_short,
        "OperationalState",
        "OperationalState Submodel idShort is stable.",
    )

    assert_equal(
        mapping.equipment_phase_id_short,
        "EquipmentPhase",
        "EquipmentPhase collection idShort is stable.",
    )

    assert_equal(
        mapping.equipment_phase_path,
        "EquipmentPhase",
        "EquipmentPhase logical path is deterministic.",
    )

    assert_true(
        isinstance(
            mapping.properties,
            AASPhasePropertyMapping,
        ),
        "Structural mapping owns AASPhasePropertyMapping.",
    )


# ============================================================================
# TEST 6
# Resource identity
# ============================================================================


def test_resource_identity() -> None:
    print()
    print(
        "--- TEST 6: Resource identity ---"
    )

    identity = BaSyxPhaseResourceIdentity(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
        aas_id=(
            "urn:factory-ax-lab:aas:EQ-101"
        ),
        operational_state_submodel_id=(
            "urn:factory-ax-lab:"
            "submodel:EQ-101:operationalstate"
        ),
        operational_state_id_short=(
            "OperationalState"
        ),
        equipment_phase_id_short=(
            "EquipmentPhase"
        ),
    )

    assert_equal(
        identity.resource_key,
        (
            "PLANT-001",
            "EQ-101",
        ),
        "Resource context remains plant_id + equipment_id.",
    )


# ============================================================================
# TEST 7
# Factory AX Lab naming convention
# ============================================================================


def test_default_identity_resolution() -> None:
    print()
    print(
        "--- TEST 7: Default identity resolution ---"
    )

    resolver = BaSyxPhaseIdentityResolver()

    identity = resolver.resolve(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
    )

    assert_equal(
        identity.aas_id,
        "urn:factory-ax-lab:aas:EQ-101",
        "Default AAS identifier follows Factory AX Lab convention.",
    )

    assert_equal(
        identity.operational_state_submodel_id,
        (
            "urn:factory-ax-lab:"
            "submodel:EQ-101:operationalstate"
        ),
        "OperationalState Submodel follows existing Equipment convention.",
    )

    assert_equal(
        identity.operational_state_id_short,
        "OperationalState",
        "Resolved identity carries OperationalState idShort.",
    )

    assert_equal(
        identity.equipment_phase_id_short,
        "EquipmentPhase",
        "Resolved identity carries EquipmentPhase idShort.",
    )

    assert_equal(
        identity.plant_id,
        "PLANT-001",
        "Plant remains part of resource context.",
    )


# ============================================================================
# TEST 8
# Restart stability
# ============================================================================


def test_resolution_is_restart_stable() -> None:
    print()
    print(
        "--- TEST 8: Resolution stability ---"
    )

    resolver_a = BaSyxPhaseIdentityResolver()
    resolver_b = BaSyxPhaseIdentityResolver()

    first = resolver_a.resolve(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
    )

    second = resolver_b.resolve(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
    )

    assert_equal(
        first,
        second,
        "Independent resolver instances produce identical identity.",
    )

    assert_equal(
        hash(first),
        hash(second),
        "Resolved immutable identities have stable equality/hash semantics.",
    )


# ============================================================================
# TEST 9
# Equipment isolation
# ============================================================================


def test_equipment_identity_isolation() -> None:
    print()
    print(
        "--- TEST 9: Equipment identity isolation ---"
    )

    resolver = BaSyxPhaseIdentityResolver()

    eq_101 = resolver.resolve(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
    )

    eq_102 = resolver.resolve(
        plant_id="PLANT-001",
        equipment_id="EQ-102",
    )

    assert_true(
        eq_101.aas_id != eq_102.aas_id,
        "Different Equipment receives different AAS identifier.",
    )

    assert_true(
        (
            eq_101.operational_state_submodel_id
            != eq_102.operational_state_submodel_id
        ),
        "Different Equipment receives different Submodel identifier.",
    )


# ============================================================================
# TEST 10
# Plant context is not duplicated into existing BaSyx naming scheme
# ============================================================================


def test_plant_context_does_not_change_basyx_identifier() -> None:
    print()
    print(
        "--- TEST 10: Plant context / BaSyx naming ---"
    )

    resolver = BaSyxPhaseIdentityResolver()

    plant_001 = resolver.resolve(
        plant_id="PLANT-001",
        equipment_id="EQ-101",
    )

    plant_002 = resolver.resolve(
        plant_id="PLANT-002",
        equipment_id="EQ-101",
    )

    assert_equal(
        plant_001.aas_id,
        plant_002.aas_id,
        (
            "Current BaSyx convention derives AAS identity "
            "from globally unique equipment_id."
        ),
    )

    assert_equal(
        plant_001.operational_state_submodel_id,
        plant_002.operational_state_submodel_id,
        (
            "Current Submodel convention does not duplicate "
            "plant_id into the identifier."
        ),
    )

    assert_true(
        plant_001.resource_key
        != plant_002.resource_key,
        (
            "Plant remains distinct in the canonical "
            "resource context."
        ),
    )


# ============================================================================
# TEST 11
# Custom Equipment-centric templates
# ============================================================================


def test_custom_templates() -> None:
    print()
    print(
        "--- TEST 11: Custom templates ---"
    )

    resolver = BaSyxPhaseIdentityResolver(
        aas_id_template=(
            "urn:test:asset:{equipment_id}"
        ),
        operational_state_submodel_id_template=(
            "urn:test:submodel:"
            "{equipment_id}:state"
        ),
    )

    identity = resolver.resolve(
        plant_id="PLANT-X",
        equipment_id="EQ-X",
    )

    assert_equal(
        identity.aas_id,
        "urn:test:asset:EQ-X",
        "Custom equipment-centric AAS template resolves.",
    )

    assert_equal(
        identity.operational_state_submodel_id,
        "urn:test:submodel:EQ-X:state",
        "Custom equipment-centric Submodel template resolves.",
    )

    assert_equal(
        identity.plant_id,
        "PLANT-X",
        "Custom identity still retains Plant context.",
    )


# ============================================================================
# TEST 12
# equipment_id template variable is mandatory
# ============================================================================


def test_missing_equipment_template_variable_rejected() -> None:
    print()
    print(
        "--- TEST 12: Missing equipment_id template variable ---"
    )

    def invalid_aas_template() -> None:
        BaSyxPhaseIdentityResolver(
            aas_id_template=(
                "urn:test:fixed-aas"
            ),
        )

    assert_raises(
        BaSyxPhaseMappingError,
        invalid_aas_template,
        "AAS template without equipment_id is rejected.",
    )

    def invalid_submodel_template() -> None:
        BaSyxPhaseIdentityResolver(
            operational_state_submodel_id_template=(
                "urn:test:fixed-state"
            ),
        )

    assert_raises(
        BaSyxPhaseMappingError,
        invalid_submodel_template,
        "Submodel template without equipment_id is rejected.",
    )


# ============================================================================
# TEST 13
# plant_id remains optionally usable in custom templates
# ============================================================================


def test_custom_template_may_include_plant_id() -> None:
    print()
    print(
        "--- TEST 13: Optional Plant-aware custom template ---"
    )

    resolver = BaSyxPhaseIdentityResolver(
        aas_id_template=(
            "urn:test:{plant_id}:"
            "asset:{equipment_id}"
        ),
        operational_state_submodel_id_template=(
            "urn:test:{plant_id}:"
            "submodel:{equipment_id}:state"
        ),
    )

    identity = resolver.resolve(
        plant_id="PLANT-X",
        equipment_id="EQ-X",
    )

    assert_equal(
        identity.aas_id,
        "urn:test:PLANT-X:asset:EQ-X",
        "Custom template may explicitly include plant_id.",
    )

    assert_equal(
        identity.operational_state_submodel_id,
        (
            "urn:test:PLANT-X:"
            "submodel:EQ-X:state"
        ),
        "Plant-aware custom Submodel template remains supported.",
    )


# ============================================================================
# TEST 14
# Empty resolver identity rejection
# ============================================================================


def test_empty_resolver_identity_rejected() -> None:
    print()
    print(
        "--- TEST 14: Empty resolver identity ---"
    )

    resolver = BaSyxPhaseIdentityResolver()

    def empty_plant() -> None:
        resolver.resolve(
            plant_id="",
            equipment_id="EQ-101",
        )

    assert_raises(
        BaSyxPhaseMappingError,
        empty_plant,
        "Empty plant_id is rejected.",
    )

    def empty_equipment() -> None:
        resolver.resolve(
            plant_id="PLANT-001",
            equipment_id="   ",
        )

    assert_raises(
        BaSyxPhaseMappingError,
        empty_equipment,
        "Empty equipment_id is rejected.",
    )


# ============================================================================
# TEST 15
# Known Factory AX Lab Equipment example
# ============================================================================


def test_eq101_operational_state_naming() -> None:
    print()
    print(
        "--- TEST 15: EQ-101 OperationalState naming ---"
    )

    identity = (
        BaSyxPhaseIdentityResolver().resolve(
            plant_id="PLANT-001",
            equipment_id="EQ-101",
        )
    )

    assert_equal(
        identity.operational_state_submodel_id,
        (
            "urn:factory-ax-lab:"
            "submodel:EQ-101:operationalstate"
        ),
        (
            "EQ-101 OperationalState uses the established "
            "factory-ax-lab Submodel namespace."
        ),
    )


# ============================================================================
# TEST 16
# Default exported contracts stay aligned
# ============================================================================


def test_default_exported_contracts() -> None:
    print()
    print(
        "--- TEST 16: Default exported contracts ---"
    )

    assert_equal(
        DEFAULT_PHASE_PROPERTY_MAPPING,
        AASPhasePropertyMapping(),
        "Default exported Property mapping matches contract.",
    )

    assert_equal(
        DEFAULT_BASYX_PHASE_MAPPING,
        BaSyxPhaseMapping(),
        "Default exported structural mapping matches contract.",
    )

    resolved = (
        DEFAULT_BASYX_PHASE_IDENTITY_RESOLVER.resolve(
            plant_id="PLANT-001",
            equipment_id="EQ-101",
        )
    )

    expected = (
        BaSyxPhaseIdentityResolver().resolve(
            plant_id="PLANT-001",
            equipment_id="EQ-101",
        )
    )

    assert_equal(
        resolved,
        expected,
        "Default exported resolver matches current naming contract.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "BaSyx Phase Mapping Self-Test ==="
    )

    test_default_property_mapping()
    test_projection_map()

    test_duplicate_property_id_short_rejected()
    test_empty_property_id_short_rejected()

    test_structural_mapping()
    test_resource_identity()

    test_default_identity_resolution()
    test_resolution_is_restart_stable()

    test_equipment_identity_isolation()
    test_plant_context_does_not_change_basyx_identifier()

    test_custom_templates()
    test_missing_equipment_template_variable_rejected()
    test_custom_template_may_include_plant_id()

    test_empty_resolver_identity_rejected()
    test_eq101_operational_state_naming()

    test_default_exported_contracts()

    print()
    print(
        "=== BaSyx Phase Mapping Test Summary ==="
    )

    print(
        "DEFAULT PROPERTY MAPPING = PASS"
    )
    print(
        "PROJECTION FIELD MAP     = PASS"
    )
    print(
        "DUPLICATE IDSHORT GUARD  = PASS"
    )
    print(
        "EMPTY IDSHORT GUARD      = PASS"
    )
    print(
        "STRUCTURAL MAPPING       = PASS"
    )
    print(
        "RESOURCE CONTEXT         = PASS"
    )
    print(
        "FACTORY-AX-LAB NAMING    = PASS"
    )
    print(
        "RESTART STABILITY        = PASS"
    )
    print(
        "EQUIPMENT ISOLATION      = PASS"
    )
    print(
        "PLANT CONTEXT            = PASS"
    )
    print(
        "CUSTOM TEMPLATES         = PASS"
    )
    print(
        "TEMPLATE VALIDATION      = PASS"
    )
    print(
        "OPTIONAL PLANT TEMPLATE  = PASS"
    )
    print(
        "IDENTITY VALIDATION      = PASS"
    )
    print(
        "EQ-101 NAMING            = PASS"
    )
    print(
        "DEFAULT EXPORTS          = PASS"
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