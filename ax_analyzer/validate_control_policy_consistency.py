import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema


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

POLICY_SCHEMA_FILE = (
    PROJECT_ROOT
    / "config"
    / "analytics_policy.schema.json"
)

CONTROL_INTENT_FILE = (
    PROJECT_ROOT
    / "config"
    / "control_intent_profile.json"
)

CONTROL_INTENT_SCHEMA_FILE = (
    PROJECT_ROOT
    / "config"
    / "control_intent_profile.schema.json"
)

VALIDATOR_VERSION = "1.0.0"

SEVERITY_ORDER = {
    "INFO": 0,
    "WARNING": 1,
    "ERROR": 2,
}

SUPPORTED_NUMERIC_RULE_TYPES = {
    "HIGH_LIMIT",
    "LOW_LIMIT",
    "OUTSIDE_RANGE",
}


@dataclass
class Finding:
    finding_id: str
    severity: str
    code: str
    message: str
    rule_id: str | None = None
    equipment_id: str | None = None
    batch_state: str | None = None
    measurement_type: str | None = None
    target_value: Any = None
    warning_threshold: Any = None
    critical_threshold: Any = None
    margin_value: float | None = None
    margin_ratio: float | None = None
    details: dict | None = None


class FindingCollector:
    def __init__(self) -> None:
        self._findings: list[Finding] = []

    def add(
        self,
        severity: str,
        code: str,
        message: str,
        **kwargs,
    ) -> None:
        finding_id = (
            f"FIND-{len(self._findings) + 1:05d}"
        )

        self._findings.append(
            Finding(
                finding_id=finding_id,
                severity=severity,
                code=code,
                message=message,
                **kwargs,
            )
        )

    @property
    def findings(self) -> list[Finding]:
        return list(self._findings)

    def count(self, severity: str) -> int:
        return sum(
            1
            for finding in self._findings
            if finding.severity == severity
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


def validate_json_schema(
    instance_file: Path,
    schema_file: Path,
    document_name: str,
) -> None:
    instance = load_json(
        instance_file
    )

    schema = load_json(
        schema_file
    )

    try:
        jsonschema.validate(
            instance=instance,
            schema=schema,
        )

    except jsonschema.ValidationError as error:
        location = ".".join(
            str(part)
            for part in error.absolute_path
        )

        if not location:
            location = "<root>"

        raise ValueError(
            f"{document_name} schema validation "
            f"failed at {location}: "
            f"{error.message}"
        ) from error


def normalize_state(
    value: Any,
) -> str:
    if value is None:
        return ""

    return str(value).strip().upper()


def build_registry_indexes(
    registry: dict,
) -> dict:
    equipment_by_id = {
        equipment["equipment_id"]: (
            equipment
        )
        for equipment in registry[
            "equipment"
        ]
    }

    measurements_by_equipment = {}

    for tag in registry["tags"]:
        equipment_id = tag[
            "equipment_id"
        ]

        measurement_type = tag[
            "measurement_type"
        ]

        measurements_by_equipment.setdefault(
            equipment_id,
            set(),
        ).add(
            measurement_type
        )

    return {
        "equipment_by_id": (
            equipment_by_id
        ),
        "measurements_by_equipment": (
            measurements_by_equipment
        ),
    }


def get_enabled_rules(
    policy: dict,
) -> list[tuple[str, dict]]:
    rules = []

    for equipment_policy in policy[
        "equipment_policies"
    ]:
        equipment_id = equipment_policy[
            "equipment_id"
        ]

        if not equipment_policy.get(
            "enabled",
            False,
        ):
            continue

        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            if not rule.get(
                "enabled",
                False,
            ):
                continue

            rules.append(
                (
                    equipment_id,
                    rule,
                )
            )

    return rules


def get_applicable_states(
    rule: dict,
    available_states: set[str],
) -> set[str]:
    configured_states = (
        rule.get(
            "applicable_when"
        )
        or {}
    ).get(
        "batch_states",
        [],
    )

    if not configured_states:
        return set(
            available_states
        )

    return {
        normalize_state(state)
        for state in configured_states
    }


def validate_references(
    registry: dict,
    policy: dict,
    control_intent: dict,
    indexes: dict,
    findings: FindingCollector,
) -> dict:
    registry_plant_id = registry[
        "plant"
    ][
        "plant_id"
    ]

    profile_plant_id = control_intent[
        "plant_id"
    ]

    if registry_plant_id != profile_plant_id:
        findings.add(
            "ERROR",
            "PLANT_ID_MISMATCH",
            (
                "Control Intent plant_id does not "
                "match Plant Registry."
            ),
            details={
                "registry_plant_id": (
                    registry_plant_id
                ),
                "profile_plant_id": (
                    profile_plant_id
                ),
            },
        )

    equipment_by_id = indexes[
        "equipment_by_id"
    ]

    referenced_equipment_ids = set()

    for batch_state, state_intent in (
        control_intent[
            "batch_states"
        ].items()
    ):
        for equipment_id in state_intent[
            "equipment"
        ]:
            referenced_equipment_ids.add(
                equipment_id
            )

            if equipment_id not in (
                equipment_by_id
            ):
                findings.add(
                    "ERROR",
                    "UNKNOWN_EQUIPMENT_REFERENCE",
                    (
                        f"Control Intent references unknown "
                        f"Equipment {equipment_id}."
                    ),
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                )

    enabled_rules = get_enabled_rules(
        policy
    )

    measurements_by_equipment = indexes[
        "measurements_by_equipment"
    ]

    for equipment_id, rule in enabled_rules:
        rule_id = rule[
            "rule_id"
        ]

        measurement_type = rule[
            "measurement_type"
        ]

        if equipment_id not in equipment_by_id:
            findings.add(
                "ERROR",
                "RULE_UNKNOWN_EQUIPMENT",
                (
                    f"Rule {rule_id} references unknown "
                    f"Equipment {equipment_id}."
                ),
                rule_id=rule_id,
                equipment_id=equipment_id,
                measurement_type=measurement_type,
            )
            continue

        equipment_measurements = (
            measurements_by_equipment.get(
                equipment_id,
                set(),
            )
        )

        if measurement_type not in (
            equipment_measurements
        ):
            findings.add(
                "ERROR",
                "RULE_MEASUREMENT_NOT_MAPPED",
                (
                    f"Rule {rule_id} measurement "
                    f"{measurement_type} is not mapped "
                    f"to {equipment_id} in Plant Registry."
                ),
                rule_id=rule_id,
                equipment_id=equipment_id,
                measurement_type=measurement_type,
            )

    return {
        "registry_equipment_count": len(
            equipment_by_id
        ),
        "referenced_equipment_count": len(
            referenced_equipment_ids
        ),
    }


def validate_threshold_order(
    enabled_rules: list[tuple[str, dict]],
    findings: FindingCollector,
) -> None:
    for equipment_id, rule in enabled_rules:
        rule_id = rule[
            "rule_id"
        ]

        rule_type = rule[
            "rule_type"
        ]

        measurement_type = rule[
            "measurement_type"
        ]

        if rule_type == "HIGH_LIMIT":
            warning = float(
                rule[
                    "warning_threshold"
                ]
            )

            critical = float(
                rule[
                    "critical_threshold"
                ]
            )

            if not warning < critical:
                findings.add(
                    "ERROR",
                    "INVALID_HIGH_LIMIT_ORDER",
                    (
                        f"Rule {rule_id} requires "
                        "warning_threshold < "
                        "critical_threshold."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    measurement_type=(
                        measurement_type
                    ),
                    warning_threshold=warning,
                    critical_threshold=critical,
                )

        elif rule_type == "LOW_LIMIT":
            warning = float(
                rule[
                    "warning_threshold"
                ]
            )

            critical = float(
                rule[
                    "critical_threshold"
                ]
            )

            if not critical < warning:
                findings.add(
                    "ERROR",
                    "INVALID_LOW_LIMIT_ORDER",
                    (
                        f"Rule {rule_id} requires "
                        "critical_threshold < "
                        "warning_threshold."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    measurement_type=(
                        measurement_type
                    ),
                    warning_threshold=warning,
                    critical_threshold=critical,
                )

        elif rule_type == "OUTSIDE_RANGE":
            warning_range = rule[
                "warning_range"
            ]

            critical_range = rule[
                "critical_range"
            ]

            warning_min = float(
                warning_range["min"]
            )

            warning_max = float(
                warning_range["max"]
            )

            critical_min = float(
                critical_range["min"]
            )

            critical_max = float(
                critical_range["max"]
            )

            valid = (
                critical_min
                <= warning_min
                < warning_max
                <= critical_max
            )

            if not valid:
                findings.add(
                    "ERROR",
                    "INVALID_RANGE_ORDER",
                    (
                        f"Rule {rule_id} range order "
                        "is inconsistent."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    measurement_type=(
                        measurement_type
                    ),
                    details={
                        "warning_range": (
                            warning_range
                        ),
                        "critical_range": (
                            critical_range
                        ),
                    },
                )


def classify_target_zone(
    rule: dict,
    target_value: float,
) -> tuple[str, float | None, float | None]:
    rule_type = rule[
        "rule_type"
    ]

    if rule_type == "LOW_LIMIT":
        warning = float(
            rule[
                "warning_threshold"
            ]
        )

        critical = float(
            rule[
                "critical_threshold"
            ]
        )

        margin = target_value - warning

        denominator = max(
            abs(target_value),
            1e-12,
        )

        margin_ratio = (
            margin / denominator
        )

        if target_value <= critical:
            return (
                "CRITICAL",
                margin,
                margin_ratio,
            )

        if target_value <= warning:
            return (
                "WARNING",
                margin,
                margin_ratio,
            )

        return (
            "NORMAL",
            margin,
            margin_ratio,
        )

    if rule_type == "HIGH_LIMIT":
        warning = float(
            rule[
                "warning_threshold"
            ]
        )

        critical = float(
            rule[
                "critical_threshold"
            ]
        )

        margin = warning - target_value

        denominator = max(
            abs(target_value),
            1e-12,
        )

        margin_ratio = (
            margin / denominator
        )

        if target_value >= critical:
            return (
                "CRITICAL",
                margin,
                margin_ratio,
            )

        if target_value >= warning:
            return (
                "WARNING",
                margin,
                margin_ratio,
            )

        return (
            "NORMAL",
            margin,
            margin_ratio,
        )

    if rule_type == "OUTSIDE_RANGE":
        warning_range = rule[
            "warning_range"
        ]

        critical_range = rule[
            "critical_range"
        ]

        warning_min = float(
            warning_range["min"]
        )

        warning_max = float(
            warning_range["max"]
        )

        critical_min = float(
            critical_range["min"]
        )

        critical_max = float(
            critical_range["max"]
        )

        if (
            target_value <= critical_min
            or target_value >= critical_max
        ):
            return (
                "CRITICAL",
                None,
                None,
            )

        if (
            target_value <= warning_min
            or target_value >= warning_max
        ):
            return (
                "WARNING",
                None,
                None,
            )

        lower_margin = (
            target_value - warning_min
        )

        upper_margin = (
            warning_max - target_value
        )

        margin = min(
            lower_margin,
            upper_margin,
        )

        denominator = max(
            abs(target_value),
            1e-12,
        )

        return (
            "NORMAL",
            margin,
            margin / denominator,
        )

    return (
        "NOT_SUPPORTED",
        None,
        None,
    )


def validate_target_thresholds(
    enabled_rules: list[tuple[str, dict]],
    control_intent: dict,
    findings: FindingCollector,
) -> dict:
    states = {
        normalize_state(state)
        for state in control_intent[
            "batch_states"
        ]
    }

    validation_policy = control_intent[
        "validation_policy"
    ]

    minimum_margin_ratio = float(
        validation_policy[
            "minimum_warning_margin_ratio"
        ]
    )

    recommended_margin_ratio = float(
        validation_policy[
            "recommended_warning_margin_ratio"
        ]
    )

    checks = 0
    matches = 0

    for equipment_id, rule in enabled_rules:
        if rule[
            "rule_type"
        ] not in SUPPORTED_NUMERIC_RULE_TYPES:
            continue

        rule_id = rule[
            "rule_id"
        ]

        measurement_type = rule[
            "measurement_type"
        ]

        applicable_states = (
            get_applicable_states(
                rule,
                states,
            )
        )

        for batch_state in sorted(
            applicable_states
        ):
            state_intent = control_intent[
                "batch_states"
            ].get(
                batch_state
            )

            if state_intent is None:
                findings.add(
                    "ERROR",
                    "RULE_UNKNOWN_BATCH_STATE",
                    (
                        f"Rule {rule_id} references "
                        f"undefined Batch State "
                        f"{batch_state}."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                    measurement_type=(
                        measurement_type
                    ),
                )
                continue

            equipment_intent = (
                state_intent[
                    "equipment"
                ].get(
                    equipment_id,
                    {},
                )
            )

            targets = equipment_intent.get(
                "control_targets",
                {},
            )

            if measurement_type not in targets:
                continue

            target_value = targets[
                measurement_type
            ]

            if isinstance(
                target_value,
                bool,
            ) or not isinstance(
                target_value,
                (
                    int,
                    float,
                ),
            ):
                findings.add(
                    "WARNING",
                    "NON_NUMERIC_TARGET_SKIPPED",
                    (
                        f"Target for {equipment_id}/"
                        f"{measurement_type} in "
                        f"{batch_state} is not numeric."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                    measurement_type=(
                        measurement_type
                    ),
                    target_value=target_value,
                )
                continue

            matches += 1
            checks += 1

            target_value = float(
                target_value
            )

            (
                zone,
                margin_value,
                margin_ratio,
            ) = classify_target_zone(
                rule,
                target_value,
            )

            warning_threshold = rule.get(
                "warning_threshold"
            )

            critical_threshold = rule.get(
                "critical_threshold"
            )

            if zone == "CRITICAL":
                findings.add(
                    "ERROR",
                    "NORMAL_TARGET_IN_CRITICAL_ZONE",
                    (
                        f"Normal target {target_value} for "
                        f"{equipment_id}/{measurement_type} "
                        f"in {batch_state} is inside the "
                        "critical zone."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                    measurement_type=(
                        measurement_type
                    ),
                    target_value=target_value,
                    warning_threshold=(
                        warning_threshold
                    ),
                    critical_threshold=(
                        critical_threshold
                    ),
                    margin_value=margin_value,
                    margin_ratio=margin_ratio,
                )

            elif zone == "WARNING":
                findings.add(
                    "ERROR",
                    "NORMAL_TARGET_IN_WARNING_ZONE",
                    (
                        f"Normal target {target_value} for "
                        f"{equipment_id}/{measurement_type} "
                        f"in {batch_state} is inside the "
                        "warning zone."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                    measurement_type=(
                        measurement_type
                    ),
                    target_value=target_value,
                    warning_threshold=(
                        warning_threshold
                    ),
                    critical_threshold=(
                        critical_threshold
                    ),
                    margin_value=margin_value,
                    margin_ratio=margin_ratio,
                )

            elif (
                margin_ratio is not None
                and margin_ratio
                < minimum_margin_ratio
            ):
                findings.add(
                    "WARNING",
                    "TARGET_MARGIN_BELOW_MINIMUM",
                    (
                        f"Normal target {target_value} for "
                        f"{equipment_id}/{measurement_type} "
                        f"in {batch_state} has insufficient "
                        "warning margin."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                    measurement_type=(
                        measurement_type
                    ),
                    target_value=target_value,
                    warning_threshold=(
                        warning_threshold
                    ),
                    critical_threshold=(
                        critical_threshold
                    ),
                    margin_value=margin_value,
                    margin_ratio=margin_ratio,
                    details={
                        "minimum_warning_margin_ratio": (
                            minimum_margin_ratio
                        ),
                    },
                )

            elif (
                margin_ratio is not None
                and margin_ratio
                < recommended_margin_ratio
            ):
                findings.add(
                    "INFO",
                    "TARGET_MARGIN_BELOW_RECOMMENDED",
                    (
                        f"Normal target {target_value} for "
                        f"{equipment_id}/{measurement_type} "
                        f"in {batch_state} has less than "
                        "the recommended warning margin."
                    ),
                    rule_id=rule_id,
                    equipment_id=equipment_id,
                    batch_state=batch_state,
                    measurement_type=(
                        measurement_type
                    ),
                    target_value=target_value,
                    warning_threshold=(
                        warning_threshold
                    ),
                    critical_threshold=(
                        critical_threshold
                    ),
                    margin_value=margin_value,
                    margin_ratio=margin_ratio,
                    details={
                        "recommended_warning_margin_ratio": (
                            recommended_margin_ratio
                        ),
                    },
                )

    return {
        "target_rule_matches": matches,
        "target_threshold_checks": checks,
    }


def validate_demand_targets(
    control_intent: dict,
    findings: FindingCollector,
) -> int:
    service_target_mapping = {
        "steam": "SteamFlow",
        "cooling_water": (
            "CoolingWaterFlow"
        ),
        "compressed_air": (
            "CompressedAirPressure"
        ),
    }

    checks = 0

    for batch_state, state_intent in (
        control_intent[
            "batch_states"
        ].items()
    ):
        for equipment_id, equipment_intent in (
            state_intent[
                "equipment"
            ].items()
        ):
            demands = equipment_intent.get(
                "service_demand",
                {},
            )

            targets = equipment_intent.get(
                "control_targets",
                {},
            )

            for service_name, demand in (
                demands.items()
            ):
                target_name = (
                    service_target_mapping.get(
                        service_name
                    )
                )

                if target_name is None:
                    findings.add(
                        "INFO",
                        "SERVICE_TARGET_MAPPING_UNDEFINED",
                        (
                            f"No target mapping is defined for "
                            f"service {service_name}."
                        ),
                        equipment_id=equipment_id,
                        batch_state=batch_state,
                        details={
                            "service": service_name,
                            "demand": demand,
                        },
                    )
                    continue

                if target_name not in targets:
                    findings.add(
                        "WARNING",
                        "SERVICE_TARGET_MISSING",
                        (
                            f"Service {service_name} has demand "
                            f"{demand}, but target {target_name} "
                            "is missing."
                        ),
                        equipment_id=equipment_id,
                        batch_state=batch_state,
                        measurement_type=target_name,
                        details={
                            "service": service_name,
                            "demand": demand,
                        },
                    )
                    continue

                target_value = targets[
                    target_name
                ]

                if isinstance(
                    target_value,
                    bool,
                ) or not isinstance(
                    target_value,
                    (
                        int,
                        float,
                    ),
                ):
                    continue

                target_value = float(
                    target_value
                )

                checks += 1

                if (
                    demand == "REQUIRED"
                    and target_value <= 0.0
                ):
                    findings.add(
                        "ERROR",
                        "REQUIRED_SERVICE_NONPOSITIVE_TARGET",
                        (
                            f"Required service {service_name} "
                            f"has non-positive target "
                            f"{target_value}."
                        ),
                        equipment_id=equipment_id,
                        batch_state=batch_state,
                        measurement_type=target_name,
                        target_value=target_value,
                        details={
                            "service": service_name,
                            "demand": demand,
                        },
                    )

                elif (
                    demand == "OFF"
                    and target_value > 0.0
                ):
                    findings.add(
                        "ERROR",
                        "OFF_SERVICE_POSITIVE_TARGET",
                        (
                            f"Off service {service_name} has "
                            f"positive target {target_value}."
                        ),
                        equipment_id=equipment_id,
                        batch_state=batch_state,
                        measurement_type=target_name,
                        target_value=target_value,
                        details={
                            "service": service_name,
                            "demand": demand,
                        },
                    )

                elif (
                    demand == "STANDBY"
                    and target_value <= 0.0
                ):
                    findings.add(
                        "WARNING",
                        "STANDBY_SERVICE_NONPOSITIVE_TARGET",
                        (
                            f"Standby service {service_name} "
                            f"has non-positive target "
                            f"{target_value}."
                        ),
                        equipment_id=equipment_id,
                        batch_state=batch_state,
                        measurement_type=target_name,
                        target_value=target_value,
                        details={
                            "service": service_name,
                            "demand": demand,
                        },
                    )

    return checks


def validate_unbounded_rules(
    enabled_rules: list[tuple[str, dict]],
    findings: FindingCollector,
) -> None:
    for equipment_id, rule in enabled_rules:
        applicable_states = (
            rule.get(
                "applicable_when"
            )
            or {}
        ).get(
            "batch_states",
            [],
        )

        if applicable_states:
            continue

        if rule[
            "rule_type"
        ] not in SUPPORTED_NUMERIC_RULE_TYPES:
            continue

        findings.add(
            "INFO",
            "RULE_APPLIES_TO_ALL_BATCH_STATES",
            (
                f"Rule {rule['rule_id']} has no "
                "batch-state applicability filter."
            ),
            rule_id=rule[
                "rule_id"
            ],
            equipment_id=equipment_id,
            measurement_type=rule[
                "measurement_type"
            ],
        )


def build_report(
    registry: dict,
    policy: dict,
    control_intent: dict,
    findings: FindingCollector,
    metrics: dict,
) -> dict:
    serialized_findings = [
        asdict(finding)
        for finding in findings.findings
    ]

    return {
        "validator_version": (
            VALIDATOR_VERSION
        ),
        "validated_at": utc_now_text(),
        "inputs": {
            "plant_registry": str(
                REGISTRY_FILE
            ),
            "analytics_policy": str(
                POLICY_FILE
            ),
            "control_intent_profile": str(
                CONTROL_INTENT_FILE
            ),
        },
        "identity": {
            "plant_id": registry[
                "plant"
            ][
                "plant_id"
            ],
            "policy_id": policy[
                "policy_id"
            ],
            "profile_id": control_intent[
                "profile_id"
            ],
        },
        "summary": {
            "errors": findings.count(
                "ERROR"
            ),
            "warnings": findings.count(
                "WARNING"
            ),
            "info": findings.count(
                "INFO"
            ),
            **metrics,
        },
        "findings": serialized_findings,
    }


def print_report(
    report: dict,
    verbose: bool,
) -> None:
    summary = report[
        "summary"
    ]

    identity = report[
        "identity"
    ]

    print(
        "=== Factory AX Lab V2 "
        "Control/Policy Consistency Validator ==="
    )

    print(
        f"Validator version : "
        f"{report['validator_version']}"
    )

    print(
        f"Plant             : "
        f"{identity['plant_id']}"
    )

    print(
        f"Policy            : "
        f"{identity['policy_id']}"
    )

    print(
        f"Control profile   : "
        f"{identity['profile_id']}"
    )

    print(
        f"Rules checked     : "
        f"{summary['rules_checked']}"
    )

    print(
        f"States checked    : "
        f"{summary['states_checked']}"
    )

    print(
        f"Target matches    : "
        f"{summary['target_rule_matches']}"
    )

    print(
        f"Threshold checks  : "
        f"{summary['target_threshold_checks']}"
    )

    print(
        f"Demand checks     : "
        f"{summary['demand_target_checks']}"
    )

    print()

    print(
        f"ERRORS   = "
        f"{summary['errors']}"
    )

    print(
        f"WARNINGS = "
        f"{summary['warnings']}"
    )

    print(
        f"INFO     = "
        f"{summary['info']}"
    )

    if not report[
        "findings"
    ]:
        print()
        print(
            "CONSISTENCY_VALID = True"
        )
        return

    print()
    print("Findings:")

    for finding in report[
        "findings"
    ]:
        if (
            not verbose
            and finding[
                "severity"
            ] == "INFO"
        ):
            continue

        print(
            f"[{finding['severity']}] "
            f"{finding['finding_id']} "
            f"{finding['code']}"
        )

        context_parts = []

        for key in (
            "batch_state",
            "equipment_id",
            "rule_id",
            "measurement_type",
        ):
            value = finding.get(
                key
            )

            if value is not None:
                context_parts.append(
                    f"{key}={value}"
                )

        if context_parts:
            print(
                "  "
                + " | ".join(
                    context_parts
                )
            )

        print(
            f"  {finding['message']}"
        )

        if finding.get(
            "target_value"
        ) is not None:
            print(
                f"  target="
                f"{finding['target_value']} | "
                f"warning="
                f"{finding['warning_threshold']} | "
                f"critical="
                f"{finding['critical_threshold']}"
            )

        if finding.get(
            "margin_ratio"
        ) is not None:
            print(
                f"  margin="
                f"{finding['margin_value']:.6f} | "
                f"margin_ratio="
                f"{finding['margin_ratio']:.6f}"
            )

    print()

    print(
        "CONSISTENCY_VALID = "
        f"{summary['errors'] == 0}"
    )


def write_report(
    report: dict,
    output_file: Path,
) -> None:
    output_file.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_file = (
        output_file.with_suffix(
            output_file.suffix
            + ".tmp"
        )
    )

    with open(
        temporary_file,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            report,
            file,
            indent=2,
            ensure_ascii=False,
        )

    temporary_file.replace(
        output_file
    )


def run_validation() -> dict:
    validate_json_schema(
        CONTROL_INTENT_FILE,
        CONTROL_INTENT_SCHEMA_FILE,
        "Control Intent Profile",
    )

    if POLICY_SCHEMA_FILE.exists():
        validate_json_schema(
            POLICY_FILE,
            POLICY_SCHEMA_FILE,
            "Analytics Policy",
        )

    registry = load_json(
        REGISTRY_FILE
    )

    policy = load_json(
        POLICY_FILE
    )

    control_intent = load_json(
        CONTROL_INTENT_FILE
    )

    indexes = build_registry_indexes(
        registry
    )

    enabled_rules = get_enabled_rules(
        policy
    )

    findings = FindingCollector()

    reference_metrics = (
        validate_references(
            registry,
            policy,
            control_intent,
            indexes,
            findings,
        )
    )

    validate_threshold_order(
        enabled_rules,
        findings,
    )

    target_metrics = (
        validate_target_thresholds(
            enabled_rules,
            control_intent,
            findings,
        )
    )

    demand_checks = (
        validate_demand_targets(
            control_intent,
            findings,
        )
    )

    validate_unbounded_rules(
        enabled_rules,
        findings,
    )

    metrics = {
        "rules_checked": len(
            enabled_rules
        ),
        "states_checked": len(
            control_intent[
                "batch_states"
            ]
        ),
        "demand_target_checks": (
            demand_checks
        ),
        **reference_metrics,
        **target_metrics,
    }

    return build_report(
        registry,
        policy,
        control_intent,
        findings,
        metrics,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Validate Factory AX Lab V2 "
            "Control Intent and Analytics "
            "Policy consistency."
        )
    )

    parser.add_argument(
        "--output",
        type=Path,
        help=(
            "Write the validation report "
            "as JSON."
        ),
    )

    parser.add_argument(
        "--verbose",
        action="store_true",
        help=(
            "Show INFO findings in console "
            "output."
        ),
    )

    parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help=(
            "Return exit code 1 when warnings "
            "exist, even if there are no errors."
        ),
    )

    args = parser.parse_args()

    try:
        report = run_validation()

    except (
        FileNotFoundError,
        json.JSONDecodeError,
        jsonschema.SchemaError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        print(
            "VALIDATION_EXECUTION_FAILED"
        )

        print(
            f"{type(error).__name__}: "
            f"{error}"
        )

        return 2

    print_report(
        report,
        verbose=args.verbose,
    )

    if args.output is not None:
        write_report(
            report,
            args.output,
        )

        print()

        print(
            f"REPORT_WRITTEN = "
            f"{args.output}"
        )

    summary = report[
        "summary"
    ]

    if summary[
        "errors"
    ] > 0:
        return 1

    if (
        args.fail_on_warning
        and summary[
            "warnings"
        ] > 0
    ):
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(
        main()
    )
