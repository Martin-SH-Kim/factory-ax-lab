import os
from datetime import datetime

from influxdb_client_3 import (
    InfluxDBClient3,
    Point,
)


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

MEASUREMENT = "tag_telemetry"


def get_client() -> InfluxDBClient3:
    if not INFLUX_TOKEN:
        raise RuntimeError(
            "INFLUXDB3_AUTH_TOKEN "
            "environment variable is not set."
        )

    return InfluxDBClient3(
        host=INFLUX_HOST,
        token=INFLUX_TOKEN,
        database=INFLUX_DATABASE,
    )


def get_point_timestamp(
    record: dict,
):
    source_timestamp = record.get(
        "source_timestamp"
    )

    if source_timestamp is not None:
        return source_timestamp

    return record["timestamp"]


def get_status_code_value(
    record: dict,
) -> int:
    status_code = record.get(
        "status_code",
        "",
    )

    if "value=0" in status_code:
        return 0

    return -1


def build_point(
    plant_id: str,
    record: dict,
) -> Point:
    point = (
        Point(MEASUREMENT)
        .tag(
            "plant_id",
            plant_id,
        )
        .tag(
            "tag_id",
            record["tag_id"],
        )
        .tag(
            "plc_id",
            record["plc_id"],
        )
        .tag(
            "process_id",
            record["process_id"],
        )
        .tag(
            "equipment_id",
            record["equipment_id"],
        )
        .tag(
            "measurement_type",
            record["measurement_type"],
        )
    )

    value = record.get("value")

    if isinstance(value, bool):
        point = point.field(
            "value_text",
            str(value),
        )

    elif isinstance(
        value,
        (int, float),
    ):
        point = point.field(
            "value_numeric",
            float(value),
        )

    elif value is not None:
        point = point.field(
            "value_text",
            str(value),
        )

    else:
        point = point.field(
            "value_text",
            "",
        )

    status_code_value = (
        get_status_code_value(record)
    )

    point = (
        point
        .field(
            "opcua_good",
            status_code_value == 0,
        )
        .field(
            "status_code_value",
            status_code_value,
        )
        .time(
            get_point_timestamp(
                record
            )
        )
    )

    return point


def write_tag_telemetry_batch(
    plant_id: str,
    records,
) -> int:
    records = list(records)

    if not records:
        return 0

    points = [
        build_point(
            plant_id,
            record,
        )
        for record in records
    ]

    client = get_client()

    try:
        client.write(
            record=points
        )
    finally:
        client.close()

    return len(points)