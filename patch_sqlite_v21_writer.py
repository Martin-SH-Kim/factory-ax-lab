from pathlib import Path
import shutil

COLLECTOR = Path('opcua-collector/collector.py')
WRITER = Path('rtdb/database_v21.py')
COLLECTOR_BACKUP = Path('opcua-collector/collector.before_sqlite_v21_writer.py')

if not COLLECTOR.exists():
    raise SystemExit(f'File not found: {COLLECTOR.resolve()}')
if WRITER.exists():
    raise SystemExit(f'Refusing to overwrite existing file: {WRITER}')

writer_source = r'''import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = PROJECT_ROOT / "rtdb" / "factory_rtdb_v2.db"
TABLE = "tag_telemetry_v21"

INSERT_SQL = f"""
INSERT OR IGNORE INTO {TABLE} (
    telemetry_schema_version,
    observation_id,
    observation_identity_mode,
    plant_id,
    batch_id,
    tag_id,
    plc_id,
    process_id,
    equipment_id,
    measurement_type,
    value_numeric,
    value_text,
    source_timestamp,
    collected_at,
    opcua_good,
    status_code_value,
    quality_status
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""".strip()


def record_to_row(record: dict) -> tuple:
    return (
        record["telemetry_schema_version"],
        record["observation_id"],
        record["observation_identity_mode"],
        record["plant_id"],
        record.get("batch_id"),
        record["tag_id"],
        record["plc_id"],
        record["process_id"],
        record["equipment_id"],
        record["measurement_type"],
        record.get("value_numeric"),
        record.get("value_text"),
        record.get("source_timestamp"),
        record["collected_at"],
        1 if record["opcua_good"] else 0,
        int(record["status_code_value"]),
        record["quality_status"],
    )


def insert_canonical_telemetry_batch(records) -> int:
    records = list(records)
    if not records:
        return 0

    rows = [record_to_row(record) for record in records]

    with sqlite3.connect(DB_PATH) as conn:
        before = conn.total_changes
        conn.executemany(INSERT_SQL, rows)
        inserted = conn.total_changes - before
        conn.commit()

    return inserted
'''

collector = COLLECTOR.read_text(encoding='utf-8')
original = collector

# Add isolated v2.1 adapter import beside the existing RTDB adapter.
old_import = 'from rtdb.database_v2 import insert_tag_telemetry_batch\n'
new_import = (
    old_import
    + 'from rtdb.database_v21 import insert_canonical_telemetry_batch\n'
)
if old_import not in collector:
    raise SystemExit('Existing RTDB import anchor not found.')
collector = collector.replace(old_import, new_import, 1)

# Keep legacy write, then add v2.1 write from canonical_records.
old_write = '            saved_count = insert_tag_telemetry_batch(values.values())\n'
new_write = '''            saved_count = insert_tag_telemetry_batch(values.values())\n            v21_saved_count = insert_canonical_telemetry_batch(\n                canonical_records\n            )\n'''
if old_write not in collector:
    raise SystemExit('Legacy SQLite write anchor not found.')
collector = collector.replace(old_write, new_write, 1)

# Add v2.1 count without changing existing DB_SAVED semantics.
old_summary = '                f"DB_SAVED={saved_count} | "\n'
new_summary = '''                f"DB_SAVED={saved_count} | "\n                f"V21_DB_SAVED={v21_saved_count} | "\n'''
if old_summary not in collector:
    raise SystemExit('DB_SAVED log anchor not found.')
collector = collector.replace(old_summary, new_summary, 1)

if collector == original:
    raise SystemExit('No collector changes were made.')

compile(writer_source, str(WRITER), 'exec')
compile(collector, str(COLLECTOR), 'exec')

if not COLLECTOR_BACKUP.exists():
    shutil.copy2(COLLECTOR, COLLECTOR_BACKUP)

WRITER.write_text(writer_source, encoding='utf-8')
COLLECTOR.write_text(collector, encoding='utf-8')

print('CREATED =', WRITER)
print('UPDATED =', COLLECTOR)
print('BACKUP =', COLLECTOR_BACKUP)
print('V21_TABLE = tag_telemetry_v21')
print('V21_INSERT_MODE = INSERT OR IGNORE')
print('LEGACY_SQLITE_WRITE = PRESERVED')
print('INFLUX_WRITE = UNCHANGED')
print('PY_COMPILE = OK')
