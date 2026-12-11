import argparse
import base64
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


PROJECT_ROOT = Path(__file__).parent.parent

REGISTRY_FILE = (
    PROJECT_ROOT
    / "config"
    / "plant_registry.json"
)

BASYX_URL = os.getenv(
    "BASYX_URL",
    "http://localhost:8082",
).rstrip("/")

ADAPTER_VERSION = "2.1.0"

HTTP_TIMEOUT_SECONDS = 10

QUALITY_STATUSES = {
    "GOOD",
    "STALE",
    "BAD",
}

CONDITION_FIELDS = {
    "OverallCondition",
    "Severity",
    "CurrentDecision",
    "ReasonCodes",
    "LastEvaluationTimestamp",
}

DATA_QUALITY_PROPERTIES = (
    "OverallStatus",
    "TotalTagCount",
    "GoodTagCount",
    "StaleTagCount",
    "BadTagCount",
    "LastEvaluationTimestamp",
)

CONDITION_PROPERTIES = (
    "OverallCondition",
    "Severity",
    "CurrentDecision",
    "ReasonCodes",
    "LastEvaluationTimestamp",
)


def utc_now_text() -> str:
    return datetime.now(
        timezone.utc
    ).isoformat(
        timespec="milliseconds"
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


def encode_identifier(
    identifier: str,
) -> str:
    encoded = base64.urlsafe_b64encode(
        identifier.encode("utf-8")
    ).decode("ascii")

    return encoded.rstrip("=")


def get_submodel_id(
    owner_id: str,
    submodel_name: str,
) -> str:
    normalized_name = (
        submodel_name
        .strip()
        .replace("_", "-")
        .replace(" ", "-")
        .lower()
    )

    return (
        "urn:factory-ax-lab:"
        f"submodel:{owner_id}:"
        f"{normalized_name}"
    )


def build_property_uri(
    submodel_id: str,
    property_id_short: str,
    value_only: bool = False,
) -> str:
    encoded_submodel_id = (
        encode_identifier(
            submodel_id
        )
    )

    encoded_property_path = quote(
        property_id_short,
        safe=".",
    )

    uri = (
        f"{BASYX_URL}"
        f"/submodels/"
        f"{encoded_submodel_id}"
        f"/submodel-elements/"
        f"{encoded_property_path}"
    )

    if value_only:
        uri += "/$value"

    return uri


def read_response_body(
    response,
) -> Any:
    body = response.read()

    if not body:
        return None

    text = body.decode("utf-8")

    content_type = response.headers.get(
        "Content-Type",
        "",
    )

    if "application/json" in content_type:
        return json.loads(text)

    return text


def raise_api_error(
    method: str,
    uri: str,
    error: Exception,
) -> None:
    if isinstance(
        error,
        HTTPError,
    ):
        response_body = (
            error.read()
            .decode(
                "utf-8",
                errors="replace",
            )
        )

        raise RuntimeError(
            f"BaSyx API {method} failed: "
            f"HTTP {error.code} "
            f"{error.reason}\n"
            f"URI: {uri}\n"
            f"Response: {response_body}"
        ) from error

    if isinstance(
        error,
        URLError,
    ):
        raise RuntimeError(
            f"BaSyx API connection failed: "
            f"{error.reason}\n"
            f"URI: {uri}"
        ) from error

    raise error


def basyx_get(
    uri: str,
) -> Any:
    request = Request(
        uri,
        method="GET",
        headers={
            "Accept": "application/json",
        },
    )

    try:
        with urlopen(
            request,
            timeout=HTTP_TIMEOUT_SECONDS,
        ) as response:
            return read_response_body(
                response
            )

    except (
        HTTPError,
        URLError,
    ) as error:
        raise_api_error(
            "GET",
            uri,
            error,
        )


def basyx_patch_value(
    submodel_id: str,
    property_id_short: str,
    value: Any,
) -> None:
    uri = build_property_uri(
        submodel_id,
        property_id_short,
        value_only=True,
    )

    body = json.dumps(
        value,
        ensure_ascii=False,
    ).encode("utf-8")

    request = Request(
        uri,
        data=body,
        method="PATCH",
        headers={
            "Content-Type": (
                "application/json"
            ),
            "Accept": "application/json",
        },
    )

    try:
        with urlopen(
            request,
            timeout=HTTP_TIMEOUT_SECONDS,
        ) as response:
            if response.status != 204:
                raise RuntimeError(
                    "Unexpected BaSyx PATCH "
                    f"status: {response.status}\n"
                    f"URI: {uri}"
                )

    except (
        HTTPError,
        URLError,
    ) as error:
        raise_api_error(
            "PATCH",
            uri,
            error,
        )


def get_property(
    owner_id: str,
    submodel_name: str,
    property_id_short: str,
) -> dict:
    submodel_id = get_submodel_id(
        owner_id,
        submodel_name,
    )

    uri = build_property_uri(
        submodel_id,
        property_id_short,
        value_only=False,
    )

    result = basyx_get(
        uri
    )

    if not isinstance(
        result,
        dict,
    ):
        raise RuntimeError(
            "Unexpected BaSyx Property "
            f"response: {result}"
        )

    return result


def get_property_value(
    owner_id: str,
    submodel_name: str,
    property_id_short: str,
) -> Any:
    prop = get_property(
        owner_id,
        submodel_name,
        property_id_short,
    )

    return prop.get(
        "value"
    )


def patch_property(
    owner_id: str,
    submodel_name: str,
    property_id_short: str,
    value: Any,
) -> None:
    submodel_id = get_submodel_id(
        owner_id,
        submodel_name,
    )

    basyx_patch_value(
        submodel_id,
        property_id_short,
        value,
    )


def check_basyx_health() -> None:
    result = basyx_get(
        f"{BASYX_URL}/health"
    )

    if not isinstance(
        result,
        dict,
    ):
        raise RuntimeError(
            "Unexpected BaSyx health "
            f"response: {result}"
        )

    if result.get("status") != "UP":
        raise RuntimeError(
            "BaSyx is not healthy: "
            f"{result}"
        )


def ensure_unique_records(
    records: list[dict],
) -> None:
    tag_ids = [
        record.get("tag_id")
        for record in records
    ]

    counter = Counter(
        tag_ids
    )

    duplicates = sorted(
        str(tag_id)
        for tag_id, count
        in counter.items()
        if count > 1
    )

    if duplicates:
        raise ValueError(
            "Duplicate quality records: "
            + ", ".join(duplicates)
        )


def build_registry_indexes(
    registry: dict,
) -> dict:
    equipment_by_id = {
        equipment["equipment_id"]:
        equipment
        for equipment
        in registry["equipment"]
    }

    tag_by_id = {
        tag["tag_id"]: tag
        for tag in registry["tags"]
    }

    tag_ids_by_equipment = (
        defaultdict(set)
    )

    active_tag_ids = set()

    for tag in registry["tags"]:
        if tag.get(
            "status",
            "ACTIVE",
        ) != "ACTIVE":
            continue

        tag_id = tag["tag_id"]
        equipment_id = tag[
            "equipment_id"
        ]

        active_tag_ids.add(
            tag_id
        )

        tag_ids_by_equipment[
            equipment_id
        ].add(
            tag_id
        )

    return {
        "equipment_by_id": (
            equipment_by_id
        ),
        "tag_by_id": tag_by_id,
        "active_tag_ids": (
            active_tag_ids
        ),
        "tag_ids_by_equipment": dict(
            tag_ids_by_equipment
        ),
    }


def validate_quality_records(
    records: list[dict],
    registry_indexes: dict,
    strict: bool,
) -> None:
    ensure_unique_records(
        records
    )

    active_tag_ids = registry_indexes[
        "active_tag_ids"
    ]

    tag_by_id = registry_indexes[
        "tag_by_id"
    ]

    provided_tag_ids = set()

    errors = []

    for record in records:
        required_fields = [
            "tag_id",
            "equipment_id",
            "quality_status",
        ]

        missing_fields = [
            field_name
            for field_name
            in required_fields
            if field_name not in record
        ]

        if missing_fields:
            errors.append(
                "Record missing fields: "
                + ", ".join(
                    missing_fields
                )
            )
            continue

        tag_id = record["tag_id"]

        provided_tag_ids.add(
            tag_id
        )

        tag = tag_by_id.get(
            tag_id
        )

        if tag is None:
            errors.append(
                f"Unknown tag_id: {tag_id}"
            )
            continue

        expected_equipment_id = tag[
            "equipment_id"
        ]

        if (
            record["equipment_id"]
            != expected_equipment_id
        ):
            errors.append(
                f"{tag_id} equipment mismatch: "
                f"record="
                f"{record['equipment_id']}, "
                f"registry="
                f"{expected_equipment_id}"
            )

        quality_status = record[
            "quality_status"
        ]

        if (
            quality_status
            not in QUALITY_STATUSES
        ):
            errors.append(
                f"{tag_id} invalid "
                f"quality_status: "
                f"{quality_status}"
            )

    if strict:
        missing_records = (
            active_tag_ids
            - provided_tag_ids
        )

        extra_records = (
            provided_tag_ids
            - active_tag_ids
        )

        if missing_records:
            errors.append(
                "Missing active Tag records: "
                + ", ".join(
                    sorted(
                        missing_records
                    )
                )
            )

        if extra_records:
            errors.append(
                "Unexpected Tag records: "
                + ", ".join(
                    sorted(
                        extra_records
                    )
                )
            )

    if errors:
        raise ValueError(
            "Quality record validation "
            "failed:\n"
            + "\n".join(errors)
        )


def calculate_overall_status(
    counts: Counter,
    total_count: int,
) -> str:
    if counts["BAD"] > 0:
        return "BAD"

    if counts["STALE"] > 0:
        return "STALE"

    if (
        total_count > 0
        and counts["GOOD"]
        == total_count
    ):
        return "GOOD"

    return "UNKNOWN"


def build_quality_summary(
    records: Iterable[dict],
    expected_total_count: int,
    evaluated_at: str,
) -> dict:
    records = list(
        records
    )

    counts = Counter(
        record["quality_status"]
        for record in records
    )

    overall_status = (
        calculate_overall_status(
            counts,
            expected_total_count,
        )
    )

    return {
        "OverallStatus": (
            overall_status
        ),
        "TotalTagCount": (
            expected_total_count
        ),
        "GoodTagCount": (
            counts["GOOD"]
        ),
        "StaleTagCount": (
            counts["STALE"]
        ),
        "BadTagCount": (
            counts["BAD"]
        ),
        "LastEvaluationTimestamp": (
            evaluated_at
        ),
    }


def normalize_reason_codes(
    reason_codes,
) -> str:
    if reason_codes is None:
        return ""

    if isinstance(
        reason_codes,
        str,
    ):
        return reason_codes

    return ",".join(
        sorted(
            str(item)
            for item in reason_codes
        )
    )


def normalize_condition(
    condition: dict,
    evaluated_at: str,
) -> dict:
    unknown_fields = (
        set(condition)
        - CONDITION_FIELDS
    )

    if unknown_fields:
        raise ValueError(
            "Unknown Condition fields: "
            + ", ".join(
                sorted(
                    unknown_fields
                )
            )
        )

    return {
        "OverallCondition": (
            condition.get(
                "OverallCondition",
                "UNKNOWN",
            )
        ),
        "Severity": (
            condition.get(
                "Severity",
                "INFO",
            )
        ),
        "CurrentDecision": (
            condition.get(
                "CurrentDecision",
                "NOT_EVALUATED",
            )
        ),
        "ReasonCodes": (
            normalize_reason_codes(
                condition.get(
                    "ReasonCodes"
                )
            )
        ),
        "LastEvaluationTimestamp": (
            condition.get(
                "LastEvaluationTimestamp",
                evaluated_at,
            )
        ),
    }


def validate_runtime_structure(
    registry: dict,
) -> None:
    owners = [
        registry["plant"]["plant_id"]
    ]

    owners.extend(
        equipment["equipment_id"]
        for equipment
        in registry["equipment"]
    )

    errors = []

    for owner_id in owners:
        for property_name in (
            DATA_QUALITY_PROPERTIES
        ):
            try:
                prop = get_property(
                    owner_id,
                    "DataQualitySummary",
                    property_name,
                )

                if (
                    prop.get("modelType")
                    != "Property"
                ):
                    errors.append(
                        f"{owner_id}."
                        "DataQualitySummary."
                        f"{property_name} "
                        "is not a Property."
                    )

            except RuntimeError as error:
                errors.append(
                    str(error)
                )

        for property_name in (
            CONDITION_PROPERTIES
        ):
            try:
                prop = get_property(
                    owner_id,
                    "ConditionMonitoring",
                    property_name,
                )

                if (
                    prop.get("modelType")
                    != "Property"
                ):
                    errors.append(
                        f"{owner_id}."
                        "ConditionMonitoring."
                        f"{property_name} "
                        "is not a Property."
                    )

            except RuntimeError as error:
                errors.append(
                    str(error)
                )

    if errors:
        raise ValueError(
            "BaSyx runtime structure "
            "validation failed:\n"
            + "\n".join(errors)
        )


def normalize_value_for_compare(
    value: Any,
) -> str:
    if value is None:
        return ""

    return str(value)


def apply_property_map(
    owner_id: str,
    submodel_name: str,
    values: dict,
    persist: bool,
) -> int:
    if not persist:
        return 0

    timestamp_property = (
        "LastEvaluationTimestamp"
    )

    state_values = {
        property_name: value
        for property_name, value
        in values.items()
        if (
            property_name
            != timestamp_property
        )
    }

    changed_properties = {}

    for (
        property_name,
        new_value,
    ) in state_values.items():
        current_value = (
            get_property_value(
                owner_id,
                submodel_name,
                property_name,
            )
        )

        if (
            normalize_value_for_compare(
                current_value
            )
            !=
            normalize_value_for_compare(
                new_value
            )
        ):
            changed_properties[
                property_name
            ] = new_value

    if not changed_properties:
        return 0

    for (
        property_name,
        new_value,
    ) in changed_properties.items():
        patch_property(
            owner_id,
            submodel_name,
            property_name,
            new_value,
        )

    if timestamp_property in values:
        patch_property(
            owner_id,
            submodel_name,
            timestamp_property,
            values[
                timestamp_property
            ],
        )

    return (
        len(changed_properties)
        + (
            1
            if timestamp_property
            in values
            else 0
        )
    )


def apply_data_quality_snapshot(
    registry: dict,
    records: list[dict],
    evaluated_at: str,
    strict: bool = True,
    persist: bool = True,
) -> dict:
    registry_indexes = (
        build_registry_indexes(
            registry
        )
    )

    validate_quality_records(
        records,
        registry_indexes,
        strict,
    )

    active_tag_ids = registry_indexes[
        "active_tag_ids"
    ]

    records_by_equipment = (
        defaultdict(list)
    )

    for record in records:
        records_by_equipment[
            record["equipment_id"]
        ].append(
            record
        )

    plant_id = registry[
        "plant"
    ]["plant_id"]

    plant_summary = (
        build_quality_summary(
            records,
            len(active_tag_ids),
            evaluated_at,
        )
    )

    updated_properties = (
        apply_property_map(
            plant_id,
            "DataQualitySummary",
            plant_summary,
            persist,
        )
    )

    tag_ids_by_equipment = (
        registry_indexes[
            "tag_ids_by_equipment"
        ]
    )

    equipment_summaries = {}

    for equipment in registry[
        "equipment"
    ]:
        equipment_id = equipment[
            "equipment_id"
        ]

        expected_tag_count = len(
            tag_ids_by_equipment.get(
                equipment_id,
                set(),
            )
        )

        equipment_records = (
            records_by_equipment.get(
                equipment_id,
                [],
            )
        )

        summary = build_quality_summary(
            equipment_records,
            expected_tag_count,
            evaluated_at,
        )

        updated_properties += (
            apply_property_map(
                equipment_id,
                "DataQualitySummary",
                summary,
                persist,
            )
        )

        equipment_summaries[
            equipment_id
        ] = summary

    return {
        "plant": plant_summary,
        "equipment": (
            equipment_summaries
        ),
        "updated_properties": (
            updated_properties
        ),
    }


def apply_condition_snapshot(
    registry: dict,
    plant_condition: dict | None,
    equipment_conditions: dict | None,
    evaluated_at: str,
    persist: bool = True,
) -> dict:
    applied = {
        "plant": None,
        "equipment": {},
        "updated_properties": 0,
    }

    if plant_condition is not None:
        normalized_plant = (
            normalize_condition(
                plant_condition,
                evaluated_at,
            )
        )

        plant_id = registry[
            "plant"
        ]["plant_id"]

        applied[
            "updated_properties"
        ] += apply_property_map(
            plant_id,
            "ConditionMonitoring",
            normalized_plant,
            persist,
        )

        applied["plant"] = (
            normalized_plant
        )

    if equipment_conditions is None:
        return applied

    known_equipment_ids = {
        equipment["equipment_id"]
        for equipment
        in registry["equipment"]
    }

    unknown_equipment_ids = (
        set(equipment_conditions)
        - known_equipment_ids
    )

    if unknown_equipment_ids:
        raise ValueError(
            "Unknown Equipment condition IDs: "
            + ", ".join(
                sorted(
                    unknown_equipment_ids
                )
            )
        )

    for (
        equipment_id,
        condition,
    ) in equipment_conditions.items():
        normalized_condition = (
            normalize_condition(
                condition,
                evaluated_at,
            )
        )

        applied[
            "updated_properties"
        ] += apply_property_map(
            equipment_id,
            "ConditionMonitoring",
            normalized_condition,
            persist,
        )

        applied["equipment"][
            equipment_id
        ] = normalized_condition

    return applied


def sync_runtime_state(
    quality_records: Iterable[dict] | None = None,
    plant_condition: dict | None = None,
    equipment_conditions: dict | None = None,
    evaluated_at: str | None = None,
    strict_quality: bool = True,
    persist: bool = True,
) -> dict:
    registry = load_json(
        REGISTRY_FILE
    )

    if evaluated_at is None:
        evaluated_at = utc_now_text()

    if persist:
        check_basyx_health()

    result = {
        "adapter_version": (
            ADAPTER_VERSION
        ),
        "basyx_url": BASYX_URL,
        "evaluated_at": (
            evaluated_at
        ),
        "data_quality": None,
        "condition_monitoring": None,
        "persisted": False,
        "updated_properties": 0,
    }

    if quality_records is not None:
        quality_records = list(
            quality_records
        )

        result["data_quality"] = (
            apply_data_quality_snapshot(
                registry,
                quality_records,
                evaluated_at,
                strict=strict_quality,
                persist=persist,
            )
        )

        result[
            "updated_properties"
        ] += result[
            "data_quality"
        ]["updated_properties"]

    if (
        plant_condition is not None
        or equipment_conditions
        is not None
    ):
        result[
            "condition_monitoring"
        ] = apply_condition_snapshot(
            registry,
            plant_condition,
            equipment_conditions,
            evaluated_at,
            persist=persist,
        )

        result[
            "updated_properties"
        ] += result[
            "condition_monitoring"
        ]["updated_properties"]

    result["persisted"] = bool(
        persist
    )

    return result


def sync_data_quality_snapshot(
    quality_records: Iterable[dict],
    evaluated_at: str | None = None,
    strict: bool = True,
) -> dict:
    return sync_runtime_state(
        quality_records=(
            quality_records
        ),
        evaluated_at=evaluated_at,
        strict_quality=strict,
        persist=True,
    )


def sync_condition_snapshot(
    plant_condition: dict | None = None,
    equipment_conditions: dict | None = None,
    evaluated_at: str | None = None,
) -> dict:
    return sync_runtime_state(
        plant_condition=(
            plant_condition
        ),
        equipment_conditions=(
            equipment_conditions
        ),
        evaluated_at=evaluated_at,
        persist=True,
    )


def build_self_test_records(
    registry: dict,
) -> list:
    evaluated_at = utc_now_text()

    return [
        {
            "timestamp": evaluated_at,
            "tag_id": tag["tag_id"],
            "plc_id": tag["plc_id"],
            "process_id": (
                tag["process_id"]
            ),
            "equipment_id": (
                tag["equipment_id"]
            ),
            "measurement_type": (
                tag["measurement_type"]
            ),
            "quality_status": "GOOD",
            "quality_profile": (
                tag["quality_profile"]
            ),
            "opcua_quality": "GOOD",
            "freshness": "FRESH",
            "age_seconds": 0.0,
            "stale_threshold_sec": (
                registry[
                    "data_quality_policy"
                ]["profiles"][
                    tag["quality_profile"]
                ][
                    "stale_threshold_sec"
                ]
            ),
        }
        for tag in registry["tags"]
        if tag.get(
            "status",
            "ACTIVE",
        ) == "ACTIVE"
    ]


def run_self_test() -> dict:
    registry = load_json(
        REGISTRY_FILE
    )

    records = build_self_test_records(
        registry
    )

    result = sync_runtime_state(
        quality_records=records,
        evaluated_at=utc_now_text(),
        strict_quality=True,
        persist=False,
    )

    plant_summary = result[
        "data_quality"
    ]["plant"]

    if (
        plant_summary["OverallStatus"]
        != "GOOD"
    ):
        raise RuntimeError(
            "Self-test Plant status "
            "is not GOOD."
        )

    if (
        plant_summary["GoodTagCount"]
        != len(records)
    ):
        raise RuntimeError(
            "Self-test GOOD count "
            "does not match records."
        )

    if result["updated_properties"] != 0:
        raise RuntimeError(
            "Self-test unexpectedly "
            "updated BaSyx."
        )

    return result


def read_summary(
    owner_id: str,
    submodel_name: str,
    property_names: Iterable[str],
) -> dict:
    return {
        property_name: (
            get_property_value(
                owner_id,
                submodel_name,
                property_name,
            )
        )
        for property_name in property_names
    }


def print_inspection() -> None:
    registry = load_json(
        REGISTRY_FILE
    )

    check_basyx_health()

    plant_id = registry[
        "plant"
    ]["plant_id"]

    data_quality = read_summary(
        plant_id,
        "DataQualitySummary",
        DATA_QUALITY_PROPERTIES,
    )

    condition = read_summary(
        plant_id,
        "ConditionMonitoring",
        CONDITION_PROPERTIES,
    )

    print(
        "=== Factory AX Lab V2 "
        "BaSyx Adapter Inspection ==="
    )

    print(
        f"Adapter version : "
        f"{ADAPTER_VERSION}"
    )

    print(
        f"BaSyx URL       : "
        f"{BASYX_URL}"
    )

    print(
        f"Plant           : "
        f"{plant_id}"
    )

    print(
        f"Data Quality    : "
        f"{data_quality}"
    )

    print(
        f"Condition       : "
        f"{condition}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Factory AX Lab V2 "
            "BaSyx runtime summary adapter"
        )
    )

    parser.add_argument(
        "--self-test",
        action="store_true",
        help=(
            "Validate aggregation logic "
            "without changing BaSyx"
        ),
    )

    parser.add_argument(
        "--inspect",
        action="store_true",
        help=(
            "Display current Plant "
            "summary from BaSyx"
        ),
    )

    parser.add_argument(
        "--validate-runtime",
        action="store_true",
        help=(
            "Validate Plant and Equipment "
            "summary structures in BaSyx"
        ),
    )

    args = parser.parse_args()

    if args.self_test:
        result = run_self_test()

        plant_summary = result[
            "data_quality"
        ]["plant"]

        print(
            "=== Factory AX Lab V2 "
            "BaSyx Adapter Self-Test ==="
        )

        print(
            f"PLANT_STATUS   = "
            f"{plant_summary['OverallStatus']}"
        )

        print(
            f"TOTAL_TAGS     = "
            f"{plant_summary['TotalTagCount']}"
        )

        print(
            f"GOOD_TAGS      = "
            f"{plant_summary['GoodTagCount']}"
        )

        print(
            f"STALE_TAGS     = "
            f"{plant_summary['StaleTagCount']}"
        )

        print(
            f"BAD_TAGS       = "
            f"{plant_summary['BadTagCount']}"
        )

        print(
            "BASYX_UPDATED  = False"
        )

        print(
            "SELF_TEST      = OK"
        )

        return

    if args.inspect:
        print_inspection()
        return

    if args.validate_runtime:
        registry = load_json(
            REGISTRY_FILE
        )

        check_basyx_health()

        validate_runtime_structure(
            registry
        )

        print(
            "=== Factory AX Lab V2 "
            "BaSyx Runtime Validation ==="
        )

        print(
            "OWNERS          = "
            f"{1 + len(registry['equipment'])}"
        )

        print(
            "DATA_QUALITY_SM = OK"
        )

        print(
            "CONDITION_SM    = OK"
        )

        print(
            "VALIDATION      = OK"
        )

        return

    parser.print_help()


if __name__ == "__main__":
    main()