import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from aas.adapter_v2 import sync_condition_snapshot

REGISTRY_FILE = PROJECT_ROOT / "config" / "plant_registry.json"
POLICY_FILE = PROJECT_ROOT / "config" / "analytics_policy.json"
ANALYZER_VERSION = "2.1.0"

CONDITION_PRIORITY = {"NORMAL": 0, "WARNING": 1, "CRITICAL": 2}
SUPPORTED_RULE_TYPES = {
    "HIGH_LIMIT", "LOW_LIMIT", "OUTSIDE_RANGE", "EXPECTED_STATE"
}
UNKNOWN_BATCH_ID = "UNKNOWN"
UNKNOWN_BATCH_STATE = "UNKNOWN"


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def load_json(file_path: Path) -> dict:
    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


def normalize_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def normalize_state_value(value: Any) -> str:
    return normalize_text(value).upper()


def convert_numeric(value: Any, context: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{context}: boolean value cannot be analyzed as numeric.")
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{context}: value is not numeric: {value!r}") from error


def get_record_value(record: dict) -> Any:
    candidate_fields = ("value", "tag_value", "measurement_value", "current_value")
    for field_name in candidate_fields:
        if field_name in record:
            return record[field_name]
    raise ValueError(
        "Telemetry record does not contain a supported value field. Expected one of: "
        + ", ".join(candidate_fields) + f". Record={record}"
    )


def normalize_analysis_context(analysis_context: dict | None) -> dict:
    source = analysis_context or {}
    batch_id = (
        normalize_text(
            source.get("batch_id")
        )
        or UNKNOWN_BATCH_ID
    )
    batch_state = (
        normalize_state_value(
            source.get("batch_state")
        )
        or UNKNOWN_BATCH_STATE
    )

    raw_equipment = source.get(
        "equipment",
        {},
    )

    equipment = {}

    if isinstance(raw_equipment, dict):
        for equipment_id, context in (
            raw_equipment.items()
        ):
            if not isinstance(context, dict):
                continue

            equipment[equipment_id] = {
                **context,
                "operating_state": (
                    normalize_state_value(
                        context.get(
                            "operating_state"
                        )
                    )
                    or "UNKNOWN"
                ),
                "operating_mode": (
                    normalize_state_value(
                        context.get(
                            "operating_mode"
                        )
                    )
                    or "UNKNOWN"
                ),
                "commanded_state": (
                    normalize_state_value(
                        context.get(
                            "commanded_state"
                        )
                    )
                    or "UNKNOWN"
                ),
                "availability_state": (
                    normalize_state_value(
                        context.get(
                            "availability_state"
                        )
                    )
                    or "UNKNOWN"
                ),
            }

    return {
        "batch_id": batch_id,
        "batch_state": batch_state,
        "equipment": equipment,
    }


def build_registry_indexes(registry: dict) -> dict:
    tag_by_id = {tag["tag_id"]: tag for tag in registry["tags"]}
    equipment_by_id = {
        equipment["equipment_id"]: equipment for equipment in registry["equipment"]
    }
    tags_by_equipment = defaultdict(list)
    tags_by_equipment_and_measurement = defaultdict(lambda: defaultdict(list))
    for tag in registry["tags"]:
        if tag.get("status", "ACTIVE") != "ACTIVE":
            continue
        equipment_id = tag["equipment_id"]
        measurement_type = tag["measurement_type"]
        tags_by_equipment[equipment_id].append(tag)
        tags_by_equipment_and_measurement[equipment_id][measurement_type].append(tag)
    return {
        "tag_by_id": tag_by_id,
        "equipment_by_id": equipment_by_id,
        "tags_by_equipment": dict(tags_by_equipment),
        "tags_by_equipment_and_measurement": {
            equipment_id: dict(measurements)
            for equipment_id, measurements in tags_by_equipment_and_measurement.items()
        },
    }


def build_policy_indexes(policy: dict) -> dict:
    return {
        "equipment_policy_by_id": {
            item["equipment_id"]: item for item in policy["equipment_policies"]
        }
    }


def validate_snapshot_records(records: list[dict], registry_indexes: dict) -> None:
    errors = []
    tag_by_id = registry_indexes["tag_by_id"]
    seen_tag_ids = set()
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            errors.append(f"Record {index} is not an object.")
            continue
        tag_id = record.get("tag_id")
        if not tag_id:
            errors.append(f"Record {index} has no tag_id.")
            continue
        if tag_id in seen_tag_ids:
            errors.append(f"Duplicate telemetry record: {tag_id}")
        seen_tag_ids.add(tag_id)
        registry_tag = tag_by_id.get(tag_id)
        if registry_tag is None:
            errors.append(f"Unknown Tag: {tag_id}")
            continue
        if record.get("equipment_id") != registry_tag["equipment_id"]:
            errors.append(
                f"{tag_id} equipment mismatch: record={record.get('equipment_id')}, "
                f"registry={registry_tag['equipment_id']}"
            )
        if record.get("measurement_type") != registry_tag["measurement_type"]:
            errors.append(
                f"{tag_id} measurement mismatch: record={record.get('measurement_type')}, "
                f"registry={registry_tag['measurement_type']}"
            )
        try:
            get_record_value(record)
        except ValueError as error:
            errors.append(f"{tag_id}: {error}")
    if errors:
        raise ValueError("Telemetry snapshot validation failed:\n" + "\n".join(errors))


def group_records_by_equipment(records: Iterable[dict]) -> dict:
    grouped = defaultdict(list)
    for record in records:
        grouped[record["equipment_id"]].append(record)
    return dict(grouped)


def build_measurement_map(records: Iterable[dict]) -> dict:
    result = defaultdict(list)
    for record in records:
        result[record["measurement_type"]].append(record)
    return dict(result)


def choose_condition(current_condition: str, candidate_condition: str) -> str:
    if CONDITION_PRIORITY.get(candidate_condition, -1) > CONDITION_PRIORITY.get(current_condition, -1):
        return candidate_condition
    return current_condition


def rule_is_applicable(
    rule: dict,
    equipment_id: str,
    analysis_context: dict,
) -> bool:
    applicable_when = (
        rule.get("applicable_when")
        or {}
    )

    batch_states = applicable_when.get(
        "batch_states",
        [],
    )

    if batch_states:
        current_batch_state = (
            analysis_context[
                "batch_state"
            ]
        )
        allowed_batch_states = {
            normalize_state_value(value)
            for value in batch_states
        }
        if (
            current_batch_state
            not in allowed_batch_states
        ):
            return False

    equipment_states = applicable_when.get(
        "equipment_states",
        [],
    )
    equipment_phases = applicable_when.get(
        "equipment_phases",
        [],
    )

    equipment_context = None
    if equipment_states or equipment_phases:
        equipment_context = (
            analysis_context.get(
                "equipment",
                {},
            ).get(equipment_id)
        )
        if not isinstance(
            equipment_context,
            dict,
        ):
            return False

    if equipment_states:
        current_equipment_state = (
            normalize_state_value(
                equipment_context.get(
                    "operating_state"
                )
            )
        )
        allowed_equipment_states = {
            normalize_state_value(value)
            for value in equipment_states
        }
        if (
            current_equipment_state
            not in allowed_equipment_states
        ):
            return False

    if equipment_phases:
        current_equipment_phase = (
            normalize_state_value(
                equipment_context.get(
                    "operating_phase"
                )
            )
        )
        allowed_equipment_phases = {
            normalize_state_value(value)
            for value in equipment_phases
        }
        if (
            current_equipment_phase
            not in allowed_equipment_phases
        ):
            return False

    return True

def make_reason(source_type: str, source_id: str, equipment_id: str,
                measurement_type: str, condition: str, reason_code: str,
                detail: str, tag_id: str | None, value: Any) -> dict:
    return {
        "source_type": source_type,
        "source_id": source_id,
        "equipment_id": equipment_id,
        "measurement_type": measurement_type,
        "condition": condition,
        "reason_code": reason_code,
        "detail": detail,
        "tag_id": tag_id,
        "value": value,
    }


def evaluate_high_limit(rule: dict, equipment_id: str, record: dict) -> dict | None:
    value = convert_numeric(get_record_value(record), f"{equipment_id}/{rule['rule_id']}/{rule['measurement_type']}")
    warning = float(rule["warning_threshold"])
    critical = float(rule["critical_threshold"])
    if value >= critical:
        return make_reason("RULE", rule["rule_id"], equipment_id, rule["measurement_type"],
                           "CRITICAL", rule["reason_codes"]["critical"],
                           f"{rule['measurement_type']} value {value} is greater than or equal to critical threshold {critical}.",
                           record.get("tag_id"), value)
    if value >= warning:
        return make_reason("RULE", rule["rule_id"], equipment_id, rule["measurement_type"],
                           "WARNING", rule["reason_codes"]["warning"],
                           f"{rule['measurement_type']} value {value} is greater than or equal to warning threshold {warning}.",
                           record.get("tag_id"), value)
    return None


def evaluate_low_limit(rule: dict, equipment_id: str, record: dict) -> dict | None:
    value = convert_numeric(get_record_value(record), f"{equipment_id}/{rule['rule_id']}/{rule['measurement_type']}")
    warning = float(rule["warning_threshold"])
    critical = float(rule["critical_threshold"])
    if value <= critical:
        return make_reason("RULE", rule["rule_id"], equipment_id, rule["measurement_type"],
                           "CRITICAL", rule["reason_codes"]["critical"],
                           f"{rule['measurement_type']} value {value} is less than or equal to critical threshold {critical}.",
                           record.get("tag_id"), value)
    if value <= warning:
        return make_reason("RULE", rule["rule_id"], equipment_id, rule["measurement_type"],
                           "WARNING", rule["reason_codes"]["warning"],
                           f"{rule['measurement_type']} value {value} is less than or equal to warning threshold {warning}.",
                           record.get("tag_id"), value)
    return None


def evaluate_outside_range(rule: dict, equipment_id: str, record: dict) -> dict | None:
    value = convert_numeric(get_record_value(record), f"{equipment_id}/{rule['rule_id']}/{rule['measurement_type']}")
    wr = rule["warning_range"]
    cr = rule["critical_range"]
    wmin, wmax = float(wr["min"]), float(wr["max"])
    cmin, cmax = float(cr["min"]), float(cr["max"])
    if value <= cmin or value >= cmax:
        return make_reason("RULE", rule["rule_id"], equipment_id, rule["measurement_type"],
                           "CRITICAL", rule["reason_codes"]["critical"],
                           f"{rule['measurement_type']} value {value} is outside the critical operating range [{cmin}, {cmax}].",
                           record.get("tag_id"), value)
    if value <= wmin or value >= wmax:
        return make_reason("RULE", rule["rule_id"], equipment_id, rule["measurement_type"],
                           "WARNING", rule["reason_codes"]["warning"],
                           f"{rule['measurement_type']} value {value} is outside the warning operating range [{wmin}, {wmax}].",
                           record.get("tag_id"), value)
    return None


def evaluate_expected_state(rule: dict, equipment_id: str, record: dict) -> dict | None:
    raw_value = get_record_value(record)
    normalized_value = normalize_state_value(raw_value)
    expected_values = {normalize_state_value(value) for value in rule["expected_values"]}
    if normalized_value in expected_values:
        return None
    critical_tokens = {"ALARM", "CRITICAL", "FAULT", "FAILED", "FAIL", "TRIP", "TRIPPED", "EMERGENCY", "SHUTDOWN"}
    is_critical = any(token in normalized_value for token in critical_tokens)
    condition = "CRITICAL" if is_critical else "WARNING"
    reason_key = "critical" if is_critical else "warning"
    return make_reason(
        "RULE", rule["rule_id"], equipment_id, rule["measurement_type"], condition,
        rule["reason_codes"][reason_key],
        f"{rule['measurement_type']} value {raw_value!r} is not one of the expected states: " + ", ".join(sorted(expected_values)) + ".",
        record.get("tag_id"), raw_value,
    )


def evaluate_rule_record(rule: dict, equipment_id: str, record: dict) -> dict | None:
    rule_type = rule["rule_type"]
    if rule_type not in SUPPORTED_RULE_TYPES:
        raise ValueError(f"Unsupported rule_type: {rule_type}")
    handlers = {
        "HIGH_LIMIT": evaluate_high_limit,
        "LOW_LIMIT": evaluate_low_limit,
        "OUTSIDE_RANGE": evaluate_outside_range,
        "EXPECTED_STATE": evaluate_expected_state,
    }
    return handlers[rule_type](rule, equipment_id, record)


def find_recommendations(equipment_policy: dict, reason_codes: Iterable[str]) -> list:
    recommendations = []
    policy_recommendations = equipment_policy.get("recommendations", {})
    for reason_code in sorted(set(reason_codes)):
        for recommendation in policy_recommendations.get(reason_code, []):
            if recommendation not in recommendations:
                recommendations.append(recommendation)
    return recommendations


def build_normal_result(equipment_id: str, equipment_name: str,
                        decision_policy: dict, evaluated_at: str) -> dict:
    decision = decision_policy["NORMAL"]
    return {
        "equipment_id": equipment_id,
        "equipment_name": equipment_name,
        "overall_condition": "NORMAL",
        "severity": decision["severity"],
        "current_decision": decision["decision"],
        "reason_codes": [],
        "reasons": [],
        "recommendations": [],
        "rules_configured": 0,
        "rules_applicable": 0,
        "rules_evaluated": 0,
        "rules_skipped_context": 0,
        "skipped_rule_ids": [],
        "missing_measurements": [],
        "evaluation_errors": [],
        "evaluated_at": evaluated_at,
    }


def evaluate_equipment(equipment_id: str, equipment_name: str,
                       equipment_policy: dict, records: list[dict],
                       decision_policy: dict, analysis_context: dict,
                       evaluated_at: str) -> dict:
    result = build_normal_result(equipment_id, equipment_name, decision_policy, evaluated_at)
    rules = [r for r in equipment_policy.get("rules", []) if r.get("enabled", False)]
    result["rules_configured"] = len(rules)
    if not equipment_policy.get("enabled", False):
        result["current_decision"] = "POLICY_DISABLED"
        return result

    measurement_map = build_measurement_map(records)
    condition = "NORMAL"
    reasons = []
    missing_measurements = []
    evaluation_errors = []
    skipped_rule_ids = []
    rules_applicable = 0
    rules_evaluated = 0

    for rule in rules:
        if not rule_is_applicable(
            rule,
            equipment_id,
            analysis_context,
        ):
            skipped_rule_ids.append(rule["rule_id"])
            continue

        rules_applicable += 1
        measurement_type = rule["measurement_type"]
        measurement_records = measurement_map.get(measurement_type, [])
        if not measurement_records:
            missing_measurements.append(measurement_type)
            continue

        rules_evaluated += 1
        for record in measurement_records:
            try:
                reason = evaluate_rule_record(rule, equipment_id, record)
            except ValueError as error:
                evaluation_errors.append(f"{rule['rule_id']}: {error}")
                continue
            if reason is None:
                continue
            reasons.append(reason)
            condition = choose_condition(condition, reason["condition"])

    reason_codes = sorted({reason["reason_code"] for reason in reasons})
    decision = decision_policy[condition]
    result.update({
        "overall_condition": condition,
        "severity": decision["severity"],
        "current_decision": decision["decision"],
        "reason_codes": reason_codes,
        "reasons": reasons,
        "recommendations": find_recommendations(equipment_policy, reason_codes),
        "rules_applicable": rules_applicable,
        "rules_evaluated": rules_evaluated,
        "rules_triggered": len(reasons),
        "rules_skipped_context": len(skipped_rule_ids),
        "skipped_rule_ids": sorted(skipped_rule_ids),
        "missing_measurements": sorted(set(missing_measurements)),
        "evaluation_errors": evaluation_errors,
    })
    return result


def aggregate_plant_condition(plant_id: str, equipment_results: dict,
                              decision_policy: dict, evaluated_at: str) -> dict:
    condition = "NORMAL"
    abnormal, critical, warning = [], [], []
    reason_codes = set()
    for equipment_id, result in equipment_results.items():
        equipment_condition = result["overall_condition"]
        condition = choose_condition(condition, equipment_condition)
        if equipment_condition != "NORMAL":
            abnormal.append(equipment_id)
        if equipment_condition == "CRITICAL":
            critical.append(equipment_id)
        elif equipment_condition == "WARNING":
            warning.append(equipment_id)
        for reason_code in result["reason_codes"]:
            reason_codes.add(f"{equipment_id}:{reason_code}")
    decision = decision_policy[condition]
    return {
        "plant_id": plant_id,
        "overall_condition": condition,
        "severity": decision["severity"],
        "current_decision": decision["decision"],
        "reason_codes": sorted(reason_codes),
        "equipment_count": len(equipment_results),
        "normal_count": sum(1 for r in equipment_results.values() if r["overall_condition"] == "NORMAL"),
        "warning_count": len(warning),
        "critical_count": len(critical),
        "abnormal_equipment_ids": sorted(abnormal),
        "warning_equipment_ids": sorted(warning),
        "critical_equipment_ids": sorted(critical),
        "evaluated_at": evaluated_at,
    }


def analyze_snapshot(records: Iterable[dict], analysis_context: dict | None = None,
                     evaluated_at: str | None = None) -> dict:
    registry = load_json(REGISTRY_FILE)
    policy = load_json(POLICY_FILE)
    registry_indexes = build_registry_indexes(registry)
    policy_indexes = build_policy_indexes(policy)
    records = list(records)
    validate_snapshot_records(records, registry_indexes)
    context = normalize_analysis_context(analysis_context)
    if evaluated_at is None:
        evaluated_at = utc_now_text()

    records_by_equipment = group_records_by_equipment(records)
    equipment_results = {}
    for equipment in registry["equipment"]:
        equipment_id = equipment["equipment_id"]
        equipment_name = equipment.get("equipment_name", equipment_id)
        equipment_policy = policy_indexes["equipment_policy_by_id"][equipment_id]
        equipment_records = records_by_equipment.get(equipment_id, [])
        equipment_results[equipment_id] = evaluate_equipment(
            equipment_id, equipment_name, equipment_policy, equipment_records,
            policy["decision_policy"], context, evaluated_at,
        )

    plant_result = aggregate_plant_condition(
        registry["plant"]["plant_id"], equipment_results,
        policy["decision_policy"], evaluated_at,
    )
    total_configured = sum(r["rules_configured"] for r in equipment_results.values())
    total_applicable = sum(r["rules_applicable"] for r in equipment_results.values())
    total_evaluated = sum(r["rules_evaluated"] for r in equipment_results.values())
    total_triggered = sum(r["rules_triggered"] for r in equipment_results.values())
    total_skipped = sum(r["rules_skipped_context"] for r in equipment_results.values())
    evaluation_error_count = sum(len(r["evaluation_errors"]) for r in equipment_results.values())
    missing_measurement_count = sum(len(r["missing_measurements"]) for r in equipment_results.values())

    return {
        "analyzer_version": ANALYZER_VERSION,
        "policy_id": policy["policy_id"],
        "context": context,
        "plant": plant_result,
        "equipment": equipment_results,
        "summary": {
            "telemetry_record_count": len(records),
            "equipment_count": len(equipment_results),
            "rules_configured": total_configured,
            "rules_applicable": total_applicable,
            "rules_evaluated": total_evaluated,
            "rules_triggered": total_triggered,
            "rules_skipped_context": total_skipped,
            "evaluation_error_count": evaluation_error_count,
            "missing_measurement_count": missing_measurement_count,
            "trend_evaluation_enabled": False,
        },
        "evaluated_at": evaluated_at,
    }


def build_basyx_conditions(analysis_result: dict) -> tuple[dict, dict]:
    plant = analysis_result["plant"]
    plant_condition = {
        "OverallCondition": plant["overall_condition"],
        "Severity": plant["severity"],
        "CurrentDecision": plant["current_decision"],
        "ReasonCodes": plant["reason_codes"],
        "LastEvaluationTimestamp": plant["evaluated_at"],
    }
    equipment_conditions = {}
    for equipment_id, result in analysis_result["equipment"].items():
        equipment_conditions[equipment_id] = {
            "OverallCondition": result["overall_condition"],
            "Severity": result["severity"],
            "CurrentDecision": result["current_decision"],
            "ReasonCodes": result["reason_codes"],
            "LastEvaluationTimestamp": result["evaluated_at"],
        }
    return plant_condition, equipment_conditions


def sync_analysis_to_basyx(analysis_result: dict) -> dict:
    plant_condition, equipment_conditions = build_basyx_conditions(analysis_result)
    return sync_condition_snapshot(
        plant_condition=plant_condition,
        equipment_conditions=equipment_conditions,
        evaluated_at=analysis_result["evaluated_at"],
    )


def choose_normal_numeric_value(rule: dict) -> float:
    rule_type = rule["rule_type"]
    if rule_type == "HIGH_LIMIT":
        warning = float(rule["warning_threshold"])
        return warning - max(abs(warning) * 0.1, 1.0)
    if rule_type == "LOW_LIMIT":
        warning = float(rule["warning_threshold"])
        return warning + max(abs(warning) * 0.1, 1.0)
    if rule_type == "OUTSIDE_RANGE":
        wr = rule["warning_range"]
        return (float(wr["min"]) + float(wr["max"])) / 2.0
    raise ValueError(f"Normal numeric value cannot be generated for {rule_type}.")


def choose_normal_value_for_rules(
    rules: list[dict],
) -> Any:
    if not rules:
        return 0.0

    rule_types = {
        rule["rule_type"]
        for rule in rules
    }

    if rule_types == {"EXPECTED_STATE"}:
        expected_sets = [
            {
                normalize_state_value(value)
                for value in rule["expected_values"]
            }
            for rule in rules
        ]

        common_values = set.intersection(
            *expected_sets
        )

        if not common_values:
            raise RuntimeError(
                "Self-test cannot find a common "
                "EXPECTED_STATE normal value for: "
                + ", ".join(
                    rule["rule_id"]
                    for rule in rules
                )
            )

        return sorted(common_values)[0]

    numeric_rules = [
        rule
        for rule in rules
        if rule["rule_type"]
        in {
            "HIGH_LIMIT",
            "LOW_LIMIT",
            "OUTSIDE_RANGE",
        }
    ]

    if len(numeric_rules) != len(rules):
        raise RuntimeError(
            "Self-test cannot mix numeric and "
            "state Rules for one measurement: "
            + ", ".join(
                rule["rule_id"]
                for rule in rules
            )
        )

    lower_bound = float("-inf")
    upper_bound = float("inf")

    for rule in numeric_rules:
        rule_type = rule["rule_type"]

        if rule_type == "HIGH_LIMIT":
            upper_bound = min(
                upper_bound,
                float(
                    rule["warning_threshold"]
                ),
            )

        elif rule_type == "LOW_LIMIT":
            lower_bound = max(
                lower_bound,
                float(
                    rule["warning_threshold"]
                ),
            )

        elif rule_type == "OUTSIDE_RANGE":
            warning_range = rule[
                "warning_range"
            ]
            lower_bound = max(
                lower_bound,
                float(
                    warning_range["min"]
                ),
            )
            upper_bound = min(
                upper_bound,
                float(
                    warning_range["max"]
                ),
            )

    epsilon = 0.001

    finite_lower = (
        lower_bound != float("-inf")
    )
    finite_upper = (
        upper_bound != float("inf")
    )

    if finite_lower and finite_upper:
        if lower_bound >= upper_bound:
            raise RuntimeError(
                "Self-test Rules have no common "
                "normal numeric interval: "
                + ", ".join(
                    rule["rule_id"]
                    for rule in rules
                )
            )

        return (
            lower_bound
            + upper_bound
        ) / 2.0

    if finite_lower:
        offset = max(
            abs(lower_bound) * 0.1,
            1.0,
        )
        return lower_bound + max(
            offset,
            epsilon,
        )

    if finite_upper:
        offset = max(
            abs(upper_bound) * 0.1,
            1.0,
        )
        return upper_bound - max(
            offset,
            epsilon,
        )

    return 0.0


def build_self_test_records(
    registry: dict,
    policy: dict,
    analysis_context: dict,
) -> list:
    policy_by_equipment = {
        equipment_policy[
            "equipment_id"
        ]: equipment_policy
        for equipment_policy
        in policy["equipment_policies"]
    }

    rules_by_equipment_and_measurement = (
        defaultdict(
            lambda: defaultdict(list)
        )
    )

    for (
        equipment_id,
        equipment_policy,
    ) in policy_by_equipment.items():
        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            if not rule.get(
                "enabled",
                False,
            ):
                continue

            if not rule_is_applicable(
                rule,
                equipment_id,
                analysis_context,
            ):
                continue

            rules_by_equipment_and_measurement[
                equipment_id
            ][
                rule[
                    "measurement_type"
                ]
            ].append(
                rule
            )

    evaluated_at = utc_now_text()
    records = []

    for tag in registry["tags"]:
        if tag.get(
            "status",
            "ACTIVE",
        ) != "ACTIVE":
            continue

        equipment_id = tag[
            "equipment_id"
        ]
        measurement_type = tag[
            "measurement_type"
        ]

        applicable_rules = (
            rules_by_equipment_and_measurement[
                equipment_id
            ].get(
                measurement_type,
                [],
            )
        )

        value: Any = 0.0

        if applicable_rules:
            value = choose_normal_value_for_rules(
                applicable_rules
            )

        records.append(
            {
                "timestamp": evaluated_at,
                "tag_id": tag["tag_id"],
                "equipment_id": equipment_id,
                "measurement_type": (
                    measurement_type
                ),
                "quality_status": "GOOD",
                "value": value,
            }
        )

    return records

def collect_policy_batch_states(policy: dict) -> list[str]:
    states = set()
    for equipment_policy in policy["equipment_policies"]:
        for rule in equipment_policy.get("rules", []):
            if not rule.get("enabled", False):
                continue
            for state in (rule.get("applicable_when") or {}).get("batch_states", []):
                normalized = normalize_state_value(state)
                if normalized:
                    states.add(normalized)
    return sorted(states)


def build_self_test_equipment_context(
    policy: dict,
    batch_state: str,
) -> dict:
    equipment_context = {}

    for equipment_policy in policy[
        "equipment_policies"
    ]:
        equipment_id = equipment_policy[
            "equipment_id"
        ]

        candidate_states = []
        candidate_phases = []

        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            if not rule.get(
                "enabled",
                False,
            ):
                continue

            applicable_when = (
                rule.get("applicable_when")
                or {}
            )

            batch_states = applicable_when.get(
                "batch_states",
                [],
            )

            if (
                batch_states
                and batch_state
                not in {
                    normalize_state_value(value)
                    for value in batch_states
                }
            ):
                continue

            candidate_states.extend(
                applicable_when.get(
                    "equipment_states",
                    [],
                )
            )
            candidate_phases.extend(
                applicable_when.get(
                    "equipment_phases",
                    [],
                )
            )

        operating_state = (
            normalize_state_value(
                candidate_states[0]
            )
            if candidate_states
            else "RUNNING"
        )

        operating_phase = (
            normalize_state_value(
                candidate_phases[0]
            )
            if candidate_phases
            else "STABLE"
        )

        equipment_context[equipment_id] = {
            "operating_state": operating_state,
            "operating_phase": operating_phase,
            "phase_seconds": 10,
            "operating_mode": "AUTO",
            "commanded_state": "RUNNING",
            "availability_state": "AVAILABLE",
            "source": {
                "source_type": "SELF_TEST",
                "source_id": "ANALYZER_SELF_TEST",
            },
            "service_demand": {},
            "control_targets": {},
        }

    return equipment_context

def run_self_test() -> dict:
    registry = load_json(REGISTRY_FILE)
    policy = load_json(POLICY_FILE)
    states = collect_policy_batch_states(policy)
    if not states:
        states = [UNKNOWN_BATCH_STATE]

    covered_rule_ids = set()
    state_results = {}
    for state in states:
        analysis_context = {
            "batch_id": (
                "BATCH-SELF-TEST"
            ),
            "batch_state": state,
            "equipment": (
                build_self_test_equipment_context(
                    policy,
                    state,
                )
            ),
        }

        records = build_self_test_records(
            registry,
            policy,
            analysis_context,
        )

        result = analyze_snapshot(
            records,
            analysis_context=(
                analysis_context
            ),
            evaluated_at=utc_now_text(),
        )
        if result["plant"]["overall_condition"] != "NORMAL":
            raise RuntimeError(f"Self-test Plant Condition is not NORMAL for state {state}.")
        abnormal = [eid for eid, item in result["equipment"].items() if item["overall_condition"] != "NORMAL"]
        if abnormal:
            raise RuntimeError(f"Self-test generated abnormal Equipment for state {state}: " + ", ".join(abnormal))
        for equipment_policy in policy["equipment_policies"]:
            for rule in equipment_policy.get("rules", []):
                if (
                    rule.get(
                        "enabled",
                        False,
                    )
                    and rule_is_applicable(
                        rule,
                        equipment_policy[
                            "equipment_id"
                        ],
                        result["context"],
                    )
                ):
                    covered_rule_ids.add(
                        rule["rule_id"]
                    )
        state_results[state] = result

    enabled_rule_ids = {
        rule["rule_id"]
        for equipment_policy in policy["equipment_policies"]
        for rule in equipment_policy.get("rules", [])
        if rule.get("enabled", False)
    }
    missing = sorted(enabled_rule_ids - covered_rule_ids)
    if missing:
        raise RuntimeError("Self-test did not cover enabled Rules: " + ", ".join(missing))

    return {
        "analyzer_version": ANALYZER_VERSION,
        "policy_id": policy["policy_id"],
        "states_tested": states,
        "enabled_rule_count": len(enabled_rule_ids),
        "covered_rule_count": len(covered_rule_ids),
        "state_results": state_results,
        "self_test": "OK",
    }


def load_snapshot_file(snapshot_file: Path) -> list:
    data = load_json(snapshot_file)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for candidate_key in ("records", "telemetry", "values"):
            candidate = data.get(candidate_key)
            if isinstance(candidate, list):
                return candidate
    raise ValueError("Snapshot JSON must be an array or an object containing records, telemetry, or values array.")


def print_analysis_result(result: dict, show_normal: bool) -> None:
    plant = result["plant"]
    summary = result["summary"]
    context = result["context"]
    print("=== Factory AX Lab V2 Rule Analyzer ===")
    print(f"Analyzer version : {result['analyzer_version']}")
    print(f"Policy           : {result['policy_id']}")
    print(f"Batch ID         : {context['batch_id']}")
    print(f"Batch state      : {context['batch_state']}")
    print(
        f"Equipment ctx    : "
        f"{len(context.get('equipment', {}))}"
    )
    print(f"Telemetry        : {summary['telemetry_record_count']}")
    print(f"Rules configured : {summary['rules_configured']}")
    print(f"Rules applicable : {summary['rules_applicable']}")
    print(f"Rules evaluated  : {summary['rules_evaluated']}")
    print(f"Rules skipped    : {summary['rules_skipped_context']}")
    print(f"Rules triggered  : {summary['rules_triggered']}")
    print(f"Plant condition  : {plant['overall_condition']}")
    print(f"Plant severity   : {plant['severity']}")
    print(f"Plant decision   : {plant['current_decision']}")
    print(f"Equipment counts : NORMAL={plant['normal_count']}, WARNING={plant['warning_count']}, CRITICAL={plant['critical_count']}")
    print()
    for equipment_id in sorted(result["equipment"]):
        equipment = result["equipment"][equipment_id]
        if not show_normal and equipment["overall_condition"] == "NORMAL":
            continue
        print(f"{equipment_id} | {equipment['equipment_name']} | {equipment['overall_condition']} | {equipment['severity']} | {equipment['current_decision']}")
        if equipment["skipped_rule_ids"]:
            print("  Skipped: " + ", ".join(equipment["skipped_rule_ids"]))
        for reason in equipment["reasons"]:
            print(f"  Reason : {reason['reason_code']} | {reason['detail']}")
        for recommendation in equipment["recommendations"]:
            print(f"  Action : {recommendation}")
        if equipment["missing_measurements"]:
            print("  Missing: " + ", ".join(equipment["missing_measurements"]))
        for error in equipment["evaluation_errors"]:
            print(f"  Error  : {error}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Factory AX Lab V2 policy-driven Rule Analyzer")
    parser.add_argument("--self-test", action="store_true", help="Run context-aware synthetic Rule self-test.")
    parser.add_argument("--snapshot", type=Path, help="Analyze a telemetry snapshot JSON file.")
    parser.add_argument("--batch-id", default=UNKNOWN_BATCH_ID, help="Batch ID for snapshot analysis.")
    parser.add_argument("--batch-state", default=UNKNOWN_BATCH_STATE, help="Current Batch State for Rule applicability.")
    parser.add_argument("--sync-basyx", action="store_true", help="Synchronize analysis results to BaSyx ConditionMonitoring.")
    parser.add_argument("--show-normal", action="store_true", help="Show NORMAL Equipment in console output.")
    args = parser.parse_args()

    if args.self_test:
        result = run_self_test()
        print("=== Factory AX Lab V2 Context-Aware Analyzer Self-Test ===")
        print(f"Analyzer version : {result['analyzer_version']}")
        print(f"Policy           : {result['policy_id']}")
        print("States tested    : " + ", ".join(result["states_tested"]))
        print(f"Enabled Rules    : {result['enabled_rule_count']}")
        print(f"Covered Rules    : {result['covered_rule_count']}")
        print("SELF_TEST        = OK")
        print("BASYX_UPDATED    = False")
        return

    if args.snapshot:
        records = load_snapshot_file(args.snapshot)
        result = analyze_snapshot(
            records,
            analysis_context={"batch_id": args.batch_id, "batch_state": args.batch_state},
        )
        print_analysis_result(result, show_normal=args.show_normal)
        if args.sync_basyx:
            basyx_result = sync_analysis_to_basyx(result)
            print()
            print(f"BASYX_UPDATED    = {basyx_result['updated_properties']}")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
