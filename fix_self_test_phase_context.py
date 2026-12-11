from pathlib import Path
import shutil

TARGET = Path('ax_analyzer/analyzer_v2.py')
BACKUP = Path('ax_analyzer/analyzer_v2.before_self_test_phase_fix.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

start = text.find('def build_self_test_equipment_context(\n')
end = text.find('\ndef run_self_test(', start)
if start < 0 or end < 0:
    raise SystemExit('build_self_test_equipment_context block not found.')

new_function = r'''def build_self_test_equipment_context(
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
'''

text = text[:start] + new_function + text[end:]

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('SELF_TEST_OPERATING_PHASE = ENABLED')
print('DEFAULT_ACTIVE_PHASE = STABLE')
print('PHASE_CONSTRAINED_RULES = HONORED')
print('PY_COMPILE = OK')
