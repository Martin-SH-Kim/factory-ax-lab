"""Read-only EventStore v2 evidence reader for Orchestrator.

The original stored event_json bytes are the hash authority. This module
never initializes or modifies the EventStore database.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from uuid import UUID


class EventEvidenceError(RuntimeError):
    """Base class for failure to obtain trustworthy event evidence."""


class EventNotFound(EventEvidenceError):
    pass


class EventIntegrityError(EventEvidenceError):
    pass


class EventMismatch(EventEvidenceError):
    pass


class EventStoreUnavailable(EventEvidenceError):
    pass


@dataclass(frozen=True, slots=True)
class VerifiedEventEvidence:
    event_id: str
    content_hash: str
    event: dict[str, Any]


def _event_id(value: Any) -> str:
    try:
        if not isinstance(value, (str, UUID)):
            raise ValueError('not a UUID')
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise EventIntegrityError('Invalid eventId') from exc


def _canonical(event: Mapping[str, Any]) -> str:
    """Mirror EventStore canonical_event_json for semantic comparison only."""
    try:
        return json.dumps(event, ensure_ascii=False, allow_nan=False,
                          sort_keys=True, separators=(',', ':'))
    except (TypeError, ValueError) as exc:
        raise EventMismatch('Delivered event is not canonicalizable JSON') from exc


class EventStoreHashReader:
    def __init__(self, database_path: str | Path, *, timeout_seconds: float = 5.0):
        self.database_path = Path(database_path).expanduser().resolve()
        if timeout_seconds <= 0:
            raise ValueError('timeout_seconds must be positive')
        self.timeout_seconds = timeout_seconds

    def read(self, event_id: str | UUID, *, delivered_event: Mapping[str, Any] | None = None) -> VerifiedEventEvidence:
        expected_id = _event_id(event_id)
        if not self.database_path.is_file():
            raise EventStoreUnavailable('EventStore database does not exist')
        connection: sqlite3.Connection | None = None
        try:
            # mode=ro ensures SQLite cannot create or write the database.
            connection = sqlite3.connect(
                self.database_path.as_uri() + '?mode=ro',
                uri=True,
                timeout=self.timeout_seconds,
            )
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA query_only=ON')
            row = connection.execute(
                'SELECT event_id, content_hash, event_json '
                'FROM equipment_phase_events WHERE event_id = ?',
                (expected_id,),
            ).fetchone()
        except sqlite3.Error as exc:
            raise EventStoreUnavailable(f'EventStore read failed: {type(exc).__name__}') from exc
        finally:
            if connection is not None:
                connection.close()

        if row is None:
            raise EventNotFound('Event ID not found in durable EventStore')
        stored_id, stored_hash, raw_json = row['event_id'], row['content_hash'], row['event_json']
        if not isinstance(stored_id, str) or stored_id != expected_id:
            raise EventIntegrityError('Relational event_id mismatch')
        if not isinstance(raw_json, str) or not isinstance(stored_hash, str) or len(stored_hash) != 64:
            raise EventIntegrityError('Stored event_json/content_hash malformed')
        digest = hashlib.sha256(raw_json.encode('utf-8')).hexdigest()
        if not hmac.compare_digest(digest, stored_hash):
            raise EventIntegrityError('Stored SHA-256 does not match event_json')
        try:
            event = json.loads(raw_json)
        except (ValueError, TypeError) as exc:
            raise EventIntegrityError('Stored event_json is invalid JSON') from exc
        if not isinstance(event, dict):
            raise EventIntegrityError('Stored event_json must be an object')
        if event.get('eventId') != expected_id:
            raise EventIntegrityError('Stored JSON eventId mismatch')
        if delivered_event is not None:
            if not isinstance(delivered_event, Mapping):
                raise EventMismatch('Delivered event must be a mapping')
            try:
                delivered_id = _event_id(delivered_event.get('eventId'))
            except EventIntegrityError as exc:
                raise EventMismatch('Delivered eventId invalid') from exc
            if delivered_id != expected_id:
                raise EventMismatch('Delivered eventId mismatch')
            if _canonical(delivered_event) != _canonical(event):
                raise EventMismatch('Delivered event differs from stored event')
        return VerifiedEventEvidence(expected_id, stored_hash, event)
