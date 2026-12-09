import os

from influxdb_client_3 import (
    InfluxDBClient3,
    Point,
)


INFLUX_HOST = os.getenv(
    "INFLUX_HOST",
    "http://127.0.0.1:8181",
)

INFLUX_DATABASE = os.getenv(
    "INFLUX_DATABASE",
    "factory_ax",
)

INFLUX_TOKEN = os.getenv(
    "INFLUXDB3_AUTH_TOKEN",
)


def get_client():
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


def write_process_telemetry(
    timestamp,
    asset_id,
    batch_id,
    batch_state,
    temperature,
    pressure,
    agitator_rpm,
    feed_flow,
    valve_position,
    anomaly_mode,
):
    client = get_client()

    point = (
        Point("reactor_telemetry")
        .tag(
            "asset_id",
            asset_id,
        )
        .tag(
            "batch_state",
            batch_state,
        )
        .field(
            "temperature",
            float(temperature),
        )
        .field(
            "pressure",
            float(pressure),
        )
        .field(
            "agitator_rpm",
            int(agitator_rpm),
        )
        .field(
            "feed_flow",
            float(feed_flow),
        )
        .field(
            "valve_position",
            float(valve_position),
        )
        .field(
            "anomaly_mode",
            anomaly_mode,
        )
        .time(timestamp)
    )

    if batch_id:
        point = point.tag(
            "batch_id",
            batch_id,
        )

    client.write(
        record=point
    )

    client.close()


if __name__ == "__main__":
    write_process_telemetry(
        asset_id="Reactor001",
        batch_id="BATCH-TEST-001",
        batch_state="REACTION",
        temperature=82.5,
        pressure=3.3,
        agitator_rpm=845,
        feed_flow=0.0,
        valve_position=10.0,
        anomaly_mode="PROCESS_ANOMALY",
    )

    print(
        "InfluxDB telemetry write test completed."
    )