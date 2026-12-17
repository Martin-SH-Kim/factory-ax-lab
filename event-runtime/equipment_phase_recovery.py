from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable
from uuid import UUID

from models import EquipmentPhaseRuntimeState


class EquipmentPhaseRecoveryError(RuntimeError):
    """
    Raised when durable Equipment Phase Event history cannot be replayed
    into a consistent Runtime State.
    """


def parse_utc_rfc3339(
    value: Any,
    field_name: str,
) -> datetime:
    """
    Parse a required RFC 3339 timestamp and normalize it to UTC.
    """
    if not isinstance(value, str) or not value.strip():
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must be a non-empty RFC 3339 string."
        )

    normalized = value.strip()

    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must be RFC 3339."
        ) from error

    if parsed.tzinfo is None:
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must include a UTC offset."
        )

    return parsed.astimezone(timezone.utc)


def require_string(
    container: dict[str, Any],
    field_name: str,
) -> str:
    """
    Return a required non-empty string field.
    """
    value = container.get(field_name)

    if not isinstance(value, str) or not value.strip():
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must be a non-empty string."
        )

    return value.strip()


def optional_string(
    container: dict[str, Any],
    field_name: str,
) -> str | None:
    """
    Return an optional non-empty string field.
    """
    value = container.get(field_name)

    if value is None:
        return None

    if not isinstance(value, str) or not value.strip():
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must be a non-empty string when provided."
        )

    return value.strip()


def require_uuid(
    value: Any,
    field_name: str,
) -> UUID:
    """
    Parse a required UUID field.
    """
    if not isinstance(value, str) or not value.strip():
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must be a non-empty UUID string."
        )

    try:
        return UUID(value)
    except ValueError as error:
        raise EquipmentPhaseRecoveryError(
            f"{field_name} must be a valid UUID."
        ) from error


def get_payload(
    event: dict[str, Any],
) -> dict[str, Any]:
    """
    Return the canonical Event V2 payload object.
    """
    payload = event.get("payload")

    if not isinstance(payload, dict):
        raise EquipmentPhaseRecoveryError(
            "Event payload must be an object."
        )

    return payload


def event_sort_key(
    event: dict[str, Any],
) -> tuple[datetime, datetime, str]:
    """
    Return deterministic replay ordering.

    SQLite already returns this order, but the Rebuilder does not rely on
    caller ordering.
    """
    occurred_at = parse_utc_rfc3339(
        event.get("occurredAt"),
        "occurredAt",
    )

    observed_at = parse_utc_rfc3339(
        event.get("observedAt"),
        "observedAt",
    )

    event_id = require_string(
        event,
        "eventId",
    )

    return (
        occurred_at,
        observed_at,
        event_id,
    )


class EquipmentPhaseStateRebuilder:
    """
    Rebuild Equipment Phase Runtime State from committed Event V2 history.

    Recovery is intentionally separate from the live Observation command path.

    Stored Events are NOT sent through EquipmentPhaseStateMachine.process(),
    because process() is allowed to create and persist new Events.
    """

    SUPPORTED_EVENT_TYPES = {
        "equipment.phase.observed",
        "equipment.phase.changed",
    }

    def rebuild(
        self,
        events: Iterable[dict[str, Any]],
    ) -> list[EquipmentPhaseRuntimeState]:
        """
        Replay committed Events and return reconstructed Runtime States.
        """
        ordered_events = sorted(
            list(events),
            key=event_sort_key,
        )

        states: dict[
            tuple[str, str],
            EquipmentPhaseRuntimeState,
        ] = {}

        for event in ordered_events:
            self._apply_event(
                states=states,
                event=event,
            )

        return list(
            states.values()
        )

    def _apply_event(
        self,
        *,
        states: dict[
            tuple[str, str],
            EquipmentPhaseRuntimeState,
        ],
        event: dict[str, Any],
    ) -> None:
        if not isinstance(event, dict):
            raise EquipmentPhaseRecoveryError(
                "Each stored Event must be an object."
            )

        event_type = require_string(
            event,
            "eventType",
        )

        if event_type not in self.SUPPORTED_EVENT_TYPES:
            raise EquipmentPhaseRecoveryError(
                f"Unsupported Event type during recovery: {event_type}"
            )

        event_id = require_uuid(
            event.get("eventId"),
            "eventId",
        )

        plant_id = require_string(
            event,
            "plantId",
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
            raise EquipmentPhaseRecoveryError(
                "occurredAt must not be later than observedAt."
            )

        payload = get_payload(
            event
        )

        process_id = require_string(
            payload,
            "processId",
        )

        equipment_id = require_string(
            payload,
            "equipmentId",
        )

        batch_id = optional_string(
            payload,
            "batchId",
        )

        state_key = (
            plant_id,
            equipment_id,
        )

        if event_type == "equipment.phase.observed":
            self._apply_observed_event(
                states=states,
                state_key=state_key,
                plant_id=plant_id,
                process_id=process_id,
                equipment_id=equipment_id,
                occurred_at=occurred_at,
                observed_at=observed_at,
                event_id=event_id,
                batch_id=batch_id,
                payload=payload,
            )
            return

        self._apply_changed_event(
            states=states,
            state_key=state_key,
            plant_id=plant_id,
            process_id=process_id,
            equipment_id=equipment_id,
            occurred_at=occurred_at,
            observed_at=observed_at,
            event_id=event_id,
            batch_id=batch_id,
            payload=payload,
            causation_id=event.get("causationId"),
        )

    def _apply_observed_event(
        self,
        *,
        states: dict[
            tuple[str, str],
            EquipmentPhaseRuntimeState,
        ],
        state_key: tuple[str, str],
        plant_id: str,
        process_id: str,
        equipment_id: str,
        occurred_at: datetime,
        observed_at: datetime,
        event_id: UUID,
        batch_id: str | None,
        payload: dict[str, Any],
    ) -> None:
        if state_key in states:
            raise EquipmentPhaseRecoveryError(
                "Duplicate initial equipment.phase.observed Event for "
                f"{state_key}."
            )

        current_phase = require_string(
            payload,
            "currentPhase",
        )

        states[state_key] = EquipmentPhaseRuntimeState(
            plant_id=plant_id,
            process_id=process_id,
            equipment_id=equipment_id,
            initialized=True,
            confirmed_phase=current_phase,
            last_occurred_at=occurred_at,
            last_observed_at=observed_at,
            last_event_id=event_id,
            batch_id=batch_id,
            pending_transition=None,
        )

    def _apply_changed_event(
        self,
        *,
        states: dict[
            tuple[str, str],
            EquipmentPhaseRuntimeState,
        ],
        state_key: tuple[str, str],
        plant_id: str,
        process_id: str,
        equipment_id: str,
        occurred_at: datetime,
        observed_at: datetime,
        event_id: UUID,
        batch_id: str | None,
        payload: dict[str, Any],
        causation_id: Any,
    ) -> None:
        state = states.get(
            state_key
        )

        if state is None:
            raise EquipmentPhaseRecoveryError(
                "equipment.phase.changed appeared before the initial "
                f"equipment.phase.observed Event for {state_key}."
            )

        if state.plant_id != plant_id:
            raise EquipmentPhaseRecoveryError(
                f"Plant identity changed during recovery for {state_key}."
            )

        if state.process_id != process_id:
            raise EquipmentPhaseRecoveryError(
                f"Process identity changed during recovery for {state_key}."
            )

        if state.equipment_id != equipment_id:
            raise EquipmentPhaseRecoveryError(
                f"Equipment identity changed during recovery for {state_key}."
            )

        previous_phase = require_string(
            payload,
            "previousPhase",
        )

        current_phase = require_string(
            payload,
            "currentPhase",
        )

        if previous_phase != state.confirmed_phase:
            raise EquipmentPhaseRecoveryError(
                "Phase history is inconsistent for "
                f"{state_key}: Event previousPhase={previous_phase!r}, "
                f"recovered confirmedPhase={state.confirmed_phase!r}."
            )

        if state.last_occurred_at is not None:
            if occurred_at < state.last_occurred_at:
                raise EquipmentPhaseRecoveryError(
                    f"Out-of-order durable Event history for {state_key}."
                )

        if causation_id is not None:
            parsed_causation_id = require_uuid(
                causation_id,
                "causationId",
            )

            if (
                state.last_event_id is not None
                and parsed_causation_id != state.last_event_id
            ):
                raise EquipmentPhaseRecoveryError(
                    "Event causation chain is inconsistent for "
                    f"{state_key}."
                )

        # Recovery applies only already-committed facts.
        # No PendingTransition is created.
        state.confirmed_phase = current_phase
        state.last_occurred_at = occurred_at
        state.last_observed_at = observed_at
        state.last_event_id = event_id
        state.batch_id = batch_id
        state.pending_transition = None


def rebuild_equipment_phase_states(
    events: Iterable[dict[str, Any]],
) -> list[EquipmentPhaseRuntimeState]:
    """
    Convenience function for Collector startup recovery.
    """
    return EquipmentPhaseStateRebuilder().rebuild(
        events
    )
