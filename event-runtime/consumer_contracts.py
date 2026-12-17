from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Protocol, runtime_checkable
from uuid import UUID


# ============================================================================
# Factory AX Lab V2
# Event Consumer / Checkpoint Contracts
#
# Design principles
# ----------------------------------------------------------------------------
# 1. Durable Event Store owns facts.
# 2. Consumer Checkpoint Store owns per-consumer delivery progress.
# 3. SUCCESS / ALREADY_APPLIED / SKIPPED may advance a checkpoint.
# 4. RETRYABLE_FAILURE / PERMANENT_FAILURE must not advance a checkpoint.
# 5. Delivery is at-least-once.
# 6. Consumers must therefore be idempotent.
# 7. Consumers progress independently.
# 8. One consumer preserves strict event order within one stream.
# ============================================================================


# ============================================================================
# Exceptions
# ============================================================================


class ConsumerContractError(ValueError):
    """
    Raised when Consumer contract data is invalid.
    """


class CheckpointContractError(ValueError):
    """
    Raised when Checkpoint contract data is invalid.
    """


# ============================================================================
# Validation helpers
# ============================================================================


def require_non_empty(
    value: str,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise ConsumerContractError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise ConsumerContractError(
            f"{field_name} must not be empty."
        )

    return normalized


def require_utc(
    value: datetime,
    field_name: str,
) -> datetime:
    if not isinstance(value, datetime):
        raise CheckpointContractError(
            f"{field_name} must be datetime."
        )

    if value.tzinfo is None:
        raise CheckpointContractError(
            f"{field_name} must be timezone-aware."
        )

    normalized = value.astimezone(
        timezone.utc
    )

    return normalized


def parse_uuid(
    value: UUID | str,
    field_name: str,
) -> UUID:
    if isinstance(value, UUID):
        return value

    if not isinstance(value, str):
        raise ConsumerContractError(
            f"{field_name} must be UUID or UUID string."
        )

    try:
        return UUID(
            value
        )
    except ValueError as error:
        raise ConsumerContractError(
            f"{field_name} must be a valid UUID."
        ) from error


# ============================================================================
# Consumer Status
# ============================================================================


class ConsumerStatus(str, Enum):
    """
    Result of consuming one Event.

    Success-family statuses:
        SUCCESS
        ALREADY_APPLIED
        SKIPPED

    Failure-family statuses:
        RETRYABLE_FAILURE
        PERMANENT_FAILURE
    """

    SUCCESS = "SUCCESS"
    ALREADY_APPLIED = "ALREADY_APPLIED"
    SKIPPED = "SKIPPED"

    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"

    @property
    def advances_checkpoint(self) -> bool:
        """
        Whether Dispatcher may advance the Consumer checkpoint.
        """
        return self in {
            ConsumerStatus.SUCCESS,
            ConsumerStatus.ALREADY_APPLIED,
            ConsumerStatus.SKIPPED,
        }

    @property
    def is_success(self) -> bool:
        """
        Whether the result belongs to the successful-delivery family.
        """
        return self.advances_checkpoint

    @property
    def is_failure(self) -> bool:
        """
        Whether checkpoint advancement must be prohibited.
        """
        return not self.advances_checkpoint

    @property
    def is_retryable(self) -> bool:
        """
        Whether automatic redelivery is appropriate.
        """
        return self == ConsumerStatus.RETRYABLE_FAILURE


# ============================================================================
# Consumer Result
# ============================================================================


@dataclass(frozen=True, slots=True)
class ConsumerResult:
    """
    Result returned by one EventConsumer for one delivered Event.

    A ConsumerResult does not itself update a checkpoint.
    Dispatcher owns the checkpoint decision.
    """

    consumer_id: str
    event_id: UUID
    status: ConsumerStatus

    detail: str = ""
    error_code: str | None = None

    def __post_init__(
        self,
    ) -> None:
        normalized_consumer_id = require_non_empty(
            self.consumer_id,
            "consumer_id",
        )

        object.__setattr__(
            self,
            "consumer_id",
            normalized_consumer_id,
        )

        object.__setattr__(
            self,
            "event_id",
            parse_uuid(
                self.event_id,
                "event_id",
            ),
        )

        if not isinstance(
            self.status,
            ConsumerStatus,
        ):
            raise ConsumerContractError(
                "status must be ConsumerStatus."
            )

        if not isinstance(
            self.detail,
            str,
        ):
            raise ConsumerContractError(
                "detail must be a string."
            )

        if self.error_code is not None:
            normalized_error_code = require_non_empty(
                self.error_code,
                "error_code",
            )

            object.__setattr__(
                self,
                "error_code",
                normalized_error_code,
            )

    @property
    def advances_checkpoint(self) -> bool:
        return self.status.advances_checkpoint


# ============================================================================
# Event Consumer Protocol
# ============================================================================


@runtime_checkable
class EventConsumer(Protocol):
    """
    Synchronous V1 Event Consumer contract.

    consume() must return ConsumerResult.

    Consumers should convert expected downstream failures into explicit
    ConsumerStatus results rather than silently swallowing failures.

    Unexpected exceptions may still escape. Dispatcher must treat such an
    exception as non-success and must not advance the checkpoint.
    """

    @property
    def consumer_id(self) -> str:
        ...

    def consume(
        self,
        event: dict[str, Any],
    ) -> ConsumerResult:
        ...


# ============================================================================
# Consumer Checkpoint
# ============================================================================


@dataclass(frozen=True, slots=True)
class ConsumerCheckpoint:
    """
    Durable progress for one Consumer + Event Stream.

    Identity:
        consumer_id + stream_id

    Replay cursor:
        last_occurred_at
        last_observed_at
        last_event_id

    processed_count is operational metadata, not an Event offset.

    version is reserved for optimistic concurrency.
    """

    consumer_id: str
    stream_id: str

    last_event_id: UUID | None

    last_occurred_at: datetime | None
    last_observed_at: datetime | None

    checkpointed_at: datetime

    processed_count: int = 0
    version: int = 0

    def __post_init__(
        self,
    ) -> None:
        object.__setattr__(
            self,
            "consumer_id",
            require_non_empty(
                self.consumer_id,
                "consumer_id",
            ),
        )

        object.__setattr__(
            self,
            "stream_id",
            require_non_empty(
                self.stream_id,
                "stream_id",
            ),
        )

        checkpointed_at = require_utc(
            self.checkpointed_at,
            "checkpointed_at",
        )

        object.__setattr__(
            self,
            "checkpointed_at",
            checkpointed_at,
        )

        cursor_values = (
            self.last_event_id,
            self.last_occurred_at,
            self.last_observed_at,
        )

        cursor_is_empty = all(
            value is None
            for value in cursor_values
        )

        cursor_is_complete = all(
            value is not None
            for value in cursor_values
        )

        if not (
            cursor_is_empty
            or cursor_is_complete
        ):
            raise CheckpointContractError(
                "Checkpoint cursor must be completely empty "
                "or completely populated."
            )

        if cursor_is_complete:
            object.__setattr__(
                self,
                "last_event_id",
                parse_uuid(
                    self.last_event_id,
                    "last_event_id",
                ),
            )

            last_occurred_at = require_utc(
                self.last_occurred_at,
                "last_occurred_at",
            )

            last_observed_at = require_utc(
                self.last_observed_at,
                "last_observed_at",
            )

            if (
                last_occurred_at
                > last_observed_at
            ):
                raise CheckpointContractError(
                    "last_occurred_at must not be later "
                    "than last_observed_at."
                )

            object.__setattr__(
                self,
                "last_occurred_at",
                last_occurred_at,
            )

            object.__setattr__(
                self,
                "last_observed_at",
                last_observed_at,
            )

        if (
            not isinstance(
                self.processed_count,
                int,
            )
            or isinstance(
                self.processed_count,
                bool,
            )
            or self.processed_count < 0
        ):
            raise CheckpointContractError(
                "processed_count must be an integer >= 0."
            )

        if (
            not isinstance(
                self.version,
                int,
            )
            or isinstance(
                self.version,
                bool,
            )
            or self.version < 0
        ):
            raise CheckpointContractError(
                "version must be an integer >= 0."
            )

        if (
            cursor_is_empty
            and self.processed_count != 0
        ):
            raise CheckpointContractError(
                "An empty checkpoint cursor must have "
                "processed_count == 0."
            )

    @property
    def checkpoint_key(
        self,
    ) -> tuple[str, str]:
        return (
            self.consumer_id,
            self.stream_id,
        )

    @property
    def has_cursor(
        self,
    ) -> bool:
        return (
            self.last_event_id is not None
        )

    @property
    def replay_cursor(
        self,
    ) -> tuple[
        datetime,
        datetime,
        UUID,
    ] | None:
        """
        Return the deterministic Event replay cursor.

        Ordering:
            occurredAt
            observedAt
            eventId
        """
        if not self.has_cursor:
            return None

        if (
            self.last_occurred_at is None
            or self.last_observed_at is None
            or self.last_event_id is None
        ):
            raise CheckpointContractError(
                "Checkpoint cursor is internally incomplete."
            )

        return (
            self.last_occurred_at,
            self.last_observed_at,
            self.last_event_id,
        )


# ============================================================================
# Checkpoint Store Protocol
# ============================================================================


@runtime_checkable
class CheckpointStore(Protocol):
    """
    Durable Consumer progress contract.

    Implementations must not advance progress when the expected version does
    not match the current stored version.
    """

    def get(
        self,
        *,
        consumer_id: str,
        stream_id: str,
    ) -> ConsumerCheckpoint | None:
        ...

    def advance(
        self,
        *,
        consumer_id: str,
        stream_id: str,
        event: dict[str, Any],
        expected_version: int | None,
    ) -> ConsumerCheckpoint:
        ...


# ============================================================================
# Dispatcher policy helpers
# ============================================================================


def should_advance_checkpoint(
    result: ConsumerResult,
) -> bool:
    """
    Central checkpoint advancement policy.

    Keeping this decision in one helper prevents Dispatcher implementations
    from accidentally treating RETRYABLE/PERMANENT failure as success.
    """
    return result.advances_checkpoint


def should_stop_consumer_stream(
    result: ConsumerResult,
) -> bool:
    """
    V1 uses strict ordered consumption within one Consumer stream.

    Any failure stops delivery of subsequent Events for that Consumer until
    the failed Event is resolved or replayed successfully.
    """
    return result.status in {
        ConsumerStatus.RETRYABLE_FAILURE,
        ConsumerStatus.PERMANENT_FAILURE,
    }