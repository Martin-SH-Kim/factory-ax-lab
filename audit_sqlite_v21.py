import sqlite3
from pathlib import Path

ROOT = Path.cwd()
DB_PATH = ROOT / "rtdb" / "factory_rtdb_v2.db"
TABLE = "tag_telemetry_v21"
EXPECTED = {
    "plants": 1,
    "tags": 70,
    "plcs": 5,
    "processes": 8,
    "equipment": 15,
}


def one(conn, sql, params=()):
    row = conn.execute(sql, params).fetchone()
    return row[0] if row else None


def query_rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def main():
    print("=== Factory AX Lab V2 SQLite v2.1 Read-Only Audit ===")
    print("DATABASE =", DB_PATH)
    print("TABLE =", TABLE)
    print("MODE = READ_ONLY")

    if not DB_PATH.exists():
        raise SystemExit(f"Database not found: {DB_PATH}")

    uri = DB_PATH.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    try:
        exists = one(
            conn,
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?",
            (TABLE,),
        )
        if not exists:
            raise SystemExit(f"Table not found: {TABLE}")

        total = one(conn, f'SELECT COUNT(*) FROM "{TABLE}"')
        unique_obs = one(
            conn,
            f'SELECT COUNT(DISTINCT observation_id) FROM "{TABLE}"',
        )
        duplicate_groups = one(
            conn,
            f'''SELECT COUNT(*) FROM (
                SELECT observation_id
                FROM "{TABLE}"
                GROUP BY observation_id
                HAVING COUNT(*) > 1
            )''',
        )

        print("ROW_COUNT =", total)
        print("UNIQUE_OBSERVATIONS =", unique_obs)
        print("DUPLICATE_OBSERVATION_GROUPS =", duplicate_groups)

        print("\nSCHEMA_VERSIONS:")
        for row in query_rows(
            conn,
            f'''SELECT telemetry_schema_version, COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY telemetry_schema_version
                ORDER BY telemetry_schema_version''',
        ):
            print(" ", row)

        print("\nIDENTITY_MODES:")
        identity_rows = query_rows(
            conn,
            f'''SELECT observation_identity_mode, COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY observation_identity_mode
                ORDER BY count DESC''',
        )
        for row in identity_rows:
            print(" ", row)

        print("\nBATCH_IDS:")
        batch_rows = query_rows(
            conn,
            f'''SELECT batch_id, COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY batch_id
                ORDER BY count DESC
                LIMIT 20''',
        )
        for row in batch_rows:
            print(" ", row)
        no_batch = one(
            conn,
            f'SELECT COUNT(*) FROM "{TABLE}" WHERE batch_id IS NULL',
        )
        print("NO_BATCH_ROWS =", no_batch)

        print("\nQUALITY_DISTRIBUTION:")
        quality_rows = query_rows(
            conn,
            f'''SELECT quality_status, opcua_good, status_code_value,
                       COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY quality_status, opcua_good, status_code_value
                ORDER BY count DESC''',
        )
        for row in quality_rows:
            print(" ", row)

        invalid_both = one(
            conn,
            f'''SELECT COUNT(*) FROM "{TABLE}"
                WHERE value_numeric IS NOT NULL
                  AND value_text IS NOT NULL''',
        )
        both_null = one(
            conn,
            f'''SELECT COUNT(*) FROM "{TABLE}"
                WHERE value_numeric IS NULL
                  AND value_text IS NULL''',
        )
        print("\nVALUE_CONTRACT:")
        print("INVALID_BOTH_VALUES =", invalid_both)
        print("BOTH_NULL_VALUES =", both_null)

        missing_collected = one(
            conn,
            f'SELECT COUNT(*) FROM "{TABLE}" WHERE collected_at IS NULL',
        )
        invalid_source = one(
            conn,
            f'''SELECT COUNT(*) FROM "{TABLE}"
                WHERE observation_identity_mode = 'SOURCE_TIMESTAMP'
                  AND source_timestamp IS NULL''',
        )
        print("\nTIME_CONTRACT:")
        print("MISSING_COLLECTED_AT =", missing_collected)
        print("INVALID_SOURCE_TIMESTAMP =", invalid_source)

        coverage = dict(query_rows(
            conn,
            f'''SELECT
                COUNT(DISTINCT plant_id) AS plants,
                COUNT(DISTINCT tag_id) AS tags,
                COUNT(DISTINCT plc_id) AS plcs,
                COUNT(DISTINCT process_id) AS processes,
                COUNT(DISTINCT equipment_id) AS equipment,
                COUNT(DISTINCT measurement_type) AS measurement_types
                FROM "{TABLE}"''',
        )[0])
        print("\nREGISTRY_COVERAGE =", coverage)

        print("\nRECENT_OBSERVATIONS:")
        recent = query_rows(
            conn,
            f'''SELECT observation_id, observation_identity_mode,
                       plant_id, batch_id, tag_id, plc_id, process_id,
                       equipment_id, measurement_type,
                       value_numeric, value_text,
                       source_timestamp, collected_at,
                       opcua_good, status_code_value, quality_status
                FROM "{TABLE}"
                ORDER BY collected_at DESC, tag_id DESC
                LIMIT 10''',
        )
        for row in recent:
            print(" ", row)

        checks = {
            "has_rows": total > 0,
            "observation_ids_unique": total == unique_obs and duplicate_groups == 0,
            "schema_version_only_2_1": query_rows(
                conn,
                f'''SELECT DISTINCT telemetry_schema_version AS version
                    FROM "{TABLE}"''',
            ) == [{"version": "2.1"}],
            "numeric_text_exclusive": invalid_both == 0,
            "collected_at_complete": missing_collected == 0,
            "source_timestamp_contract": invalid_source == 0,
            "plant_coverage": coverage["plants"] == EXPECTED["plants"],
            "tag_coverage": coverage["tags"] == EXPECTED["tags"],
            "plc_coverage": coverage["plcs"] == EXPECTED["plcs"],
            "process_coverage": coverage["processes"] == EXPECTED["processes"],
            "equipment_coverage": coverage["equipment"] == EXPECTED["equipment"],
        }

        print("\nCHECKS:")
        for name, ok in checks.items():
            print(f"  {name} = {'PASS' if ok else 'FAIL'}")

        passed = all(checks.values())
        print("\nAUDIT_COMPLETE = True")
        print("NO_DATABASE_CHANGES = True")
        print("V21_AUDIT_VALID =", passed)
        return 0 if passed else 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
