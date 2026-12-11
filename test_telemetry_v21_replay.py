import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

from influxdb_client_3 import InfluxDBClient3

from rtdb.database_v21 import insert_canonical_telemetry_batch
from influxdb.database_v21 import write_canonical_telemetry_batch

ROOT = Path.cwd()
SQLITE_DB = ROOT / "rtdb" / "factory_rtdb_v2.db"
SQLITE_TABLE = "tag_telemetry_v21"
INFLUX_HOST = os.getenv("INFLUX_HOST", "http://127.0.0.1:8181")
INFLUX_DATABASE = os.getenv("INFLUX_DATABASE_V2", "factory_ax_v2")
INFLUX_TOKEN = os.getenv("INFLUXDB3_AUTH_TOKEN")
INFLUX_TABLE = "tag_telemetry_v21"
EXPECTED_CYCLE_SIZE = 70


def influx_rows(result):
    if hasattr(result, "to_pylist"):
        return result.to_pylist()
    if hasattr(result, "to_pydict"):
        data = result.to_pydict()
        keys = list(data)
        size = len(data[keys[0]]) if keys else 0
        return [{key: data[key][i] for key in keys} for i in range(size)]
    return list(result)


def sql_quote(value):
    return str(value).replace("'", "''")


def canonical_time(value):
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def sqlite_state(conn):
    row = conn.execute(
        f'''SELECT COUNT(*) AS rows,
                   COUNT(DISTINCT observation_id) AS unique_ids
            FROM "{SQLITE_TABLE}"'''
    ).fetchone()
    return {"rows": row[0], "unique_ids": row[1]}


def influx_state(client):
    data = influx_rows(client.query(
        f'''SELECT COUNT(*) AS rows,
                   COUNT(DISTINCT "observation_id") AS unique_ids
            FROM "{INFLUX_TABLE}"'''
    ))
    row = data[0]
    return {"rows": row["rows"], "unique_ids": row["unique_ids"]}


def select_latest_common_cycle(sqlite_conn, influx):
    cycles = sqlite_conn.execute(
        f'''SELECT collected_at, COUNT(*) AS count
            FROM "{SQLITE_TABLE}"
            GROUP BY collected_at
            HAVING COUNT(*) = ?
            ORDER BY collected_at DESC''',
        (EXPECTED_CYCLE_SIZE,),
    ).fetchall()

    for collected_at, _ in cycles:
        sqlite_rows = sqlite_conn.execute(
            f'''SELECT * FROM "{SQLITE_TABLE}"
                WHERE collected_at = ?
                ORDER BY tag_id''',
            (collected_at,),
        ).fetchall()
        ids = [row["observation_id"] for row in sqlite_rows]
        in_list = ",".join(f"'{sql_quote(item)}'" for item in ids)
        influx_matches = influx_rows(influx.query(
            f'''SELECT "observation_id"
                FROM "{INFLUX_TABLE}"
                WHERE "observation_id" IN ({in_list})'''
        ))
        found = {row["observation_id"] for row in influx_matches}
        if found == set(ids):
            return sqlite_rows
    raise RuntimeError("No common 70-observation cycle was found.")


def to_canonical(row):
    return {
        "telemetry_schema_version": row["telemetry_schema_version"],
        "observation_id": row["observation_id"],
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
        "source_timestamp": row["source_timestamp"],
        "collected_at": row["collected_at"],
        "opcua_good": bool(row["opcua_good"]),
        "status_code_value": int(row["status_code_value"]),
        "quality_status": row["quality_status"],
    }


def fetch_influx_records(client, ids):
    in_list = ",".join(f"'{sql_quote(item)}'" for item in ids)
    return influx_rows(client.query(
        f'''SELECT "time", "observation_id", "batch_id", "tag_id",
                   "value_numeric", "value_text", "quality_status",
                   "opcua_good", "status_code_value"
            FROM "{INFLUX_TABLE}"
            WHERE "observation_id" IN ({in_list})'''
    ))


def main():
    print("=== Factory AX Lab V2 Telemetry Replay/Retry Test ===")
    print("WARNING = THIS TEST WRITES EXISTING OBSERVATIONS AGAIN")
    print("EXPECTED_CYCLE_SIZE =", EXPECTED_CYCLE_SIZE)

    if not INFLUX_TOKEN:
        raise SystemExit("INFLUXDB3_AUTH_TOKEN is not set.")

    uri = SQLITE_DB.resolve().as_uri()
    sqlite_conn = sqlite3.connect(uri, uri=True)
    sqlite_conn.row_factory = sqlite3.Row
    influx = InfluxDBClient3(
        host=INFLUX_HOST,
        token=INFLUX_TOKEN,
        database=INFLUX_DATABASE,
    )

    try:
        cycle_rows = select_latest_common_cycle(sqlite_conn, influx)
        records = [to_canonical(row) for row in cycle_rows]
        ids = [record["observation_id"] for record in records]

        print("SELECTED =", len(records))
        print("COLLECTED_AT =", records[0]["collected_at"])
        print("BATCH_ID =", records[0]["batch_id"])
        print("UNIQUE_IDS =", len(set(ids)))

        sqlite_before = sqlite_state(sqlite_conn)
        influx_before = influx_state(influx)
        influx_selected_before = fetch_influx_records(influx, ids)

        print("\nBEFORE:")
        print("SQLITE =", sqlite_before)
        print("INFLUX =", influx_before)
        print("INFLUX_SELECTED_ROWS =", len(influx_selected_before))

        sqlite_inserted = insert_canonical_telemetry_batch(records)
        influx_requested = write_canonical_telemetry_batch(records)

        sqlite_after = sqlite_state(sqlite_conn)
        influx_after = influx_state(influx)
        influx_selected_after = fetch_influx_records(influx, ids)

        print("\nREPLAY:")
        print("SQLITE_INSERTED =", sqlite_inserted)
        print("INFLUX_WRITE_REQUESTED =", influx_requested)

        print("\nAFTER:")
        print("SQLITE =", sqlite_after)
        print("INFLUX =", influx_after)
        print("INFLUX_SELECTED_ROWS =", len(influx_selected_after))

        sqlite_row_delta = sqlite_after["rows"] - sqlite_before["rows"]
        sqlite_unique_delta = sqlite_after["unique_ids"] - sqlite_before["unique_ids"]
        influx_row_delta = influx_after["rows"] - influx_before["rows"]
        influx_unique_delta = influx_after["unique_ids"] - influx_before["unique_ids"]

        duplicate_influx = len(influx_selected_after) != EXPECTED_CYCLE_SIZE

        # Verify selected Influx observations still carry the same identity/value semantics.
        sqlite_map = {record["observation_id"]: record for record in records}
        semantic_mismatches = []
        for row in influx_selected_after:
            source = sqlite_map[row["observation_id"]]
            expected_time = source["source_timestamp"] or source["collected_at"]
            checks = {
                "batch_id": (source["batch_id"], row.get("batch_id")),
                "tag_id": (source["tag_id"], row.get("tag_id")),
                "value_text": (source["value_text"], row.get("value_text")),
                "quality_status": (source["quality_status"], row.get("quality_status")),
                "opcua_good": (source["opcua_good"], bool(row.get("opcua_good"))),
                "status_code_value": (source["status_code_value"], int(row.get("status_code_value"))),
                "time": (canonical_time(expected_time), canonical_time(row.get("time"))),
            }
            left_num = source["value_numeric"]
            right_num = row.get("value_numeric")
            numeric_ok = (
                left_num is None and right_num is None
            ) or (
                left_num is not None and right_num is not None
                and abs(float(left_num) - float(right_num)) <= 1e-9
            )
            for field, (left, right) in checks.items():
                if left != right:
                    semantic_mismatches.append((row["observation_id"], field, left, right))
            if not numeric_ok:
                semantic_mismatches.append((row["observation_id"], "value_numeric", left_num, right_num))

        print("\nDELTAS:")
        print("SQLITE_ROW_DELTA =", sqlite_row_delta)
        print("SQLITE_UNIQUE_DELTA =", sqlite_unique_delta)
        print("INFLUX_ROW_DELTA =", influx_row_delta)
        print("INFLUX_UNIQUE_DELTA =", influx_unique_delta)
        print("INFLUX_SELECTED_DUPLICATION =", duplicate_influx)
        print("SEMANTIC_MISMATCHES =", len(semantic_mismatches))
        for item in semantic_mismatches[:10]:
            print(" ", item)

        checks = {
            "selected_70_unique": len(records) == 70 and len(set(ids)) == 70,
            "sqlite_inserted_zero": sqlite_inserted == 0,
            "sqlite_row_delta_zero": sqlite_row_delta == 0,
            "sqlite_unique_delta_zero": sqlite_unique_delta == 0,
            "influx_write_requested_70": influx_requested == 70,
            "influx_row_delta_zero": influx_row_delta == 0,
            "influx_unique_delta_zero": influx_unique_delta == 0,
            "influx_selected_still_70": len(influx_selected_after) == 70,
            "semantic_mismatch_zero": len(semantic_mismatches) == 0,
        }

        print("\nCHECKS:")
        for name, ok in checks.items():
            print(f"  {name} = {'PASS' if ok else 'FAIL'}")

        valid = all(checks.values())
        print("\nREPLAY_TEST_COMPLETE = True")
        print("REPLAY_IDEMPOTENT =", valid)
        return 0 if valid else 1
    finally:
        sqlite_conn.close()
        influx.close()


if __name__ == "__main__":
    raise SystemExit(main())
