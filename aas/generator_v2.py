import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


GENERATOR_VERSION = "2.0.0"

PROJECT_ROOT = Path(__file__).parent.parent

REGISTRY_FILE = (
    PROJECT_ROOT
    / "config"
    / "plant_registry.json"
)

OUTPUT_DIR = (
    PROJECT_ROOT
    / "aas"
    / "generated"
)

OUTPUT_FILE = (
    OUTPUT_DIR
    / "factory_ax_aas_environment_v2.json"
)

MANIFEST_FILE = (
    OUTPUT_DIR
    / "generation_manifest_v2.json"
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


def write_json_atomic(
    file_path: Path,
    data: dict,
) -> None:
    file_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_file = file_path.with_suffix(
        file_path.suffix + ".tmp"
    )

    temporary_file.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    temporary_file.replace(file_path)


def load_registry() -> dict:
    return load_json(REGISTRY_FILE)


def ensure_unique(
    values,
    name: str,
) -> None:
    values = list(values)

    duplicates = [
        value
        for value, count
        in Counter(values).items()
        if count > 1
    ]

    if duplicates:
        raise ValueError(
            f"Duplicate {name}: "
            + ", ".join(sorted(duplicates))
        )


def validate_registry(
    registry: dict,
) -> None:
    required_sections = [
        "schema_version",
        "registry_id",
        "opcua",
        "plant",
        "plcs",
        "processes",
        "process_data_requirements",
        "equipment",
        "tags",
        "data_quality_policy",
    ]

    missing_sections = [
        section
        for section in required_sections
        if section not in registry
    ]

    if missing_sections:
        raise ValueError(
            "Missing registry sections: "
            + ", ".join(missing_sections)
        )

    plant = registry["plant"]

    required_plant_fields = [
        "plant_id",
        "plant_name",
        "plant_type",
        "status",
    ]

    for field_name in required_plant_fields:
        if field_name not in plant:
            raise ValueError(
                "Missing plant field: "
                f"{field_name}"
            )

    if "endpoint" not in registry["opcua"]:
        raise ValueError(
            "Missing opcua.endpoint"
        )

    if "namespace" not in registry["opcua"]:
        raise ValueError(
            "Missing opcua.namespace"
        )

    profiles = (
        registry[
            "data_quality_policy"
        ].get(
            "profiles",
            {},
        )
    )

    if not profiles:
        raise ValueError(
            "Data quality profiles are missing."
        )

    process_ids = [
        item["process_id"]
        for item in registry["processes"]
    ]

    plc_ids = [
        item["plc_id"]
        for item in registry["plcs"]
    ]

    equipment_ids = [
        item["equipment_id"]
        for item in registry["equipment"]
    ]

    requirement_ids = [
        item["requirement_id"]
        for item in registry[
            "process_data_requirements"
        ]
    ]

    tag_ids = [
        item["tag_id"]
        for item in registry["tags"]
    ]

    opcua_nodes = [
        item["opcua_node"]
        for item in registry["tags"]
    ]

    ensure_unique(
        process_ids,
        "process_id",
    )

    ensure_unique(
        plc_ids,
        "plc_id",
    )

    ensure_unique(
        equipment_ids,
        "equipment_id",
    )

    ensure_unique(
        requirement_ids,
        "requirement_id",
    )

    ensure_unique(
        tag_ids,
        "tag_id",
    )

    ensure_unique(
        opcua_nodes,
        "opcua_node",
    )

    process_id_set = set(process_ids)
    plc_id_set = set(plc_ids)
    equipment_id_set = set(equipment_ids)
    requirement_id_set = set(requirement_ids)

    equipment_by_id = {
        item["equipment_id"]: item
        for item in registry["equipment"]
    }

    requirement_by_id = {
        item["requirement_id"]: item
        for item in registry[
            "process_data_requirements"
        ]
    }

    errors = []

    for equipment in registry["equipment"]:
        equipment_id = equipment[
            "equipment_id"
        ]

        if (
            equipment["process_id"]
            not in process_id_set
        ):
            errors.append(
                f"{equipment_id} references "
                f"unknown process "
                f"{equipment['process_id']}"
            )

        if equipment["plc_id"] not in plc_id_set:
            errors.append(
                f"{equipment_id} references "
                f"unknown PLC "
                f"{equipment['plc_id']}"
            )

    for requirement in registry[
        "process_data_requirements"
    ]:
        requirement_id = requirement[
            "requirement_id"
        ]

        if (
            requirement["process_id"]
            not in process_id_set
        ):
            errors.append(
                f"{requirement_id} references "
                f"unknown process "
                f"{requirement['process_id']}"
            )

    for tag in registry["tags"]:
        tag_id = tag["tag_id"]

        if tag["process_id"] not in process_id_set:
            errors.append(
                f"{tag_id} references "
                f"unknown process "
                f"{tag['process_id']}"
            )

        if tag["plc_id"] not in plc_id_set:
            errors.append(
                f"{tag_id} references "
                f"unknown PLC "
                f"{tag['plc_id']}"
            )

        if (
            tag["equipment_id"]
            not in equipment_id_set
        ):
            errors.append(
                f"{tag_id} references "
                f"unknown equipment "
                f"{tag['equipment_id']}"
            )

        if (
            tag["requirement_id"]
            not in requirement_id_set
        ):
            errors.append(
                f"{tag_id} references "
                f"unknown requirement "
                f"{tag['requirement_id']}"
            )

        profile = tag.get(
            "quality_profile"
        )

        if profile not in profiles:
            errors.append(
                f"{tag_id} has invalid "
                f"quality profile {profile}"
            )

        equipment = equipment_by_id.get(
            tag["equipment_id"]
        )

        if equipment is not None:
            if (
                equipment["process_id"]
                != tag["process_id"]
            ):
                errors.append(
                    f"{tag_id} process does "
                    f"not match equipment "
                    f"{tag['equipment_id']}"
                )

            if (
                equipment["plc_id"]
                != tag["plc_id"]
            ):
                errors.append(
                    f"{tag_id} PLC does "
                    f"not match equipment "
                    f"{tag['equipment_id']}"
                )

        requirement = requirement_by_id.get(
            tag["requirement_id"]
        )

        if requirement is not None:
            if (
                requirement["process_id"]
                != tag["process_id"]
            ):
                errors.append(
                    f"{tag_id} process does "
                    f"not match requirement "
                    f"{tag['requirement_id']}"
                )

            if (
                requirement[
                    "measurement_type"
                ]
                != tag["measurement_type"]
            ):
                errors.append(
                    f"{tag_id} measurement "
                    f"does not match requirement "
                    f"{tag['requirement_id']}"
                )

    if errors:
        raise ValueError(
            "Registry validation failed:\n"
            + "\n".join(errors)
        )


def build_indexes(
    registry: dict,
) -> dict:
    process_by_id = {
        item["process_id"]: item
        for item in registry["processes"]
    }

    plc_by_id = {
        item["plc_id"]: item
        for item in registry["plcs"]
    }

    equipment_by_id = {
        item["equipment_id"]: item
        for item in registry["equipment"]
    }

    tags_by_equipment = defaultdict(list)

    for tag in registry["tags"]:
        tags_by_equipment[
            tag["equipment_id"]
        ].append(tag)

    equipment_by_process = defaultdict(list)

    for equipment in registry["equipment"]:
        equipment_by_process[
            equipment["process_id"]
        ].append(equipment)

    for equipment_list in (
        equipment_by_process.values()
    ):
        equipment_list.sort(
            key=lambda item: item[
                "equipment_id"
            ]
        )

    for tag_list in tags_by_equipment.values():
        tag_list.sort(
            key=lambda item: item["tag_id"]
        )

    return {
        "process_by_id": process_by_id,
        "plc_by_id": plc_by_id,
        "equipment_by_id": equipment_by_id,
        "tags_by_equipment": dict(
            tags_by_equipment
        ),
        "equipment_by_process": dict(
            equipment_by_process
        ),
    }


def slugify(
    value: str,
) -> str:
    slug = re.sub(
        r"[^a-zA-Z0-9]+",
        "-",
        value.strip(),
    )

    return slug.strip("-").lower()


def make_key(
    key_type: str,
    value: str,
) -> dict:
    return {
        "type": key_type,
        "value": value,
    }


def make_model_reference(
    key_type: str,
    value: str,
) -> dict:
    return {
        "type": "ModelReference",
        "keys": [
            make_key(
                key_type,
                value,
            )
        ],
    }


def make_external_reference(
    value: str,
) -> dict:
    return {
        "type": "ExternalReference",
        "keys": [
            make_key(
                "GlobalReference",
                value,
            )
        ],
    }


def make_submodel_reference(
    submodel_id: str,
) -> dict:
    return make_model_reference(
        "Submodel",
        submodel_id,
    )


def make_aas_reference(
    aas_id: str,
) -> dict:
    return make_model_reference(
        "AssetAdministrationShell",
        aas_id,
    )


def make_semantic_reference(
    semantic_id: str,
) -> dict:
    return make_external_reference(
        semantic_id
    )


def make_property(
    id_short: str,
    value: Any,
    value_type: str = "xs:string",
    semantic_id: str | None = None,
) -> dict:
    prop = {
        "modelType": "Property",
        "idShort": id_short,
        "valueType": value_type,
        "value": (
            ""
            if value is None
            else str(value)
        ),
    }

    if semantic_id:
        prop["semanticId"] = (
            make_semantic_reference(
                semantic_id
            )
        )

    return prop


def make_collection(
    id_short: str,
    elements: list,
    semantic_id: str | None = None,
) -> dict:
    collection = {
        "modelType": (
            "SubmodelElementCollection"
        ),
        "idShort": id_short,
        "value": elements,
    }

    if semantic_id:
        collection["semanticId"] = (
            make_semantic_reference(
                semantic_id
            )
        )

    return collection


def make_reference_element(
    id_short: str,
    reference: dict,
) -> dict:
    return {
        "modelType": "ReferenceElement",
        "idShort": id_short,
        "value": reference,
    }


def make_entity(
    id_short: str,
    entity_type: str,
    statements: list,
    global_asset_id: str | None = None,
) -> dict:
    entity = {
        "modelType": "Entity",
        "idShort": id_short,
        "entityType": entity_type,
        "statements": statements,
    }

    if global_asset_id:
        entity["globalAssetId"] = (
            global_asset_id
        )

    return entity


def get_plant_aas_id(
    plant_id: str,
) -> str:
    return (
        "urn:factory-ax-lab:"
        f"aas:plant:{plant_id}"
    )


def get_equipment_aas_id(
    equipment_id: str,
) -> str:
    return (
        "urn:factory-ax-lab:"
        f"aas:equipment:{equipment_id}"
    )


def get_plant_asset_id(
    plant_id: str,
) -> str:
    return (
        "urn:factory-ax-lab:"
        f"asset:plant:{plant_id}"
    )


def get_equipment_asset_id(
    equipment_id: str,
) -> str:
    return (
        "urn:factory-ax-lab:"
        f"asset:equipment:{equipment_id}"
    )


def get_submodel_id(
    owner_id: str,
    submodel_name: str,
) -> str:
    return (
        "urn:factory-ax-lab:"
        f"submodel:{owner_id}:"
        f"{slugify(submodel_name)}"
    )


def get_measurement_semantic_id(
    measurement_type: str,
) -> str:
    return (
        "urn:factory-ax-lab:"
        "semantic:measurement:"
        f"{slugify(measurement_type)}"
    )


def make_aas(
    aas_id: str,
    id_short: str,
    global_asset_id: str,
    submodel_ids: list[str],
) -> dict:
    return {
        "modelType": (
            "AssetAdministrationShell"
        ),
        "id": aas_id,
        "idShort": id_short,
        "assetInformation": {
            "assetKind": "Instance",
            "globalAssetId": (
                global_asset_id
            ),
        },
        "submodels": [
            make_submodel_reference(
                submodel_id
            )
            for submodel_id
            in submodel_ids
        ],
    }


def make_submodel(
    submodel_id: str,
    id_short: str,
    elements: list,
    semantic_id: str | None = None,
) -> dict:
    submodel = {
        "modelType": "Submodel",
        "id": submodel_id,
        "idShort": id_short,
        "kind": "Instance",
        "submodelElements": elements,
    }

    if semantic_id:
        submodel["semanticId"] = (
            make_semantic_reference(
                semantic_id
            )
        )

    return submodel


def build_concept_descriptions(
    registry: dict,
) -> list:
    units_by_measurement = defaultdict(set)

    for tag in registry["tags"]:
        measurement_type = tag[
            "measurement_type"
        ]

        unit = tag.get("unit")

        if unit is not None:
            units_by_measurement[
                measurement_type
            ].add(str(unit))

    concept_descriptions = []

    measurement_types = sorted(
        {
            tag["measurement_type"]
            for tag in registry["tags"]
        }
    )

    for measurement_type in (
        measurement_types
    ):
        semantic_id = (
            get_measurement_semantic_id(
                measurement_type
            )
        )

        units = sorted(
            units_by_measurement.get(
                measurement_type,
                set(),
            )
        )

        preferred_name = (
            measurement_type
        )

        definition = (
            "Factory AX Lab measurement "
            f"concept for {measurement_type}"
        )

        data_specification_content = {
            "modelType": (
                "DataSpecificationIec61360"
            ),
            "preferredName": [
                {
                    "language": "en",
                    "text": preferred_name,
                }
            ],
            "definition": [
                {
                    "language": "en",
                    "text": definition,
                }
            ],
            "dataType": "STRING",
        }

        if len(units) == 1:
            data_specification_content[
                "unit"
            ] = units[0]

        concept_description = {
            "modelType": (
                "ConceptDescription"
            ),
            "id": semantic_id,
            "idShort": (
                measurement_type
            ),
            "embeddedDataSpecifications": [
                {
                    "dataSpecification": (
                        make_external_reference(
                            "https://admin-shell.io/"
                            "DataSpecificationTemplates/"
                            "DataSpecificationIEC61360/"
                            "3/0"
                        )
                    ),
                    "dataSpecificationContent": (
                        data_specification_content
                    ),
                }
            ],
        }

        concept_descriptions.append(
            concept_description
        )

    return concept_descriptions


def build_plant_identification(
    registry: dict,
) -> dict:
    plant = registry["plant"]

    submodel_id = get_submodel_id(
        plant["plant_id"],
        "Identification",
    )

    elements = [
        make_property(
            "PlantId",
            plant["plant_id"],
        ),
        make_property(
            "PlantName",
            plant["plant_name"],
        ),
        make_property(
            "PlantType",
            plant["plant_type"],
        ),
        make_property(
            "Status",
            plant["status"],
        ),
        make_property(
            "RegistryId",
            registry["registry_id"],
        ),
        make_property(
            "RegistrySchemaVersion",
            registry["schema_version"],
        ),
    ]

    return make_submodel(
        submodel_id,
        "Identification",
        elements,
    )


def build_plant_hierarchy(
    registry: dict,
    indexes: dict,
) -> dict:
    plant = registry["plant"]

    submodel_id = get_submodel_id(
        plant["plant_id"],
        "HierarchicalStructures",
    )

    process_entities = []

    processes = sorted(
        registry["processes"],
        key=lambda item: (
            item["sequence"],
            item["process_id"],
        ),
    )

    for process in processes:
        process_id = process[
            "process_id"
        ]

        equipment_list = (
            indexes[
                "equipment_by_process"
            ].get(
                process_id,
                [],
            )
        )

        equipment_references = []

        for equipment in equipment_list:
            equipment_id = equipment[
                "equipment_id"
            ]

            equipment_references.append(
                make_reference_element(
                    f"Ref_{equipment_id}",
                    make_aas_reference(
                        get_equipment_aas_id(
                            equipment_id
                        )
                    ),
                )
            )

        process_statements = [
            make_property(
                "ProcessId",
                process_id,
            ),
            make_property(
                "ProcessName",
                process["process_name"],
            ),
            make_property(
                "Sequence",
                process["sequence"],
                value_type="xs:integer",
            ),
            make_property(
                "Status",
                process["status"],
            ),
            make_collection(
                "EquipmentReferences",
                equipment_references,
            ),
        ]

        process_entities.append(
            make_entity(
                id_short=process_id,
                entity_type=(
                    "CoManagedEntity"
                ),
                statements=(
                    process_statements
                ),
            )
        )

    elements = [
        make_property(
            "PlantId",
            plant["plant_id"],
        ),
        make_collection(
            "Processes",
            process_entities,
        ),
    ]

    return make_submodel(
        submodel_id,
        "HierarchicalStructures",
        elements,
        semantic_id=(
            "https://admin-shell.io/"
            "idta/"
            "HierarchicalStructures/"
            "1/1"
        ),
    )


def build_plant_process_context(
    registry: dict,
    indexes: dict,
) -> dict:
    plant = registry["plant"]

    submodel_id = get_submodel_id(
        plant["plant_id"],
        "ProcessContext",
    )

    process_items = []

    processes = sorted(
        registry["processes"],
        key=lambda item: (
            item["sequence"],
            item["process_id"],
        ),
    )

    for process in processes:
        process_id = process[
            "process_id"
        ]

        equipment_count = len(
            indexes[
                "equipment_by_process"
            ].get(
                process_id,
                [],
            )
        )

        process_items.append(
            make_collection(
                process_id,
                [
                    make_property(
                        "ProcessId",
                        process_id,
                    ),
                    make_property(
                        "ProcessName",
                        process[
                            "process_name"
                        ],
                    ),
                    make_property(
                        "Sequence",
                        process["sequence"],
                        value_type=(
                            "xs:integer"
                        ),
                    ),
                    make_property(
                        "EquipmentCount",
                        equipment_count,
                        value_type=(
                            "xs:integer"
                        ),
                    ),
                    make_property(
                        "Status",
                        process["status"],
                    ),
                ],
            )
        )

    elements = [
        make_property(
            "PlantId",
            plant["plant_id"],
        ),
        make_property(
            "ProcessCount",
            len(registry["processes"]),
            value_type="xs:integer",
        ),
        make_collection(
            "ProcessDefinitions",
            process_items,
        ),
    ]

    return make_submodel(
        submodel_id,
        "ProcessContext",
        elements,
    )


def make_data_quality_summary_elements(
    total_tag_count: int,
) -> list:
    return [
        make_property(
            "OverallStatus",
            "UNKNOWN",
        ),
        make_property(
            "TotalTagCount",
            total_tag_count,
            value_type="xs:integer",
        ),
        make_property(
            "GoodTagCount",
            0,
            value_type="xs:integer",
        ),
        make_property(
            "StaleTagCount",
            0,
            value_type="xs:integer",
        ),
        make_property(
            "BadTagCount",
            0,
            value_type="xs:integer",
        ),
        make_property(
            "LastEvaluationTimestamp",
            "",
            value_type="xs:dateTime",
        ),
    ]


def make_condition_monitoring_elements(
) -> list:
    return [
        make_property(
            "OverallCondition",
            "UNKNOWN",
        ),
        make_property(
            "Severity",
            "INFO",
        ),
        make_property(
            "CurrentDecision",
            "NOT_EVALUATED",
        ),
        make_property(
            "ReasonCodes",
            "",
        ),
        make_property(
            "LastEvaluationTimestamp",
            "",
            value_type="xs:dateTime",
        ),
    ]


def build_plant_data_quality_summary(
    registry: dict,
) -> dict:
    plant_id = registry[
        "plant"
    ]["plant_id"]

    submodel_id = get_submodel_id(
        plant_id,
        "DataQualitySummary",
    )

    return make_submodel(
        submodel_id,
        "DataQualitySummary",
        make_data_quality_summary_elements(
            len(registry["tags"])
        ),
    )


def build_plant_condition_monitoring(
    registry: dict,
) -> dict:
    plant_id = registry[
        "plant"
    ]["plant_id"]

    submodel_id = get_submodel_id(
        plant_id,
        "ConditionMonitoring",
    )

    return make_submodel(
        submodel_id,
        "ConditionMonitoring",
        make_condition_monitoring_elements(),
    )


def build_plant_aas(
    registry: dict,
    indexes: dict,
) -> tuple[dict, list]:
    plant = registry["plant"]
    plant_id = plant["plant_id"]

    submodels = [
        build_plant_identification(
            registry
        ),
        build_plant_hierarchy(
            registry,
            indexes,
        ),
        build_plant_process_context(
            registry,
            indexes,
        ),
        build_plant_data_quality_summary(
            registry
        ),
        build_plant_condition_monitoring(
            registry
        ),
    ]

    aas = make_aas(
        aas_id=get_plant_aas_id(
            plant_id
        ),
        id_short=plant_id,
        global_asset_id=(
            get_plant_asset_id(
                plant_id
            )
        ),
        submodel_ids=[
            item["id"]
            for item in submodels
        ],
    )

    return aas, submodels


def build_equipment_identification(
    equipment: dict,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "Identification",
    )

    elements = [
        make_property(
            "EquipmentId",
            equipment_id,
        ),
        make_property(
            "EquipmentName",
            equipment[
                "equipment_name"
            ],
        ),
        make_property(
            "EquipmentType",
            equipment[
                "equipment_type"
            ],
        ),
        make_property(
            "Status",
            equipment["status"],
        ),
    ]

    return make_submodel(
        submodel_id,
        "Identification",
        elements,
    )


def build_equipment_process_context(
    registry: dict,
    equipment: dict,
    indexes: dict,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    process = indexes[
        "process_by_id"
    ][
        equipment["process_id"]
    ]

    plc = indexes[
        "plc_by_id"
    ][
        equipment["plc_id"]
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "ProcessContext",
    )

    elements = [
        make_property(
            "PlantId",
            registry[
                "plant"
            ]["plant_id"],
        ),
        make_property(
            "ProcessId",
            process["process_id"],
        ),
        make_property(
            "ProcessName",
            process["process_name"],
        ),
        make_property(
            "PLCId",
            plc["plc_id"],
        ),
        make_property(
            "PLCName",
            plc["plc_name"],
        ),
        make_property(
            "ControlArea",
            plc["control_area"],
        ),
    ]

    return make_submodel(
        submodel_id,
        "ProcessContext",
        elements,
    )


def build_equipment_technical_data(
    equipment: dict,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "TechnicalData",
    )

    elements = [
        make_property(
            "EquipmentType",
            equipment[
                "equipment_type"
            ],
        ),
    ]

    return make_submodel(
        submodel_id,
        "TechnicalData",
        elements,
    )


def build_asset_interfaces_description(
    registry: dict,
    equipment: dict,
    tags: list,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "AssetInterfacesDescription",
    )

    node_items = []

    for tag in tags:
        node_items.append(
            make_collection(
                tag["tag_id"],
                [
                    make_property(
                        "TagId",
                        tag["tag_id"],
                    ),
                    make_property(
                        "MeasurementType",
                        tag[
                            "measurement_type"
                        ],
                        semantic_id=(
                            get_measurement_semantic_id(
                                tag[
                                    "measurement_type"
                                ]
                            )
                        ),
                    ),
                    make_property(
                        "NodeId",
                        tag["opcua_node"],
                    ),
                    make_property(
                        "TransportType",
                        tag[
                            "transport_type"
                        ],
                    ),
                    make_property(
                        "SourceType",
                        tag["source_type"],
                    ),
                ],
            )
        )

    interface = make_collection(
        "OPCUAInterface",
        [
            make_property(
                "InterfaceType",
                "OPC_UA",
            ),
            make_property(
                "Endpoint",
                registry[
                    "opcua"
                ]["endpoint"],
            ),
            make_property(
                "Namespace",
                registry[
                    "opcua"
                ]["namespace"],
            ),
            make_property(
                "PLCId",
                equipment["plc_id"],
            ),
            make_collection(
                "Nodes",
                node_items,
            ),
        ],
    )

    return make_submodel(
        submodel_id,
        "AssetInterfacesDescription",
        [interface],
        semantic_id=(
            "https://admin-shell.io/"
            "idta/"
            "AssetInterfacesDescription/"
            "1/0"
        ),
    )


def build_equipment_semantics(
    equipment: dict,
    tags: list,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "Semantics",
    )

    measurement_items = []

    for tag in tags:
        semantic_id = (
            get_measurement_semantic_id(
                tag["measurement_type"]
            )
        )

        item_elements = [
            make_property(
                "TagId",
                tag["tag_id"],
            ),
            make_property(
                "RequirementId",
                tag["requirement_id"],
            ),
            make_property(
                "MeasurementType",
                tag[
                    "measurement_type"
                ],
                semantic_id=(
                    semantic_id
                ),
            ),
            make_property(
                "Unit",
                tag.get("unit"),
            ),
            make_property(
                "SemanticId",
                semantic_id,
            ),
            make_property(
                "QualityProfile",
                tag[
                    "quality_profile"
                ],
            ),
        ]

        measurement_items.append(
            make_collection(
                tag["tag_id"],
                item_elements,
                semantic_id=semantic_id,
            )
        )

    elements = [
        make_property(
            "EquipmentId",
            equipment_id,
        ),
        make_property(
            "MeasurementCount",
            len(tags),
            value_type="xs:integer",
        ),
        make_collection(
            "Measurements",
            measurement_items,
        ),
    ]

    return make_submodel(
        submodel_id,
        "Semantics",
        elements,
    )


def build_equipment_data_quality_summary(
    equipment: dict,
    tags: list,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "DataQualitySummary",
    )

    return make_submodel(
        submodel_id,
        "DataQualitySummary",
        make_data_quality_summary_elements(
            len(tags)
        ),
    )


def build_equipment_condition_monitoring(
    equipment: dict,
) -> dict:
    equipment_id = equipment[
        "equipment_id"
    ]

    submodel_id = get_submodel_id(
        equipment_id,
        "ConditionMonitoring",
    )

    return make_submodel(
        submodel_id,
        "ConditionMonitoring",
        make_condition_monitoring_elements(),
    )


def build_equipment_aas(
    registry: dict,
    equipment: dict,
    indexes: dict,
) -> tuple[dict, list]:
    equipment_id = equipment[
        "equipment_id"
    ]

    tags = indexes[
        "tags_by_equipment"
    ].get(
        equipment_id,
        [],
    )

    submodels = [
        build_equipment_identification(
            equipment
        ),
        build_equipment_process_context(
            registry,
            equipment,
            indexes,
        ),
        build_equipment_technical_data(
            equipment
        ),
        build_asset_interfaces_description(
            registry,
            equipment,
            tags,
        ),
        build_equipment_semantics(
            equipment,
            tags,
        ),
        build_equipment_data_quality_summary(
            equipment,
            tags,
        ),
        build_equipment_condition_monitoring(
            equipment
        ),
    ]

    aas = make_aas(
        aas_id=get_equipment_aas_id(
            equipment_id
        ),
        id_short=equipment_id,
        global_asset_id=(
            get_equipment_asset_id(
                equipment_id
            )
        ),
        submodel_ids=[
            item["id"]
            for item in submodels
        ],
    )

    return aas, submodels


def build_environment(
    registry: dict,
) -> dict:
    indexes = build_indexes(
        registry
    )

    shells = []
    submodels = []

    plant_aas, plant_submodels = (
        build_plant_aas(
            registry,
            indexes,
        )
    )

    shells.append(plant_aas)

    submodels.extend(
        plant_submodels
    )

    equipment_list = sorted(
        registry["equipment"],
        key=lambda item: item[
            "equipment_id"
        ],
    )

    for equipment in equipment_list:
        equipment_aas, equipment_submodels = (
            build_equipment_aas(
                registry,
                equipment,
                indexes,
            )
        )

        shells.append(
            equipment_aas
        )

        submodels.extend(
            equipment_submodels
        )

    concept_descriptions = (
        build_concept_descriptions(
            registry
        )
    )

    return {
        "assetAdministrationShells": (
            shells
        ),
        "submodels": submodels,
        "conceptDescriptions": (
            concept_descriptions
        ),
    }


def collect_semantic_ids(
    value: Any,
) -> set:
    semantic_ids = set()

    if isinstance(value, dict):
        semantic_id = value.get(
            "semanticId"
        )

        if isinstance(
            semantic_id,
            dict,
        ):
            for key in semantic_id.get(
                "keys",
                [],
            ):
                key_value = key.get(
                    "value"
                )

                if key_value:
                    semantic_ids.add(
                        key_value
                    )

        for child in value.values():
            semantic_ids.update(
                collect_semantic_ids(
                    child
                )
            )

    elif isinstance(value, list):
        for child in value:
            semantic_ids.update(
                collect_semantic_ids(
                    child
                )
            )

    return semantic_ids


def validate_environment(
    environment: dict,
    registry: dict,
) -> dict:
    shells = environment[
        "assetAdministrationShells"
    ]

    submodels = environment[
        "submodels"
    ]

    concept_descriptions = environment[
        "conceptDescriptions"
    ]

    shell_ids = [
        item["id"]
        for item in shells
    ]

    shell_id_shorts = [
        item["idShort"]
        for item in shells
    ]

    submodel_ids = [
        item["id"]
        for item in submodels
    ]

    concept_ids = [
        item["id"]
        for item in concept_descriptions
    ]

    ensure_unique(
        shell_ids,
        "AAS id",
    )

    ensure_unique(
        shell_id_shorts,
        "AAS idShort",
    )

    ensure_unique(
        submodel_ids,
        "Submodel id",
    )

    ensure_unique(
        concept_ids,
        "ConceptDescription id",
    )

    expected_shell_count = (
        1
        + len(registry["equipment"])
    )

    if len(shells) != expected_shell_count:
        raise ValueError(
            "Unexpected AAS count: "
            f"{len(shells)} "
            f"expected {expected_shell_count}"
        )

    expected_shell_id_shorts = {
        registry[
            "plant"
        ]["plant_id"]
    }

    expected_shell_id_shorts.update(
        equipment["equipment_id"]
        for equipment
        in registry["equipment"]
    )

    actual_shell_id_shorts = set(
        shell_id_shorts
    )

    missing_shells = (
        expected_shell_id_shorts
        - actual_shell_id_shorts
    )

    extra_shells = (
        actual_shell_id_shorts
        - expected_shell_id_shorts
    )

    if missing_shells:
        raise ValueError(
            "Missing AAS: "
            + ", ".join(
                sorted(missing_shells)
            )
        )

    if extra_shells:
        raise ValueError(
            "Unexpected AAS: "
            + ", ".join(
                sorted(extra_shells)
            )
        )

    submodel_id_set = set(
        submodel_ids
    )

    broken_submodel_references = []

    total_submodel_references = 0

    for shell in shells:
        for reference in shell.get(
            "submodels",
            [],
        ):
            total_submodel_references += 1

            keys = reference.get(
                "keys",
                [],
            )

            if not keys:
                broken_submodel_references.append(
                    (
                        shell["idShort"],
                        "EMPTY_REFERENCE",
                    )
                )
                continue

            referenced_id = keys[0].get(
                "value"
            )

            if (
                referenced_id
                not in submodel_id_set
            ):
                broken_submodel_references.append(
                    (
                        shell["idShort"],
                        referenced_id,
                    )
                )

    if broken_submodel_references:
        raise ValueError(
            "Broken Submodel references: "
            + str(
                broken_submodel_references
            )
        )

    shell_id_set = set(
        shell_ids
    )

    broken_aas_references = []

    for submodel in submodels:
        if (
            submodel["idShort"]
            != "HierarchicalStructures"
        ):
            continue

        def inspect_references(
            value: Any,
        ) -> None:
            if isinstance(value, dict):
                if (
                    value.get("modelType")
                    == "ReferenceElement"
                ):
                    reference = value.get(
                        "value",
                        {},
                    )

                    keys = reference.get(
                        "keys",
                        [],
                    )

                    if keys:
                        referenced_id = (
                            keys[0].get(
                                "value"
                            )
                        )

                        if (
                            referenced_id
                            not in shell_id_set
                        ):
                            broken_aas_references.append(
                                referenced_id
                            )

                for child in value.values():
                    inspect_references(
                        child
                    )

            elif isinstance(value, list):
                for child in value:
                    inspect_references(
                        child
                    )

        inspect_references(
            submodel
        )

    if broken_aas_references:
        raise ValueError(
            "Broken AAS references: "
            + ", ".join(
                sorted(
                    set(
                        broken_aas_references
                    )
                )
            )
        )

    concept_id_set = set(
        concept_ids
    )

    semantic_ids = (
        collect_semantic_ids(
            environment
        )
    )

    internal_semantic_ids = {
        semantic_id
        for semantic_id in semantic_ids
        if semantic_id.startswith(
            "urn:factory-ax-lab:"
            "semantic:measurement:"
        )
    }

    missing_concepts = (
        internal_semantic_ids
        - concept_id_set
    )

    if missing_concepts:
        raise ValueError(
            "Missing ConceptDescriptions: "
            + ", ".join(
                sorted(
                    missing_concepts
                )
            )
        )

    expected_tag_count = len(
        registry["tags"]
    )

    interface_node_count = 0
    semantic_measurement_count = 0

    for submodel in submodels:
        if (
            submodel["idShort"]
            == "AssetInterfacesDescription"
        ):
            for element in submodel.get(
                "submodelElements",
                [],
            ):
                if (
                    element.get("idShort")
                    != "OPCUAInterface"
                ):
                    continue

                for child in element.get(
                    "value",
                    [],
                ):
                    if (
                        child.get("idShort")
                        == "Nodes"
                    ):
                        interface_node_count += len(
                            child.get(
                                "value",
                                [],
                            )
                        )

        if (
            submodel["idShort"]
            == "Semantics"
        ):
            for element in submodel.get(
                "submodelElements",
                [],
            ):
                if (
                    element.get("idShort")
                    == "Measurements"
                ):
                    semantic_measurement_count += len(
                        element.get(
                            "value",
                            [],
                        )
                    )

    if (
        interface_node_count
        != expected_tag_count
    ):
        raise ValueError(
            "Interface node mapping count "
            f"{interface_node_count} "
            f"does not match tags "
            f"{expected_tag_count}"
        )

    if (
        semantic_measurement_count
        != expected_tag_count
    ):
        raise ValueError(
            "Semantic mapping count "
            f"{semantic_measurement_count} "
            f"does not match tags "
            f"{expected_tag_count}"
        )

    return {
        "validation_status": "OK",
        "aas_count": len(shells),
        "submodel_count": (
            len(submodels)
        ),
        "submodel_reference_count": (
            total_submodel_references
        ),
        "concept_description_count": (
            len(concept_descriptions)
        ),
        "interface_node_count": (
            interface_node_count
        ),
        "semantic_measurement_count": (
            semantic_measurement_count
        ),
        "broken_submodel_reference_count": (
            len(
                broken_submodel_references
            )
        ),
        "broken_aas_reference_count": (
            len(
                broken_aas_references
            )
        ),
        "missing_concept_count": (
            len(missing_concepts)
        ),
    }


def build_manifest(
    registry: dict,
    validation_result: dict,
) -> dict:
    generated_at = datetime.now(
        timezone.utc
    ).isoformat(
        timespec="seconds"
    )

    return {
        "generator_version": (
            GENERATOR_VERSION
        ),
        "generated_at": generated_at,
        "registry_file": str(
            REGISTRY_FILE
        ),
        "registry_id": (
            registry["registry_id"]
        ),
        "registry_schema_version": (
            registry["schema_version"]
        ),
        "plant_id": (
            registry[
                "plant"
            ]["plant_id"]
        ),
        "plant_aas_count": 1,
        "equipment_aas_count": len(
            registry["equipment"]
        ),
        "total_aas_count": (
            validation_result[
                "aas_count"
            ]
        ),
        "submodel_count": (
            validation_result[
                "submodel_count"
            ]
        ),
        "submodel_reference_count": (
            validation_result[
                "submodel_reference_count"
            ]
        ),
        "concept_description_count": (
            validation_result[
                "concept_description_count"
            ]
        ),
        "registry_process_count": len(
            registry["processes"]
        ),
        "registry_plc_count": len(
            registry["plcs"]
        ),
        "registry_equipment_count": len(
            registry["equipment"]
        ),
        "registry_tag_count": len(
            registry["tags"]
        ),
        "mapped_interface_node_count": (
            validation_result[
                "interface_node_count"
            ]
        ),
        "mapped_semantic_measurement_count": (
            validation_result[
                "semantic_measurement_count"
            ]
        ),
        "broken_submodel_reference_count": (
            validation_result[
                "broken_submodel_reference_count"
            ]
        ),
        "broken_aas_reference_count": (
            validation_result[
                "broken_aas_reference_count"
            ]
        ),
        "missing_concept_count": (
            validation_result[
                "missing_concept_count"
            ]
        ),
        "validation_status": (
            validation_result[
                "validation_status"
            ]
        ),
        "output_file": str(
            OUTPUT_FILE
        ),
    }


def main() -> None:
    print(
        "=== Factory AX Lab V2 "
        "AAS Generator ==="
    )

    registry = load_registry()

    print(
        f"Registry  : "
        f"{registry['registry_id']}"
    )

    validate_registry(
        registry
    )

    print(
        "Registry validation: OK"
    )

    environment = build_environment(
        registry
    )

    validation_result = (
        validate_environment(
            environment,
            registry,
        )
    )

    print(
        "AAS environment validation: OK"
    )

    manifest = build_manifest(
        registry,
        validation_result,
    )

    write_json_atomic(
        OUTPUT_FILE,
        environment,
    )

    write_json_atomic(
        MANIFEST_FILE,
        manifest,
    )

    print(
        f"Plant AAS       : 1"
    )

    print(
        f"Equipment AAS   : "
        f"{len(registry['equipment'])}"
    )

    print(
        f"Total AAS       : "
        f"{validation_result['aas_count']}"
    )

    print(
        f"Submodels       : "
        f"{validation_result['submodel_count']}"
    )

    print(
        f"Submodel refs   : "
        f"{validation_result['submodel_reference_count']}"
    )

    print(
        f"Concepts        : "
        f"{validation_result['concept_description_count']}"
    )

    print(
        f"Interface nodes : "
        f"{validation_result['interface_node_count']}"
    )

    print(
        f"Semantic maps   : "
        f"{validation_result['semantic_measurement_count']}"
    )

    print(
        f"Output          : "
        f"{OUTPUT_FILE}"
    )

    print(
        f"Manifest        : "
        f"{MANIFEST_FILE}"
    )


if __name__ == "__main__":
    main()