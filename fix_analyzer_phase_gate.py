from pathlib import Path
import shutil

TARGET = Path('ax_analyzer/analyzer_v2.py')
BACKUP = Path('ax_analyzer/analyzer_v2.before_phase_gate_fix.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
start = text.find('def rule_is_applicable(\n')
end = text.find('\ndef ', start + 1)
if start < 0 or end < 0:
    raise SystemExit('rule_is_applicable function not found.')

new_function = r'''def rule_is_applicable(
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
'''

patched = text[:start] + new_function + text[end:]
compile(patched, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)
TARGET.write_text(patched, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('PHASE_GATE = ENABLED')
print('PY_COMPILE = OK')
