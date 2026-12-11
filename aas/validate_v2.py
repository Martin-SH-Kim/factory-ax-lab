import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).parent.parent

REGISTRY_FILE = (
    PROJECT_ROOT
    / "config"
    / "plant_registry.json"
)

AAS_FILE = (
    PROJECT_ROOT
    / "aas"
    / "generated"
    / "factory_ax_aas_environment_v2.json"
)


def load_json(
    file_path: Path,
) -> dict:
    with open(
        file_path,
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


def find_duplicates(
    values,
) -> list:
    counter = Counter(values)

    return sorted(
        value
        for value, count
        in counter.items()
        if count > 1
    )


def get_reference_target(
    reference: dict,
) -> str | None:
    keys = reference.get(
        "keys",
        [],
    )

    if not keys:
        return None

    return keys[0].get(
        "value"
    )


def walk_objects(
    value: Any,
):
    if isinstance(value, dict):
        yield value

        for child in value.values():
            yield from walk_objects(
                child
            )

    elif isinstance(value, list):
        for child in value:
            yield from walk_objects(
                child
            )


def collect_internal_semantic_ids(
    environment: dict,
) -> set:
    semantic_ids = set()

    prefix = (
        "urn:factory-ax-lab:"
        "semantic:measurement:"
    )

    for obj in walk_objects(
        environment
    ):
        semantic_reference = obj.get(
            "semanticId"
        )

        if not isinstance(
            semantic_reference,
            dict,
        ):
            continue

        for key in semantic_reference.get(
            "keys",
            [],
        ):
            value = key.get(
                "value"
            )

            if (
                isinstance(value, str)
                and value.startswith(prefix)
            ):
                semantic_ids.add(
                    value
                )

    return semantic_ids


def validate() -> list:
    errors = []

    registry = load_json(
        REGISTRY_FILE
    )

    environment = load_json(
        AAS_FILE
    )

    shells = environment.get(
        "assetAdministrationShells",
        [],
    )

    submodels = environment.get(
        "submodels",
        [],
    )

    concepts = environment.get(
        "conceptDescriptions",
        [],
    )

    # ---------------------------------
    # 1. Registry expected structure
    # ---------------------------------

    expected_aas_ids = {
        registry["plant"]["plant_id"]
    }

    expected_aas_ids.update(
        equipment["equipment_id"]
        for equipment
        in registry["equipment"]
    )

    expected_tag_ids = {
        tag["tag_id"]
        for tag in registry["tags"]
    }

    expected_measurements = {
        tag["measurement_type"]
        for tag in registry["tags"]
    }

    # ---------------------------------
    # 2. AAS count / identity
    # ---------------------------------

    actual_aas_ids = {
        shell.get("idShort")
        for shell in shells
    }

    if len(shells) != len(
        expected_aas_ids
    ):
        errors.append(
            "AAS count mismatch: "
            f"actual={len(shells)}, "
            f"expected={len(expected_aas_ids)}"
        )

    missing_aas = (
        expected_aas_ids
        - actual_aas_ids
    )

    extra_aas = (
        actual_aas_ids
        - expected_aas_ids
    )

    if missing_aas:
        errors.append(
            "Missing AAS: "
            + ", ".join(
                sorted(missing_aas)
            )
        )

    if extra_aas:
        errors.append(
            "Unexpected AAS: "
            + ", ".join(
                sorted(extra_aas)
            )
        )

    shell_ids = [
        shell.get("id")
        for shell in shells
    ]

    shell_id_duplicates = (
        find_duplicates(
            shell_ids
        )
    )

    if shell_id_duplicates:
        errors.append(
            "Duplicate AAS IDs: "
            + ", ".join(
                shell_id_duplicates
            )
        )

    shell_id_set = set(
        shell_ids
    )

    # ---------------------------------
    # 3. Submodel identities
    # ---------------------------------

    submodel_ids = [
        submodel.get("id")
        for submodel in submodels
    ]

    duplicate_submodels = (
        find_duplicates(
            submodel_ids
        )
    )

    if duplicate_submodels:
        errors.append(
            "Duplicate Submodel IDs: "
            + ", ".join(
                duplicate_submodels
            )
        )

    submodel_id_set = set(
        submodel_ids
    )

    # Expected:
    # Plant 5 +
    # Equipment 15 * 7 = 110

    expected_submodel_count = (
        5
        + len(
            registry["equipment"]
        )
        * 7
    )

    if (
        len(submodels)
        != expected_submodel_count
    ):
        errors.append(
            "Submodel count mismatch: "
            f"actual={len(submodels)}, "
            f"expected="
            f"{expected_submodel_count}"
        )

    # ---------------------------------
    # 4. Shell -> Submodel references
    # ---------------------------------

    submodel_reference_count = 0

    for shell in shells:
        for reference in shell.get(
            "submodels",
            [],
        ):
            submodel_reference_count += 1

            target = (
                get_reference_target(
                    reference
                )
            )

            if target is None:
                errors.append(
                    f"{shell.get('idShort')} "
                    "has empty Submodel reference"
                )

                continue

            if target not in submodel_id_set:
                errors.append(
                    f"{shell.get('idShort')} "
                    "references missing "
                    f"Submodel {target}"
                )

    if (
        submodel_reference_count
        != len(submodels)
    ):
        errors.append(
            "Submodel reference count "
            "mismatch: "
            f"refs="
            f"{submodel_reference_count}, "
            f"submodels={len(submodels)}"
        )

    # ---------------------------------
    # 5. Plant hierarchy references
    # ---------------------------------

    plant_id = (
        registry["plant"]["plant_id"]
    )

    plant_hierarchy = None

    for submodel in submodels:
        if (
            submodel.get("idShort")
            == "HierarchicalStructures"
            and (
                f"submodel:{plant_id}:"
                in submodel.get(
                    "id",
                    "",
                )
            )
        ):
            plant_hierarchy = submodel
            break

    if plant_hierarchy is None:
        errors.append(
            "Plant HierarchicalStructures "
            "Submodel not found"
        )

        hierarchy_equipment_targets = set()

    else:
        hierarchy_equipment_targets = set()

        for obj in walk_objects(
            plant_hierarchy
        ):
            if (
                obj.get("modelType")
                != "ReferenceElement"
            ):
                continue

            target = (
                get_reference_target(
                    obj.get(
                        "value",
                        {},
                    )
                )
            )

            if target is None:
                errors.append(
                    "Empty AAS reference "
                    "in Plant hierarchy"
                )

                continue

            hierarchy_equipment_targets.add(
                target
            )

            if target not in shell_id_set:
                errors.append(
                    "Plant hierarchy references "
                    f"missing AAS {target}"
                )

    expected_equipment_aas_ids = {
        (
            "urn:factory-ax-lab:"
            "aas:equipment:"
            f"{equipment['equipment_id']}"
        )
        for equipment
        in registry["equipment"]
    }

    missing_hierarchy_equipment = (
        expected_equipment_aas_ids
        - hierarchy_equipment_targets
    )

    extra_hierarchy_equipment = (
        hierarchy_equipment_targets
        - expected_equipment_aas_ids
    )

    if missing_hierarchy_equipment:
        errors.append(
            "Plant hierarchy missing "
            "Equipment references: "
            + ", ".join(
                sorted(
                    missing_hierarchy_equipment
                )
            )
        )

    if extra_hierarchy_equipment:
        errors.append(
            "Unexpected Plant hierarchy "
            "Equipment references: "
            + ", ".join(
                sorted(
                    extra_hierarchy_equipment
                )
            )
        )

    # ---------------------------------
    # 6. Interface Node mapping
    # ---------------------------------

    interface_tag_ids = []

    for submodel in submodels:
        if (
            submodel.get("idShort")
            != "AssetInterfacesDescription"
        ):
            continue

        for obj in walk_objects(
            submodel
        ):
            if (
                obj.get("modelType")
                == "SubmodelElementCollection"
                and (
                    obj.get("idShort")
                    in expected_tag_ids
                )
            ):
                values = obj.get(
                    "value",
                    []
                )

                has_node_id = any(
                    child.get("idShort")
                    == "NodeId"
                    for child in values
                    if isinstance(
                        child,
                        dict,
                    )
                )

                if has_node_id:
                    interface_tag_ids.append(
                        obj["idShort"]
                    )

    if len(interface_tag_ids) != len(
        registry["tags"]
    ):
        errors.append(
            "Interface node count mismatch: "
            f"actual="
            f"{len(interface_tag_ids)}, "
            f"expected="
            f"{len(registry['tags'])}"
        )

    duplicate_interface_tags = (
        find_duplicates(
            interface_tag_ids
        )
    )

    if duplicate_interface_tags:
        errors.append(
            "Duplicate Interface Tag mappings: "
            + ", ".join(
                duplicate_interface_tags
            )
        )

    missing_interface_tags = (
        expected_tag_ids
        - set(interface_tag_ids)
    )

    if missing_interface_tags:
        errors.append(
            "Missing Interface Tags: "
            + ", ".join(
                sorted(
                    missing_interface_tags
                )
            )
        )

    # ---------------------------------
    # 7. Semantic Tag mapping
    # ---------------------------------

    semantic_tag_ids = []

    for submodel in submodels:
        if (
            submodel.get("idShort")
            != "Semantics"
        ):
            continue

        for obj in walk_objects(
            submodel
        ):
            if (
                obj.get("modelType")
                == "SubmodelElementCollection"
                and (
                    obj.get("idShort")
                    in expected_tag_ids
                )
            ):
                values = obj.get(
                    "value",
                    [],
                )

                has_measurement_type = any(
                    child.get("idShort")
                    == "MeasurementType"
                    for child in values
                    if isinstance(
                        child,
                        dict,
                    )
                )

                if has_measurement_type:
                    semantic_tag_ids.append(
                        obj["idShort"]
                    )

    if len(semantic_tag_ids) != len(
        registry["tags"]
    ):
        errors.append(
            "Semantic Tag count mismatch: "
            f"actual="
            f"{len(semantic_tag_ids)}, "
            f"expected="
            f"{len(registry['tags'])}"
        )

    duplicate_semantic_tags = (
        find_duplicates(
            semantic_tag_ids
        )
    )

    if duplicate_semantic_tags:
        errors.append(
            "Duplicate Semantic mappings: "
            + ", ".join(
                duplicate_semantic_tags
            )
        )

    missing_semantic_tags = (
        expected_tag_ids
        - set(semantic_tag_ids)
    )

    if missing_semantic_tags:
        errors.append(
            "Missing Semantic Tags: "
            + ", ".join(
                sorted(
                    missing_semantic_tags
                )
            )
        )

    # ---------------------------------
    # 8. ConceptDescriptions
    # ---------------------------------

    concept_ids = [
        concept.get("id")
        for concept in concepts
    ]

    duplicate_concepts = (
        find_duplicates(
            concept_ids
        )
    )

    if duplicate_concepts:
        errors.append(
            "Duplicate ConceptDescription IDs: "
            + ", ".join(
                duplicate_concepts
            )
        )

    expected_concept_count = len(
        expected_measurements
    )

    if (
        len(concepts)
        != expected_concept_count
    ):
        errors.append(
            "ConceptDescription count "
            "mismatch: "
            f"actual={len(concepts)}, "
            f"expected="
            f"{expected_concept_count}"
        )

    concept_id_set = set(
        concept_ids
    )

    internal_semantic_ids = (
        collect_internal_semantic_ids(
            environment
        )
    )

    missing_concepts = (
        internal_semantic_ids
        - concept_id_set
    )

    if missing_concepts:
        errors.append(
            "Missing ConceptDescriptions "
            "for semantic references: "
            + ", ".join(
                sorted(
                    missing_concepts
                )
            )
        )

    # ---------------------------------
    # 9. Equipment-specific ownership
    # ---------------------------------

    equipment_tag_counts = Counter(
        tag["equipment_id"]
        for tag in registry["tags"]
    )

    aas_by_id_short = {
        shell["idShort"]: shell
        for shell in shells
    }

    submodel_by_id = {
        submodel["id"]: submodel
        for submodel in submodels
    }

    for equipment in registry[
        "equipment"
    ]:
        equipment_id = equipment[
            "equipment_id"
        ]

        shell = aas_by_id_short.get(
            equipment_id
        )

        if shell is None:
            continue

        referenced_submodels = []

        for reference in shell.get(
            "submodels",
            [],
        ):
            target = (
                get_reference_target(
                    reference
                )
            )

            if (
                target is not None
                and target
                in submodel_by_id
            ):
                referenced_submodels.append(
                    submodel_by_id[
                        target
                    ]
                )

        submodel_names = {
            submodel["idShort"]
            for submodel
            in referenced_submodels
        }

        expected_names = {
            "Identification",
            "ProcessContext",
            "TechnicalData",
            "AssetInterfacesDescription",
            "Semantics",
            "DataQualitySummary",
            "ConditionMonitoring",
        }

        missing_names = (
            expected_names
            - submodel_names
        )

        if missing_names:
            errors.append(
                f"{equipment_id} missing "
                "Submodels: "
                + ", ".join(
                    sorted(
                        missing_names
                    )
                )
            )

        expected_tag_count = (
            equipment_tag_counts[
                equipment_id
            ]
        )

        interface_count = 0
        semantics_count = 0

        for submodel in (
            referenced_submodels
        ):
            if (
                submodel["idShort"]
                == "AssetInterfacesDescription"
            ):
                for obj in walk_objects(
                    submodel
                ):
                    if (
                        obj.get("modelType")
                        == (
                            "SubmodelElementCollection"
                        )
                        and (
                            obj.get("idShort")
                            in expected_tag_ids
                        )
                    ):
                        values = obj.get(
                            "value",
                            [],
                        )

                        if any(
                            child.get("idShort")
                            == "NodeId"
                            for child in values
                            if isinstance(
                                child,
                                dict,
                            )
                        ):
                            interface_count += 1

            if (
                submodel["idShort"]
                == "Semantics"
            ):
                for obj in walk_objects(
                    submodel
                ):
                    if (
                        obj.get("modelType")
                        == (
                            "SubmodelElementCollection"
                        )
                        and (
                            obj.get("idShort")
                            in expected_tag_ids
                        )
                    ):
                        values = obj.get(
                            "value",
                            [],
                        )

                        if any(
                            child.get("idShort")
                            == "MeasurementType"
                            for child in values
                            if isinstance(
                                child,
                                dict,
                            )
                        ):
                            semantics_count += 1

        if (
            interface_count
            != expected_tag_count
        ):
            errors.append(
                f"{equipment_id} Interface "
                "mapping mismatch: "
                f"actual={interface_count}, "
                f"expected="
                f"{expected_tag_count}"
            )

        if (
            semantics_count
            != expected_tag_count
        ):
            errors.append(
                f"{equipment_id} Semantic "
                "mapping mismatch: "
                f"actual={semantics_count}, "
                f"expected="
                f"{expected_tag_count}"
            )

    # ---------------------------------
    # Report values
    # ---------------------------------

    print(
        "=== Factory AX Lab V2 "
        "AAS Validator ==="
    )

    print(
        f"AAS_COUNT              = "
        f"{len(shells)}"
    )

    print(
        f"SUBMODEL_COUNT         = "
        f"{len(submodels)}"
    )

    print(
        f"SUBMODEL_REFS          = "
        f"{submodel_reference_count}"
    )

    print(
        f"HIERARCHY_EQUIPMENT    = "
        f"{len(hierarchy_equipment_targets)}"
    )

    print(
        f"INTERFACE_TAGS         = "
        f"{len(interface_tag_ids)}"
    )

    print(
        f"SEMANTIC_TAGS          = "
        f"{len(semantic_tag_ids)}"
    )

    print(
        f"CONCEPT_DESCRIPTIONS   = "
        f"{len(concepts)}"
    )

    print(
        f"INTERNAL_SEMANTIC_IDS  = "
        f"{len(internal_semantic_ids)}"
    )

    return errors


def main() -> None:
    try:
        errors = validate()

    except Exception as error:
        print(
            "VALIDATION_STATUS       = "
            "FAILED"
        )

        print(
            f"FATAL_ERROR             = "
            f"{type(error).__name__}: "
            f"{error}"
        )

        sys.exit(1)

    if errors:
        print(
            "VALIDATION_STATUS       = "
            "FAILED"
        )

        print(
            f"ERROR_COUNT             = "
            f"{len(errors)}"
        )

        for index, error in enumerate(
            errors,
            start=1,
        ):
            print(
                f"ERROR_{index:03d}              = "
                f"{error}"
            )

        sys.exit(1)

    print(
        "ERROR_COUNT             = 0"
    )

    print(
        "VALIDATION_STATUS       = OK"
    )


if __name__ == "__main__":
    main()