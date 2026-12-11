import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).parent.parent

POLICY_FILE = (
    PROJECT_ROOT
    / "config"
    / "analytics_policy.json"
)

BACKUP_DIRECTORY = (
    PROJECT_ROOT
    / "backup"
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
    temporary_file = (
        file_path.with_suffix(
            file_path.suffix + ".tmp"
        )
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

    temporary_file.replace(
        file_path
    )


def create_backup(
    file_path: Path,
) -> Path:
    BACKUP_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    backup_file = (
        BACKUP_DIRECTORY
        / (
            f"{file_path.stem}_"
            f"before_calibration_"
            f"{timestamp}"
            f"{file_path.suffix}"
        )
    )

    shutil.copy2(
        file_path,
        backup_file,
    )

    return backup_file


def build_equipment_index(
    policy: dict,
) -> dict:
    return {
        equipment_policy[
            "equipment_id"
        ]: equipment_policy
        for equipment_policy
        in policy[
            "equipment_policies"
        ]
    }


def build_rule_index(
    policy: dict,
) -> dict:
    rule_index = {}

    for equipment_policy in policy[
        "equipment_policies"
    ]:
        equipment_id = (
            equipment_policy[
                "equipment_id"
            ]
        )

        for rule in equipment_policy[
            "rules"
        ]:
            rule_index[
                rule["rule_id"]
            ] = {
                "equipment_id": (
                    equipment_id
                ),
                "rule": rule,
            }

    return rule_index


def build_trend_index(
    policy: dict,
) -> dict:
    trend_index = {}

    for equipment_policy in policy[
        "equipment_policies"
    ]:
        equipment_id = (
            equipment_policy[
                "equipment_id"
            ]
        )

        for trend in equipment_policy[
            "trends"
        ]:
            trend_index[
                trend["trend_id"]
            ] = {
                "equipment_id": (
                    equipment_id
                ),
                "trend": trend,
            }

    return trend_index


def set_if_changed(
    target: dict,
    key: str,
    new_value: Any,
    changes: list[str],
    context: str,
) -> None:
    old_value = target.get(
        key
    )

    if old_value == new_value:
        return

    target[key] = new_value

    changes.append(
        f"{context}.{key}: "
        f"{old_value!r} -> "
        f"{new_value!r}"
    )


def set_applicable_batch_states(
    item: dict,
    batch_states: list[str],
    changes: list[str],
    context: str,
) -> None:
    new_value = {
        "batch_states": (
            batch_states
        )
    }

    set_if_changed(
        item,
        "applicable_when",
        new_value,
        changes,
        context,
    )


def set_rule_thresholds(
    rule_index: dict,
    rule_id: str,
    changes: list[str],
    warning_threshold: float | None = None,
    critical_threshold: float | None = None,
    warning_range: dict | None = None,
    critical_range: dict | None = None,
) -> None:
    entry = rule_index[
        rule_id
    ]

    rule = entry["rule"]

    context = (
        f"{entry['equipment_id']}/"
        f"{rule_id}"
    )

    if warning_threshold is not None:
        set_if_changed(
            rule,
            "warning_threshold",
            warning_threshold,
            changes,
            context,
        )

    if critical_threshold is not None:
        set_if_changed(
            rule,
            "critical_threshold",
            critical_threshold,
            changes,
            context,
        )

    if warning_range is not None:
        set_if_changed(
            rule,
            "warning_range",
            warning_range,
            changes,
            context,
        )

    if critical_range is not None:
        set_if_changed(
            rule,
            "critical_range",
            critical_range,
            changes,
            context,
        )


def set_expected_states(
    rule_index: dict,
    rule_id: str,
    expected_values: list[str],
    changes: list[str],
) -> None:
    entry = rule_index[
        rule_id
    ]

    rule = entry["rule"]

    context = (
        f"{entry['equipment_id']}/"
        f"{rule_id}"
    )

    set_if_changed(
        rule,
        "expected_values",
        expected_values,
        changes,
        context,
    )


def apply_context_model(
    rule_index: dict,
    trend_index: dict,
    changes: list[str],
) -> None:
    reaction_only_rules = {
        "RULE-00001",
        "RULE-00002",
        "RULE-00003",
        "RULE-00004",
        "RULE-00007",
        "RULE-00008",
        "RULE-00009",
        "RULE-00010",
    }

    filling_only_rules = {
        "RULE-00006",
        "RULE-00012",
    }

    centrifuge_running_rules = {
        "RULE-00013",
        "RULE-00014",
        "RULE-00015",
        "RULE-00016",
        "RULE-00017",
        "RULE-00018",
        "RULE-00019",
    }

    downstream_running_rules = {
        "RULE-00020",
        "RULE-00021",
        "RULE-00022",
        "RULE-00023",
        "RULE-00024",
        "RULE-00025",
        "RULE-00026",
        "RULE-00027",
        "RULE-00028",
        "RULE-00029",
        "RULE-00030",
        "RULE-00031",
        "RULE-00032",
        "RULE-00033",
        "RULE-00034",
        "RULE-00035",
        "RULE-00036",
    }

    product_running_rules = {
        "RULE-00040",
        "RULE-00041",
        "RULE-00042",
        "RULE-00043",
    }

    for rule_id in (
        reaction_only_rules
    ):
        entry = rule_index[
            rule_id
        ]

        set_applicable_batch_states(
            entry["rule"],
            [
                "REACTION",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{rule_id}"
            ),
        )

    for rule_id in (
        filling_only_rules
    ):
        entry = rule_index[
            rule_id
        ]

        set_applicable_batch_states(
            entry["rule"],
            [
                "FILLING",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{rule_id}"
            ),
        )

    for rule_id in (
        centrifuge_running_rules
    ):
        entry = rule_index[
            rule_id
        ]

        set_applicable_batch_states(
            entry["rule"],
            [
                "REACTION",
                "COOLING",
                "TRANSFER",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{rule_id}"
            ),
        )

    for rule_id in (
        downstream_running_rules
    ):
        entry = rule_index[
            rule_id
        ]

        set_applicable_batch_states(
            entry["rule"],
            [
                "REACTION",
                "COOLING",
                "TRANSFER",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{rule_id}"
            ),
        )

    for rule_id in (
        product_running_rules
    ):
        entry = rule_index[
            rule_id
        ]

        set_applicable_batch_states(
            entry["rule"],
            [
                "REACTION",
                "COOLING",
                "TRANSFER",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{rule_id}"
            ),
        )

    reaction_only_trends = {
        "TREND-00001",
        "TREND-00002",
        "TREND-00004",
        "TREND-00005",
        "TREND-00021",
        "TREND-00022",
    }

    filling_only_trends = {
        "TREND-00003",
        "TREND-00006",
    }

    running_process_trends = (
        set(trend_index)
        - reaction_only_trends
        - filling_only_trends
    )

    for trend_id in (
        reaction_only_trends
    ):
        entry = trend_index[
            trend_id
        ]

        set_applicable_batch_states(
            entry["trend"],
            [
                "REACTION",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{trend_id}"
            ),
        )

    for trend_id in (
        filling_only_trends
    ):
        entry = trend_index[
            trend_id
        ]

        set_applicable_batch_states(
            entry["trend"],
            [
                "FILLING",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{trend_id}"
            ),
        )

    for trend_id in (
        running_process_trends
    ):
        entry = trend_index[
            trend_id
        ]

        set_applicable_batch_states(
            entry["trend"],
            [
                "REACTION",
                "COOLING",
                "TRANSFER",
            ],
            changes,
            (
                f"{entry['equipment_id']}/"
                f"{trend_id}"
            ),
        )


def calibrate_expected_states(
    rule_index: dict,
    changes: list[str],
) -> None:
    fermenter_states = [
        "IDLE",
        "FILLING",
        "HEATING",
        "RUNNING",
        "COOLING",
        "TRANSFER",
        "COMPLETE",
    ]

    set_expected_states(
        rule_index,
        "RULE-00005",
        fermenter_states,
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00011",
        fermenter_states,
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00017",
        [
            "NORMAL",
        ],
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00029",
        [
            "IDLE",
            "RUNNING",
        ],
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00035",
        [
            "IDLE",
            "RUNNING",
        ],
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00039",
        [
            "IDLE",
            "RECEIVING",
            "COMPLETE",
        ],
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00043",
        [
            "PASS",
        ],
        changes,
    )

    set_expected_states(
        rule_index,
        "RULE-00048",
        [
            "NORMAL",
        ],
        changes,
    )


def calibrate_thresholds(
    rule_index: dict,
    changes: list[str],
) -> None:
    set_rule_thresholds(
        rule_index,
        "RULE-00001",
        changes,
        warning_threshold=36.5,
        critical_threshold=37.5,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00002",
        changes,
        warning_threshold=1.65,
        critical_threshold=1.75,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00003",
        changes,
        warning_range={
            "min": 4.9,
            "max": 6.5,
        },
        critical_range={
            "min": 4.6,
            "max": 6.8,
        },
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00004",
        changes,
        warning_threshold=15.0,
        critical_threshold=8.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00007",
        changes,
        warning_threshold=37.8,
        critical_threshold=38.8,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00008",
        changes,
        warning_threshold=1.85,
        critical_threshold=1.95,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00009",
        changes,
        warning_range={
            "min": 4.7,
            "max": 6.4,
        },
        critical_range={
            "min": 4.4,
            "max": 6.7,
        },
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00010",
        changes,
        warning_threshold=10.0,
        critical_threshold=6.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00013",
        changes,
        warning_threshold=3.5,
        critical_threshold=4.5,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00014",
        changes,
        warning_threshold=58.0,
        critical_threshold=65.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00015",
        changes,
        warning_threshold=34.0,
        critical_threshold=38.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00016",
        changes,
        warning_threshold=65.0,
        critical_threshold=72.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00018",
        changes,
        warning_threshold=15.0,
        critical_threshold=8.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00019",
        changes,
        warning_threshold=42.0,
        critical_threshold=48.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00020",
        changes,
        warning_threshold=62.0,
        critical_threshold=68.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00021",
        changes,
        warning_threshold=2.3,
        critical_threshold=2.6,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00022",
        changes,
        warning_threshold=0.65,
        critical_threshold=0.85,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00023",
        changes,
        warning_threshold=40.0,
        critical_threshold=32.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00024",
        changes,
        warning_threshold=15.0,
        critical_threshold=8.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00025",
        changes,
        warning_range={
            "min": 27.0,
            "max": 42.0,
        },
        critical_range={
            "min": 22.0,
            "max": 48.0,
        },
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00026",
        changes,
        warning_threshold=2.9,
        critical_threshold=3.2,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00027",
        changes,
        warning_threshold=0.9,
        critical_threshold=1.1,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00028",
        changes,
        warning_threshold=90.0,
        critical_threshold=85.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00030",
        changes,
        warning_threshold=15.0,
        critical_threshold=7.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00031",
        changes,
        warning_threshold=62.0,
        critical_threshold=68.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00032",
        changes,
        warning_threshold=73.0,
        critical_threshold=80.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00033",
        changes,
        warning_threshold=1.2,
        critical_threshold=1.5,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00034",
        changes,
        warning_threshold=45.0,
        critical_threshold=35.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00036",
        changes,
        warning_threshold=10.0,
        critical_threshold=3.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00037",
        changes,
        warning_threshold=36.0,
        critical_threshold=42.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00038",
        changes,
        warning_threshold=85.0,
        critical_threshold=95.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00040",
        changes,
        warning_threshold=45.0,
        critical_threshold=35.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00041",
        changes,
        warning_threshold=90.0,
        critical_threshold=85.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00042",
        changes,
        warning_threshold=9.0,
        critical_threshold=10.5,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00044",
        changes,
        warning_threshold=3.15,
        critical_threshold=2.9,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00045",
        changes,
        warning_threshold=30.0,
        critical_threshold=33.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00046",
        changes,
        warning_threshold=55.0,
        critical_threshold=35.0,
    )

    set_rule_thresholds(
        rule_index,
        "RULE-00047",
        changes,
        warning_threshold=5.5,
        critical_threshold=5.0,
    )


def calibrate_policy(
    policy: dict,
) -> list:
    changes = []

    set_if_changed(
        policy,
        "schema_version",
        "1.1",
        changes,
        "policy",
    )

    old_description = policy.get(
        "description",
        "",
    )

    description_suffix = (
        " Calibrated against the "
        "Factory AX Lab V2 simulator "
        "process model and batch-state "
        "context."
    )

    if (
        description_suffix.strip()
        not in old_description
    ):
        set_if_changed(
            policy,
            "description",
            (
                old_description.rstrip(
                    "."
                )
                + "."
                + description_suffix
            ),
            changes,
            "policy",
        )

    rule_index = build_rule_index(
        policy
    )

    trend_index = build_trend_index(
        policy
    )

    expected_rule_ids = {
        f"RULE-{number:05d}"
        for number in range(
            1,
            49,
        )
    }

    actual_rule_ids = set(
        rule_index
    )

    if (
        actual_rule_ids
        != expected_rule_ids
    ):
        missing = sorted(
            expected_rule_ids
            - actual_rule_ids
        )

        unexpected = sorted(
            actual_rule_ids
            - expected_rule_ids
        )

        raise ValueError(
            "Unexpected Rule ID set. "
            f"Missing={missing}, "
            f"Unexpected={unexpected}"
        )

    expected_trend_ids = {
        f"TREND-{number:05d}"
        for number in range(
            1,
            23,
        )
    }

    actual_trend_ids = set(
        trend_index
    )

    if (
        actual_trend_ids
        != expected_trend_ids
    ):
        missing = sorted(
            expected_trend_ids
            - actual_trend_ids
        )

        unexpected = sorted(
            actual_trend_ids
            - expected_trend_ids
        )

        raise ValueError(
            "Unexpected Trend ID set. "
            f"Missing={missing}, "
            f"Unexpected={unexpected}"
        )

    apply_context_model(
        rule_index,
        trend_index,
        changes,
    )

    calibrate_expected_states(
        rule_index,
        changes,
    )

    calibrate_thresholds(
        rule_index,
        changes,
    )

    return changes


def main() -> None:
    print(
        "=== Factory AX Lab V2 "
        "Analytics Policy Calibration ==="
    )

    if not POLICY_FILE.exists():
        raise FileNotFoundError(
            POLICY_FILE
        )

    backup_file = create_backup(
        POLICY_FILE
    )

    policy = load_json(
        POLICY_FILE
    )

    changes = calibrate_policy(
        policy
    )

    write_json_atomic(
        POLICY_FILE,
        policy,
    )

    print(
        f"POLICY_FILE      = "
        f"{POLICY_FILE}"
    )

    print(
        f"BACKUP_FILE      = "
        f"{backup_file}"
    )

    print(
        f"CHANGE_COUNT     = "
        f"{len(changes)}"
    )

    for index, change in enumerate(
        changes,
        start=1,
    ):
        print(
            f"CHANGE_{index:03d}       = "
            f"{change}"
        )

    print(
        "CALIBRATION      = OK"
    )


if __name__ == "__main__":
    main()