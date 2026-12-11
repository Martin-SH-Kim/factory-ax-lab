import json
import shutil
from pathlib import Path

ROOT = Path.cwd()
ANALYZER = ROOT / "ax_analyzer" / "analyzer_v2.py"
ANALYZER_BACKUP = ROOT / "ax_analyzer" / "analyzer_v2.before_equipment_context.py"
POLICY = ROOT / "config" / "analytics_policy.json"
POLICY_BACKUP = ROOT / "config" / "analytics_policy.before_equipment_state.json"
SCHEMA = ROOT / "config" / "analytics_policy.schema.json"
SCHEMA_BACKUP = ROOT / "config" / "analytics_policy.schema.before_equipment_state.json"


def load_json(path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json_atomic(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    temp.replace(path)


def patch_analyzer():
    if not ANALYZER.exists():
        raise SystemExit(f"Analyzer not found: {ANALYZER}")
    text = ANALYZER.read_text(encoding="utf-8")
    original = text

    old = '''def normalize_analysis_context(analysis_context: dict | None) -> dict:\n    source = analysis_context or {}\n    batch_id = normalize_text(source.get("batch_id")) or UNKNOWN_BATCH_ID\n    batch_state = normalize_state_value(source.get("batch_state")) or UNKNOWN_BATCH_STATE\n    return {"batch_id": batch_id, "batch_state": batch_state}\n'''
    new = '''def normalize_analysis_context(analysis_context: dict | None) -> dict:\n    source = analysis_context or {}\n    batch_id = (\n        normalize_text(\n            source.get("batch_id")\n        )\n        or UNKNOWN_BATCH_ID\n    )\n    batch_state = (\n        normalize_state_value(\n            source.get("batch_state")\n        )\n        or UNKNOWN_BATCH_STATE\n    )\n\n    raw_equipment = source.get(\n        "equipment",\n        {},\n    )\n\n    equipment = {}\n\n    if isinstance(raw_equipment, dict):\n        for equipment_id, context in (\n            raw_equipment.items()\n        ):\n            if not isinstance(context, dict):\n                continue\n\n            equipment[equipment_id] = {\n                **context,\n                "operating_state": (\n                    normalize_state_value(\n                        context.get(\n                            "operating_state"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n                "operating_mode": (\n                    normalize_state_value(\n                        context.get(\n                            "operating_mode"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n                "commanded_state": (\n                    normalize_state_value(\n                        context.get(\n                            "commanded_state"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n                "availability_state": (\n                    normalize_state_value(\n                        context.get(\n                            "availability_state"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n            }\n\n    return {\n        "batch_id": batch_id,\n        "batch_state": batch_state,\n        "equipment": equipment,\n    }\n'''
    if old not in text:
        raise SystemExit("normalize_analysis_context block not found.")
    text = text.replace(old, new, 1)

    old = '''def rule_is_applicable(rule: dict, analysis_context: dict) -> bool:\n    applicable_when = rule.get("applicable_when") or {}\n    batch_states = applicable_when.get("batch_states")\n    if not batch_states:\n        return True\n    current_state = analysis_context["batch_state"]\n    allowed_states = {normalize_state_value(value) for value in batch_states}\n    return current_state in allowed_states\n'''
    new = '''def rule_is_applicable(\n    rule: dict,\n    equipment_id: str,\n    analysis_context: dict,\n) -> bool:\n    applicable_when = (\n        rule.get("applicable_when")\n        or {}\n    )\n\n    batch_states = applicable_when.get(\n        "batch_states",\n        [],\n    )\n\n    if batch_states:\n        current_batch_state = (\n            analysis_context[\n                "batch_state"\n            ]\n        )\n\n        allowed_batch_states = {\n            normalize_state_value(value)\n            for value in batch_states\n        }\n\n        if (\n            current_batch_state\n            not in allowed_batch_states\n        ):\n            return False\n\n    equipment_states = (\n        applicable_when.get(\n            "equipment_states",\n            [],\n        )\n    )\n\n    if equipment_states:\n        equipment_context = (\n            analysis_context.get(\n                "equipment",\n                {},\n            ).get(\n                equipment_id\n            )\n        )\n\n        if not isinstance(\n            equipment_context,\n            dict,\n        ):\n            return False\n\n        current_equipment_state = (\n            normalize_state_value(\n                equipment_context.get(\n                    "operating_state"\n                )\n            )\n        )\n\n        allowed_equipment_states = {\n            normalize_state_value(value)\n            for value in equipment_states\n        }\n\n        if (\n            current_equipment_state\n            not in allowed_equipment_states\n        ):\n            return False\n\n    return True\n'''
    if old not in text:
        raise SystemExit("rule_is_applicable block not found.")
    text = text.replace(old, new, 1)

    old = '''        if not rule_is_applicable(rule, analysis_context):\n'''
    new = '''        if not rule_is_applicable(\n            rule,\n            equipment_id,\n            analysis_context,\n        ):\n'''
    if old not in text:
        raise SystemExit("evaluate_equipment applicability call not found.")
    text = text.replace(old, new, 1)

    # Add a self-test Equipment Context builder before run_self_test.
    marker = '''def run_self_test() -> dict:\n'''
    helper = '''def build_self_test_equipment_context(\n    policy: dict,\n    batch_state: str,\n) -> dict:\n    equipment_context = {}\n\n    for equipment_policy in policy[\n        "equipment_policies"\n    ]:\n        equipment_id = equipment_policy[\n            "equipment_id"\n        ]\n\n        candidate_states = []\n\n        for rule in equipment_policy.get(\n            "rules",\n            [],\n        ):\n            if not rule.get(\n                "enabled",\n                False,\n            ):\n                continue\n\n            applicable_when = (\n                rule.get(\n                    "applicable_when"\n                )\n                or {}\n            )\n\n            batch_states = applicable_when.get(\n                "batch_states",\n                [],\n            )\n\n            if (\n                batch_states\n                and batch_state\n                not in {\n                    normalize_state_value(value)\n                    for value in batch_states\n                }\n            ):\n                continue\n\n            candidate_states.extend(\n                applicable_when.get(\n                    "equipment_states",\n                    [],\n                )\n            )\n\n        operating_state = (\n            normalize_state_value(\n                candidate_states[0]\n            )\n            if candidate_states\n            else "RUNNING"\n        )\n\n        equipment_context[equipment_id] = {\n            "operating_state": (\n                operating_state\n            ),\n            "operating_mode": "AUTO",\n            "commanded_state": (\n                "RUNNING"\n            ),\n            "availability_state": (\n                "AVAILABLE"\n            ),\n            "source": {\n                "source_type": (\n                    "SELF_TEST"\n                ),\n                "source_id": (\n                    "ANALYZER_SELF_TEST"\n                ),\n            },\n            "service_demand": {},\n            "control_targets": {},\n        }\n\n    return equipment_context\n\n\n'''
    if marker not in text:
        raise SystemExit("run_self_test marker not found.")
    text = text.replace(marker, helper + marker, 1)

    old = '''            analysis_context={"batch_id": "BATCH-SELF-TEST", "batch_state": state},\n'''
    new = '''            analysis_context={\n                "batch_id": (\n                    "BATCH-SELF-TEST"\n                ),\n                "batch_state": state,\n                "equipment": (\n                    build_self_test_equipment_context(\n                        policy,\n                        state,\n                    )\n                ),\n            },\n'''
    if old not in text:
        raise SystemExit("Self-test analysis_context block not found.")
    text = text.replace(old, new, 1)

    old = '''                if rule.get("enabled", False) and rule_is_applicable(rule, result["context"]):\n                    covered_rule_ids.add(rule["rule_id"])\n'''
    new = '''                if (\n                    rule.get(\n                        "enabled",\n                        False,\n                    )\n                    and rule_is_applicable(\n                        rule,\n                        equipment_policy[\n                            "equipment_id"\n                        ],\n                        result["context"],\n                    )\n                ):\n                    covered_rule_ids.add(\n                        rule["rule_id"]\n                    )\n'''
    if old not in text:
        raise SystemExit("Self-test coverage applicability block not found.")
    text = text.replace(old, new, 1)

    # Print Equipment Context count in CLI results.
    old = '''    print(f"Batch state      : {context['batch_state']}")\n    print(f"Telemetry        : {summary['telemetry_record_count']}")\n'''
    new = '''    print(f"Batch state      : {context['batch_state']}")\n    print(\n        f"Equipment ctx    : "\n        f"{len(context.get('equipment', {}))}"\n    )\n    print(f"Telemetry        : {summary['telemetry_record_count']}")\n'''
    if old not in text:
        raise SystemExit("print_analysis_result context block not found.")
    text = text.replace(old, new, 1)

    if text == original:
        raise SystemExit("No analyzer changes made.")

    compile(text, str(ANALYZER), "exec")
    if not ANALYZER_BACKUP.exists():
        shutil.copy2(ANALYZER, ANALYZER_BACKUP)
    ANALYZER.write_text(text, encoding="utf-8")


def add_equipment_states_to_schema():
    if not SCHEMA.exists():
        raise SystemExit(f"Schema not found: {SCHEMA}")
    schema = load_json(SCHEMA)

    matches = []

    def walk(value):
        if isinstance(value, dict):
            props = value.get("properties")
            if isinstance(props, dict) and "batch_states" in props:
                matches.append(props)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(schema)
    if not matches:
        raise SystemExit("applicable_when properties not found in policy schema.")

    changed = False
    equipment_states_schema = {
        "type": "array",
        "items": {
            "type": "string",
            "minLength": 1,
        },
        "uniqueItems": True,
    }

    for props in matches:
        if "equipment_states" not in props:
            props["equipment_states"] = equipment_states_schema
            changed = True

    if changed:
        if not SCHEMA_BACKUP.exists():
            shutil.copy2(SCHEMA, SCHEMA_BACKUP)
        write_json_atomic(SCHEMA, schema)


def update_policy():
    if not POLICY.exists():
        raise SystemExit(f"Policy not found: {POLICY}")
    policy = load_json(POLICY)
    rule = next(
        (
            rule
            for equipment in policy["equipment_policies"]
            for rule in equipment.get("rules", [])
            if rule.get("rule_id") == "RULE-00038"
        ),
        None,
    )
    if rule is None:
        raise SystemExit("RULE-00038 not found.")

    applicable_when = rule.setdefault("applicable_when", {})
    applicable_when["equipment_states"] = ["RECEIVING"]
    rule["description"] = (
        "Detects high product tank level while the tank is receiving product."
    )

    if not POLICY_BACKUP.exists():
        shutil.copy2(POLICY, POLICY_BACKUP)
    write_json_atomic(POLICY, policy)


def main():
    patch_analyzer()
    add_equipment_states_to_schema()
    update_policy()

    print(f"ANALYZER_UPDATED = {ANALYZER}")
    print(f"ANALYZER_BACKUP = {ANALYZER_BACKUP}")
    print(f"SCHEMA_UPDATED = {SCHEMA}")
    print(f"POLICY_UPDATED = {POLICY}")
    print("RULE-00038 EQUIPMENT_STATES = ['RECEIVING']")
    print("ANALYSIS_CONTEXT = BATCH + EQUIPMENT")


if __name__ == "__main__":
    main()
