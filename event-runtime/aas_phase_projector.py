from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from consumer_contracts import (
    ConsumerResult,
    ConsumerStatus,
)


# ============================================================================
# Factory AX Lab V2
# AAS Phase Projector Contracts
#
# Responsibilities
# ----------------------------------------------------------------------------
# AASPhaseProjector:
#   - validates supported Equipment Phase Events
#   - maps Event V2 -> AASPhaseProjection
#   - compares desired projection with current AAS projection
#   - applies only newer projections
#   - returns ConsumerResult
#
# AASPhaseProjectionPort:
#   - hides the actual AAS/BaSyx implementation
#   - reads the current projection
#   - applies the desired complete projection
#
# This module does NOT:
#   - create Phase Events
#   - modify Runtime State
#   - update Consumer checkpoints
#   - own Phase history
#   - implement BaSyx HTTP
# ============================================================================


CONSUMER_ID = "aas-phase-projector"

SUPPORTED_EVENT_VERSION = "v2"

SUPPORTED_EVENT_TYPES = {
    "equipment.phase.observed",
    "equipment.phase.changed",
}


# ============================================================================
# Exceptions
# ============================================================================


class AASPhaseProjectorError(RuntimeError):
    """
    Base error for AAS Phase Projector failures.
    """


class AASPhaseEventValidationError(
    AASPhaseProjectorError
):
    """
    Raised when a supported Phase Event violates the projector contract.
    """


class AASPhasePortError(
    AASPhaseProjectorError
):
    """
    Base error for AAS Projection Port failures.
    """


class AASPhasePortRetryableError(
    AASPhasePortError
):
    """
    Temporary downstream failure.

    Examples may include unavailable service or timeout.
    Adapter implementations decide which infrastructure failures belong here.
    """


class AASPhasePortPermanentError(
    AASPhasePortError
):
    """
    Non-retryable downstream projection failure.
    """


# ============================================================================
# Validation helpers
# ============================================================================


def require_string(
    value: Any,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise AASPhaseEventValidationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise AASPhaseEventValidationError(
            f"{field_name} must not be empty."
        )

    return normalized


def optional_string(
    value: Any,
    field_name: str,
) -> str | None:
    if value is None:
        return None

    return require_string(
        value,
        field_name,
    )


def parse_uuid(
    value: Any,
    field_name: str,
) -> UUID:
    if isinstance(value, UUID):
        return value

    if not isinstance(value, str):
        raise AASPhaseEventValidationError(
            f"{field_name} must be UUID or UUID string."
        )

    try:
        return UUID(
            value
        )

    except ValueError as error:
        raise AASPhaseEventValidationError(
            f"{field_name} must be a valid UUID."
        ) from error


def parse_utc_rfc3339(
    value: Any,
    field_name: str,
) -> datetime:
    if not isinstance(value, str):
        raise AASPhaseEventValidationError(
            f"{field_name} must be an RFC 3339 string."
        )

    normalized = value.strip()

    if not normalized:
        raise AASPhaseEventValidationError(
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
        raise AASPhaseEventValidationError(
            f"{field_name} must be valid RFC 3339."
        ) from error

    if parsed.tzinfo is None:
        raise AASPhaseEventValidationError(
            f"{field_name} must include timezone information."
        )

    return parsed.astimezone(
        timezone.utc
    )


# ============================================================================
# Projection Model
# ============================================================================


@dataclass(frozen=True, slots=True)
class AASPhaseProjection:
    """
    Canonical current-state projection derived from one Phase Event.

    This is not Phase history.

    Historical truth remains in the durable Equipment Phase Event Store.
    """

    plant_id: str
    process_id: str
    equipment_id: str

    current_phase: str
    previous_phase: str | None

    occurred_at: datetime
    observed_at: datetime

    event_id: UUID

    batch_id: str | None

    source_type: str
    source_id: str

    def __post_init__(
        self,
    ) -> None:
        for field_name in (
            "plant_id",
            "process_id",
            "equipment_id",
            "current_phase",
            "source_type",
            "source_id",
        ):
            value = getattr(
                self,
                field_name,
            )

            if (
                not isinstance(value, str)
                or not value.strip()
            ):
                raise AASPhaseEventValidationError(
                    f"{field_name} must be a non-empty string."
                )

            object.__setattr__(
                self,
                field_name,
                value.strip(),
            )

        if self.previous_phase is not None:
            previous_phase = require_string(
                self.previous_phase,
                "previous_phase",
            )

            object.__setattr__(
                self,
                "previous_phase",
                previous_phase,
            )

        if self.batch_id is not None:
            batch_id = require_string(
                self.batch_id,
                "batch_id",
            )

            object.__setattr__(
                self,
                "batch_id",
                batch_id,
            )

        occurred_at = self._normalize_datetime(
            self.occurred_at,
            "occurred_at",
        )

        observed_at = self._normalize_datetime(
            self.observed_at,
            "observed_at",
        )

        if occurred_at > observed_at:
            raise AASPhaseEventValidationError(
                "occurred_at must not be later than observed_at."
            )

        object.__setattr__(
            self,
            "occurred_at",
            occurred_at,
        )

        object.__setattr__(
            self,
            "observed_at",
            observed_at,
        )

        object.__setattr__(
            self,
            "event_id",
            parse_uuid(
                self.event_id,
                "event_id",
            ),
        )

    @staticmethod
    def _normalize_datetime(
        value: datetime,
        field_name: str,
    ) -> datetime:
        if not isinstance(value, datetime):
            raise AASPhaseEventValidationError(
                f"{field_name} must be datetime."
            )

        if value.tzinfo is None:
            raise AASPhaseEventValidationError(
                f"{field_name} must be timezone-aware."
            )

        return value.astimezone(
            timezone.utc
        )

    @property
    def projection_key(
        self,
    ) -> tuple[str, str]:
        """
        Current AAS projection identity.
        """
        return (
            self.plant_id,
            self.equipment_id,
        )

    @property
    def replay_cursor(
        self,
    ) -> tuple[
        datetime,
        datetime,
        UUID,
    ]:
        """
        Same deterministic cursor used by Event replay/checkpoints.
        """
        return (
            self.occurred_at,
            self.observed_at,
            self.event_id,
        )


# ============================================================================
# AAS Projection Port
# ============================================================================


@runtime_checkable
class AASPhaseProjectionPort(Protocol):
    """
    Boundary between the pure Projector and the AAS implementation.

    BaSyx-specific HTTP belongs behind this interface.
    """

    def get_current(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> AASPhaseProjection | None:
        """
        Return current AAS Phase projection.

        None means that no Phase projection exists yet.
        """
        ...

    def apply(
        self,
        projection: AASPhaseProjection,
    ) -> None:
        """
        Apply the complete desired current-state projection.

        Implementations must be safe to call again with the same desired
        projection because checkpoint failure may cause Event redelivery.
        """
        ...


# ============================================================================
# Event -> Projection Mapping
# ============================================================================


def projection_from_event(
    event: dict[str, Any],
) -> AASPhaseProjection:
    """
    Convert one supported Equipment Phase Event V2 into the canonical
    AAS Phase projection model.

    Raises AASPhaseEventValidationError when a supported Event is malformed.
    """
    if not isinstance(
        event,
        dict,
    ):
        raise AASPhaseEventValidationError(
            "event must be an object."
        )

    event_type = require_string(
        event.get("eventType"),
        "eventType",
    )

    if event_type not in SUPPORTED_EVENT_TYPES:
        raise AASPhaseEventValidationError(
            f"Unsupported eventType: {event_type}"
        )

    event_version = require_string(
        event.get("eventVersion"),
        "eventVersion",
    )

    if event_version != SUPPORTED_EVENT_VERSION:
        raise AASPhaseEventValidationError(
            "Unsupported eventVersion: "
            f"{event_version}"
        )

    plant_id = require_string(
        event.get("plantId"),
        "plantId",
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
        raise AASPhaseEventValidationError(
            "occurredAt must not be later than observedAt."
        )

    source = event.get(
        "source"
    )

    if not isinstance(
        source,
        dict,
    ):
        raise AASPhaseEventValidationError(
            "source must be an object."
        )

    source_type = require_string(
        source.get("type"),
        "source.type",
    )

    source_id = require_string(
        source.get("id"),
        "source.id",
    )

    payload = event.get(
        "payload"
    )

    if not isinstance(
        payload,
        dict,
    ):
        raise AASPhaseEventValidationError(
            "payload must be an object."
        )

    process_id = require_string(
        payload.get("processId"),
        "payload.processId",
    )

    equipment_id = require_string(
        payload.get("equipmentId"),
        "payload.equipmentId",
    )

    current_phase = require_string(
        payload.get("currentPhase"),
        "payload.currentPhase",
    )

    batch_id = optional_string(
        payload.get("batchId"),
        "payload.batchId",
    )

    previous_phase: str | None

    if event_type == "equipment.phase.observed":
        # Initial observation must not invent a previous Phase.
        previous_phase = None

    else:
        previous_phase = require_string(
            payload.get("previousPhase"),
            "payload.previousPhase",
        )

    return AASPhaseProjection(
        plant_id=plant_id,
        process_id=process_id,
        equipment_id=equipment_id,
        current_phase=current_phase,
        previous_phase=previous_phase,
        occurred_at=occurred_at,
        observed_at=observed_at,
        event_id=event_id,
        batch_id=batch_id,
        source_type=source_type,
        source_id=source_id,
    )


# ============================================================================
# AAS Phase Projector
# ============================================================================


class AASPhaseProjector:
    """
    EventConsumer implementation that projects Equipment Phase Events
    into the current AAS Operational State representation.
    """

    def __init__(
        self,
        *,
        port: AASPhaseProjectionPort,
        consumer_id: str = CONSUMER_ID,
    ) -> None:
        if port is None:
            raise ValueError(
                "port must not be None."
            )

        normalized_consumer_id = require_string(
            consumer_id,
            "consumer_id",
        )

        self._port = port
        self._consumer_id = normalized_consumer_id

    @property
    def consumer_id(
        self,
    ) -> str:
        return self._consumer_id

    def consume(
        self,
        event: dict[str, Any],
    ) -> ConsumerResult:
        """
        Project one Event and return the Dispatcher-facing ConsumerResult.
        """
        # ------------------------------------------------------------------
        # Events outside this Consumer's responsibility are normal SKIP.
        # ------------------------------------------------------------------

        if not isinstance(
            event,
            dict,
        ):
            return self._permanent_failure(
                event_id=None,
                detail="Event must be an object.",
                error_code="INVALID_EVENT_OBJECT",
            )

        raw_event_id = event.get(
            "eventId"
        )

        event_id = self._safe_event_id(
            raw_event_id
        )

        raw_event_type = event.get(
            "eventType"
        )

        if (
            isinstance(raw_event_type, str)
            and raw_event_type.strip()
            and raw_event_type.strip()
            not in SUPPORTED_EVENT_TYPES
        ):
            if event_id is None:
                return self._permanent_failure(
                    event_id=None,
                    detail=(
                        "Unsupported Event has no valid eventId."
                    ),
                    error_code="INVALID_EVENT_ID",
                )

            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=event_id,
                status=ConsumerStatus.SKIPPED,
                detail=(
                    "Event type is outside AAS Phase "
                    "Projector responsibility."
                ),
            )

        # ------------------------------------------------------------------
        # Supported Phase Event must satisfy the full mapping contract.
        # ------------------------------------------------------------------

        try:
            desired = projection_from_event(
                event
            )

        except AASPhaseEventValidationError as error:
            return self._permanent_failure(
                event_id=event_id,
                detail=str(error),
                error_code="INVALID_PHASE_EVENT",
            )

        # ------------------------------------------------------------------
        # Read current AAS projection.
        # ------------------------------------------------------------------

        try:
            current = self._port.get_current(
                plant_id=desired.plant_id,
                equipment_id=desired.equipment_id,
            )

        except AASPhasePortRetryableError as error:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=desired.event_id,
                status=ConsumerStatus.RETRYABLE_FAILURE,
                detail=str(error),
                error_code="AAS_READ_RETRYABLE",
            )

        except AASPhasePortPermanentError as error:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=desired.event_id,
                status=ConsumerStatus.PERMANENT_FAILURE,
                detail=str(error),
                error_code="AAS_READ_PERMANENT",
            )

        except Exception as error:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=desired.event_id,
                status=ConsumerStatus.RETRYABLE_FAILURE,
                detail=(
                    "Unexpected AAS projection read failure: "
                    f"{type(error).__name__}: {error}"
                ),
                error_code="AAS_READ_EXCEPTION",
            )

        # ------------------------------------------------------------------
        # Idempotency / ordering.
        # ------------------------------------------------------------------

        if current is not None:
            if current.projection_key != desired.projection_key:
                return ConsumerResult(
                    consumer_id=self.consumer_id,
                    event_id=desired.event_id,
                    status=ConsumerStatus.PERMANENT_FAILURE,
                    detail=(
                        "Current AAS projection identity does "
                        "not match desired Equipment identity."
                    ),
                    error_code="AAS_IDENTITY_MISMATCH",
                )

            if current.event_id == desired.event_id:
                return ConsumerResult(
                    consumer_id=self.consumer_id,
                    event_id=desired.event_id,
                    status=ConsumerStatus.ALREADY_APPLIED,
                    detail=(
                        "The same Phase Event is already "
                        "represented by the AAS projection."
                    ),
                )

            if (
                desired.replay_cursor
                < current.replay_cursor
            ):
                return ConsumerResult(
                    consumer_id=self.consumer_id,
                    event_id=desired.event_id,
                    status=ConsumerStatus.SKIPPED,
                    detail=(
                        "A newer AAS Phase projection already exists."
                    ),
                )

            if (
                desired.replay_cursor
                == current.replay_cursor
            ):
                # Equal cursor with a different Event identity should be
                # impossible because eventId participates in the cursor.
                return ConsumerResult(
                    consumer_id=self.consumer_id,
                    event_id=desired.event_id,
                    status=ConsumerStatus.PERMANENT_FAILURE,
                    detail=(
                        "AAS projection cursor conflicts with "
                        "the incoming Phase Event."
                    ),
                    error_code="AAS_CURSOR_CONFLICT",
                )

        # ------------------------------------------------------------------
        # Apply complete desired projection.
        # ------------------------------------------------------------------

        try:
            self._port.apply(
                desired
            )

        except AASPhasePortRetryableError as error:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=desired.event_id,
                status=ConsumerStatus.RETRYABLE_FAILURE,
                detail=str(error),
                error_code="AAS_WRITE_RETRYABLE",
            )

        except AASPhasePortPermanentError as error:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=desired.event_id,
                status=ConsumerStatus.PERMANENT_FAILURE,
                detail=str(error),
                error_code="AAS_WRITE_PERMANENT",
            )

        except Exception as error:
            return ConsumerResult(
                consumer_id=self.consumer_id,
                event_id=desired.event_id,
                status=ConsumerStatus.RETRYABLE_FAILURE,
                detail=(
                    "Unexpected AAS projection write failure: "
                    f"{type(error).__name__}: {error}"
                ),
                error_code="AAS_WRITE_EXCEPTION",
            )

        return ConsumerResult(
            consumer_id=self.consumer_id,
            event_id=desired.event_id,
            status=ConsumerStatus.SUCCESS,
            detail=(
                "AAS Phase projection applied successfully."
            ),
        )

    # ======================================================================
    # Result helpers
    # ======================================================================

    def _permanent_failure(
        self,
        *,
        event_id: UUID | None,
        detail: str,
        error_code: str,
    ) -> ConsumerResult:
        """
        Construct PERMANENT_FAILURE.

        ConsumerResult requires a valid eventId. If the Event itself does not
        contain one, we cannot manufacture a fake identity. In that case the
        contract is fundamentally invalid and an exception is raised for the
        Dispatcher to classify as CONSUMER_EXCEPTION/contract failure.
        """
        if event_id is None:
            raise AASPhaseEventValidationError(
                detail
            )

        return ConsumerResult(
            consumer_id=self.consumer_id,
            event_id=event_id,
            status=ConsumerStatus.PERMANENT_FAILURE,
            detail=detail,
            error_code=error_code,
        )

    @staticmethod
    def _safe_event_id(
        value: Any,
    ) -> UUID | None:
        try:
            return parse_uuid(
                value,
                "eventId",
            )

        except AASPhaseEventValidationError:
            return None