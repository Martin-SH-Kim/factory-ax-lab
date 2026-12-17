from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping
from uuid import UUID

DEFAULT_DATABASE_PATH = Path(__file__).resolve().parent.parent / 'data' / 'equipment_phase_events.db'
DEFAULT_BUSY_TIMEOUT_MS = 5000
SUPPORTED_EVENT_TYPES = frozenset({
    'equipment.phase.observed',
    'equipment.phase.changed',
    'equipment.phase.transition.rejected',
})


class SQLiteEventStoreError(RuntimeError):
    pass


class EventStoreValidationError(SQLiteEventStoreError):
    pass


class EventStoreIntegrityError(SQLiteEventStoreError):
    pass


class EventStorePersistenceError(SQLiteEventStoreError):
    pass


def utc_now_rfc3339() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def require_non_empty_string(event: Mapping[str, Any], field_name: str) -> str:
    value = event.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise EventStoreValidationError(f'{field_name} must be a non-empty string.')
    return value.strip()


def optional_non_empty_string(event: Mapping[str, Any], field_name: str) -> str | None:
    value = event.get(field_name)
    if value is None:
        return None
    return require_non_empty_string(event, field_name)


def validate_uuid_string(value: str, field_name: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise EventStoreValidationError(f'{field_name} must be a valid UUID.') from exc


def parse_utc_rfc3339(value: str, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise EventStoreValidationError(f'{field_name} must be RFC 3339.')
    try:
        parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError as exc:
        raise EventStoreValidationError(f'{field_name} must be RFC 3339.') from exc
    if parsed.tzinfo is None:
        raise EventStoreValidationError(f'{field_name} must include a UTC offset.')
    return parsed.astimezone(timezone.utc)


def normalize_utc_rfc3339(value: str, field_name: str) -> str:
    return parse_utc_rfc3339(value, field_name).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def canonical_event_json(event: Mapping[str, Any]) -> str:
    try:
        return json.dumps(event, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))
    except (TypeError, ValueError) as exc:
        raise EventStoreValidationError('Event must be JSON serializable.') from exc


def event_content_hash(event_json: str) -> str:
    return hashlib.sha256(event_json.encode('utf-8')).hexdigest()


class EventProjection:
    __slots__ = ('event_id', 'event_type', 'event_version', 'plant_id', 'process_id',
                 'equipment_id', 'occurred_at', 'observed_at', 'batch_id', 'event_json', 'content_hash')

    def __init__(self, *, event_id: str, event_type: str, event_version: str,
                 plant_id: str, process_id: str, equipment_id: str, occurred_at: str,
                 observed_at: str, batch_id: str | None, event_json: str,
                 content_hash: str) -> None:
        self.event_id = event_id
        self.event_type = event_type
        self.event_version = event_version
        self.plant_id = plant_id
        self.process_id = process_id
        self.equipment_id = equipment_id
        self.occurred_at = occurred_at
        self.observed_at = observed_at
        self.batch_id = batch_id
        self.event_json = event_json
        self.content_hash = content_hash


def build_event_projection(event: Mapping[str, Any]) -> EventProjection:
    if not isinstance(event, Mapping):
        raise EventStoreValidationError('event must be a mapping.')
    event_id = validate_uuid_string(require_non_empty_string(event, 'eventId'), 'eventId')
    event_type = require_non_empty_string(event, 'eventType')
    if event_type not in SUPPORTED_EVENT_TYPES:
        raise EventStoreValidationError(f'Unsupported Equipment Phase eventType: {event_type}')
    event_version = require_non_empty_string(event, 'eventVersion')
    plant_id = require_non_empty_string(event, 'plantId')
    payload = event.get('payload')
    if not isinstance(payload, Mapping):
        raise EventStoreValidationError('payload must be an object.')
    process_id = require_non_empty_string(payload, 'processId')
    equipment_id = require_non_empty_string(payload, 'equipmentId')
    occurred_at = normalize_utc_rfc3339(require_non_empty_string(event, 'occurredAt'), 'occurredAt')
    observed_at = normalize_utc_rfc3339(require_non_empty_string(event, 'observedAt'), 'observedAt')
    if parse_utc_rfc3339(occurred_at, 'occurredAt') > parse_utc_rfc3339(observed_at, 'observedAt'):
        raise EventStoreValidationError('occurredAt must not be later than observedAt.')
    batch_id = optional_non_empty_string(payload, 'batchId')
    serialized = canonical_event_json(event)
    return EventProjection(event_id=event_id, event_type=event_type,
                           event_version=event_version, plant_id=plant_id,
                           process_id=process_id, equipment_id=equipment_id,
                           occurred_at=occurred_at, observed_at=observed_at,
                           batch_id=batch_id, event_json=serialized,
                           content_hash=event_content_hash(serialized))


class SQLiteEquipmentPhaseEventStore:
    """Durable idempotent Event V2 store. Connections are short-lived."""

    def __init__(self, database_path: Path | str = DEFAULT_DATABASE_PATH, *,
                 busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS) -> None:
        self._database_path = Path(database_path).expanduser().resolve()
        if not isinstance(busy_timeout_ms, int) or isinstance(busy_timeout_ms, bool) or busy_timeout_ms <= 0:
            raise ValueError('busy_timeout_ms must be an integer > 0.')
        self._busy_timeout_ms = busy_timeout_ms
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_database()

    @property
    def database_path(self) -> Path:
        return self._database_path

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = None
        try:
            connection = sqlite3.connect(self._database_path, timeout=self._busy_timeout_ms / 1000.0,
                                         isolation_level=None)
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys = ON')
            connection.execute(f'PRAGMA busy_timeout = {self._busy_timeout_ms}')
            yield connection
        except sqlite3.Error as exc:
            raise EventStorePersistenceError(f'SQLite Event Store operation failed: {exc}') from exc
        finally:
            if connection is not None:
                connection.close()

    def _initialize_database(self) -> None:
        with self._connection() as connection:
            connection.execute('PRAGMA journal_mode = WAL')
            connection.execute('PRAGMA synchronous = FULL')
            connection.execute('''CREATE TABLE IF NOT EXISTS equipment_phase_events (
                event_id TEXT PRIMARY KEY NOT NULL,
                event_type TEXT NOT NULL,
                event_version TEXT NOT NULL,
                plant_id TEXT NOT NULL,
                process_id TEXT NOT NULL,
                equipment_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                committed_at TEXT NOT NULL,
                batch_id TEXT NULL,
                content_hash TEXT NOT NULL,
                event_json TEXT NOT NULL,
                CHECK(length(event_id)>0), CHECK(length(event_type)>0),
                CHECK(length(event_version)>0), CHECK(length(plant_id)>0),
                CHECK(length(process_id)>0), CHECK(length(equipment_id)>0),
                CHECK(length(occurred_at)>0), CHECK(length(observed_at)>0),
                CHECK(length(committed_at)>0), CHECK(length(content_hash)=64),
                CHECK(length(event_json)>0))''')
            connection.execute('''CREATE INDEX IF NOT EXISTS idx_equipment_phase_events_replay
                ON equipment_phase_events (plant_id, equipment_id, occurred_at, observed_at, event_id)''')
            connection.execute('''CREATE INDEX IF NOT EXISTS idx_equipment_phase_events_process
                ON equipment_phase_events (plant_id, process_id, occurred_at)''')
            connection.execute('''CREATE INDEX IF NOT EXISTS idx_equipment_phase_events_type
                ON equipment_phase_events (event_type, occurred_at)''')

    def append(self, event: dict[str, Any]) -> None:
        projection = build_event_projection(event)
        with self._connection() as connection:
            try:
                connection.execute('BEGIN IMMEDIATE')
                existing = connection.execute(
                    'SELECT content_hash, event_json FROM equipment_phase_events WHERE event_id = ?',
                    (projection.event_id,)).fetchone()
                if existing is not None:
                    if (existing['content_hash'] == projection.content_hash and
                            existing['event_json'] == projection.event_json):
                        connection.execute('COMMIT')
                        return
                    connection.execute('ROLLBACK')
                    raise EventStoreIntegrityError(
                        f'eventId already exists with different Event content: {projection.event_id}')
                connection.execute('''INSERT INTO equipment_phase_events (
                    event_id, event_type, event_version, plant_id, process_id, equipment_id,
                    occurred_at, observed_at, committed_at, batch_id, content_hash, event_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (projection.event_id, projection.event_type, projection.event_version,
                     projection.plant_id, projection.process_id, projection.equipment_id,
                     projection.occurred_at, projection.observed_at, utc_now_rfc3339(),
                     projection.batch_id, projection.content_hash, projection.event_json))
                connection.execute('COMMIT')
            except Exception:
                if connection.in_transaction:
                    connection.execute('ROLLBACK')
                raise

    def get(self, event_id: UUID | str) -> dict[str, Any] | None:
        normalized = validate_uuid_string(str(event_id), 'event_id')
        with self._connection() as connection:
            row = connection.execute('SELECT event_json FROM equipment_phase_events WHERE event_id = ?',
                                     (normalized,)).fetchone()
        return None if row is None else self._decode_stored_event(row['event_json'], normalized)

    def all_events(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute('''SELECT event_id, event_json FROM equipment_phase_events
                ORDER BY occurred_at ASC, observed_at ASC, event_id ASC''').fetchall()
        return [self._decode_stored_event(row['event_json'], row['event_id']) for row in rows]

    def events_for_equipment(self, *, plant_id: str, equipment_id: str) -> list[dict[str, Any]]:
        if not isinstance(plant_id, str) or not plant_id.strip():
            raise ValueError('plant_id must not be empty.')
        if not isinstance(equipment_id, str) or not equipment_id.strip():
            raise ValueError('equipment_id must not be empty.')
        with self._connection() as connection:
            rows = connection.execute('''SELECT event_id, event_json FROM equipment_phase_events
                WHERE plant_id = ? AND equipment_id = ?
                ORDER BY occurred_at ASC, observed_at ASC, event_id ASC''',
                (plant_id.strip(), equipment_id.strip())).fetchall()
        return [self._decode_stored_event(row['event_json'], row['event_id']) for row in rows]

    def count(self) -> int:
        with self._connection() as connection:
            row = connection.execute('SELECT COUNT(*) AS event_count FROM equipment_phase_events').fetchone()
        if row is None:
            raise EventStoreIntegrityError('SQLite COUNT query returned no result.')
        return int(row['event_count'])

    def verify_integrity(self) -> int:
        with self._connection() as connection:
            rows = connection.execute('''SELECT event_id, content_hash, event_json
                FROM equipment_phase_events ORDER BY event_id ASC''').fetchall()
        for row in rows:
            if event_content_hash(row['event_json']) != row['content_hash']:
                raise EventStoreIntegrityError(f"Stored Event content hash mismatch: {row['event_id']}")
            self._decode_stored_event(row['event_json'], row['event_id'])
        return len(rows)

    def close(self) -> None:
        return None

    @staticmethod
    def _decode_stored_event(event_json: str, event_id: str) -> dict[str, Any]:
        try:
            decoded = json.loads(event_json)
        except json.JSONDecodeError as exc:
            raise EventStoreIntegrityError(f'Stored Event JSON is invalid: {event_id}') from exc
        if not isinstance(decoded, dict):
            raise EventStoreIntegrityError(f'Stored Event JSON is not an object: {event_id}')
        if decoded.get('eventId') != event_id:
            raise EventStoreIntegrityError(f'Stored row event_id does not match Event JSON eventId: {event_id}')
        return deepcopy(decoded)


def main() -> int:
    store = SQLiteEquipmentPhaseEventStore()
    try:
        print('=== Factory AX Lab V2 SQLite Equipment Phase Event Store ===')
        print(f'DATABASE = {store.database_path}')
        print(f'EVENTS = {store.count()}')
        print(f'VERIFIED = {store.verify_integrity()}')
        print('RESULT = PASS')
        return 0
    finally:
        store.close()


if __name__ == '__main__':
    raise SystemExit(main())
