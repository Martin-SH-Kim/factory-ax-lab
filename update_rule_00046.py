import json
import shutil
from pathlib import Path

PROJECT_ROOT = Path.cwd()
POLICY_FILE = PROJECT_ROOT / "config" / "analytics_policy.json"
BACKUP_FILE = PROJECT_ROOT / "config" / "analytics_policy.before_rule_00046_redesign.json"

OLD_RULE_ID = "RULE-00046"
NEW_RULE_IDS = {"RULE-00049", "RULE-00050", "RULE-00051"}


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def write_json_atomic(path: Path, data: dict) -> None:
    temp_file = path.with_suffix(path.suffix + ".tmp")
    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
        file.write("\n")
    temp_file.replace(path)


def make_rule(rule_id, warning, critical, states, description):
    return {
        "rule_id": rule_id,
        "enabled": True,
        "measurement_type": "CoolingWaterFlow",
        "rule_type": "LOW_LIMIT",
        "warning_threshold": warning,
        "critical_threshold": critical,
        "reason_codes": {
            "warning": "LOW_COOLING_WATER_FLOW",
            "critical": "CRITICAL_LOW_COOLING_WATER_FLOW"
        },
        "severity": {
            "warning": "WARNING",
            "critical": "CRITICAL"
        },
        "description": description,
        "applicable_when": {
            "batch_states": states
        }
    }


def main() -> None:
    if not POLICY_FILE.exists():
        raise SystemExit(f"Policy file not found: {POLICY_FILE}")

    policy = load_json(POLICY_FILE)

    equipment = next(
        (item for item in policy.get("equipment_policies", [])
         if item.get("equipment_id") == "EQ-801"),
        None,
    )
    if equipment is None:
        raise SystemExit("EQ-801 policy not found.")

    rules = equipment.get("rules", [])
    old = next((r for r in rules if r.get("rule_id") == OLD_RULE_ID), None)
    if old is None:
        raise SystemExit(f"{OLD_RULE_ID} not found.")

    duplicates = sorted(
        r.get("rule_id") for r in rules
        if r.get("rule_id") in NEW_RULE_IDS
    )
    if duplicates:
        raise SystemExit(
            "New rule IDs already exist; no changes made: " + ", ".join(duplicates)
        )

    # Preserve the old rule as historical configuration, but remove it from runtime evaluation.
    old["enabled"] = False
    old["description"] = (
        "Deprecated fixed cooling-water low-flow rule. Replaced by "
        "context-specific RULE-00049, RULE-00050, and RULE-00051."
    )

    insert_at = rules.index(old) + 1
    new_rules = [
        make_rule(
            "RULE-00049",
            15.0,
            10.0,
            ["HEATING"],
            "Detects insufficient cooling water flow during low-demand heating operation.",
        ),
        make_rule(
            "RULE-00050",
            32.0,
            24.0,
            ["FILLING", "TRANSFER", "COMPLETE"],
            "Detects insufficient cooling water flow during medium-demand operation.",
        ),
        make_rule(
            "RULE-00051",
            70.0,
            55.0,
            ["REACTION", "COOLING"],
            "Detects insufficient cooling water flow during high-demand operation.",
        ),
    ]
    rules[insert_at:insert_at] = new_rules

    all_rule_ids = [
        r["rule_id"]
        for item in policy.get("equipment_policies", [])
        for r in item.get("rules", [])
    ]
    if len(all_rule_ids) != len(set(all_rule_ids)):
        raise SystemExit("Duplicate rule IDs detected; no changes written.")

    for rule in new_rules:
        if not rule["critical_threshold"] < rule["warning_threshold"]:
            raise SystemExit(f"Invalid LOW_LIMIT threshold order: {rule['rule_id']}")

    if not BACKUP_FILE.exists():
        shutil.copy2(POLICY_FILE, BACKUP_FILE)

    write_json_atomic(POLICY_FILE, policy)

    active_rules = sum(
        1
        for item in policy.get("equipment_policies", [])
        for rule in item.get("rules", [])
        if rule.get("enabled", False)
    )

    print(f"UPDATED = {POLICY_FILE}")
    print(f"BACKUP = {BACKUP_FILE}")
    print(f"{OLD_RULE_ID} = DISABLED")
    for rule in new_rules:
        print(
            f"{rule['rule_id']} = ACTIVE | "
            f"W<={rule['warning_threshold']} | "
            f"C<={rule['critical_threshold']} | "
            f"STATES={rule['applicable_when']['batch_states']}"
        )
    print(f"ACTIVE_RULES = {active_rules}")


if __name__ == "__main__":
    main()
