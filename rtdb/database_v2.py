import sqlite3
from pathlib import Path


DB_FILE = (
    Path(__file__).parent
    / "factory_rtdb_v2.db"
)


def initialize_database() -> None:
    connection = sqlite3.connect(DB_FILE)

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS tag_telemetry (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            tag_id TEXT NOT NULL,
            plc_id TEXT NOT NULL,
            process_id TEXT NOT NULL,
            equipment_id TEXT NOT NULL,
            measurement_type TEXT NOT NULL,
            value_text TEXT,
            value_numeric REAL,
            source_timestamp TEXT,
            status_code TEXT NOT NULL
        )
        """
    )

    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS
        idx_tag_telemetry_tag_timestamp
        ON tag_telemetry (
            tag_id,
            timestamp
        )
        """
    )

    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS
        idx_tag_telemetry_process_timestamp
        ON tag_telemetry (
            process_id,
            timestamp
        )
        """
    )

    connection.commit()
    connection.close()

    print(
        f"RTDB V2 initialized: {DB_FILE}"
    )


def insert_tag_telemetry(
    timestamp,
    tag_id,
    plc_id,
    process_id,
    equipment_id,
    measurement_type,
    value,
    source_timestamp,
    status_code,
) -> None:
    value_text = None
    value_numeric = None

    if isinstance(value, bool):
        value_text = str(value)

    elif isinstance(value, (int, float)):
        value_numeric = float(value)

    elif value is not None:
        value_text = str(value)

    connection = sqlite3.connect(DB_FILE)

    connection.execute(
        """
        INSERT INTO tag_telemetry (
            timestamp,
            tag_id,
            plc_id,
            process_id,
            equipment_id,
            measurement_type,
            value_text,
            value_numeric,
            source_timestamp,
            status_code
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            timestamp,
            tag_id,
            plc_id,
            process_id,
            equipment_id,
            measurement_type,
            value_text,
            value_numeric,
            source_timestamp,
            status_code,
        ),
    )

    connection.commit()
    connection.close()


def get_latest_by_tag(tag_id):
    connection = sqlite3.connect(DB_FILE)

    connection.row_factory = sqlite3.Row

    row = connection.execute(
        """
        SELECT *
        FROM tag_telemetry
        WHERE tag_id = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (tag_id,),
    ).fetchone()

    connection.close()

    if row is None:
        return None

    return dict(row)

def insert_tag_telemetry_batch(
    records,
) -> int:
    rows = []

    for record in records:
        value = record["value"]

        value_text = None
        value_numeric = None

        if isinstance(value, bool):
            value_text = str(value)

        elif isinstance(value, (int, float)):
            value_numeric = float(value)

        elif value is not None:
            value_text = str(value)

        source_timestamp = record.get(
            "source_timestamp"
        )

        if source_timestamp is not None:
            source_timestamp = str(
                source_timestamp
            )

        rows.append(
            (
                record["timestamp"],
                record["tag_id"],
                record["plc_id"],
                record["process_id"],
                record["equipment_id"],
                record["measurement_type"],
                value_text,
                value_numeric,
                source_timestamp,
                record["status_code"],
            )
        )

    connection = sqlite3.connect(DB_FILE)

    connection.executemany(
        """
        INSERT INTO tag_telemetry (
            timestamp,
            tag_id,
            plc_id,
            process_id,
            equipment_id,
            measurement_type,
            value_text,
            value_numeric,
            source_timestamp,
            status_code
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )

    connection.commit()
    connection.close()

    return len(rows)

if __name__ == "__main__":
    initialize_database()