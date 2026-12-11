from pathlib import Path
import shutil

TARGET = Path('opcua-collector/collector.py')
BACKUP = Path('opcua-collector/collector.before_canonical_plant_id_fix.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
old = '''                build_canonical_telemetry_batch(\n                    PLANT_ID,\n                    context["batch_id"],\n                    values.values(),\n                )\n'''
new = '''                build_canonical_telemetry_batch(\n                    registry["plant"]["plant_id"],\n                    context["batch_id"],\n                    values.values(),\n                )\n'''

if old not in text:
    if 'registry["plant"]["plant_id"],' in text:
        raise SystemExit('Canonical plant_id fix is already applied.')
    raise SystemExit('Canonical builder PLANT_ID call site not found.')

patched = text.replace(old, new, 1)
compile(patched, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)
TARGET.write_text(patched, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('CANONICAL_PLANT_ID_SOURCE = registry["plant"]["plant_id"]')
print('STORAGE_WRITES_CHANGED = False')
print('PY_COMPILE = OK')
