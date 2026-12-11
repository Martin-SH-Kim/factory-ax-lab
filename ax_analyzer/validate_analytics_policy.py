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

POLICY_FILE = (
    PROJECT_ROOT
    / "config"
    / "analytics_policy.json"
)

SCHEMA_FILE = (
    PROJECT_ROOT
    / "config"
    / "analytics_policy.schema.json"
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


def validate_json_schema(
    policy: dict,
    schema: dict,
) -> list:
    errors = []

    try:
        import jsonschema

    except ImportError:
        errors.append(
            "Python package 'jsonschema' "
            "is not installed."
        )
        return errors

    try:
        validator_class = (
            jsonschema.validators.validator_for(
                schema
            )
        )

        validator_class.check_schema(
            schema
        )

        validator = validator_class(
            schema
        )

        schema_errors = sorted(
            validator.iter_errors(
                policy
            ),
            key=lambda error: list(
                error.absolute_path
            ),
        )

        for error in schema_errors:
            path = ".".join(
                str(item)
                for item
                in error.absolute_path
            )

            if not path:
                path = "<root>"

            errors.append(
                f"Schema [{path}]: "
                f"{error.message}"
            )

    except Exception as error:
        errors.append(
            "JSON Schema validation "
            "failed unexpectedly: "
            f"{type(error).__name__}: "
            f"{error}"
        )

    return errors


def build_registry_indexes(
    registry: dict,
) -> dict:
    equipment_by_id = {
        equipment["equipment_id"]: equipment
        for equipment in registry["equipment"]
    }

    measurements_by_equipment = {
        equipment_id: set()
        for equipment_id in equipment_by_id
    }

    tags_by_equipment = {
        equipment_id: []
        for equipment_id in equipment_by_id
    }

    for tag in registry["tags"]:
        equipment_id = tag[
            "equipment_id"
        ]

        if (
            equipment_id
            not in equipment_by_id
        ):
            continue

        measurements_by_equipment[
            equipment_id
        ].add(
            tag["measurement_type"]
        )

        tags_by_equipment[
            equipment_id
        ].append(
            tag
        )

    return {
        "equipment_by_id": (
            equipment_by_id
        ),
        "measurements_by_equipment": (
            measurements_by_equipment
        ),
        "tags_by_equipment": (
            tags_by_equipment
        ),
    }


def validate_identity(
    registry: dict,
    policy: dict,
) -> list:
    errors = []

    registry_plant_id = registry[
        "plant"
    ]["plant_id"]

    policy_plant_id = policy.get(
        "plant_id"
    )

    if (
        policy_plant_id
        != registry_plant_id
    ):
        errors.append(
            "Plant ID mismatch: "
            f"policy={policy_plant_id}, "
            f"registry={registry_plant_id}"
        )

    return errors


def validate_equipment_coverage(
    registry: dict,
    policy: dict,
) -> list:
    errors = []

    registry_equipment_ids = {
        equipment["equipment_id"]
        for equipment
        in registry["equipment"]
    }

    policy_equipment_ids = [
        equipment_policy.get(
            "equipment_id"
        )
        for equipment_policy
        in policy.get(
            "equipment_policies",
            [],
        )
    ]

    duplicates = find_duplicates(
        policy_equipment_ids
    )

    if duplicates:
        errors.append(
            "Duplicate equipment policies: "
            + ", ".join(duplicates)
        )

    policy_equipment_id_set = set(
        policy_equipment_ids
    )

    missing_equipment = (
        registry_equipment_ids
        - policy_equipment_id_set
    )

    unknown_equipment = (
        policy_equipment_id_set
        - registry_equipment_ids
    )

    if missing_equipment:
        errors.append(
            "Equipment missing from policy: "
            + ", ".join(
                sorted(
                    missing_equipment
                )
            )
        )

    if unknown_equipment:
        errors.append(
            "Unknown equipment in policy: "
            + ", ".join(
                sorted(
                    unknown_equipment
                )
            )
        )

    return errors


def validate_rule_ids(
    policy: dict,
) -> list:
    rule_ids = []

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            rule_ids.append(
                rule.get("rule_id")
            )

    duplicates = find_duplicates(
        rule_ids
    )

    if not duplicates:
        return []

    return [
        "Duplicate Rule IDs: "
        + ", ".join(duplicates)
    ]


def validate_trend_ids(
    policy: dict,
) -> list:
    trend_ids = []

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        for trend in equipment_policy.get(
            "trends",
            [],
        ):
            trend_ids.append(
                trend.get("trend_id")
            )

    duplicates = find_duplicates(
        trend_ids
    )

    if not duplicates:
        return []

    return [
        "Duplicate Trend IDs: "
        + ", ".join(duplicates)
    ]


def validate_measurements(
    policy: dict,
    registry_indexes: dict,
) -> list:
    errors = []

    measurements_by_equipment = (
        registry_indexes[
            "measurements_by_equipment"
        ]
    )

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        equipment_id = (
            equipment_policy.get(
                "equipment_id"
            )
        )

        measurements = (
            measurements_by_equipment.get(
                equipment_id,
                set(),
            )
        )

        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            measurement_type = rule.get(
                "measurement_type"
            )

            if (
                measurement_type
                not in measurements
            ):
                errors.append(
                    f"{rule.get('rule_id')} "
                    f"on {equipment_id} "
                    "references unavailable "
                    "measurement: "
                    f"{measurement_type}"
                )

        for trend in equipment_policy.get(
            "trends",
            [],
        ):
            measurement_type = trend.get(
                "measurement_type"
            )

            if (
                measurement_type
                not in measurements
            ):
                errors.append(
                    f"{trend.get('trend_id')} "
                    f"on {equipment_id} "
                    "references unavailable "
                    "measurement: "
                    f"{measurement_type}"
                )

    return errors


def validate_numeric_range(
    range_value: Any,
    context: str,
) -> list:
    errors = []

    if not isinstance(
        range_value,
        dict,
    ):
        return errors

    minimum = range_value.get(
        "min"
    )

    maximum = range_value.get(
        "max"
    )

    if not isinstance(
        minimum,
        (int, float),
    ):
        return errors

    if not isinstance(
        maximum,
        (int, float),
    ):
        return errors

    if minimum >= maximum:
        errors.append(
            f"{context}: "
            "min must be less than max "
            f"({minimum} >= {maximum})"
        )

    return errors


def validate_rule_semantics(
    policy: dict,
) -> list:
    errors = []

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        equipment_id = (
            equipment_policy.get(
                "equipment_id"
            )
        )

        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            rule_id = rule.get(
                "rule_id"
            )

            rule_type = rule.get(
                "rule_type"
            )

            context = (
                f"{equipment_id}/"
                f"{rule_id}"
            )

            if (
                rule_type
                == "HIGH_LIMIT"
            ):
                warning = rule.get(
                    "warning_threshold"
                )

                critical = rule.get(
                    "critical_threshold"
                )

                if (
                    isinstance(
                        warning,
                        (int, float),
                    )
                    and isinstance(
                        critical,
                        (int, float),
                    )
                    and critical <= warning
                ):
                    errors.append(
                        f"{context}: "
                        "HIGH_LIMIT requires "
                        "critical_threshold > "
                        "warning_threshold "
                        f"({critical} <= "
                        f"{warning})"
                    )

            elif (
                rule_type
                == "LOW_LIMIT"
            ):
                warning = rule.get(
                    "warning_threshold"
                )

                critical = rule.get(
                    "critical_threshold"
                )

                if (
                    isinstance(
                        warning,
                        (int, float),
                    )
                    and isinstance(
                        critical,
                        (int, float),
                    )
                    and critical >= warning
                ):
                    errors.append(
                        f"{context}: "
                        "LOW_LIMIT requires "
                        "critical_threshold < "
                        "warning_threshold "
                        f"({critical} >= "
                        f"{warning})"
                    )

            elif (
                rule_type
                == "OUTSIDE_RANGE"
            ):
                warning_range = rule.get(
                    "warning_range"
                )

                critical_range = rule.get(
                    "critical_range"
                )

                errors.extend(
                    validate_numeric_range(
                        warning_range,
                        (
                            f"{context}/"
                            "warning_range"
                        ),
                    )
                )

                errors.extend(
                    validate_numeric_range(
                        critical_range,
                        (
                            f"{context}/"
                            "critical_range"
                        ),
                    )
                )

                if (
                    isinstance(
                        warning_range,
                        dict,
                    )
                    and isinstance(
                        critical_range,
                        dict,
                    )
                ):
                    warning_min = (
                        warning_range.get(
                            "min"
                        )
                    )

                    warning_max = (
                        warning_range.get(
                            "max"
                        )
                    )

                    critical_min = (
                        critical_range.get(
                            "min"
                        )
                    )

                    critical_max = (
                        critical_range.get(
                            "max"
                        )
                    )

                    values = [
                        warning_min,
                        warning_max,
                        critical_min,
                        critical_max,
                    ]

                    if all(
                        isinstance(
                            value,
                            (int, float),
                        )
                        for value in values
                    ):
                        if (
                            critical_min
                            > warning_min
                            or critical_max
                            < warning_max
                        ):
                            errors.append(
                                f"{context}: "
                                "critical_range "
                                "must contain "
                                "warning_range."
                            )

            elif (
                rule_type
                == "EXPECTED_STATE"
            ):
                expected_values = rule.get(
                    "expected_values",
                    [],
                )

                serialized_values = [
                    json.dumps(
                        value,
                        sort_keys=True,
                    )
                    for value
                    in expected_values
                ]

                if (
                    len(serialized_values)
                    != len(
                        set(
                            serialized_values
                        )
                    )
                ):
                    errors.append(
                        f"{context}: "
                        "expected_values "
                        "contains duplicates."
                    )

    return errors


def validate_trend_semantics(
    policy: dict,
) -> list:
    errors = []

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        equipment_id = (
            equipment_policy.get(
                "equipment_id"
            )
        )

        for trend in equipment_policy.get(
            "trends",
            [],
        ):
            trend_id = trend.get(
                "trend_id"
            )

            context = (
                f"{equipment_id}/"
                f"{trend_id}"
            )

            warning_change = trend.get(
                "warning_change"
            )

            critical_change = trend.get(
                "critical_change"
            )

            if (
                isinstance(
                    warning_change,
                    (int, float),
                )
                and isinstance(
                    critical_change,
                    (int, float),
                )
                and (
                    critical_change
                    <= warning_change
                )
            ):
                errors.append(
                    f"{context}: "
                    "critical_change must "
                    "be greater than "
                    "warning_change "
                    f"({critical_change} <= "
                    f"{warning_change})"
                )

            sample_count = (
                trend.get(
                    "window",
                    {},
                ).get(
                    "sample_count"
                )
            )

            if (
                isinstance(
                    sample_count,
                    int,
                )
                and sample_count < 2
            ):
                errors.append(
                    f"{context}: "
                    "sample_count must "
                    "be at least 2."
                )

    return errors


def collect_generated_reason_codes(
    equipment_policy: dict,
) -> set:
    reason_codes = set()

    for rule in equipment_policy.get(
        "rules",
        [],
    ):
        reasons = rule.get(
            "reason_codes",
            {},
        )

        warning = reasons.get(
            "warning"
        )

        critical = reasons.get(
            "critical"
        )

        if warning:
            reason_codes.add(
                warning
            )

        if critical:
            reason_codes.add(
                critical
            )

    for trend in equipment_policy.get(
        "trends",
        [],
    ):
        reasons = trend.get(
            "reason_codes",
            {},
        )

        warning = reasons.get(
            "warning"
        )

        critical = reasons.get(
            "critical"
        )

        if warning:
            reason_codes.add(
                warning
            )

        if critical:
            reason_codes.add(
                critical
            )

    return reason_codes


def validate_recommendations(
    policy: dict,
) -> list:
    errors = []

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        equipment_id = (
            equipment_policy.get(
                "equipment_id"
            )
        )

        generated_reason_codes = (
            collect_generated_reason_codes(
                equipment_policy
            )
        )

        recommendations = (
            equipment_policy.get(
                "recommendations",
                {},
            )
        )

        recommendation_codes = set(
            recommendations.keys()
        )

        unknown_codes = (
            recommendation_codes
            - generated_reason_codes
        )

        missing_codes = (
            generated_reason_codes
            - recommendation_codes
        )

        if unknown_codes:
            errors.append(
                f"{equipment_id}: "
                "recommendations reference "
                "unknown Reason Codes: "
                + ", ".join(
                    sorted(
                        unknown_codes
                    )
                )
            )

        if missing_codes:
            errors.append(
                f"{equipment_id}: "
                "missing recommendations "
                "for Reason Codes: "
                + ", ".join(
                    sorted(
                        missing_codes
                    )
                )
            )

    return errors


def validate_decision_policy(
    policy: dict,
) -> list:
    errors = []

    expected_levels = {
        "NORMAL",
        "WARNING",
        "CRITICAL",
    }

    decision_policy = policy.get(
        "decision_policy",
        {},
    )

    severity_priority = (
        policy.get(
            "severity_policy",
            {},
        ).get(
            "priority",
            [],
        )
    )

    condition_levels = (
        policy.get(
            "defaults",
            {},
        ).get(
            "condition_levels",
            [],
        )
    )

    if (
        set(
            decision_policy.keys()
        )
        != expected_levels
    ):
        errors.append(
            "decision_policy must "
            "define exactly NORMAL, "
            "WARNING, CRITICAL."
        )

    if (
        set(
            severity_priority
        )
        != expected_levels
    ):
        errors.append(
            "severity_policy.priority "
            "must contain NORMAL, "
            "WARNING, CRITICAL."
        )

    if (
        set(
            condition_levels
        )
        != expected_levels
    ):
        errors.append(
            "defaults.condition_levels "
            "must contain NORMAL, "
            "WARNING, CRITICAL."
        )

    return errors


def get_policy_statistics(
    policy: dict,
) -> dict:
    equipment_policies = policy.get(
        "equipment_policies",
        [],
    )

    rules = [
        rule
        for equipment
        in equipment_policies
        for rule
        in equipment.get(
            "rules",
            [],
        )
    ]

    trends = [
        trend
        for equipment
        in equipment_policies
        for trend
        in equipment.get(
            "trends",
            [],
        )
    ]

    active_equipment_count = sum(
        1
        for equipment
        in equipment_policies
        if equipment.get(
            "enabled",
            False,
        )
    )

    active_rule_count = sum(
        1
        for rule in rules
        if rule.get(
            "enabled",
            False,
        )
    )

    active_trend_count = sum(
        1
        for trend in trends
        if trend.get(
            "enabled",
            False,
        )
    )

    reason_codes = set()

    recommendation_codes = set()

    for equipment in (
        equipment_policies
    ):
        reason_codes.update(
            collect_generated_reason_codes(
                equipment
            )
        )

        recommendation_codes.update(
            equipment.get(
                "recommendations",
                {},
            ).keys()
        )

    return {
        "equipment_count": len(
            equipment_policies
        ),
        "active_equipment_count": (
            active_equipment_count
        ),
        "rule_count": len(
            rules
        ),
        "active_rule_count": (
            active_rule_count
        ),
        "trend_count": len(
            trends
        ),
        "active_trend_count": (
            active_trend_count
        ),
        "reason_code_count": len(
            reason_codes
        ),
        "recommendation_code_count": (
            len(
                recommendation_codes
            )
        ),
    }


def validate_policy() -> tuple[
    list[str],
    dict,
]:
    registry = load_json(
        REGISTRY_FILE
    )

    policy = load_json(
        POLICY_FILE
    )

    schema = load_json(
        SCHEMA_FILE
    )

    registry_indexes = (
        build_registry_indexes(
            registry
        )
    )

    errors = []

    errors.extend(
        validate_json_schema(
            policy,
            schema,
        )
    )

    errors.extend(
        validate_identity(
            registry,
            policy,
        )
    )

    errors.extend(
        validate_equipment_coverage(
            registry,
            policy,
        )
    )

    errors.extend(
        validate_rule_ids(
            policy
        )
    )

    errors.extend(
        validate_trend_ids(
            policy
        )
    )

    errors.extend(
        validate_measurements(
            policy,
            registry_indexes,
        )
    )

    errors.extend(
        validate_rule_semantics(
            policy
        )
    )

    errors.extend(
        validate_trend_semantics(
            policy
        )
    )

    errors.extend(
        validate_recommendations(
            policy
        )
    )

    errors.extend(
        validate_decision_policy(
            policy
        )
    )

    statistics = (
        get_policy_statistics(
            policy
        )
    )

    return (
        errors,
        statistics,
    )


def main() -> None:
    print(
        "=== Factory AX Lab V2 "
        "Analytics Policy Validator ==="
    )

    try:
        errors, statistics = (
            validate_policy()
        )

    except FileNotFoundError as error:
        print(
            "VALIDATION_STATUS  = FAILED"
        )

        print(
            "FATAL_ERROR        = "
            f"File not found: "
            f"{error.filename}"
        )

        sys.exit(1)

    except json.JSONDecodeError as error:
        print(
            "VALIDATION_STATUS  = FAILED"
        )

        print(
            "FATAL_ERROR        = "
            f"Invalid JSON: {error}"
        )

        sys.exit(1)

    except Exception as error:
        print(
            "VALIDATION_STATUS  = FAILED"
        )

        print(
            "FATAL_ERROR        = "
            f"{type(error).__name__}: "
            f"{error}"
        )

        sys.exit(1)

    print(
        "POLICY             = "
        f"{POLICY_FILE.name}"
    )

    print(
        "SCHEMA             = "
        f"{SCHEMA_FILE.name}"
    )

    print(
        "EQUIPMENT          = "
        f"{statistics['equipment_count']}"
    )

    print(
        "ACTIVE_EQUIPMENT   = "
        f"{statistics['active_equipment_count']}"
    )

    print(
        "RULES              = "
        f"{statistics['rule_count']}"
    )

    print(
        "ACTIVE_RULES       = "
        f"{statistics['active_rule_count']}"
    )

    print(
        "TRENDS             = "
        f"{statistics['trend_count']}"
    )

    print(
        "ACTIVE_TRENDS      = "
        f"{statistics['active_trend_count']}"
    )

    print(
        "REASON_CODES       = "
        f"{statistics['reason_code_count']}"
    )

    print(
        "RECOMMENDATIONS    = "
        f"{statistics['recommendation_code_count']}"
    )

    if errors:
        print(
            "ERROR_COUNT        = "
            f"{len(errors)}"
        )

        print(
            "VALIDATION_STATUS  = FAILED"
        )

        for index, error in enumerate(
            errors,
            start=1,
        ):
            print(
                f"ERROR_{index:03d}          = "
                f"{error}"
            )

        sys.exit(1)

    print(
        "ERROR_COUNT        = 0"
    )

    print(
        "VALIDATION_STATUS  = OK"
    )


if __name__ == "__main__":
    main()