from pathlib import Path
import shutil

TARGET = Path('ax_analyzer/analyzer_v2.py')
BACKUP = Path('ax_analyzer/analyzer_v2.before_context_aware_self_test.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

start = text.find('def build_self_test_records(')
end = text.find('\ndef collect_policy_batch_states(', start)
if start < 0 or end < 0:
    raise SystemExit('Self-test record builder block not found.')

replacement = r'''def choose_normal_value_for_rules(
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
'''
text = text[:start] + replacement + text[end:]

# Replace run_self_test's one-time records creation and per-state analysis block.
old = '''    records = build_self_test_records(registry, policy)\n    states = collect_policy_batch_states(policy)\n'''
new = '''    states = collect_policy_batch_states(policy)\n'''
if old not in text:
    raise SystemExit('run_self_test initial records block not found.')
text = text.replace(old, new, 1)

old = '''        result = analyze_snapshot(\n            records,\n            analysis_context={\n                "batch_id": (\n                    "BATCH-SELF-TEST"\n                ),\n                "batch_state": state,\n                "equipment": (\n                    build_self_test_equipment_context(\n                        policy,\n                        state,\n                    )\n                ),\n            },\n            evaluated_at=utc_now_text(),\n        )\n'''
new = '''        analysis_context = {\n            "batch_id": (\n                "BATCH-SELF-TEST"\n            ),\n            "batch_state": state,\n            "equipment": (\n                build_self_test_equipment_context(\n                    policy,\n                    state,\n                )\n            ),\n        }\n\n        records = build_self_test_records(\n            registry,\n            policy,\n            analysis_context,\n        )\n\n        result = analyze_snapshot(\n            records,\n            analysis_context=(\n                analysis_context\n            ),\n            evaluated_at=utc_now_text(),\n        )\n'''
if old not in text:
    raise SystemExit('run_self_test per-state analysis block not found.')
text = text.replace(old, new, 1)

if text == original:
    raise SystemExit('No changes made.')

compile(text, str(TARGET), 'exec')
if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)
TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('SELF_TEST = CONTEXT_AWARE')
print('NORMAL_VALUE = APPLICABLE_RULE_INTERSECTION')
