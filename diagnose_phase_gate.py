import json
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ax_analyzer.analyzer_v2 import (
    normalize_analysis_context,
    rule_is_applicable,
)

POLICY_FILE = PROJECT_ROOT / "config" / "analytics_policy.json"
FACTORY_DATA_FILE = PROJECT_ROOT / "data" / "factory_data.json"


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def main() -> int:
    policy = load_json(POLICY_FILE)
    factory = load_json(FACTORY_DATA_FILE)

    raw_equipment = factory.get("equipment_context", {})
    analysis_context = normalize_analysis_context(
        {
            "batch_id": factory.get("batch_id"),
            "batch_state": factory.get("factory_state"),
            "equipment": raw_equipment,
        }
    )

    active_rules = []
    stable_gated_rules = []
    applicable_rules = []
    skipped_rules = []
    violations = []

    phase_counts = Counter(
        context.get("operating_phase", "UNKNOWN")
        for context in analysis_context.get("equipment", {}).values()
    )

    for equipment_policy in policy.get("equipment_policies", []):
        equipment_id = equipment_policy["equipment_id"]
        equipment_context = analysis_context.get("equipment", {}).get(
            equipment_id,
            {},
        )
        operating_state = equipment_context.get(
            "operating_state",
            "UNKNOWN",
        )
        operating_phase = equipment_context.get(
            "operating_phase",
            "UNKNOWN",
        )
        phase_seconds = equipment_context.get(
            "phase_seconds",
            0,
        )

        for rule in equipment_policy.get("rules", []):
            if not rule.get("enabled", False):
                continue

            rule_id = rule["rule_id"]
            active_rules.append(rule_id)

            applicable_when = rule.get("applicable_when") or {}
            required_phases = applicable_when.get(
                "equipment_phases",
                [],
            )

            if required_phases:
                stable_gated_rules.append(rule_id)

            applicable = rule_is_applicable(
                rule,
                equipment_id,
                analysis_context,
            )

            row = {
                "equipment_id": equipment_id,
                "rule_id": rule_id,
                "measurement_type": rule.get("measurement_type"),
                "operating_state": operating_state,
                "operating_phase": operating_phase,
                "phase_seconds": phase_seconds,
                "required_batch_states": applicable_when.get(
                    "batch_states",
                    [],
                ),
                "required_equipment_states": applicable_when.get(
                    "equipment_states",
                    [],
                ),
                "required_equipment_phases": required_phases,
                "applicable": applicable,
            }

            if applicable:
                applicable_rules.append(row)
            else:
                skipped_rules.append(row)

            if (
                required_phases == ["STABLE"]
                and operating_phase != "STABLE"
                and applicable
            ):
                violations.append(row)

    print("=== Factory AX Lab V2 Phase Gate Diagnostic ===")
    print("BATCH =", analysis_context["batch_id"])
    print("STATE =", analysis_context["batch_state"])
    print("EQUIPMENT =", len(analysis_context.get("equipment", {})))
    print("PHASE_COUNTS =", dict(phase_counts))
    print("ACTIVE_RULES =", len(active_rules))
    print("STABLE_GATED_RULES =", len(stable_gated_rules))
    print("APPLICABLE_RULES =", len(applicable_rules))
    print("SKIPPED_RULES =", len(skipped_rules))
    print("PHASE_GATE_VIOLATIONS =", len(violations))
    print()

    print("--- NON-STABLE EQUIPMENT / STABLE-GATED RULES ---")
    shown = 0
    for row in applicable_rules + skipped_rules:
        if row["required_equipment_phases"] != ["STABLE"]:
            continue
        if row["operating_phase"] == "STABLE":
            continue
        shown += 1
        print(
            f"{row['equipment_id']} | {row['rule_id']} | "
            f"{row['measurement_type']} | "
            f"STATE={row['operating_state']} | "
            f"PHASE={row['operating_phase']} | "
            f"SECONDS={row['phase_seconds']} | "
            f"APPLICABLE={row['applicable']}"
        )

    if shown == 0:
        print("NONE")

    print()
    print("--- DIRECT SYNTHETIC GATE CHECK ---")

    sample = None
    for equipment_policy in policy.get("equipment_policies", []):
        equipment_id = equipment_policy["equipment_id"]
        for rule in equipment_policy.get("rules", []):
            if (
                rule.get("enabled", False)
                and (rule.get("applicable_when") or {}).get(
                    "equipment_phases"
                ) == ["STABLE"]
            ):
                sample = (equipment_id, rule)
                break
        if sample is not None:
            break

    if sample is None:
        print("NO_STABLE_GATED_RULE_FOUND")
        return 2

    equipment_id, rule = sample
    base_context = analysis_context.get("equipment", {}).get(
        equipment_id,
        {},
    ).copy()

    batch_states = (rule.get("applicable_when") or {}).get(
        "batch_states",
        [],
    )
    equipment_states = (rule.get("applicable_when") or {}).get(
        "equipment_states",
        [],
    )

    test_batch_state = (
        batch_states[0]
        if batch_states
        else analysis_context["batch_state"]
    )
    test_equipment_state = (
        equipment_states[0]
        if equipment_states
        else base_context.get("operating_state", "RUNNING")
    )

    ramping_context = {
        "batch_id": "PHASE-GATE-DIAGNOSTIC",
        "batch_state": test_batch_state,
        "equipment": {
            equipment_id: {
                **base_context,
                "operating_state": test_equipment_state,
                "operating_phase": "RAMPING",
                "phase_seconds": 2,
            }
        },
    }
    stable_context = {
        "batch_id": "PHASE-GATE-DIAGNOSTIC",
        "batch_state": test_batch_state,
        "equipment": {
            equipment_id: {
                **base_context,
                "operating_state": test_equipment_state,
                "operating_phase": "STABLE",
                "phase_seconds": 10,
            }
        },
    }

    ramping_result = rule_is_applicable(
        rule,
        equipment_id,
        normalize_analysis_context(ramping_context),
    )
    stable_result = rule_is_applicable(
        rule,
        equipment_id,
        normalize_analysis_context(stable_context),
    )

    print("SAMPLE =", equipment_id, rule["rule_id"])
    print("REQUIRED_PHASES =", ["STABLE"])
    print("RAMPING_RESULT =", ramping_result)
    print("STABLE_RESULT =", stable_result)
    print()

    gate_ok = (
        not ramping_result
        and stable_result
        and not violations
    )

    print("PHASE_GATE_VALID =", gate_ok)

    return 0 if gate_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
