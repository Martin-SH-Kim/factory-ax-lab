from pathlib import Path
import shutil

TARGET = Path('plc-simulator/simulator.py')
BACKUP = Path('plc-simulator/simulator.before_event_signature_fix.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
old = '''        equipment_id="EQ-701",\n        correlation_id=(\n'''
new = '''        correlation_id=(\n'''

if old not in text:
    raise SystemExit('equipment_id argument was not found in the Product Tank event call.')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

text = text.replace(old, new, 1)
compile(text, str(TARGET), 'exec')
TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('REMOVED_UNSUPPORTED_ARGUMENT = equipment_id')
print('PY_COMPILE = OK')
