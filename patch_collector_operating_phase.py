from pathlib import Path
import shutil

TARGET = Path('opcua-collector/collector.py')
BACKUP = Path('opcua-collector/collector.before_operating_phase.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

old = '''EQUIPMENT_CONTEXT_SCALAR_FIELDS = {\n    "operating_state": "OperatingState",\n    "operating_mode": "OperatingMode",\n    "commanded_state": "CommandedState",\n    "availability_state": "AvailabilityState",\n    "observed_at": "ObservedAt",\n}\n'''
new = '''EQUIPMENT_CONTEXT_SCALAR_FIELDS = {\n    "operating_state": "OperatingState",\n    "operating_phase": "OperatingPhase",\n    "phase_seconds": "PhaseSeconds",\n    "operating_mode": "OperatingMode",\n    "commanded_state": "CommandedState",\n    "availability_state": "AvailabilityState",\n    "observed_at": "ObservedAt",\n}\n'''

if old not in text:
    if (
        '"operating_phase": "OperatingPhase"' in text
        and '"phase_seconds": "PhaseSeconds"' in text
    ):
        raise SystemExit(
            'Operating Phase fields are already present; no changes made.'
        )
    raise SystemExit('EQUIPMENT_CONTEXT_SCALAR_FIELDS block not found.')

text = text.replace(old, new, 1)

# Extend startup output so the collector contract is visible at launch.
old_print = '''        print(\n            "Equipment ctx  : "\n            f"{len(equipment_context_nodes)}"\n        )\n        print(f"BatchState ID  : {BATCH_STATE_NODE_ID}")\n'''
new_print = '''        print(\n            "Equipment ctx  : "\n            f"{len(equipment_context_nodes)}"\n        )\n        print(\n            "Equipment phase: OperatingPhase + PhaseSeconds"\n        )\n        print(f"BatchState ID  : {BATCH_STATE_NODE_ID}")\n'''
if old_print not in text:
    raise SystemExit('Collector startup output block not found.')
text = text.replace(old_print, new_print, 1)

# Add per-cycle phase coverage metrics without mixing them into telemetry.
old_cycle = '''            (\n                equipment_context,\n                equipment_context_errors,\n            ) = await read_equipment_context(\n                equipment_context_nodes\n            )\n\n            for tag_id, item in tag_nodes.items():\n'''
new_cycle = '''            (\n                equipment_context,\n                equipment_context_errors,\n            ) = await read_equipment_context(\n                equipment_context_nodes\n            )\n\n            phase_counts = Counter(\n                context.get(\n                    "operating_phase",\n                    "UNKNOWN",\n                )\n                for context in equipment_context.values()\n            )\n\n            for tag_id, item in tag_nodes.items():\n'''
if old_cycle not in text:
    raise SystemExit('Equipment Context read block not found.')
text = text.replace(old_cycle, new_cycle, 1)

old_summary = '''            print(f"QUALITY COUNTS : {dict(quality_counts)}")\n\n            if tag_errors:\n'''
new_summary = '''            print(f"QUALITY COUNTS : {dict(quality_counts)}")\n            print(f"PHASE COUNTS   : {dict(phase_counts)}")\n\n            if tag_errors:\n'''
if old_summary not in text:
    raise SystemExit('Collector summary output block not found.')
text = text.replace(old_summary, new_summary, 1)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('OPERATING_PHASE_READ = ENABLED')
print('PHASE_SECONDS_READ = ENABLED')
print('ANALYSIS_CONTEXT = BATCH + EQUIPMENT + PHASE')
print('TELEMETRY_RECORDS = UNCHANGED')
print('PY_COMPILE = OK')
