import sqlite3
from pathlib import Path
from datetime import datetime, timezone


DB_FILE = Path(__file__).parent / "factory_rtdb.db"


def initialize_database():
    connection = sqlite3.connect(DB_FILE)

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS process_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            temperature REAL NOT NULL,
            pressure REAL NOT NULL,
            agitator_rpm INTEGER NOT NULL,
            feed_flow REAL NOT NULL,
            valve_position REAL NOT NULL,
            batch_state TEXT NOT NULL,
            anomaly_mode TEXT NOT NULL,
            batch_id TEXT
        )
        """
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS batch_summary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT NOT NULL UNIQUE,
            asset_id TEXT NOT NULL,

            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            duration_sec INTEGER NOT NULL,
            final_state TEXT NOT NULL,
            sample_count INTEGER NOT NULL,
            min_temperature REAL,
            max_temperature REAL,
            avg_temperature REAL,
            min_pressure REAL,
            max_pressure REAL,
            avg_pressure REAL,
            avg_agitator_rpm REAL,
            anomaly_count INTEGER NOT NULL DEFAULT 0,
            result TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )

    connection.commit()
    connection.close()

    print(f"RTDB initialized: {DB_FILE}")


def insert_process_data(
    timestamp,
    temperature,
    pressure,
    agitator_rpm,
    feed_flow,
    valve_position,
    batch_state,
    anomaly_mode,
    batch_id,
):
    connection = sqlite3.connect(DB_FILE)

    connection.execute(
        """
        INSERT INTO process_data (
            timestamp,
            temperature,
            pressure,
            agitator_rpm,
            feed_flow,
            valve_position,
            batch_state,
            anomaly_mode,
            batch_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            timestamp,
            temperature,
            pressure,
            agitator_rpm,
            feed_flow,
            valve_position,
            batch_state,
            anomaly_mode,
            batch_id,
        ),
    )

    connection.commit()
    connection.close()

def row_to_dict(row):
    if row is None:
        return None

    return {
        "id": row[0],
        "timestamp": row[1],
        "temperature": row[2],
        "pressure": row[3],
        "agitator_rpm": row[4],
        "feed_flow": row[5],
        "valve_position": row[6],
        "batch_state": row[7],
        "anomaly_mode": row[8],
        "batch_id": row[9],
    }


def get_latest_data():
    connection = sqlite3.connect(DB_FILE)

    row = connection.execute(
        """
        SELECT *
        FROM process_data
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()

    connection.close()

    return row_to_dict(row)


def get_recent_data(seconds=30):
    connection = sqlite3.connect(DB_FILE)

    rows = connection.execute(
        """
        SELECT *
        FROM process_data
        WHERE datetime(timestamp) >= datetime(
            (SELECT MAX(timestamp) FROM process_data),
            ?
        )
        ORDER BY id ASC
        """,
        (f"-{seconds} seconds",),
    ).fetchall()

    connection.close()

    return [row_to_dict(row) for row in rows]

def get_data_by_state(state):
    connection = sqlite3.connect(DB_FILE)

    rows = connection.execute(
        """
        SELECT *
        FROM process_data
        WHERE batch_state = ?
        ORDER BY id ASC
        """,
        (state,),
    ).fetchall()

    connection.close()

    return [row_to_dict(row) for row in rows]

def create_batch_summary(batch_id, asset_id):
    connection = sqlite3.connect(DB_FILE)

    row = connection.execute(
        """
        SELECT
            MIN(timestamp),
            MAX(timestamp),
            COUNT(*),
            MIN(temperature),
            MAX(temperature),
            AVG(temperature),
            MIN(pressure),
            MAX(pressure),
            AVG(pressure),
            AVG(agitator_rpm),
            SUM(
                CASE
                    WHEN anomaly_mode <> 'NORMAL' THEN 1
                    ELSE 0
                END
            )
        FROM process_data
        WHERE batch_id = ?
          AND batch_state IN (
              'FILLING',
              'HEATING',
              'REACTION',
              'COOLING',
              'COMPLETE'
          )
        """,
        (batch_id,),
    ).fetchone()

    if row is None or row[0] is None:
        connection.close()
        return None

    start_time = row[0]
    end_time = row[1]
    sample_count = row[2]
    min_temperature = row[3]
    max_temperature = row[4]
    avg_temperature = row[5]
    min_pressure = row[6]
    max_pressure = row[7]
    avg_pressure = row[8]
    avg_agitator_rpm = row[9]
    anomaly_count = row[10]

    completed = connection.execute(
        """
        SELECT 1
        FROM process_data
        WHERE batch_id = ?
          AND batch_state = 'COMPLETE'
        LIMIT 1
        """,
        (batch_id,),
    ).fetchone()

    if completed is None:
        connection.close()
        return None

    start_dt = datetime.fromisoformat(start_time)
    end_dt = datetime.fromisoformat(end_time)

    duration_sec = int(
        (end_dt - start_dt).total_seconds()
    )

    result = (
        "ABNORMAL"
        if anomaly_count > 0
        else "NORMAL"
    )

    created_at = datetime.now(
        timezone.utc
    ).isoformat(timespec="seconds")

    connection.execute(
        """
        INSERT OR IGNORE INTO batch_summary (
            batch_id,
            asset_id,
            start_time,
            end_time,
            duration_sec,
            final_state,
            sample_count,
            min_temperature,
            max_temperature,
            avg_temperature,
            min_pressure,
            max_pressure,
            avg_pressure,
            avg_agitator_rpm,
            anomaly_count,
            result,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            batch_id,
            asset_id,
            start_time,
            end_time,
            duration_sec,
            "COMPLETE",
            sample_count,
            min_temperature,
            max_temperature,
            avg_temperature,
            min_pressure,
            max_pressure,
            avg_pressure,
            avg_agitator_rpm,
            anomaly_count,
            result,
            created_at,
        ),
    )

    connection.commit()
    connection.close()

    return {
        "batch_id": batch_id,
        "asset_id": asset_id,
        "start_time": start_time,
        "end_time": end_time,
        "duration_sec": duration_sec,
        "final_state": "COMPLETE",
        "sample_count": sample_count,
        "min_temperature": min_temperature,
        "max_temperature": max_temperature,
        "avg_temperature": avg_temperature,
        "min_pressure": min_pressure,
        "max_pressure": max_pressure,
        "avg_pressure": avg_pressure,
        "avg_agitator_rpm": avg_agitator_rpm,
        "anomaly_count": anomaly_count,
        "result": result,
        "created_at": created_at,
    }

if __name__ == "__main__":
    initialize_database()