from pathlib import Path
import shutil

TARGET = Path('ax_analyzer/analyzer_v2.py')
BACKUP = Path('ax_analyzer/analyzer_v2.before_equipment_phases.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

# 1) Normalize operating_phase and phase_seconds in analysis context.
old = '''                "operating_state": (\n                    normalize_state_value(\n                        context.get(\n                            "operating_state"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n                "operating_mode": (\n'''
new = '''                "operating_state": (\n                    normalize_state_value(\n                        context.get(\n                            "operating_state"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n                "operating_phase": (\n                    normalize_state_value(\n                        context.get(\n                            "operating_phase"\n                        )\n                    )\n                    or "UNKNOWN"\n                ),\n                "phase_seconds": (\n                    max(\n                        0,\n                        int(\n                            context.get(\n                                "phase_seconds",\n                                0,\n                            )\n                            or 0\n                        ),\n                    )\n                ),\n                "operating_mode": (\n'''
if old not in text:
    raise SystemExit('normalize_analysis_context equipment block not found.')
text = text.replace(old, new, 1)

# 2) Add equipment_phases as a third AND gate after equipment_states.
old = '''        if (\n            current_equipment_state\n            not in allowed_equipment_states\n        ):\n            return False\n\n    return True\n'''
new = '''        if (\n            current_equipment_state\n            not in allowed_equipment_states\n        ):\n            return False\n\n    equipment_phases = (\n        applicable_when.get(\n            "equipment_phases",\n            [],\n        )\n    )\n\n    if equipment_phases:\n        equipment_context = (\n            analysis_context.get(\n                "equipment",\n                {},\n            ).get(\n                equipment_id\n            )\n        )\n\n        if not isinstance(\n            equipment_context,\n            dict,\n        ):\n            return False\n\n        current_equipment_phase = (\n            normalize_state_value(\n                equipment_context.get(\n                    "operating_phase"\n                )\n            )\n        )\n\n        allowed_equipment_phases = {\n            normalize_state_value(value)\n            for value in equipment_phases\n        }\n\n        if (\n            current_equipment_phase\n            not in allowed_equipment_phases\n        ):\n            return False\n\n    return True\n'''
if old not in text:
    raise SystemExit('rule_is_applicable tail block not found.')
text = text.replace(old, new, 1)

# 3) Make self-test Equipment Context phase-aware. When an applicable rule
# requires phases, use one of those phases. Otherwise default active equipment
# to STABLE so legacy rules remain covered.
old = '''        candidate_states = []\n\n        for rule in equipment_policy.get(\n'''
new = '''        candidate_states = []\n        candidate_phases = []\n\n        for rule in equipment_policy.get(\n'''
if old not in text:
    raise SystemExit('self-test candidate_states block not found.')
text = text.replace(old, new, 1)

old = '''            candidate_states.extend(\n                applicable_when.get(\n                    "equipment_states",\n                    [],\n                )\n            )\n\n        operating_state = (\n'''
new = '''            candidate_states.extend(\n                applicable_when.get(\n                    "equipment_states",\n                    [],\n                )\n            )\n\n            candidate_phases.extend(\n                applicable_when.get(\n                    "equipment_phases",\n                    [],\n                )\n            )\n\n        operating_state = (\n'''
if old not in text:
    raise SystemExit('self-test candidate phase insertion point not found.')
text = text.replace(old, new, 1)

old = '''        equipment_context[equipment_id] = {\n            "operating_state": (\n                operating_state\n            ),\n            "operating_mode": "AUTO",\n'''
new = '''        operating_phase = (\n            normalize_state_value(\n                candidate_phases[0]\n            )\n            if candidate_phases\n            else (\n                "INACTIVE"\n                if operating_state in {\n                    "IDLE",\n                    "STOPPED",\n                    "EMPTY",\n                    "AVAILABLE",\n                    "COMPLETE",\n                }\n                else "STABLE"\n            )\n        )\n\n        equipment_context[equipment_id] = {\n            "operating_state": (\n                operating_state\n            ),\n            "operating_phase": (\n                operating_phase\n            ),\n            "phase_seconds": 10,\n            "operating_mode": "AUTO",\n'''
if old not in text:
    raise SystemExit('self-test equipment context block not found.')
text = text.replace(old, new, 1)

# 4) Surface phase context count in CLI output if that block exists.
old = '''    print(\n        f"Equipment ctx    : "\n        f"{len(context.get('equipment', {}))}"\n    )\n    print(f"Telemetry        : {summary['telemetry_record_count']}")\n'''
new = '''    print(\n        f"Equipment ctx    : "\n        f"{len(context.get('equipment', {}))}"\n    )\n    phase_counts = {}\n    for equipment_context in context.get(\n        "equipment",\n        {},\n    ).values():\n        phase = equipment_context.get(\n            "operating_phase",\n            "UNKNOWN",\n        )\n        phase_counts[phase] = (\n            phase_counts.get(phase, 0) + 1\n        )\n    print(f"Equipment phases : {phase_counts}")\n    print(f"Telemetry        : {summary['telemetry_record_count']}")\n'''
if old in text:
    text = text.replace(old, new, 1)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('ANALYSIS_CONTEXT_PHASE = ENABLED')
print('APPLICABILITY = BATCH_STATE + EQUIPMENT_STATE + EQUIPMENT_PHASE')
print('SELF_TEST_PHASE_CONTEXT = ENABLED')
print('LEGACY_RULE_COMPATIBILITY = PRESERVED')
print('PY_COMPILE = OK')
