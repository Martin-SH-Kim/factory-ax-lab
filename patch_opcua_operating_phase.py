from pathlib import Path
import shutil

TARGET = Path('opcua-server/server.py')
BACKUP = Path('opcua-server/server.before_operating_phase.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

old = '''EQUIPMENT_SCALAR_FIELDS = {\n    "operating_state": "OperatingState",\n    "operating_mode": "OperatingMode",\n    "commanded_state": "CommandedState",\n    "availability_state": "AvailabilityState",\n    "observed_at": "ObservedAt",\n}\n'''
new = '''EQUIPMENT_SCALAR_FIELDS = {\n    "operating_state": "OperatingState",\n    "operating_phase": "OperatingPhase",\n    "phase_seconds": "PhaseSeconds",\n    "operating_mode": "OperatingMode",\n    "commanded_state": "CommandedState",\n    "availability_state": "AvailabilityState",\n    "observed_at": "ObservedAt",\n}\n'''

if old not in text:
    if '"operating_phase": "OperatingPhase"' in text and '"phase_seconds": "PhaseSeconds"' in text:
        raise SystemExit('Operating Phase fields are already present; no changes made.')
    raise SystemExit('EQUIPMENT_SCALAR_FIELDS block not found.')

text = text.replace(old, new, 1)

# Require the new runtime contract before starting the OPC UA address space.
old_wait = '''        if (\n            factory_data is not None\n            and factory_data.get("plcs")\n            and factory_data.get("equipment_context")\n        ):\n            return factory_data\n        print("Waiting for factory_data.json schema 2.1...")\n'''
new_wait = '''        equipment_context = (\n            factory_data.get("equipment_context", {})\n            if factory_data is not None\n            else {}\n        )\n\n        phase_contract_ready = (\n            bool(equipment_context)\n            and all(\n                context.get("schema_version") == "1.1"\n                and "operating_phase" in context\n                and "phase_seconds" in context\n                for context in equipment_context.values()\n            )\n        )\n\n        if (\n            factory_data is not None\n            and factory_data.get("plcs")\n            and phase_contract_ready\n        ):\n            return factory_data\n\n        print(\n            "Waiting for factory_data.json "\n            "Equipment Context schema 1.1..."\n        )\n'''
if old_wait not in text:
    raise SystemExit('wait_for_factory_data contract block not found.')
text = text.replace(old_wait, new_wait, 1)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('OPERATING_PHASE_NODE = ENABLED')
print('PHASE_SECONDS_NODE = ENABLED')
print('EQUIPMENT_CONTEXT_SCHEMA_REQUIRED = 1.1')
print('EXPECTED_EQUIPMENT_CONTEXT_VARIABLES = 142')
print('PY_COMPILE = OK')
