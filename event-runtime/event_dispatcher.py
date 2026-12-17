from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID

from consumer_contracts import (
    CheckpointStore,
    ConsumerResult,
    ConsumerStatus,
    EventConsumer,
    should_advance_checkpoint,
    should_stop_consumer_stream,
)


# ============================================================================
# Factory AX Lab V2
# Equipment Phase Event Dispatcher
#
# Responsibilities
# ----------------------------------------------------------------------------
# 1. Determine the Consumer's unprocessed Event backlog.
# 2. Deliver Events in deterministic Event cursor order.
# 3. Validate ConsumerResult identity.
# 4. Advance Checkpoint only for successful delivery semantics.
# 5. Stop one Consumer stream on Consumer or Checkpoint failure.
# 6. Preserve at-least-once delivery.
#
# This Dispatcher does NOT:
#   - own Event facts
#   - modify Events
#   - implement Consumer business logic
#   - retry forever
#   - share checkpoints between Consumers
#   - roll back another Consumer's progress
#
# Delivery semantics:
#   At-least-once + idempotent Consumer
# ============================================================================


# ============================================================================
# Exceptions
# ============================================================================


class DispatcherError(RuntimeError):
    """
    Base error for Dispatcher contract failures.
    """


class DispatcherValidationError(DispatcherError):
    """
    Raised when Dispatcher input itself is invalid.
    """


# ============================================================================
# Stop Reason
# ============================================================================


class DispatchStopReason(str, Enum):
    """
    Reason the Dispatcher stopped processing one Consumer stream.
    """

    END_OF_STREAM = "END_OF_STREAM"

    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"

    CONSUMER_EXCEPTION = "CONSUMER_EXCEPTION"
    CONSUMER_CONTRACT_FAILURE = "CONSUMER_CONTRACT_FAILURE"

    CHECKPOINT_FAILURE = "CHECKPOINT_FAILURE"


# ============================================================================
# Dispatch Result
# ============================================================================


@dataclass(frozen=True, slots=True)
class DispatchResult:
    """
    Result of one Consumer dispatch cycle.

    events_available
        Number of Events after filtering against the Consumer checkpoint.

    events_attempted
        Number of Events passed to Consumer.consume().

    events_succeeded
        Number of Events for which both:
            1. Consumer returned success-family status.
            2. Checkpoint advancement succeeded.

    last_successful_event_id
        Last Event whose Consumer handling and checkpoint commit both
        completed successfully.

    stopped
        True when processing stopped because of failure.

    stop_reason
        END_OF_STREAM for successful completion.
        Failure reason otherwise.

    failed_event_id
        Event at which processing stopped, when applicable.
    """

    consumer_id: str
    stream_id: str

    events_available: int
    events_attempted: int
    events_succeeded: int

    last_successful_event_id: str | None

    stopped: bool
    stop_reason: DispatchStopReason

    failed_event_id: str | None = None
    detail: str = ""

    def __post_init__(
        self,
    ) -> None:
        if (
            not isinstance(
                self.consumer_id,
                str,
            )
            or not self.consumer_id.strip()
        ):
            raise DispatcherValidationError(
                "consumer_id must be a non-empty string."
            )

        if (
            not isinstance(
                self.stream_id,
                str,
            )
            or not self.stream_id.strip()
        ):
            raise DispatcherValidationError(
                "stream_id must be a non-empty string."
            )

        for field_name in (
            "events_available",
            "events_attempted",
            "events_succeeded",
        ):
            value = getattr(
                self,
                field_name,
            )

            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
            ):
                raise DispatcherValidationError(
                    f"{field_name} must be an integer >= 0."
                )

        if self.events_attempted > self.events_available:
            raise DispatcherValidationError(
                "events_attempted must not exceed "
                "events_available."
            )

        if self.events_succeeded > self.events_attempted:
            raise DispatcherValidationError(
                "events_succeeded must not exceed "
                "events_attempted."
            )

        if not isinstance(
            self.stop_reason,
            DispatchStopReason,
        ):
            raise DispatcherValidationError(
                "stop_reason must be DispatchStopReason."
            )

        if not isinstance(
            self.stopped,
            bool,
        ):
            raise DispatcherValidationError(
                "stopped must be bool."
            )

        if (
            not isinstance(
                self.detail,
                str,
            )
        ):
            raise DispatcherValidationError(
                "detail must be a string."
            )


# ============================================================================
# Event helpers
# ============================================================================


def require_non_empty_string(
    value: Any,
    field_name: str,
) -> str:
    if not isinstance(
        value,
        str,
    ):
        raise DispatcherValidationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise DispatcherValidationError(
            f"{field_name} must not be empty."
        )

    return normalized


def parse_uuid(
    value: Any,
    field_name: str,
) -> UUID:
    if isinstance(
        value,
        UUID,
    ):
        return value

    if not isinstance(
        value,
        str,
    ):
        raise DispatcherValidationError(
            f"{field_name} must be UUID or UUID string."
        )

    try:
        return UUID(
            value
        )

    except ValueError as error:
        raise DispatcherValidationError(
            f"{field_name} must be a valid UUID."
        ) from error


def parse_utc_rfc3339(
    value: Any,
    field_name: str,
) -> datetime:
    if not isinstance(
        value,
        str,
    ):
        raise DispatcherValidationError(
            f"{field_name} must be an RFC 3339 string."
        )

    normalized = value.strip()

    if not normalized:
        raise DispatcherValidationError(
            f"{field_name} must not be empty."
        )

    if normalized.endswith(
        "Z"
    ):
        normalized = (
            normalized[:-1]
            + "+00:00"
        )

    try:
        parsed = (
            datetime.fromisoformat(
                normalized
            )
        )

    except ValueError as error:
        raise DispatcherValidationError(
            f"{field_name} must be valid RFC 3339."
        ) from error

    if parsed.tzinfo is None:
        raise DispatcherValidationError(
            f"{field_name} must contain timezone information."
        )

    return parsed.astimezone(
        timezone.utc
    )


def get_event_cursor(
    event: dict[str, Any],
) -> tuple[
    datetime,
    datetime,
    UUID,
]:
    """
    Return deterministic Event order cursor:

        occurredAt
        observedAt
        eventId
    """
    if not isinstance(
        event,
        dict,
    ):
        raise DispatcherValidationError(
            "Each Event must be an object."
        )

    event_id = parse_uuid(
        event.get(
            "eventId"
        ),
        "eventId",
    )

    occurred_at = (
        parse_utc_rfc3339(
            event.get(
                "occurredAt"
            ),
            "occurredAt",
        )
    )

    observed_at = (
        parse_utc_rfc3339(
            event.get(
                "observedAt"
            ),
            "observedAt",
        )
    )

    if occurred_at > observed_at:
        raise DispatcherValidationError(
            "occurredAt must not be later than observedAt."
        )

    return (
        occurred_at,
        observed_at,
        event_id,
    )


def get_event_id(
    event: dict[str, Any],
) -> str:
    event_id = parse_uuid(
        event.get(
            "eventId"
        ),
        "eventId",
    )

    return str(
        event_id
    )


# ============================================================================
# Equipment Phase Event Dispatcher
# ============================================================================


class EquipmentPhaseEventDispatcher:
    """
    Ordered V1 Event Dispatcher.

    Dispatcher scope
    ----------------
    One call to dispatch() processes one Consumer against one Event stream.

    Checkpoint semantics
    --------------------
    SUCCESS
    ALREADY_APPLIED
    SKIPPED
        -> Checkpoint advance.

    RETRYABLE_FAILURE
    PERMANENT_FAILURE
    exception
    contract failure
    checkpoint failure
        -> Checkpoint remains at last durably committed Event.
        -> Consumer stream stops.

    Consumer isolation
    ------------------
    Dispatcher holds no global progress state.

    Different Consumers use independent checkpoint identities and may therefore
    progress independently through the same durable Event stream.
    """

    def __init__(
        self,
        *,
        stream_id: str,
        checkpoint_store: CheckpointStore,
    ) -> None:
        self._stream_id = (
            require_non_empty_string(
                stream_id,
                "stream_id",
            )
        )

        self._checkpoint_store = (
            checkpoint_store
        )

        if checkpoint_store is None:
            raise DispatcherValidationError(
                "checkpoint_store must not be None."
            )

    @property
    def stream_id(
        self,
    ) -> str:
        return self._stream_id

    def dispatch(
        self,
        *,
        consumer: EventConsumer,
        events: list[dict[str, Any]],
    ) -> DispatchResult:
        """
        Deliver all currently eligible Events to one Consumer.

        Input Events may contain Events already represented by the Consumer's
        durable checkpoint. Those Events are filtered before delivery.

        Eligible Events are always processed in deterministic cursor order.
        """
        if consumer is None:
            raise DispatcherValidationError(
                "consumer must not be None."
            )

        consumer_id = self._get_consumer_id(
            consumer
        )

        if not isinstance(
            events,
            list,
        ):
            raise DispatcherValidationError(
                "events must be a list."
            )

        ordered_events = self._prepare_events(
            events
        )

        try:
            checkpoint = (
                self._checkpoint_store.get(
                    consumer_id=consumer_id,
                    stream_id=self._stream_id,
                )
            )

        except Exception as error:
            return DispatchResult(
                consumer_id=consumer_id,
                stream_id=self._stream_id,
                events_available=0,
                events_attempted=0,
                events_succeeded=0,
                last_successful_event_id=None,
                stopped=True,
                stop_reason=(
                    DispatchStopReason.CHECKPOINT_FAILURE
                ),
                failed_event_id=None,
                detail=(
                    "Unable to read Consumer checkpoint: "
                    f"{type(error).__name__}: {error}"
                ),
            )

        eligible_events = (
            self._filter_after_checkpoint(
                ordered_events,
                checkpoint,
            )
        )

        events_available = len(
            eligible_events
        )

        if not eligible_events:
            return DispatchResult(
                consumer_id=consumer_id,
                stream_id=self._stream_id,
                events_available=0,
                events_attempted=0,
                events_succeeded=0,
                last_successful_event_id=(
                    str(
                        checkpoint.last_event_id
                    )
                    if (
                        checkpoint is not None
                        and checkpoint.last_event_id
                        is not None
                    )
                    else None
                ),
                stopped=False,
                stop_reason=(
                    DispatchStopReason.END_OF_STREAM
                ),
                failed_event_id=None,
                detail=(
                    "No Events are available after "
                    "the current Consumer checkpoint."
                ),
            )

        events_attempted = 0
        events_succeeded = 0

        last_successful_event_id = (
            str(
                checkpoint.last_event_id
            )
            if (
                checkpoint is not None
                and checkpoint.last_event_id
                is not None
            )
            else None
        )

        current_version = (
            checkpoint.version
            if checkpoint is not None
            else None
        )

        for event in eligible_events:
            event_id = get_event_id(
                event
            )

            events_attempted += 1

            # --------------------------------------------------------------
            # Consumer invocation
            # --------------------------------------------------------------

            try:
                consumer_result = (
                    consumer.consume(
                        event
                    )
                )

            except Exception as error:
                return DispatchResult(
                    consumer_id=consumer_id,
                    stream_id=self._stream_id,
                    events_available=events_available,
                    events_attempted=events_attempted,
                    events_succeeded=events_succeeded,
                    last_successful_event_id=(
                        last_successful_event_id
                    ),
                    stopped=True,
                    stop_reason=(
                        DispatchStopReason
                        .CONSUMER_EXCEPTION
                    ),
                    failed_event_id=event_id,
                    detail=(
                        "Consumer raised an exception: "
                        f"{type(error).__name__}: {error}"
                    ),
                )

            # --------------------------------------------------------------
            # Consumer contract validation
            # --------------------------------------------------------------

            contract_error = (
                self._validate_consumer_result(
                    consumer_id=consumer_id,
                    event_id=event_id,
                    result=consumer_result,
                )
            )

            if contract_error is not None:
                return DispatchResult(
                    consumer_id=consumer_id,
                    stream_id=self._stream_id,
                    events_available=events_available,
                    events_attempted=events_attempted,
                    events_succeeded=events_succeeded,
                    last_successful_event_id=(
                        last_successful_event_id
                    ),
                    stopped=True,
                    stop_reason=(
                        DispatchStopReason
                        .CONSUMER_CONTRACT_FAILURE
                    ),
                    failed_event_id=event_id,
                    detail=contract_error,
                )

            # --------------------------------------------------------------
            # Failure-family result
            # --------------------------------------------------------------

            if should_stop_consumer_stream(
                consumer_result
            ):
                stop_reason = (
                    self._stop_reason_for_status(
                        consumer_result.status
                    )
                )

                return DispatchResult(
                    consumer_id=consumer_id,
                    stream_id=self._stream_id,
                    events_available=events_available,
                    events_attempted=events_attempted,
                    events_succeeded=events_succeeded,
                    last_successful_event_id=(
                        last_successful_event_id
                    ),
                    stopped=True,
                    stop_reason=stop_reason,
                    failed_event_id=event_id,
                    detail=(
                        consumer_result.detail
                    ),
                )

            # --------------------------------------------------------------
            # Only success-family results are allowed below this point.
            # --------------------------------------------------------------

            if not should_advance_checkpoint(
                consumer_result
            ):
                return DispatchResult(
                    consumer_id=consumer_id,
                    stream_id=self._stream_id,
                    events_available=events_available,
                    events_attempted=events_attempted,
                    events_succeeded=events_succeeded,
                    last_successful_event_id=(
                        last_successful_event_id
                    ),
                    stopped=True,
                    stop_reason=(
                        DispatchStopReason
                        .CONSUMER_CONTRACT_FAILURE
                    ),
                    failed_event_id=event_id,
                    detail=(
                        "ConsumerResult status neither "
                        "advances checkpoint nor requests "
                        "ordered stream stop."
                    ),
                )

            # --------------------------------------------------------------
            # Durable checkpoint commit
            # --------------------------------------------------------------

            try:
                new_checkpoint = (
                    self._checkpoint_store.advance(
                        consumer_id=consumer_id,
                        stream_id=self._stream_id,
                        event=event,
                        expected_version=(
                            current_version
                        ),
                    )
                )

            except Exception as error:
                # Consumer side effect may already have succeeded.
                #
                # Checkpoint MUST remain unchanged. Redelivery after restart
                # is therefore expected. Consumer idempotency protects the
                # downstream side effect.
                return DispatchResult(
                    consumer_id=consumer_id,
                    stream_id=self._stream_id,
                    events_available=events_available,
                    events_attempted=events_attempted,
                    events_succeeded=events_succeeded,
                    last_successful_event_id=(
                        last_successful_event_id
                    ),
                    stopped=True,
                    stop_reason=(
                        DispatchStopReason
                        .CHECKPOINT_FAILURE
                    ),
                    failed_event_id=event_id,
                    detail=(
                        "Consumer succeeded but checkpoint "
                        "advance failed: "
                        f"{type(error).__name__}: {error}"
                    ),
                )

            events_succeeded += 1

            last_successful_event_id = (
                event_id
            )

            current_version = (
                new_checkpoint.version
            )

        # ------------------------------------------------------------------
        # Entire eligible backlog completed.
        # ------------------------------------------------------------------

        return DispatchResult(
            consumer_id=consumer_id,
            stream_id=self._stream_id,
            events_available=events_available,
            events_attempted=events_attempted,
            events_succeeded=events_succeeded,
            last_successful_event_id=(
                last_successful_event_id
            ),
            stopped=False,
            stop_reason=(
                DispatchStopReason.END_OF_STREAM
            ),
            failed_event_id=None,
            detail=(
                "Eligible Event backlog processed successfully."
            ),
        )

    # ======================================================================
    # Consumer validation
    # ======================================================================

    @staticmethod
    def _get_consumer_id(
        consumer: EventConsumer,
    ) -> str:
        try:
            consumer_id = (
                consumer.consumer_id
            )

        except Exception as error:
            raise DispatcherValidationError(
                "Unable to read consumer_id."
            ) from error

        return require_non_empty_string(
            consumer_id,
            "consumer.consumer_id",
        )

    @staticmethod
    def _validate_consumer_result(
        *,
        consumer_id: str,
        event_id: str,
        result: Any,
    ) -> str | None:
        if not isinstance(
            result,
            ConsumerResult,
        ):
            return (
                "Consumer must return ConsumerResult."
            )

        if result.consumer_id != consumer_id:
            return (
                "ConsumerResult consumer_id does not match "
                f"the invoked Consumer: expected={consumer_id}, "
                f"actual={result.consumer_id}."
            )

        if str(
            result.event_id
        ) != event_id:
            return (
                "ConsumerResult event_id does not match "
                f"the delivered Event: expected={event_id}, "
                f"actual={result.event_id}."
            )

        return None

    @staticmethod
    def _stop_reason_for_status(
        status: ConsumerStatus,
    ) -> DispatchStopReason:
        if (
            status
            == ConsumerStatus.RETRYABLE_FAILURE
        ):
            return (
                DispatchStopReason
                .RETRYABLE_FAILURE
            )

        if (
            status
            == ConsumerStatus.PERMANENT_FAILURE
        ):
            return (
                DispatchStopReason
                .PERMANENT_FAILURE
            )

        raise DispatcherValidationError(
            "Failure stop reason requested for "
            f"non-failure status {status.value}."
        )

    # ======================================================================
    # Event ordering / filtering
    # ======================================================================

    @staticmethod
    def _prepare_events(
        events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """
        Validate and sort supplied Events by deterministic replay cursor.

        The input list itself is not modified.
        """
        prepared: list[
            tuple[
                tuple[
                    datetime,
                    datetime,
                    UUID,
                ],
                dict[str, Any],
            ]
        ] = []

        seen_event_ids: set[
            UUID
        ] = set()

        for event in events:
            cursor = get_event_cursor(
                event
            )

            event_id = cursor[2]

            if event_id in seen_event_ids:
                raise DispatcherValidationError(
                    "Duplicate eventId in Dispatcher input: "
                    f"{event_id}"
                )

            seen_event_ids.add(
                event_id
            )

            prepared.append(
                (
                    cursor,
                    event,
                )
            )

        prepared.sort(
            key=lambda item: item[0]
        )

        return [
            event
            for (
                _cursor,
                event,
            ) in prepared
        ]

    @staticmethod
    def _filter_after_checkpoint(
        events: list[dict[str, Any]],
        checkpoint,
    ) -> list[dict[str, Any]]:
        """
        Return only Events strictly after the existing checkpoint cursor.

        No checkpoint means EARLIEST bootstrap behavior.
        """
        if checkpoint is None:
            return list(
                events
            )

        checkpoint_cursor = (
            checkpoint.replay_cursor
        )

        if checkpoint_cursor is None:
            # Current SQLite implementation does not persist empty rows,
            # but the contract permits an empty bootstrap checkpoint.
            return list(
                events
            )

        eligible: list[
            dict[str, Any]
        ] = []

        for event in events:
            event_cursor = (
                get_event_cursor(
                    event
                )
            )

            if (
                event_cursor
                > checkpoint_cursor
            ):
                eligible.append(
                    event
                )

        return eligible