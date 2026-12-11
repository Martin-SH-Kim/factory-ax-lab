import os
from datetime import datetime

from influxdb_client_3 import InfluxDBClient3, Point

INFLUX_HOST = os.getenv(
    "INFLUX_HOST",
    "http://127.0.0.1:8181",
)
INFLUX_DATABASE = os.getenv(
    "INFLUX_DATABASE_V2",
    "factory_ax_v2",
)
INFLUX_TOKEN = os.getenv(
    "INFLUXDB3_AUTH_TOKEN",
)
MEASUREMENT = "tag_telemetry_v21"


def get_client() -> InfluxDBClient3:
    if not INFLUX_TOKEN:
        raise RuntimeError(
            "INFLUXDB3_AUTH_TOKEN environment variable is not set."
        )
    return InfluxDBClient3(
        host=INFLUX_HOST,
        token=INFLUX_TOKEN,
        database=INFLUX_DATABASE,
    )


def parse_canonical_timestamp(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    return datetime.fromisoformat(normalized)


def build_point(record: dict) -> Point:
    point = (
        Point(MEASUREMENT)
        .tag("plant_id", record["plant_id"])
        .tag("tag_id", record["tag_id"])
        .tag("plc_id", record["plc_id"])
        .tag("process_id", record["process_id"])
        .tag("equipment_id", record["equipment_id"])
        .tag("measurement_type", record["measurement_type"])
    )

    batch_id = record.get("batch_id")
    if batch_id:
        point = point.tag("batch_id", batch_id)

    point = (
        point
        .field("observation_id", record["observation_id"])
        .field(
            "telemetry_schema_version",
            record["telemetry_schema_version"],
        )
        .field(
            "observation_identity_mode",
            record["observation_identity_mode"],
        )
        .field("opcua_good", bool(record["opcua_good"]))
        .field(
            "status_code_value",
            int(record["status_code_value"]),
        )
        .field("quality_status", record["quality_status"])
    )

    if record.get("value_numeric") is not None:
        point = point.field(
            "value_numeric",
            float(record["value_numeric"]),
        )
    elif record.get("value_text") is not None:
        point = point.field(
            "value_text",
            str(record["value_text"]),
        )

    timestamp = record.get("source_timestamp")
    if timestamp is None:
        timestamp = record["collected_at"]

    return point.time(
        parse_canonical_timestamp(timestamp)
    )


def write_canonical_telemetry_batch(records) -> int:
    records = list(records)
    if not records:
        return 0

    points = [build_point(record) for record in records]

    client = get_client()
    try:
        client.write(record=points)
    finally:
        client.close()

    return len(points)
