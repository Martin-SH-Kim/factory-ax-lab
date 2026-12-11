import os
from pathlib import Path

try:
    from influxdb_client_3 import InfluxDBClient3
except ImportError as error:
    raise SystemExit(
        "Missing package: influxdb-client-3. "
        "Use the Python environment that runs influxdb/database_v2.py."
    ) from error

ROOT = Path.cwd()
HOST = os.getenv("INFLUX_HOST", "http://127.0.0.1:8181")
DATABASE = os.getenv("INFLUX_DATABASE_V2", "factory_ax_v2")
TOKEN = os.getenv("INFLUXDB3_AUTH_TOKEN")
TABLE = "tag_telemetry"
SAMPLE_LIMIT = 5


def rows(result):
    if result is None:
        return []
    if hasattr(result, "to_pylist"):
        return result.to_pylist()
    if hasattr(result, "to_pydict"):
        data = result.to_pydict()
        keys = list(data)
        length = len(data[keys[0]]) if keys else 0
        return [
            {key: data[key][i] for key in keys}
            for i in range(length)
        ]
    try:
        return list(result)
    except TypeError:
        return [result]


def print_rows(label, result, limit=None):
    data = rows(result)
    print(label, "=", len(data))
    shown = data if limit is None else data[:limit]
    for row in shown:
        print(" ", row)
    if limit is not None and len(data) > limit:
        print("  ...")
    return data


def main():
    print("=== Factory AX Lab V2 InfluxDB 3 Schema Audit ===")
    print("ROOT =", ROOT)
    print("MODE = READ_ONLY")
    print("HOST =", HOST)
    print("DATABASE =", DATABASE)
    print("TOKEN =", "SET" if TOKEN else "NOT_FOUND")

    if not TOKEN:
        print("CONFIGURATION_INCOMPLETE = True")
        print("INFLUXDB3_AUTH_TOKEN is not set in this PowerShell process.")
        return 2

    client = InfluxDBClient3(
        host=HOST,
        token=TOKEN,
        database=DATABASE,
    )

    try:
        tables = print_rows(
            "TABLES",
            client.query("SHOW TABLES"),
        )

        table_names = {
            str(row.get("table_name"))
            for row in tables
            if isinstance(row, dict) and row.get("table_name")
        }

        if TABLE not in table_names:
            print("EXPECTED_TABLE_FOUND = False")
            print("EXPECTED_TABLE =", TABLE)
            return 3

        print("EXPECTED_TABLE_FOUND = True")
        print()

        # information_schema is queried using SELECT only.
        column_sql = f"""
SELECT
    column_name,
    data_type,
    ordinal_position
FROM information_schema.columns
WHERE table_schema = 'iox'
  AND table_name = '{TABLE}'
ORDER BY ordinal_position
""".strip()

        columns = print_rows(
            "COLUMNS",
            client.query(column_sql),
        )

        names = {
            row.get("column_name")
            for row in columns
            if isinstance(row, dict)
        }

        expected_tags = {
            "plant_id",
            "tag_id",
            "plc_id",
            "process_id",
            "equipment_id",
            "measurement_type",
        }
        expected_fields = {
            "value_numeric",
            "value_text",
            "opcua_good",
            "status_code_value",
        }

        print("EXPECTED_TAG_COLUMNS_PRESENT =", sorted(expected_tags & names))
        print("MISSING_EXPECTED_TAG_COLUMNS =", sorted(expected_tags - names))
        print("EXPECTED_FIELD_COLUMNS_PRESENT =", sorted(expected_fields & names))
        print("MISSING_EXPECTED_FIELD_COLUMNS =", sorted(expected_fields - names))
        print("BATCH_ID_PRESENT =", "batch_id" in names)

        quality_candidates = sorted(
            name
            for name in names
            if name and any(
                token in name.lower()
                for token in (
                    "quality",
                    "status",
                    "fresh",
                    "age",
                    "stale",
                    "opcua",
                )
            )
        )
        print("QUALITY_RELATED_COLUMNS =", quality_candidates)

        context_candidates = sorted(
            name
            for name in names
            if name in {
                "operating_state",
                "operating_phase",
                "phase_seconds",
                "commanded_state",
                "availability_state",
                "service_demand",
                "control_targets",
            }
        )
        print("EQUIPMENT_CONTEXT_COLUMNS =", context_candidates)
        print()

        recent_sql = f'''
SELECT *
FROM "{TABLE}"
ORDER BY time DESC
LIMIT {SAMPLE_LIMIT}
'''.strip()
        print_rows(
            "RECENT_ROWS",
            client.query(recent_sql),
            limit=SAMPLE_LIMIT,
        )

        print()
        cardinality_queries = {
            "PLANT_IDS": "plant_id",
            "TAG_IDS": "tag_id",
            "PLC_IDS": "plc_id",
            "PROCESS_IDS": "process_id",
            "EQUIPMENT_IDS": "equipment_id",
            "MEASUREMENT_TYPES": "measurement_type",
        }
        for label, column in cardinality_queries.items():
            if column not in names:
                continue
            query = (
                f'SELECT COUNT(DISTINCT "{column}") AS count '
                f'FROM "{TABLE}"'
            )
            data = rows(client.query(query))
            count = data[0].get("count") if data else None
            print(label, "=", count)

        count_data = rows(
            client.query(
                f'SELECT COUNT(*) AS count FROM "{TABLE}"'
            )
        )
        print(
            "ROW_COUNT =",
            count_data[0].get("count") if count_data else None,
        )

        time_data = rows(
            client.query(
                f'SELECT MIN(time) AS earliest, MAX(time) AS latest '
                f'FROM "{TABLE}"'
            )
        )
        if time_data:
            print("EARLIEST_TIME =", time_data[0].get("earliest"))
            print("LATEST_TIME =", time_data[0].get("latest"))

        print()
        print("STORAGE_ALIGNMENT:")
        print("  TABLE = tag_telemetry")
        print("  MODEL = TAG_CENTRIC_TIME_SERIES")
        print("  BATCH_CONTEXT_STORED =", "batch_id" in names)
        print("  EQUIPMENT_CONTEXT_STORED =", bool(context_candidates))
        print(
            "  DETAILED_DATA_QUALITY_STORED =",
            any(
                name in names
                for name in {
                    "quality_status",
                    "freshness",
                    "age_seconds",
                    "quality_profile",
                    "stale_threshold_sec",
                }
            ),
        )

        print()
        print("AUDIT_COMPLETE = True")
        print("NO_INFLUXDB_CHANGES = True")
        return 0

    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
