import os

from influxdb_client_3 import InfluxDBClient3

HOST = os.getenv("INFLUX_HOST", "http://127.0.0.1:8181")
DATABASE = os.getenv("INFLUX_DATABASE_V2", "factory_ax_v2")
TOKEN = os.getenv("INFLUXDB3_AUTH_TOKEN")
TABLE = "tag_telemetry_v21"

EXPECTED = {
    "plants": 1,
    "tags": 70,
    "plcs": 5,
    "processes": 8,
    "equipment": 15,
    "measurement_types": 45,
}


def rows(result):
    if result is None:
        return []
    if hasattr(result, "to_pylist"):
        return result.to_pylist()
    if hasattr(result, "to_pydict"):
        data = result.to_pydict()
        keys = list(data)
        size = len(data[keys[0]]) if keys else 0
        return [
            {key: data[key][index] for key in keys}
            for index in range(size)
        ]
    return list(result)


def query(client, sql):
    return rows(client.query(sql))


def scalar(client, sql, column):
    data = query(client, sql)
    return data[0].get(column) if data else None


def main():
    print("=== Factory AX Lab V2 InfluxDB v2.1 Read-Only Audit ===")
    print("HOST =", HOST)
    print("DATABASE =", DATABASE)
    print("TABLE =", TABLE)
    print("MODE = READ_ONLY")
    print("TOKEN =", "SET" if TOKEN else "NOT_FOUND")

    if not TOKEN:
        raise SystemExit("INFLUXDB3_AUTH_TOKEN is not set.")

    client = InfluxDBClient3(
        host=HOST,
        token=TOKEN,
        database=DATABASE,
    )

    try:
        tables = query(client, "SHOW TABLES")
        table_found = any(
            row.get("table_schema") == "iox"
            and row.get("table_name") == TABLE
            for row in tables
        )
        print("TABLE_FOUND =", table_found)
        if not table_found:
            raise SystemExit(f"Table not found: {TABLE}")

        columns = query(
            client,
            "SELECT column_name, data_type, ordinal_position "
            "FROM information_schema.columns "
            "WHERE table_schema = 'iox' "
            f"AND table_name = '{TABLE}' "
            "ORDER BY ordinal_position",
        )
        print("\nCOLUMNS =", len(columns))
        for row in columns:
            print(" ", row)

        total = scalar(
            client,
            f'SELECT COUNT(*) AS count FROM "{TABLE}"',
            "count",
        )
        unique_obs = scalar(
            client,
            f'SELECT COUNT(DISTINCT "observation_id") AS count FROM "{TABLE}"',
            "count",
        )
        print("\nROW_COUNT =", total)
        print("UNIQUE_OBSERVATIONS =", unique_obs)

        duplicate_rows = query(
            client,
            f'''SELECT "observation_id", COUNT(*) AS occurrence_count
                FROM "{TABLE}"
                GROUP BY "observation_id"
                HAVING COUNT(*) > 1
                ORDER BY occurrence_count DESC''',
        )
        print("DUPLICATE_OBSERVATION_GROUPS =", len(duplicate_rows))
        for row in duplicate_rows[:10]:
            print(" ", row)

        print("\nSCHEMA_VERSIONS:")
        schema_versions = query(
            client,
            f'''SELECT "telemetry_schema_version", COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY "telemetry_schema_version"
                ORDER BY "telemetry_schema_version"''',
        )
        for row in schema_versions:
            print(" ", row)

        print("\nIDENTITY_MODES:")
        identity_modes = query(
            client,
            f'''SELECT "observation_identity_mode", COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY "observation_identity_mode"
                ORDER BY count DESC''',
        )
        for row in identity_modes:
            print(" ", row)

        print("\nBATCH_IDS:")
        batch_rows = query(
            client,
            f'''SELECT "batch_id", COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY "batch_id"
                ORDER BY count DESC
                LIMIT 20''',
        )
        for row in batch_rows:
            print(" ", row)
        no_batch = scalar(
            client,
            f'''SELECT COUNT(*) AS count FROM "{TABLE}"
                WHERE "batch_id" IS NULL''',
            "count",
        )
        print("NO_BATCH_ROWS =", no_batch)

        print("\nQUALITY_DISTRIBUTION:")
        quality_rows = query(
            client,
            f'''SELECT "quality_status", "opcua_good", "status_code_value",
                       COUNT(*) AS count
                FROM "{TABLE}"
                GROUP BY "quality_status", "opcua_good", "status_code_value"
                ORDER BY count DESC''',
        )
        for row in quality_rows:
            print(" ", row)

        invalid_both = scalar(
            client,
            f'''SELECT COUNT(*) AS count FROM "{TABLE}"
                WHERE "value_numeric" IS NOT NULL
                  AND "value_text" IS NOT NULL''',
            "count",
        )
        both_null = scalar(
            client,
            f'''SELECT COUNT(*) AS count FROM "{TABLE}"
                WHERE "value_numeric" IS NULL
                  AND "value_text" IS NULL''',
            "count",
        )
        print("\nVALUE_CONTRACT:")
        print("INVALID_BOTH_VALUES =", invalid_both)
        print("BOTH_NULL_VALUES =", both_null)

        coverage_rows = query(
            client,
            f'''SELECT
                COUNT(DISTINCT "plant_id") AS plants,
                COUNT(DISTINCT "tag_id") AS tags,
                COUNT(DISTINCT "plc_id") AS plcs,
                COUNT(DISTINCT "process_id") AS processes,
                COUNT(DISTINCT "equipment_id") AS equipment,
                COUNT(DISTINCT "measurement_type") AS measurement_types
                FROM "{TABLE}"''',
        )
        coverage = coverage_rows[0] if coverage_rows else {}
        print("\nREGISTRY_COVERAGE =", coverage)

        time_rows = query(
            client,
            f'''SELECT MIN("time") AS earliest_time,
                       MAX("time") AS latest_time
                FROM "{TABLE}"''',
        )
        time_range = time_rows[0] if time_rows else {}
        print("TIME_RANGE =", time_range)

        print("\nRECENT_OBSERVATIONS:")
        recent = query(
            client,
            f'''SELECT
                "time",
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
                "opcua_good",
                "status_code_value",
                "quality_status",
                "telemetry_schema_version"
                FROM "{TABLE}"
                ORDER BY "time" DESC
                LIMIT 10''',
        )
        for row in recent:
            print(" ", row)

        checks = {
            "has_rows": bool(total and total > 0),
            "observation_ids_present": bool(unique_obs and unique_obs > 0),
            "observation_ids_unique_current_run": total == unique_obs
            and len(duplicate_rows) == 0,
            "schema_version_only_2_1": (
                len(schema_versions) == 1
                and schema_versions[0].get("telemetry_schema_version") == "2.1"
            ),
            "numeric_text_exclusive": invalid_both == 0,
            "values_present": both_null == 0,
            "plant_coverage": coverage.get("plants") == EXPECTED["plants"],
            "tag_coverage": coverage.get("tags") == EXPECTED["tags"],
            "plc_coverage": coverage.get("plcs") == EXPECTED["plcs"],
            "process_coverage": coverage.get("processes") == EXPECTED["processes"],
            "equipment_coverage": coverage.get("equipment") == EXPECTED["equipment"],
            "measurement_type_coverage": (
                coverage.get("measurement_types") == EXPECTED["measurement_types"]
            ),
        }

        print("\nCHECKS:")
        for name, ok in checks.items():
            print(f"  {name} = {'PASS' if ok else 'FAIL'}")

        passed = all(checks.values())
        print("\nAUDIT_COMPLETE = True")
        print("NO_INFLUXDB_CHANGES = True")
        print("V21_AUDIT_VALID =", passed)
        return 0 if passed else 1

    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
