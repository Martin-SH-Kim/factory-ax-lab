from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATABASE_PATH = (
    PROJECT_ROOT
    / "data"
    / "equipment_phase_events.db"
)

TABLE_NAME = "equipment_phase_events"

TARGET_EQUIPMENT_ID = "EQ-101"


# ============================================================================
# Safety
# ============================================================================


def open_readonly_database(
    database_path: Path,
) -> sqlite3.Connection:
    """
    Open SQLite strictly in read-only mode.

    mode=ro prevents this audit from creating or modifying the database.
    """
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Event database does not exist: {database_path}"
        )

    uri = (
        database_path.resolve().as_uri()
        + "?mode=ro"
    )

    connection = sqlite3.connect(
        uri,
        uri=True,
    )

    connection.row_factory = sqlite3.Row

    return connection


# ============================================================================
# Parsing
# ============================================================================


def parse_event_json(
    raw_json: str,
    event_id: str,
) -> dict[str, Any]:
    try:
        event = json.loads(
            raw_json
        )
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid event_json for {event_id}: {error}"
        ) from error

    if not isinstance(
        event,
        dict,
    ):
        raise ValueError(
            f"Event {event_id} is not a JSON object."
        )

    return event


def parse_timestamp(
    value: str,
) -> datetime:
    return datetime.fromisoformat(
        value.replace(
            "Z",
            "+00:00",
        )
    )


def get_payload(
    event: dict[str, Any],
) -> dict[str, Any]:
    payload = event.get(
        "payload"
    )

    if isinstance(
        payload,
        dict,
    ):
        return payload

    return {}


# ============================================================================
# Audit helpers
# ============================================================================


def print_event(
    event: dict[str, Any],
) -> None:
    payload = get_payload(
        event
    )

    source = event.get(
        "source"
    )

    if not isinstance(
        source,
        dict,
    ):
        source = {}

    print(
        "  EVENT ID       = "
        f"{event.get('eventId')}"
    )
    print(
        "  TYPE           = "
        f"{event.get('eventType')}"
    )
    print(
        "  PLANT          = "
        f"{event.get('plantId')}"
    )
    print(
        "  PROCESS        = "
        f"{payload.get('processId')}"
    )
    print(
        "  EQUIPMENT      = "
        f"{payload.get('equipmentId')}"
    )
    print(
        "  PREVIOUS PHASE = "
        f"{payload.get('previousPhase')}"
    )
    print(
        "  CURRENT PHASE  = "
        f"{payload.get('currentPhase')}"
    )
    print(
        "  OCCURRED AT    = "
        f"{event.get('occurredAt')}"
    )
    print(
        "  OBSERVED AT    = "
        f"{event.get('observedAt')}"
    )
    print(
        "  BATCH ID       = "
        f"{payload.get('batchId')}"
    )
    print(
        "  SOURCE TYPE    = "
        f"{source.get('type')}"
    )
    print(
        "  SOURCE ID      = "
        f"{source.get('id')}"
    )


# ============================================================================
# Main audit
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Event Store Read-Only Audit ==="
    )

    print()
    print(
        "SAFETY = SQLITE READ-ONLY MODE"
    )

    print(
        f"DATABASE = {DATABASE_PATH}"
    )

    connection: (
        sqlite3.Connection | None
    ) = None

    try:
        connection = (
            open_readonly_database(
                DATABASE_PATH
            )
        )

        # ------------------------------------------------------------------
        # Schema presence
        # ------------------------------------------------------------------

        table = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE
                type = 'table'
                AND name = ?
            """,
            (
                TABLE_NAME,
            ),
        ).fetchone()

        if table is None:
            raise RuntimeError(
                f"Required table not found: {TABLE_NAME}"
            )

        print()
        print(
            "[PASS] Event Store table exists."
        )

        # ------------------------------------------------------------------
        # Load records
        # ------------------------------------------------------------------

        rows = connection.execute(
            """
            SELECT
                event_id,
                event_type,
                event_version,
                plant_id,
                process_id,
                equipment_id,
                occurred_at,
                observed_at,
                committed_at,
                batch_id,
                content_hash,
                event_json
            FROM equipment_phase_events
            ORDER BY
                occurred_at ASC,
                observed_at ASC,
                event_id ASC
            """
        ).fetchall()

        print()
        print(
            "=== Store Summary ==="
        )

        print(
            f"TOTAL EVENTS = {len(rows)}"
        )

        if not rows:
            print()
            print(
                "RESULT = EMPTY"
            )

            return 0

        events: list[
            dict[str, Any]
        ] = []

        malformed_events: list[
            tuple[str, str]
        ] = []

        for row in rows:
            event_id = row[
                "event_id"
            ]

            try:
                event = parse_event_json(
                    row["event_json"],
                    event_id,
                )

                events.append(
                    event
                )

            except Exception as error:
                malformed_events.append(
                    (
                        event_id,
                        str(error),
                    )
                )

        print(
            "DECODED EVENTS = "
            f"{len(events)}"
        )

        print(
            "MALFORMED JSON = "
            f"{len(malformed_events)}"
        )

        # ------------------------------------------------------------------
        # Event type distribution
        # ------------------------------------------------------------------

        event_type_counts = Counter(
            event.get(
                "eventType",
                "<missing>",
            )
            for event in events
        )

        print()
        print(
            "=== Event Types ==="
        )

        for (
            event_type,
            count,
        ) in sorted(
            event_type_counts.items()
        ):
            print(
                f"{event_type:30} {count}"
            )

        # ------------------------------------------------------------------
        # Equipment distribution
        # ------------------------------------------------------------------

        equipment_counts = Counter(
            get_payload(
                event
            ).get(
                "equipmentId",
                "<missing>",
            )
            for event in events
        )

        print()
        print(
            "=== Events by Equipment ==="
        )

        for (
            equipment_id,
            count,
        ) in sorted(
            equipment_counts.items()
        ):
            print(
                f"{equipment_id:15} {count}"
            )

        # ------------------------------------------------------------------
        # Duplicate Event IDs
        # ------------------------------------------------------------------

        event_id_counts = Counter(
            str(
                event.get(
                    "eventId",
                    "",
                )
            )
            for event in events
        )

        duplicate_event_ids = sorted(
            event_id
            for (
                event_id,
                count,
            ) in event_id_counts.items()
            if (
                event_id
                and count > 1
            )
        )

        print()
        print(
            "=== Identity Audit ==="
        )

        print(
            "DUPLICATE EVENT IDS = "
            f"{len(duplicate_event_ids)}"
        )

        for event_id in duplicate_event_ids:
            print(
                f"  {event_id}"
            )

        # ------------------------------------------------------------------
        # UUID validation
        # ------------------------------------------------------------------

        invalid_uuid_count = 0

        for event in events:
            try:
                UUID(
                    str(
                        event.get(
                            "eventId"
                        )
                    )
                )
            except Exception:
                invalid_uuid_count += 1

        print(
            "INVALID EVENT UUIDS = "
            f"{invalid_uuid_count}"
        )

        # ------------------------------------------------------------------
        # Time audit
        # ------------------------------------------------------------------

        invalid_time_count = 0
        inverted_time_count = 0

        for event in events:
            try:
                occurred_at = (
                    parse_timestamp(
                        event[
                            "occurredAt"
                        ]
                    )
                )

                observed_at = (
                    parse_timestamp(
                        event[
                            "observedAt"
                        ]
                    )
                )

                if (
                    occurred_at
                    > observed_at
                ):
                    inverted_time_count += 1

            except Exception:
                invalid_time_count += 1

        print()
        print(
            "=== Timestamp Audit ==="
        )

        print(
            "INVALID TIMESTAMPS = "
            f"{invalid_time_count}"
        )

        print(
            "OCCURRED > OBSERVED = "
            f"{inverted_time_count}"
        )

        # ------------------------------------------------------------------
        # Replay ordering audit per Equipment
        # ------------------------------------------------------------------

        events_by_equipment: dict[
            str,
            list[
                dict[str, Any]
            ],
        ] = defaultdict(
            list
        )

        for event in events:
            equipment_id = str(
                get_payload(
                    event
                ).get(
                    "equipmentId",
                    "<missing>",
                )
            )

            events_by_equipment[
                equipment_id
            ].append(
                event
            )

        ordering_violations: list[
            tuple[
                str,
                str,
            ]
        ] = []

        for (
            equipment_id,
            equipment_events,
        ) in events_by_equipment.items():
            previous_cursor = None

            for event in equipment_events:
                try:
                    cursor = (
                        parse_timestamp(
                            event[
                                "occurredAt"
                            ]
                        ),
                        parse_timestamp(
                            event[
                                "observedAt"
                            ]
                        ),
                        UUID(
                            event[
                                "eventId"
                            ]
                        ),
                    )

                except Exception:
                    continue

                if (
                    previous_cursor
                    is not None
                    and cursor
                    < previous_cursor
                ):
                    ordering_violations.append(
                        (
                            equipment_id,
                            event[
                                "eventId"
                            ],
                        )
                    )

                previous_cursor = (
                    cursor
                )

        print()
        print(
            "=== Replay Ordering Audit ==="
        )

        print(
            "ORDERING VIOLATIONS = "
            f"{len(ordering_violations)}"
        )

        for (
            equipment_id,
            event_id,
        ) in ordering_violations:
            print(
                "  "
                f"{equipment_id} | "
                f"{event_id}"
            )

        # ------------------------------------------------------------------
        # Last known Event per Equipment
        # ------------------------------------------------------------------

        print()
        print(
            "=== Last Event per Equipment ==="
        )

        for equipment_id in sorted(
            events_by_equipment
        ):
            equipment_events = (
                events_by_equipment[
                    equipment_id
                ]
            )

            last_event = (
                equipment_events[-1]
            )

            payload = get_payload(
                last_event
            )

            print(
                f"{equipment_id:15} "
                f"{str(payload.get('currentPhase')):15} "
                f"{last_event.get('eventType')} "
                f"{last_event.get('occurredAt')}"
            )

        # ------------------------------------------------------------------
        # EQ-101 detailed history
        # ------------------------------------------------------------------

        eq101_events = (
            events_by_equipment.get(
                TARGET_EQUIPMENT_ID,
                [],
            )
        )

        print()
        print(
            f"=== {TARGET_EQUIPMENT_ID} Event History ==="
        )

        print(
            "EVENT COUNT = "
            f"{len(eq101_events)}"
        )

        for (
            index,
            event,
        ) in enumerate(
            eq101_events,
            start=1,
        ):
            payload = (
                get_payload(
                    event
                )
            )

            print(
                f"{index:02}. "
                f"{event.get('eventType')} | "
                f"{payload.get('previousPhase')} "
                f"-> {payload.get('currentPhase')} | "
                f"{event.get('occurredAt')} | "
                f"{event.get('eventId')}"
            )

        # ------------------------------------------------------------------
        # Latest global Event
        # ------------------------------------------------------------------

        latest_event = events[-1]

        print()
        print(
            "=== Latest Event in Replay Order ==="
        )

        print_event(
            latest_event
        )

        # ------------------------------------------------------------------
        # Malformed records
        # ------------------------------------------------------------------

        if malformed_events:
            print()
            print(
                "=== Malformed Event Records ==="
            )

            for (
                event_id,
                error,
            ) in malformed_events:
                print(
                    f"{event_id} | {error}"
                )

        # ------------------------------------------------------------------
        # Final summary
        # ------------------------------------------------------------------

        findings = (
            len(malformed_events)
            + len(duplicate_event_ids)
            + invalid_uuid_count
            + invalid_time_count
            + inverted_time_count
            + len(ordering_violations)
        )

        print()
        print(
            "=== Read-Only Audit Summary ==="
        )

        print(
            f"EVENT RECORDS       = {len(rows)}"
        )
        print(
            f"EQUIPMENT REPRESENTED = {len(events_by_equipment)}"
        )
        print(
            f"EQ-101 EVENTS       = {len(eq101_events)}"
        )
        print(
            f"AUDIT FINDINGS      = {findings}"
        )

        print()
        print(
            "DATABASE WRITE OPERATIONS = 0"
        )

        if findings == 0:
            print(
                "RESULT = PASS"
            )
            return 0

        print(
            "RESULT = FINDINGS"
        )

        return 1

    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(
        main()
    )