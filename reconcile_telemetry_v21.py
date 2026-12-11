import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from influxdb_client_3 import InfluxDBClient3

ROOT = Path.cwd()
SQLITE_DB = ROOT / "rtdb" / "factory_rtdb_v2.db"
SQLITE_TABLE = "tag_telemetry_v21"
INFLUX_HOST = os.getenv("INFLUX_HOST", "http://127.0.0.1:8181")
INFLUX_DATABASE = os.getenv("INFLUX_DATABASE_V2", "factory_ax_v2")
INFLUX_TOKEN = os.getenv("INFLUXDB3_AUTH_TOKEN")
INFLUX_TABLE = "tag_telemetry_v21"
MAX_DETAIL = 20
FLOAT_TOLERANCE = 1e-9


def influx_rows(result):
    if result is None:
        return []
    if hasattr(result, "to_pylist"):
        return result.to_pylist()
    if hasattr(result, "to_pydict"):
        data = result.to_pydict()
        keys = list(data)
        size = len(data[keys[0]]) if keys else 0
        return [
            {key: data[key][i] for key in keys}
            for i in range(size)
        ]
    return list(result)


def canonical_time(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (
        parsed.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def numeric_equal(left, right):
    if left is None or right is None:
        return left is right
    return abs(float(left) - float(right)) <= FLOAT_TOLERANCE


def normalize_sqlite(row):
    return {
        "observation_id": row["observation_id"],
        "telemetry_schema_version": row["telemetry_schema_version"],
        "observation_identity_mode": row["observation_identity_mode"],
        "plant_id": row["plant_id"],
        "batch_id": row["batch_id"],
        "tag_id": row["tag_id"],
        "plc_id": row["plc_id"],
        "process_id": row["process_id"],
        "equipment_id": row["equipment_id"],
        "measurement_type": row["measurement_type"],
        "value_numeric": row["value_numeric"],
        "value_text": row["value_text"],
        "opcua_good": bool(row["opcua_good"]),
        "status_code_value": int(row["status_code_value"]),
        "quality_status": row["quality_status"],
        "time": canonical_time(
            row["source_timestamp"]
            if row["observation_identity_mode"] == "SOURCE_TIMESTAMP"
            else row["collected_at"]
        ),
    }


def normalize_influx(row):
    return {
        "observation_id": row.get("observation_id"),
        "telemetry_schema_version": row.get("telemetry_schema_version"),
        "observation_identity_mode": row.get("observation_identity_mode"),
        "plant_id": row.get("plant_id"),
        "batch_id": row.get("batch_id"),
        "tag_id": row.get("tag_id"),
        "plc_id": row.get("plc_id"),
        "process_id": row.get("process_id"),
        "equipment_id": row.get("equipment_id"),
        "measurement_type": row.get("measurement_type"),
        "value_numeric": row.get("value_numeric"),
        "value_text": row.get("value_text"),
        "opcua_good": bool(row.get("opcua_good")),
        "status_code_value": int(row.get("status_code_value")),
        "quality_status": row.get("quality_status"),
        "time": canonical_time(row.get("time")),
    }


def compare_records(left, right):
    mismatches = []
    exact_fields = [
        "telemetry_schema_version",
        "observation_identity_mode",
        "plant_id",
        "batch_id",
        "tag_id",
        "plc_id",
        "process_id",
        "equipment_id",
        "measurement_type",
        "value_text",
        "opcua_good",
        "status_code_value",
        "quality_status",
        "time",
    ]
    for field in exact_fields:
        if left[field] != right[field]:
            mismatches.append(
                (field, left[field], right[field])
            )
    if not numeric_equal(left["value_numeric"], right["value_numeric"]):
        mismatches.append(
            ("value_numeric", left["value_numeric"], right["value_numeric"])
        )
    return mismatches


def main():
    print("=== Factory AX Lab V2 SQLite-InﬂuxDB Reconciliation ===")
    print("MODE = READ_ONLY")
    print("SQLITE_DB =", SQLITE_DB)
    print("SQLITE_TABLE =", SQLITE_TABLE)
    print("INFLUX_HOST =", INFLUX_HOST)
    print("INFLUX_DATABASE =", INFLUX_DATABASE)
    print("INFLUX_TABLE =", INFLUX_TABLE)
    print("TOKEN =", "SET" if INFLUX_TOKEN else "NOT_FOUND")

    if not SQLITE_DB.exists():
        raise SystemExit(f"SQLite DB not found: {SQLITE_DB}")
    if not INFLUX_TOKEN:
        raise SystemExit("INFLUXDB3_AUTH_TOKEN is not set.")

    sqlite_uri = SQLITE_DB.resolve().as_uri() + "?mode=ro"
    sqlite_conn = sqlite3.connect(sqlite_uri, uri=True)
    sqlite_conn.row_factory = sqlite3.Row

    influx = InfluxDBClient3(
        host=INFLUX_HOST,
        token=INFLUX_TOKEN,
        database=INFLUX_DATABASE,
    )

    try:
        sqlite_rows = sqlite_conn.execute(
            f'''SELECT
                observation_id,
                telemetry_schema_version,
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
                FROM "{SQLITE_TABLE}"'''
        ).fetchall()

        influx_result = influx.query(
            f'''SELECT
                "time",
                "observation_id",
                "telemetry_schema_version",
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
                "quality_status"
                FROM "{INFLUX_TABLE}"'''
        )
        influx_data = influx_rows(influx_result)

        sqlite_map = {
            row["observation_id"]: normalize_sqlite(row)
            for row in sqlite_rows
        }
        influx_map = {
            row.get("observation_id"): normalize_influx(row)
            for row in influx_data
            if row.get("observation_id") is not None
        }

        sqlite_ids = set(sqlite_map)
        influx_ids = set(influx_map)
        common_ids = sqlite_ids & influx_ids
        sqlite_only = sqlite_ids - influx_ids
        influx_only = influx_ids - sqlite_ids

        field_mismatch_counts = {}
        mismatch_records = []

        for observation_id in common_ids:
            mismatches = compare_records(
                sqlite_map[observation_id],
                influx_map[observation_id],
            )
            if mismatches:
                mismatch_records.append(
                    (observation_id, mismatches)
                )
                for field, _, _ in mismatches:
                    field_mismatch_counts[field] = (
                        field_mismatch_counts.get(field, 0) + 1
                    )

        print("\nCOUNTS:")
        print("SQLITE_ROWS =", len(sqlite_rows))
        print("SQLITE_UNIQUE_OBSERVATIONS =", len(sqlite_ids))
        print("INFLUX_ROWS =", len(influx_data))
        print("INFLUX_UNIQUE_OBSERVATIONS =", len(influx_ids))
        print("COMMON_OBSERVATIONS =", len(common_ids))
        print("SQLITE_ONLY =", len(sqlite_only))
        print("INFLUX_ONLY =", len(influx_only))
        print("MISMATCHED_COMMON_OBSERVATIONS =", len(mismatch_records))

        print("\nFIELD_MISMATCH_COUNTS:")
        if not field_mismatch_counts:
            print("  NONE")
        for field, count in sorted(field_mismatch_counts.items()):
            print(f"  {field} = {count}")

        print("\nSQLITE_ONLY_SAMPLE:")
        for observation_id in sorted(sqlite_only)[:MAX_DETAIL]:
            row = sqlite_map[observation_id]
            print(
                " ", observation_id,
                "|", row["tag_id"],
                "|", row["batch_id"],
                "|", row["time"],
            )

        print("\nINFLUX_ONLY_SAMPLE:")
        for observation_id in sorted(influx_only)[:MAX_DETAIL]:
            row = influx_map[observation_id]
            print(
                " ", observation_id,
                "|", row["tag_id"],
                "|", row["batch_id"],
                "|", row["time"],
            )

        print("\nMISMATCH_SAMPLE:")
        for observation_id, mismatches in mismatch_records[:MAX_DETAIL]:
            print(" ", observation_id)
            for field, sqlite_value, influx_value in mismatches:
                print(
                    f"    {field}: SQLITE={sqlite_value!r} "
                    f"INFLUX={influx_value!r}"
                )

        # Side-by-side writers were enabled at different times, so global row
        # equality is not required. The authoritative reconciliation criterion
        # here is semantic equality for every overlapping observation.
        checks = {
            "sqlite_has_observations": len(sqlite_ids) > 0,
            "influx_has_observations": len(influx_ids) > 0,
            "common_observations_exist": len(common_ids) > 0,
            "common_observations_match": len(mismatch_records) == 0,
        }

        print("\nCHECKS:")
        for name, ok in checks.items():
            print(f"  {name} = {'PASS' if ok else 'FAIL'}")

        valid = all(checks.values())
        print("\nRECONCILIATION_COMPLETE = True")
        print("NO_SQLITE_CHANGES = True")
        print("NO_INFLUXDB_CHANGES = True")
        print("RECONCILIATION_VALID =", valid)
        return 0 if valid else 1

    finally:
        sqlite_conn.close()
        influx.close()


if __name__ == "__main__":
    raise SystemExit(main())
