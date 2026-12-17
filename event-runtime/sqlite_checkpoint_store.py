from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import UUID

from consumer_contracts import (
    ConsumerCheckpoint,
)


# ============================================================================
# Factory AX Lab V2
# SQLite Consumer Checkpoint Store
#
# Responsibilities
# ----------------------------------------------------------------------------
# 1. Persist per-consumer Event delivery progress.
# 2. Keep progress independent by (consumer_id, stream_id).
# 3. Advance progress only through explicit advance().
# 4. Protect updates with optimistic concurrency.
# 5. Preserve deterministic replay cursor:
#       occurredAt + observedAt + eventId
#
# This store does NOT:
#   - consume Events
#   - decide Consumer success/failure
#   - dispatch Events
#   - own Event facts
#   - reset progress automatically
#
# Delivery model:
#   At-least-once delivery + idempotent Consumer
# ============================================================================


DEFAULT_DATABASE_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "event_consumer_checkpoints.db"
)

DEFAULT_BUSY_TIMEOUT_MS = 5_000


# ============================================================================
# Exceptions
# ============================================================================


class CheckpointStoreError(RuntimeError):
    """
    Base error for SQLite Consumer Checkpoint Store failures.
    """


class CheckpointValidationError(CheckpointStoreError):
    """
    Raised when Event or checkpoint identity data is invalid.
    """


class CheckpointConflictError(CheckpointStoreError):
    """
    Raised when optimistic concurrency validation fails.
    """


class CheckpointRegressionError(CheckpointStoreError):
    """
    Raised when an advance request would move progress backward
    or re-advance the same Event.
    """


class CheckpointPersistenceError(CheckpointStoreError):
    """
    Raised when SQLite persistence fails.
    """


# ============================================================================
# Value helpers
# ============================================================================


def require_non_empty_string(
    value: Any,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise CheckpointValidationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise CheckpointValidationError(
            f"{field_name} must not be empty."
        )

    return normalized


def parse_uuid(
    value: Any,
    field_name: str,
) -> UUID:
    if isinstance(value, UUID):
        return value

    if not isinstance(value, str):
        raise CheckpointValidationError(
            f"{field_name} must be UUID or UUID string."
        )

    try:
        return UUID(
            value
        )
    except ValueError as error:
        raise CheckpointValidationError(
            f"{field_name} must be a valid UUID."
        ) from error


def parse_utc_rfc3339(
    value: Any,
    field_name: str,
) -> datetime:
    if not isinstance(value, str):
        raise CheckpointValidationError(
            f"{field_name} must be an RFC 3339 string."
        )

    normalized = value.strip()

    if not normalized:
        raise CheckpointValidationError(
            f"{field_name} must not be empty."
        )

    if normalized.endswith("Z"):
        normalized = (
            normalized[:-1]
            + "+00:00"
        )

    try:
        parsed = datetime.fromisoformat(
            normalized
        )

    except ValueError as error:
        raise CheckpointValidationError(
            f"{field_name} must be valid RFC 3339."
        ) from error

    if parsed.tzinfo is None:
        raise CheckpointValidationError(
            f"{field_name} must include timezone information."
        )

    return parsed.astimezone(
        timezone.utc
    )


def to_utc_rfc3339(
    value: datetime,
) -> str:
    if not isinstance(value, datetime):
        raise CheckpointValidationError(
            "Timestamp must be datetime."
        )

    if value.tzinfo is None:
        raise CheckpointValidationError(
            "Timestamp must be timezone-aware."
        )

    return (
        value
        .astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def utc_now() -> datetime:
    return datetime.now(
        timezone.utc
    )


# ============================================================================
# Event cursor
# ============================================================================


def extract_event_cursor(
    event: dict[str, Any],
) -> tuple[
    datetime,
    datetime,
    UUID,
]:
    """
    Extract deterministic replay cursor from one Event V2.

    Ordering:
        occurredAt
        observedAt
        eventId
    """
    if not isinstance(
        event,
        dict,
    ):
        raise CheckpointValidationError(
            "event must be an object."
        )

    event_id = parse_uuid(
        event.get("eventId"),
        "eventId",
    )

    occurred_at = parse_utc_rfc3339(
        event.get("occurredAt"),
        "occurredAt",
    )

    observed_at = parse_utc_rfc3339(
        event.get("observedAt"),
        "observedAt",
    )

    if occurred_at > observed_at:
        raise CheckpointValidationError(
            "occurredAt must not be later than observedAt."
        )

    return (
        occurred_at,
        observed_at,
        event_id,
    )


# ============================================================================
# SQLite Store
# ============================================================================


class SQLiteConsumerCheckpointStore:
    """
    Durable SQLite implementation of CheckpointStore.

    Primary key:
        consumer_id + stream_id

    Optimistic concurrency:
        expected_version must match the current stored version.

    Bootstrap:
        No existing row + expected_version in {None, 0}
        creates version 1.

    Existing checkpoint:
        Successful advance increments version by one.

    Checkpoint advancement is strictly monotonic according to:
        occurredAt
        observedAt
        eventId
    """

    def __init__(
        self,
        database_path: Path | str = DEFAULT_DATABASE_PATH,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        self._database_path = Path(
            database_path
        ).expanduser().resolve()

        if (
            not isinstance(
                busy_timeout_ms,
                int,
            )
            or isinstance(
                busy_timeout_ms,
                bool,
            )
            or busy_timeout_ms <= 0
        ):
            raise ValueError(
                "busy_timeout_ms must be an integer > 0."
            )

        self._busy_timeout_ms = (
            busy_timeout_ms
        )

        self._database_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._initialize_database()

    @property
    def database_path(
        self,
    ) -> Path:
        return self._database_path

    @contextmanager
    def _connection(
        self,
    ) -> Iterator[sqlite3.Connection]:
        connection: sqlite3.Connection | None = None

        try:
            connection = sqlite3.connect(
                self._database_path,
                timeout=(
                    self._busy_timeout_ms
                    / 1_000.0
                ),
                isolation_level=None,
            )

            connection.row_factory = (
                sqlite3.Row
            )

            connection.execute(
                "PRAGMA foreign_keys = ON"
            )

            connection.execute(
                f"PRAGMA busy_timeout = "
                f"{self._busy_timeout_ms}"
            )

            yield connection

        except sqlite3.Error as error:
            raise CheckpointPersistenceError(
                "SQLite Checkpoint Store operation failed: "
                f"{error}"
            ) from error

        finally:
            if connection is not None:
                connection.close()

    def _initialize_database(
        self,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                "PRAGMA journal_mode = WAL"
            )

            connection.execute(
                "PRAGMA synchronous = FULL"
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS consumer_checkpoints (
                    consumer_id TEXT NOT NULL,
                    stream_id TEXT NOT NULL,

                    last_event_id TEXT NOT NULL,
                    last_occurred_at TEXT NOT NULL,
                    last_observed_at TEXT NOT NULL,

                    checkpointed_at TEXT NOT NULL,

                    processed_count INTEGER NOT NULL,
                    version INTEGER NOT NULL,

                    PRIMARY KEY (
                        consumer_id,
                        stream_id
                    ),

                    CHECK (length(consumer_id) > 0),
                    CHECK (length(stream_id) > 0),
                    CHECK (length(last_event_id) > 0),
                    CHECK (length(last_occurred_at) > 0),
                    CHECK (length(last_observed_at) > 0),
                    CHECK (length(checkpointed_at) > 0),
                    CHECK (processed_count >= 0),
                    CHECK (version >= 1)
                )
                """
            )

    # ======================================================================
    # Public read
    # ======================================================================

    def get(
        self,
        *,
        consumer_id: str,
        stream_id: str,
    ) -> ConsumerCheckpoint | None:
        normalized_consumer_id = (
            require_non_empty_string(
                consumer_id,
                "consumer_id",
            )
        )

        normalized_stream_id = (
            require_non_empty_string(
                stream_id,
                "stream_id",
            )
        )

        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT
                    consumer_id,
                    stream_id,
                    last_event_id,
                    last_occurred_at,
                    last_observed_at,
                    checkpointed_at,
                    processed_count,
                    version
                FROM consumer_checkpoints
                WHERE
                    consumer_id = ?
                    AND stream_id = ?
                """,
                (
                    normalized_consumer_id,
                    normalized_stream_id,
                ),
            ).fetchone()

        if row is None:
            return None

        return self._row_to_checkpoint(
            row
        )

    # ======================================================================
    # Public advance
    # ======================================================================

    def advance(
        self,
        *,
        consumer_id: str,
        stream_id: str,
        event: dict[str, Any],
        expected_version: int | None,
    ) -> ConsumerCheckpoint:
        """
        Atomically advance Consumer progress to one successfully handled Event.

        New checkpoint:
            expected_version may be None or 0.
            Stored version becomes 1.
            processed_count becomes 1.

        Existing checkpoint:
            expected_version must exactly match current version.
            Stored version increments by one.
            processed_count increments by one.

        Cursor regression and duplicate cursor advancement are rejected.
        """
        normalized_consumer_id = (
            require_non_empty_string(
                consumer_id,
                "consumer_id",
            )
        )

        normalized_stream_id = (
            require_non_empty_string(
                stream_id,
                "stream_id",
            )
        )

        self._validate_expected_version(
            expected_version
        )

        (
            occurred_at,
            observed_at,
            event_id,
        ) = extract_event_cursor(
            event
        )

        try:
            with self._connection() as connection:
                connection.execute(
                    "BEGIN IMMEDIATE"
                )

                row = connection.execute(
                    """
                    SELECT
                        consumer_id,
                        stream_id,
                        last_event_id,
                        last_occurred_at,
                        last_observed_at,
                        checkpointed_at,
                        processed_count,
                        version
                    FROM consumer_checkpoints
                    WHERE
                        consumer_id = ?
                        AND stream_id = ?
                    """,
                    (
                        normalized_consumer_id,
                        normalized_stream_id,
                    ),
                ).fetchone()

                if row is None:
                    checkpoint = (
                        self._insert_first_checkpoint(
                            connection=connection,
                            consumer_id=(
                                normalized_consumer_id
                            ),
                            stream_id=(
                                normalized_stream_id
                            ),
                            occurred_at=occurred_at,
                            observed_at=observed_at,
                            event_id=event_id,
                            expected_version=(
                                expected_version
                            ),
                        )
                    )

                    connection.execute(
                        "COMMIT"
                    )

                    return checkpoint

                current = (
                    self._row_to_checkpoint(
                        row
                    )
                )

                checkpoint = (
                    self._advance_existing_checkpoint(
                        connection=connection,
                        current=current,
                        occurred_at=occurred_at,
                        observed_at=observed_at,
                        event_id=event_id,
                        expected_version=expected_version,
                    )
                )

                connection.execute(
                    "COMMIT"
                )

                return checkpoint

        except (
            CheckpointConflictError,
            CheckpointRegressionError,
            CheckpointValidationError,
        ):
            raise

        except CheckpointPersistenceError:
            raise

        except sqlite3.Error as error:
            raise CheckpointPersistenceError(
                "Unable to advance Consumer checkpoint: "
                f"{error}"
            ) from error

    # ======================================================================
    # Mutation internals
    # ======================================================================

    @staticmethod
    def _validate_expected_version(
        expected_version: int | None,
    ) -> None:
        if expected_version is None:
            return

        if (
            not isinstance(
                expected_version,
                int,
            )
            or isinstance(
                expected_version,
                bool,
            )
            or expected_version < 0
        ):
            raise CheckpointValidationError(
                "expected_version must be None "
                "or an integer >= 0."
            )

    def _insert_first_checkpoint(
        self,
        *,
        connection: sqlite3.Connection,
        consumer_id: str,
        stream_id: str,
        occurred_at: datetime,
        observed_at: datetime,
        event_id: UUID,
        expected_version: int | None,
    ) -> ConsumerCheckpoint:
        if expected_version not in {
            None,
            0,
        }:
            raise CheckpointConflictError(
                "Checkpoint does not exist, but "
                f"expected_version={expected_version}."
            )

        checkpointed_at = utc_now()

        connection.execute(
            """
            INSERT INTO consumer_checkpoints (
                consumer_id,
                stream_id,
                last_event_id,
                last_occurred_at,
                last_observed_at,
                checkpointed_at,
                processed_count,
                version
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                consumer_id,
                stream_id,
                str(event_id),
                to_utc_rfc3339(
                    occurred_at
                ),
                to_utc_rfc3339(
                    observed_at
                ),
                to_utc_rfc3339(
                    checkpointed_at
                ),
                1,
                1,
            ),
        )

        return ConsumerCheckpoint(
            consumer_id=consumer_id,
            stream_id=stream_id,
            last_event_id=event_id,
            last_occurred_at=occurred_at,
            last_observed_at=observed_at,
            checkpointed_at=checkpointed_at,
            processed_count=1,
            version=1,
        )

    def _advance_existing_checkpoint(
        self,
        *,
        connection: sqlite3.Connection,
        current: ConsumerCheckpoint,
        occurred_at: datetime,
        observed_at: datetime,
        event_id: UUID,
        expected_version: int | None,
    ) -> ConsumerCheckpoint:
        if expected_version is None:
            raise CheckpointConflictError(
                "Existing checkpoint requires "
                "expected_version."
            )

        if expected_version != current.version:
            raise CheckpointConflictError(
                "Checkpoint version mismatch: "
                f"expected={expected_version}, "
                f"actual={current.version}."
            )

        new_cursor = (
            occurred_at,
            observed_at,
            event_id,
        )

        current_cursor = (
            current.replay_cursor
        )

        if current_cursor is None:
            raise CheckpointPersistenceError(
                "Stored checkpoint unexpectedly "
                "has no replay cursor."
            )

        if new_cursor == current_cursor:
            raise CheckpointRegressionError(
                "Checkpoint is already positioned "
                f"at Event {event_id}."
            )

        if new_cursor < current_cursor:
            raise CheckpointRegressionError(
                "Checkpoint advance would move "
                "the replay cursor backward."
            )

        new_version = (
            current.version
            + 1
        )

        new_processed_count = (
            current.processed_count
            + 1
        )

        checkpointed_at = utc_now()

        cursor = connection.execute(
            """
            UPDATE consumer_checkpoints
            SET
                last_event_id = ?,
                last_occurred_at = ?,
                last_observed_at = ?,
                checkpointed_at = ?,
                processed_count = ?,
                version = ?
            WHERE
                consumer_id = ?
                AND stream_id = ?
                AND version = ?
            """,
            (
                str(event_id),
                to_utc_rfc3339(
                    occurred_at
                ),
                to_utc_rfc3339(
                    observed_at
                ),
                to_utc_rfc3339(
                    checkpointed_at
                ),
                new_processed_count,
                new_version,
                current.consumer_id,
                current.stream_id,
                expected_version,
            ),
        )

        if cursor.rowcount != 1:
            raise CheckpointConflictError(
                "Checkpoint changed concurrently "
                "during update."
            )

        return ConsumerCheckpoint(
            consumer_id=(
                current.consumer_id
            ),
            stream_id=(
                current.stream_id
            ),
            last_event_id=event_id,
            last_occurred_at=occurred_at,
            last_observed_at=observed_at,
            checkpointed_at=checkpointed_at,
            processed_count=(
                new_processed_count
            ),
            version=new_version,
        )

    # ======================================================================
    # Decode
    # ======================================================================

    @staticmethod
    def _row_to_checkpoint(
        row: sqlite3.Row,
    ) -> ConsumerCheckpoint:
        try:
            last_event_id = parse_uuid(
                row["last_event_id"],
                "last_event_id",
            )

            last_occurred_at = (
                parse_utc_rfc3339(
                    row["last_occurred_at"],
                    "last_occurred_at",
                )
            )

            last_observed_at = (
                parse_utc_rfc3339(
                    row["last_observed_at"],
                    "last_observed_at",
                )
            )

            checkpointed_at = (
                parse_utc_rfc3339(
                    row["checkpointed_at"],
                    "checkpointed_at",
                )
            )

            processed_count = int(
                row["processed_count"]
            )

            version = int(
                row["version"]
            )

        except (
            KeyError,
            TypeError,
            ValueError,
            CheckpointValidationError,
        ) as error:
            raise CheckpointPersistenceError(
                "Stored checkpoint row is invalid."
            ) from error

        return ConsumerCheckpoint(
            consumer_id=row[
                "consumer_id"
            ],
            stream_id=row[
                "stream_id"
            ],
            last_event_id=last_event_id,
            last_occurred_at=(
                last_occurred_at
            ),
            last_observed_at=(
                last_observed_at
            ),
            checkpointed_at=(
                checkpointed_at
            ),
            processed_count=(
                processed_count
            ),
            version=version,
        )

    # ======================================================================
    # Inspection
    # ======================================================================

    def count(
        self,
    ) -> int:
        """
        Return number of Consumer + Stream checkpoint records.
        """
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS checkpoint_count
                FROM consumer_checkpoints
                """
            ).fetchone()

        if row is None:
            raise CheckpointPersistenceError(
                "Checkpoint COUNT query returned no result."
            )

        return int(
            row["checkpoint_count"]
        )

    def all_checkpoints(
        self,
    ) -> list[ConsumerCheckpoint]:
        """
        Return all checkpoints in deterministic identity order.
        """
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT
                    consumer_id,
                    stream_id,
                    last_event_id,
                    last_occurred_at,
                    last_observed_at,
                    checkpointed_at,
                    processed_count,
                    version
                FROM consumer_checkpoints
                ORDER BY
                    consumer_id ASC,
                    stream_id ASC
                """
            ).fetchall()

        return [
            self._row_to_checkpoint(
                row
            )
            for row in rows
        ]

    def close(
        self,
    ) -> None:
        """
        No-op.

        Connections are short-lived and scoped per operation.
        """
        return None


# ============================================================================
# Standalone inspection
# ============================================================================


def main() -> int:
    store = SQLiteConsumerCheckpointStore()

    print(
        "=== Factory AX Lab V2 "
        "SQLite Consumer Checkpoint Store ==="
    )

    print(
        f"DATABASE = {store.database_path}"
    )

    print(
        f"CHECKPOINTS = {store.count()}"
    )

    print(
        "RESULT = PASS"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )