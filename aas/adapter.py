import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).parent.parent
sys.path.append(str(PROJECT_ROOT))

from rtdb.database import get_latest_data


AAS_FILE = (
    PROJECT_ROOT
    / "aas"
    / "reactor001_aas.json"
)

TAG_REGISTRY_FILE = (
    PROJECT_ROOT
    / "config"
    / "tag_registry.json"
)


def load_json(file_path):
    with open(
        file_path,
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


def save_json(file_path, data):
    with open(
        file_path,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2,
        )


def find_submodel(aas_data, id_short):
    for submodel in aas_data["submodels"]:
        if submodel["idShort"] == id_short:
            return submodel

    return None


def find_property(submodel, id_short):
    for element in submodel["submodelElements"]:
        if element["idShort"] == id_short:
            return element

    return None


def create_semantic_reference(semantic_id):
    return {
        "type": "ExternalReference",
        "keys": [
            {
                "type": "GlobalReference",
                "value": semantic_id,
            }
        ],
    }

def create_concept_description(tag):
    semantic_id = tag.get("semantic_id")

    if not semantic_id:
        return None

    concept_description = {
        "modelType": "ConceptDescription",
        "id": semantic_id,
        "idShort": tag["aas_property"],
        "displayName": [
            {
                "language": "en",
                "text": tag.get(
                    "preferred_name",
                    tag["aas_property"],
                ),
            }
        ],
        "description": [
            {
                "language": "en",
                "text": tag.get(
                    "definition",
                    tag["aas_property"],
                ),
            }
        ],
    }

    return concept_description

def sync_operational_data():
    aas_data = load_json(AAS_FILE)
    registry = load_json(TAG_REGISTRY_FILE)

    latest_data = get_latest_data()

    if latest_data is None:
        print("RTDB에 데이터가 없습니다.")
        return

    operational_data = find_submodel(
        aas_data,
        "OperationalData",
    )

    if operational_data is None:
        print(
            "OperationalData Submodel을 "
            "찾을 수 없습니다."
        )
        return

    updated_count = 0

    for tag in registry["tags"]:
        if tag["aas_submodel"] != "OperationalData":
            continue

        source_field = tag["source_field"]
        aas_property = tag["aas_property"]
        semantic_id = tag.get("semantic_id")

        if source_field not in latest_data:
            print(
                f"RTDB field not found: "
                f"{source_field}"
            )
            continue

        prop = find_property(
            operational_data,
            aas_property,
        )

        if prop is None:
            print(
                f"AAS Property not found: "
                f"{aas_property}"
            )
            continue

        prop["value"] = str(
            latest_data[source_field]
        )

        if semantic_id:
            prop["semanticId"] = (
                create_semantic_reference(
                    semantic_id
                )
            )

        print(
            f"{tag['tag_id']} | "
            f"{source_field} -> "
            f"OperationalData.{aas_property} = "
            f"{latest_data[source_field]} | "
            f"semanticId={semantic_id}"
        )

        updated_count += 1

    save_json(
        AAS_FILE,
        aas_data,
    )

    print()
    print(
        f"AAS OperationalData synchronized: "
        f"{updated_count} properties"
    )

def sync_concept_descriptions():
    aas_data = load_json(AAS_FILE)
    registry = load_json(TAG_REGISTRY_FILE)

    concept_descriptions = []

    for tag in registry["tags"]:
        concept_description = (
            create_concept_description(tag)
        )

        if concept_description is None:
            continue

        concept_descriptions.append(
            concept_description
        )

        print(
            f"ConceptDescription: "
            f"{tag['semantic_id']} | "
            f"{tag.get('preferred_name')}"
        )

    aas_data["conceptDescriptions"] = (
        concept_descriptions
    )

    save_json(
        AAS_FILE,
        aas_data,
    )

    print()
    print(
        f"ConceptDescriptions synchronized: "
        f"{len(concept_descriptions)}"
    )

def sync_condition_monitoring(
    ax_decision,
    trend_status,
    reason_codes,
    severity,
    plc_mismatch_detected,
):
    aas_data = load_json(AAS_FILE)

    condition_monitoring = find_submodel(
        aas_data,
        "ConditionMonitoring",
    )

    if condition_monitoring is None:
        print(
            "ConditionMonitoring Submodel을 "
            "찾을 수 없습니다."
        )
        return

    values = {
        "AXDecision": ax_decision,
        "TrendStatus": trend_status,
        "Severity": severity,
        "ReasonCodes": ",".join(
            sorted(reason_codes)
        ),
        "PLCMismatchDetected": str(
            plc_mismatch_detected
        ).lower(),
    }

    for property_name, value in values.items():
        prop = find_property(
            condition_monitoring,
            property_name,
        )

        if prop is None:
            print(
                f"AAS Property not found: "
                f"ConditionMonitoring."
                f"{property_name}"
            )
            continue

        prop["value"] = str(value)

    save_json(
        AAS_FILE,
        aas_data,
    )

def sync_data_quality(
    overall_status,
    stale_tags,
    evaluation_timestamp,
    tag_quality_items,
):
    aas_data = load_json(AAS_FILE)

    data_quality = find_submodel(
        aas_data,
        "DataQuality",
    )

    if data_quality is None:
        print(
            "DataQuality Submodel을 "
            "찾을 수 없습니다."
        )
        return

    values = {
        "OverallStatus": overall_status,
        "StaleTagCount": len(stale_tags),
        "StaleTags": ",".join(
            sorted(stale_tags)
        ),
        "LastEvaluationTimestamp": (
            evaluation_timestamp.isoformat()
        ),
    }

    for property_name, value in values.items():
        prop = find_property(
            data_quality,
            property_name,
        )

        if prop is None:
            print(
                f"AAS Property not found: "
                f"DataQuality."
                f"{property_name}"
            )
            continue

        prop["value"] = str(value)

    tag_quality_collection = None

    for element in data_quality.get(
        "submodelElements",
        [],
    ):
        if (
            element.get("modelType")
            == "SubmodelElementCollection"
            and element.get("idShort")
            == "TagQuality"
        ):
            tag_quality_collection = element
            break

    if tag_quality_collection is None:
        print(
            "AAS Collection not found: "
            "DataQuality.TagQuality"
        )
        return

    tag_quality_collection["value"] = []

    for item in tag_quality_items:
        tag_collection = {
            "modelType": (
                "SubmodelElementCollection"
            ),
            "idShort": item["tag_id"],
            "value": [
                {
                    "modelType": "Property",
                    "idShort": "SourceField",
                    "valueType": "xs:string",
                    "value": str(
                        item["source_field"]
                    ),
                },
                {
                    "modelType": "Property",
                    "idShort": "Status",
                    "valueType": "xs:string",
                    "value": str(
                        item["status"]
                    ),
                },
                {
                    "modelType": "Property",
                    "idShort": (
                        "SourceTimestamp"
                    ),
                    "valueType": "xs:dateTime",
                    "value": str(
                        item[
                            "source_timestamp"
                        ]
                    ),
                },
                {
                    "modelType": "Property",
                    "idShort": "AgeSeconds",
                    "valueType": "xs:double",
                    "value": str(
                        item["age_seconds"]
                    ),
                },
                {
                    "modelType": "Property",
                    "idShort": (
                        "StaleThresholdSeconds"
                    ),
                    "valueType": "xs:double",
                    "value": str(
                        item[
                            "stale_threshold_seconds"
                        ]
                    ),
                },
                {
                    "modelType": "Property",
                    "idShort": "OPCUAStatus",
                    "valueType": "xs:string",
                    "value": str(
                        item["opcua_status"]
                    ),
                },
            ],
        }

        tag_quality_collection[
            "value"
        ].append(tag_collection)

    save_json(
        AAS_FILE,
        aas_data,
    )


if __name__ == "__main__":
    sync_operational_data()
    sync_concept_descriptions()