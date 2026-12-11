import json
import shutil
from pathlib import Path

import jsonschema


POLICY_FILE = Path("config/analytics_policy.json")
SCHEMA_FILE = Path("config/analytics_policy.schema.json")
BACKUP_FILE = Path(
    "config/analytics_policy.before_stable_phase.json"
)

# These Rules must remain phase-independent.
# RULE-00038 protects product-tank level while RECEIVING.
# RULE-00039 validates the product-tank lifecycle state itself.
PHASE_INDEPENDENT_RULE_IDS = {
    "RULE-00038",
    "RULE-00039",
}

# In Factory AX Lab V2 these are analytical Rules, not safety interlocks.
# Numeric steady-state checks and expected-state checks are gated by STABLE.
STABLE_RULE_TYPES = {
    "HIGH_LIMIT",
    "LOW_LIMIT",
    "OUTSIDE_RANGE",
    "EXPECTED_STATE",
}

# Trend analysis over process values should also wait for stable operation.
STABLE_TREND_TYPES = {
    "RAPID_RISE",
    "RAPID_FALL",
}


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def write_json_atomic(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")

    with temporary.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            indent=2,
            ensure_ascii=False,
        )
        file.write("\n")

    temporary.replace(path)


def add_stable_phase(item: dict) -> bool:
    applicable_when = item.setdefault(
        "applicable_when",
        {},
    )

    existing = applicable_when.get(
        "equipment_phases"
    )

    if existing is None:
        applicable_when[
            "equipment_phases"
        ] = ["STABLE"]
        return True

    if existing == ["STABLE"]:
        return False

    raise SystemExit(
        f"{item.get('rule_id') or item.get('trend_id')} "
        "already has a different equipment_phases contract: "
        f"{existing}"
    )


def main() -> None:
    if not POLICY_FILE.exists():
        raise SystemExit(
            f"Policy not found: {POLICY_FILE.resolve()}"
        )

    if not SCHEMA_FILE.exists():
        raise SystemExit(
            f"Schema not found: {SCHEMA_FILE.resolve()}"
        )

    policy = load_json(POLICY_FILE)
    schema = load_json(SCHEMA_FILE)

    updated_rules = []
    updated_trends = []
    unchanged_rules = []
    phase_independent = []

    for equipment_policy in policy.get(
        "equipment_policies",
        [],
    ):
        equipment_id = equipment_policy[
            "equipment_id"
        ]

        for rule in equipment_policy.get(
            "rules",
            [],
        ):
            if not rule.get("enabled", False):
                continue

            rule_id = rule["rule_id"]

            if rule_id in PHASE_INDEPENDENT_RULE_IDS:
                phase_independent.append(
                    (equipment_id, rule_id)
                )
                continue

            if rule.get("rule_type") not in STABLE_RULE_TYPES:
                phase_independent.append(
                    (equipment_id, rule_id)
                )
                continue

            changed = add_stable_phase(rule)

            if changed:
                updated_rules.append(
                    (equipment_id, rule_id)
                )
            else:
                unchanged_rules.append(
                    (equipment_id, rule_id)
                )

        for trend in equipment_policy.get(
            "trends",
            [],
        ):
            if not trend.get("enabled", False):
                continue

            trend_id = trend["trend_id"]

            if trend.get("trend_type") not in STABLE_TREND_TYPES:
                continue

            if add_stable_phase(trend):
                updated_trends.append(
                    (equipment_id, trend_id)
                )

    # Validate the fully patched document before writing anything.
    jsonschema.validate(
        instance=policy,
        schema=schema,
    )

    if not BACKUP_FILE.exists():
        shutil.copy2(
            POLICY_FILE,
            BACKUP_FILE,
        )

    write_json_atomic(
        POLICY_FILE,
        policy,
    )

    # Reload and validate persisted content.
    persisted = load_json(POLICY_FILE)
    jsonschema.validate(
        instance=persisted,
        schema=schema,
    )

    active_rules = sum(
        1
        for equipment_policy in persisted.get(
            "equipment_policies",
            [],
        )
        for rule in equipment_policy.get(
            "rules",
            [],
        )
        if rule.get("enabled", False)
    )

    stable_rules = sum(
        1
        for equipment_policy in persisted.get(
            "equipment_policies",
            [],
        )
        for rule in equipment_policy.get(
            "rules",
            [],
        )
        if (
            rule.get("enabled", False)
            and (
                rule.get("applicable_when")
                or {}
            ).get("equipment_phases")
            == ["STABLE"]
        )
    )

    active_trends = sum(
        1
        for equipment_policy in persisted.get(
            "equipment_policies",
            [],
        )
        for trend in equipment_policy.get(
            "trends",
            [],
        )
        if trend.get("enabled", False)
    )

    stable_trends = sum(
        1
        for equipment_policy in persisted.get(
            "equipment_policies",
            [],
        )
        for trend in equipment_policy.get(
            "trends",
            [],
        )
        if (
            trend.get("enabled", False)
            and (
                trend.get("applicable_when")
                or {}
            ).get("equipment_phases")
            == ["STABLE"]
        )
    )

    print("UPDATED =", POLICY_FILE)
    print("BACKUP =", BACKUP_FILE)
    print("ACTIVE_RULES =", active_rules)
    print("STABLE_GATED_RULES =", stable_rules)
    print("NEWLY_UPDATED_RULES =", len(updated_rules))
    print("ALREADY_STABLE_RULES =", len(unchanged_rules))
    print("PHASE_INDEPENDENT_RULES =", len(phase_independent))
    print("ACTIVE_TRENDS =", active_trends)
    print("STABLE_GATED_TRENDS =", stable_trends)
    print("NEWLY_UPDATED_TRENDS =", len(updated_trends))
    print("SCHEMA_VALID = True")

    print()
    print("PHASE-INDEPENDENT:")
    for equipment_id, item_id in phase_independent:
        print(f"  {equipment_id} | {item_id}")


if __name__ == "__main__":
    main()
