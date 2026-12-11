import sqlite3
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
