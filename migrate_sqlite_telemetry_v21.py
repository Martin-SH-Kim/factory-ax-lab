import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path.cwd()
DB_PATH = ROOT / "rtdb" / "factory_rtdb_v2.db"
BACKUP_DIR = ROOT / "rtdb"
LEGACY_TABLE = "tag_telemetry"
NEW_TABLE = "tag_telemetry_v21"

CREATE_TABLE_SQL = f'''
CREATE TABLE IF NOT EXISTS {NEW_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telemetry_schema_version TEXT NOT NULL
        CHECK (telemetry_schema_version = '2.1'),
    observation_id TEXT NOT NULL UNIQUE,
    observation_identity_mode TEXT NOT NULL
        CHECK (observation_identity_mode IN (
            'SOURCE_TIMESTAMP',
            'COLLECTION_FALLBACK'
        )),
    plant_id TEXT NOT NULL,
    batch_id TEXT,
    tag_id TEXT NOT NULL,
    plc_id TEXT NOT NULL,
    process_id TEXT NOT NULL,
    equipment_id TEXT NOT NULL,
    measurement_type TEXT NOT NULL,
    value_numeric REAL,
    value_text TEXT,
    source_timestamp TEXT,
    collected_at TEXT NOT NULL,
    opcua_good INTEGER NOT NULL
        CHECK (opcua_good IN (0, 1)),
    status_code_value INTEGER NOT NULL,
    quality_status TEXT NOT NULL
        CHECK (quality_status IN (
            'GOOD',
            'STALE',
            'BAD',
            'UNKNOWN'
        )),
    CHECK (
        value_numeric IS NULL
        OR value_text IS NULL
    ),
    CHECK (
        observation_identity_mode != 'SOURCE_TIMESTAMP'
        OR source_timestamp IS NOT NULL
    )
)
'''.strip()

INDEXES = {
    "idx_tag_telemetry_v21_tag_collected": (
        "tag_id, collected_at"
    ),
    "idx_tag_telemetry_v21_process_collected": (
        "process_id, collected_at"
    ),
    "idx_tag_telemetry_v21_equipment_collected": (
        "equipment_id, collected_at"
    ),
    "idx_tag_telemetry_v21_batch_collected": (
        "batch_id, collected_at"
    ),
}

EXPECTED_COLUMNS = [
    "id",
    "telemetry_schema_version",
    "observation_id",
    "observation_identity_mode",
    "plant_id",
    "batch_id",
    "tag_id",
    "plc_id",
    "process_id",
    "equipment_id",
    "measurement_type",
    "value_numeric",
    "value_text",
    "source_timestamp",
    "collected_at",
    "opcua_good",
    "status_code_value",
    "quality_status",
]


def table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type='table' AND name=?",
        (name,),
    ).fetchone() is not None


def row_count(conn, table):
    return conn.execute(
        f'SELECT COUNT(*) FROM "{table}"'
    ).fetchone()[0]


def get_columns(conn, table):
    return [
        row[1]
        for row in conn.execute(
            f'PRAGMA table_info("{table}")'
        ).fetchall()
    ]


def get_indexes(conn, table):
    result = {}
    for row in conn.execute(
        f'PRAGMA index_list("{table}")'
    ).fetchall():
        name = row[1]
        cols = [
            info[2]
            for info in conn.execute(
                f'PRAGMA index_info("{name}")'
            ).fetchall()
        ]
        result[name] = {
            "unique": bool(row[2]),
            "columns": cols,
        }
    return result


def create_backup():
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUP_DIR / f"factory_rtdb_v2.before_v21_{stamp}.db"
    shutil.copy2(DB_PATH, backup)
    return backup


def verify_constraints(conn):
    tests = []
    conn.execute("SAVEPOINT constraint_test")
    try:
        base = (
            "2.1",
            "00000000-0000-5000-8000-000000000001",
            "SOURCE_TIMESTAMP",
            "PLANT-001",
            None,
            "TAG-99999",
            "PLC-999",
            "PROC-999",
            "EQ-999",
            "ConstraintTest",
            1.0,
            None,
            "2026-12-11T00:00:00Z",
            "2026-12-11T00:00:01Z",
            1,
            0,
            "GOOD",
        )
        placeholders = ",".join("?" for _ in base)
        fields = (
            "telemetry_schema_version, observation_id, "
            "observation_identity_mode, plant_id, batch_id, "
            "tag_id, plc_id, process_id, equipment_id, "
            "measurement_type, value_numeric, value_text, "
            "source_timestamp, collected_at, opcua_good, "
            "status_code_value, quality_status"
        )
        conn.execute(
            f'INSERT INTO "{NEW_TABLE}" ({fields}) VALUES ({placeholders})',
            base,
        )
        tests.append(("valid_row", True))

        invalid_cases = {
            "numeric_and_text": list(base),
            "bad_identity_mode": list(base),
            "source_timestamp_required": list(base),
            "bad_quality_status": list(base),
            "bad_opcua_good": list(base),
        }
        invalid_cases["numeric_and_text"][1] = "00000000-0000-5000-8000-000000000002"
        invalid_cases["numeric_and_text"][11] = "1.0"
        invalid_cases["bad_identity_mode"][1] = "00000000-0000-5000-8000-000000000003"
        invalid_cases["bad_identity_mode"][2] = "INVALID"
        invalid_cases["source_timestamp_required"][1] = "00000000-0000-5000-8000-000000000004"
        invalid_cases["source_timestamp_required"][12] = None
        invalid_cases["bad_quality_status"][1] = "00000000-0000-5000-8000-000000000005"
        invalid_cases["bad_quality_status"][16] = "INVALID"
        invalid_cases["bad_opcua_good"][1] = "00000000-0000-5000-8000-000000000006"
        invalid_cases["bad_opcua_good"][14] = 2

        for name, values in invalid_cases.items():
            try:
                conn.execute(
                    f'INSERT INTO "{NEW_TABLE}" ({fields}) VALUES ({placeholders})',
                    values,
                )
                tests.append((name, False))
            except sqlite3.IntegrityError:
                tests.append((name, True))
    finally:
        conn.execute("ROLLBACK TO constraint_test")
        conn.execute("RELEASE constraint_test")

    return tests


def main():
    print("=== Factory AX Lab V2 SQLite RTDB v2.1 Migration ===")
    print("DATABASE =", DB_PATH)
    print("STRATEGY = SIDE_BY_SIDE")
    print("LEGACY_TABLE =", LEGACY_TABLE)
    print("NEW_TABLE =", NEW_TABLE)
    print("LEGACY_BACKFILL = DISABLED")

    if not DB_PATH.exists():
        raise SystemExit(f"Database not found: {DB_PATH}")

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        if not table_exists(conn, LEGACY_TABLE):
            raise SystemExit(f"Legacy table not found: {LEGACY_TABLE}")

        legacy_before = row_count(conn, LEGACY_TABLE)
        new_existed_before = table_exists(conn, NEW_TABLE)
        new_before = row_count(conn, NEW_TABLE) if new_existed_before else 0

        print("LEGACY_ROWS_BEFORE =", legacy_before)
        print("NEW_TABLE_EXISTED_BEFORE =", new_existed_before)
        print("NEW_ROWS_BEFORE =", new_before)

    backup = create_backup()
    print("BACKUP =", backup)

    with sqlite3.connect(DB_PATH) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(CREATE_TABLE_SQL)
            for name, columns in INDEXES.items():
                conn.execute(
                    f'CREATE INDEX IF NOT EXISTS "{name}" '
                    f'ON "{NEW_TABLE}" ({columns})'
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        columns = get_columns(conn, NEW_TABLE)
        if columns != EXPECTED_COLUMNS:
            raise RuntimeError(
                "Unexpected v2.1 column contract:\n"
                f"EXPECTED={EXPECTED_COLUMNS}\nACTUAL={columns}"
            )

        indexes = get_indexes(conn, NEW_TABLE)
        missing_indexes = sorted(
            set(INDEXES) - set(indexes)
        )
        if missing_indexes:
            raise RuntimeError(
                f"Missing indexes: {missing_indexes}"
            )

        legacy_after = row_count(conn, LEGACY_TABLE)
        new_after = row_count(conn, NEW_TABLE)

        if legacy_after != legacy_before:
            raise RuntimeError(
                "Legacy row count changed during migration: "
                f"{legacy_before} -> {legacy_after}"
            )

        if not new_existed_before and new_after != 0:
            raise RuntimeError(
                "Fresh v2.1 table must contain zero migrated rows."
            )

        constraint_results = verify_constraints(conn)
        failed = [name for name, ok in constraint_results if not ok]
        if failed:
            raise RuntimeError(
                f"Constraint verification failed: {failed}"
            )

        print("COLUMNS =", len(columns))
        for column in columns:
            print(" ", column)

        print("INDEXES:")
        for name, metadata in indexes.items():
            print(
                f"  {name} | UNIQUE={metadata['unique']} "
                f"| COLUMNS={metadata['columns']}"
            )

        print("CONSTRAINT_TESTS:")
        for name, ok in constraint_results:
            print(f"  {name} = {'PASS' if ok else 'FAIL'}")

        print("LEGACY_ROWS_AFTER =", legacy_after)
        print("NEW_ROWS_AFTER =", new_after)
        print("LEGACY_ROWS_UNCHANGED =", legacy_after == legacy_before)
        print("SCHEMA_VALID = True")
        print("CONSTRAINTS_VALID = True")
        print("MIGRATION_COMPLETE = True")
        print("LEGACY_DATA_MODIFIED = False")


if __name__ == "__main__":
    main()
