"""Read-only audit of Factory AX Lab V2 Event Store and Consumer Checkpoints.

No database initialization, writes, migrations, checkpoint changes, or AAS calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import UUID

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EVENTS = ROOT / "data" / "equipment_phase_events.db"
DEFAULT_CHECKPOINTS = ROOT / "data" / "event_consumer_checkpoints.db"


class AuditError(RuntimeError):
    pass


def utc_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing timestamp")
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return parsed.astimezone(timezone.utc)


def event_cursor(event: dict) -> tuple[datetime, datetime, UUID]:
    occurred = utc_timestamp(event["occurredAt"])
    observed = utc_timestamp(event["observedAt"])
    if occurred > observed:
        raise ValueError("occurredAt is later than observedAt")
    return occurred, observed, UUID(event["eventId"])


@contextmanager
def readonly_connection(path: Path) -> Iterator[sqlite3.Connection]:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise AuditError(f"Database file not found: {path}")
    # URI mode=ro prevents opening a writable database; query_only is a second guard.
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        yield connection
    finally:
        connection.close()


def require_columns(connection: sqlite3.Connection, table: str, required: set[str]) -> None:
    tables = {r["name"] for r in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if table not in tables:
        raise AuditError(f"Required table missing: {table}")
    columns = {r["name"] for r in connection.execute(f"PRAGMA table_info({table})")}
    missing = required - columns
    if missing:
        raise AuditError(f"Missing columns in {table}: {sorted(missing)}")


def audit(event_db: Path, checkpoint_db: Path, detail_limit: int) -> int:
    problems: list[str] = []
    warnings: list[str] = []
    types: Counter[str] = Counter()
    events_by_id: dict[str, tuple[datetime, datetime, UUID]] = {}
    checkpoints_checked = 0
    backlog: list[tuple[str, str, int]] = []

    # Both connections stay open during the audit. Each read transaction gives
    # its own consistent SQLite snapshot; there is no cross-DB atomic snapshot.
    with readonly_connection(event_db) as events_conn, readonly_connection(checkpoint_db) as cp_conn:
        require_columns(events_conn, "equipment_phase_events", {
            "event_id", "event_type", "occurred_at", "observed_at", "content_hash", "event_json"})
        require_columns(cp_conn, "consumer_checkpoints", {
            "consumer_id", "stream_id", "last_event_id", "last_occurred_at",
            "last_observed_at", "processed_count", "version"})

        events_conn.execute("BEGIN")
        cp_conn.execute("BEGIN")
        try:
            event_rows = events_conn.execute("""
                SELECT event_id, event_type, occurred_at, observed_at,
                       content_hash, event_json
                FROM equipment_phase_events
                ORDER BY occurred_at, observed_at, event_id
            """).fetchall()
            cp_rows = cp_conn.execute("""
                SELECT consumer_id, stream_id, last_event_id, last_occurred_at,
                       last_observed_at, processed_count, version
                FROM consumer_checkpoints ORDER BY consumer_id, stream_id
            """).fetchall()

            previous_cursor = None
            for row in event_rows:
                event_id = row["event_id"]
                types[str(row["event_type"])] += 1
                raw = row["event_json"]
                if not isinstance(raw, str):
                    problems.append(f"Event {event_id}: event_json is not text")
                    continue
                digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
                if digest != row["content_hash"]:
                    problems.append(f"Event {event_id}: SHA-256 mismatch")
                try:
                    event = json.loads(raw)
                    if not isinstance(event, dict):
                        raise ValueError("JSON root is not an object")
                    if event.get("eventId") != event_id:
                        raise ValueError("eventId differs from relational column")
                    if event.get("eventType") != row["event_type"]:
                        raise ValueError("eventType differs from relational column")
                    cursor = event_cursor(event)
                    relational_cursor = (
                        utc_timestamp(row["occurred_at"]),
                        utc_timestamp(row["observed_at"]), UUID(event_id))
                    if cursor != relational_cursor:
                        raise ValueError("cursor differs from relational columns")
                    if event_id in events_by_id:
                        raise ValueError("duplicate eventId")
                    events_by_id[event_id] = cursor
                    if previous_cursor is not None and cursor < previous_cursor:
                        problems.append(f"Event {event_id}: replay order regression")
                    previous_cursor = cursor
                except (ValueError, TypeError, KeyError, OverflowError) as exc:
                    problems.append(f"Event {event_id}: {exc}")

            for row in cp_rows:
                checkpoints_checked += 1
                identity = f"{row['consumer_id']} / {row['stream_id']}"
                try:
                    version = row["version"]
                    processed = row["processed_count"]
                    if type(version) is not int or version < 1:
                        raise ValueError("invalid checkpoint version")
                    if type(processed) is not int or processed < 1:
                        raise ValueError("invalid processed_count")
                    if processed != version:
                        warnings.append(f"{identity}: processed_count differs from version (review if migrated)")
                    checkpoint_id = row["last_event_id"]
                    if not isinstance(checkpoint_id, str):
                        raise ValueError("missing last_event_id")
                    stored_cursor = events_by_id.get(checkpoint_id)
                    if stored_cursor is None:
                        raise ValueError(f"checkpoint Event not found: {checkpoint_id}")
                    cp_cursor = (
                        utc_timestamp(row["last_occurred_at"]),
                        utc_timestamp(row["last_observed_at"]), UUID(checkpoint_id))
                    if cp_cursor != stored_cursor:
                        raise ValueError("checkpoint cursor differs from Event Store")
                    remaining = sum(1 for cursor in events_by_id.values() if cursor > cp_cursor)
                    backlog.append((str(row["consumer_id"]), str(row["stream_id"]), remaining))
                except (ValueError, TypeError, KeyError, OverflowError) as exc:
                    problems.append(f"Checkpoint {identity}: {exc}")
        finally:
            cp_conn.execute("ROLLBACK")
            events_conn.execute("ROLLBACK")

    print("=== Factory AX Lab V2 Read-only Dispatcher Checkpoint Audit ===")
    print(f"Event DB       : {event_db.resolve()}")
    print(f"Checkpoint DB  : {checkpoint_db.resolve()}")
    print(f"Event rows     : {sum(types.values())}")
    print(f"Indexed Events : {len(events_by_id)}")
    print(f"Checkpoints    : {checkpoints_checked}")
    print("EVENT TYPES:")
    for kind, count in sorted(types.items()):
        print(f"  {kind}: {count}")
    print("CHECKPOINT BACKLOG (snapshot estimate):")
    for consumer, stream, count in backlog:
        print(f"  {consumer} / {stream}: {count}")
    if not backlog:
        print("  No checkpoint rows; new consumers may start from earliest Event.")
    print(f"ERRORS        : {len(problems)}")
    print(f"WARNINGS      : {len(warnings)}")
    for label, items in (("ERROR", problems), ("WARNING", warnings)):
        for message in items[:detail_limit]:
            print(f"  {label}: {message}")
        if len(items) > detail_limit:
            print(f"  ... {len(items) - detail_limit} additional {label.lower()}(s)")
    print("AUDIT RESULT  : " + ("FAIL" if problems else "PASS"))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Event Store and Dispatcher checkpoint audit")
    parser.add_argument("--event-db", type=Path, default=DEFAULT_EVENTS)
    parser.add_argument("--checkpoint-db", type=Path, default=DEFAULT_CHECKPOINTS)
    parser.add_argument("--detail-limit", type=int, default=20)
    args = parser.parse_args(argv)
    if args.detail_limit < 1:
        parser.error("--detail-limit must be >= 1")
    try:
        return audit(args.event_db, args.checkpoint_db, args.detail_limit)
    except (AuditError, sqlite3.Error, OSError) as exc:
        print(f"AUDIT RESULT  : ERROR\nCAUSE         : {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
