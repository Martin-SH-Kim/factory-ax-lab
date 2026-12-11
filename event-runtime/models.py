"""
Factory AX Lab V2
Event Runtime Data Models

Runtime models
--------------
1. Observation
2. PendingTransition
3. EquipmentPhaseRuntimeState

Architecture principles
-----------------------
- Persist Fact, Rebuild State.
- Persist Event Before Advancing Confirmed State.
- Event Store is the System of Record for committed event history.
- Runtime state is reconstructable working state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class RuntimeModelError(ValueError):
    """
    Raised when a runtime model violates one of its invariants.
    """


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ObservationQuality(str, Enum):
    """
    Quality of an observed runtime value.

    Only GOOD observations are eligible to advance
    Equipment Phase runtime state.
    """

    GOOD = "GOOD"
    STALE = "STALE"
    BAD = "BAD"
    UNKNOWN = "UNKNOWN"


class SourceType(str, Enum):
    """
    Runtime source types aligned with Event V2.
    """

    COLLECTOR = "COLLECTOR"
    PLC = "PLC"
    OPCUA = "OPCUA"
    ORCHESTRATOR = "ORCHESTRATOR"
    APC = "APC"
    SIMULATOR = "SIMULATOR"


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def require_non_empty(
    value: str,
    field_name: str,
) -> None:
    """
    Ensure a string field contains a meaningful value.
    """

    if not isinstance(value, str):
        raise RuntimeModelError(
            f"{field_name} must be a string."
        )

    if not value.strip():
        raise RuntimeModelError(
            f"{field_name} must not be empty."
        )


def require_utc(
    value: datetime,
    field_name: str,
) -> None:
    """
    Ensure a datetime is timezone-aware and normalized to UTC.
    """

    if not isinstance(value, datetime):
        raise RuntimeModelError(
            f"{field_name} must be a datetime."
        )

    if value.tzinfo is None:
        raise RuntimeModelError(
            f"{field_name} must be timezone-aware."
        )

    offset = value.utcoffset()

    if offset is None or offset.total_seconds() != 0:
        raise RuntimeModelError(
            f"{field_name} must use UTC."
        )


def require_uuid_v7(
    value: UUID,
    field_name: str,
) -> None:
    """
    Ensure a UUID object is UUID version 7.
    """

    if not isinstance(value, UUID):
        raise RuntimeModelError(
            f"{field_name} must be a UUID."
        )

    if value.version != 7:
        raise RuntimeModelError(
            f"{field_name} must be UUIDv7."
        )


# ---------------------------------------------------------------------------
# Observation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Observation:
    """
    Runtime evidence observed from a source.

    An Observation is input to the phase state machine.

    It is not itself proof that a transition occurred.
    """

    plant_id: str
    process_id: str
    equipment_id: str

    phase: str

    occurred_at: datetime
    observed_at: datetime

    quality: ObservationQuality

    source_type: SourceType
    source_id: str

    batch_id: Optional[str] = None

    def __post_init__(self) -> None:
        require_non_empty(
            self.plant_id,
            "plant_id",
        )

        require_non_empty(
            self.process_id,
            "process_id",
        )

        require_non_empty(
            self.equipment_id,
            "equipment_id",
        )

        require_non_empty(
            self.phase,
            "phase",
        )

        require_non_empty(
            self.source_id,
            "source_id",
        )

        require_utc(
            self.occurred_at,
            "occurred_at",
        )

        require_utc(
            self.observed_at,
            "observed_at",
        )

        if self.occurred_at > self.observed_at:
            raise RuntimeModelError(
                "occurred_at must not be later than observed_at."
            )

        if (
            self.batch_id is not None
            and not self.batch_id.strip()
        ):
            raise RuntimeModelError(
                "batch_id must not be empty when provided."
            )

    @property
    def is_trusted(self) -> bool:
        """
        Whether this observation is allowed to participate
        in confirmed Phase-state transitions.
        """

        return self.quality == ObservationQuality.GOOD


# ---------------------------------------------------------------------------
# PendingTransition
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PendingTransition:
    """
    Detected Equipment Phase transition awaiting durable
    Event Store persistence.

    The event ID is created once and retained across retries.

    Creating this object does NOT mean that confirmed runtime
    state has advanced.
    """

    event_id: UUID

    plant_id: str
    process_id: str
    equipment_id: str

    previous_phase: str
    current_phase: str

    occurred_at: datetime
    observed_at: datetime

    source_type: SourceType
    source_id: str

    event_type: str = "equipment.phase.changed"
    event_version: str = "v2"

    batch_id: Optional[str] = None
    correlation_id: Optional[str] = None
    causation_id: Optional[UUID] = None

    reason_type: Optional[str] = None
    reason_detail: Optional[str] = None

    def __post_init__(self) -> None:
        require_uuid_v7(
            self.event_id,
            "event_id",
        )

        require_non_empty(
            self.plant_id,
            "plant_id",
        )

        require_non_empty(
            self.process_id,
            "process_id",
        )

        require_non_empty(
            self.equipment_id,
            "equipment_id",
        )

        require_non_empty(
            self.previous_phase,
            "previous_phase",
        )

        require_non_empty(
            self.current_phase,
            "current_phase",
        )

        require_non_empty(
            self.source_id,
            "source_id",
        )

        require_non_empty(
            self.event_type,
            "event_type",
        )

        require_non_empty(
            self.event_version,
            "event_version",
        )

        require_utc(
            self.occurred_at,
            "occurred_at",
        )

        require_utc(
            self.observed_at,
            "observed_at",
        )

        if self.occurred_at > self.observed_at:
            raise RuntimeModelError(
                "occurred_at must not be later than observed_at."
            )

        if self.previous_phase == self.current_phase:
            raise RuntimeModelError(
                "previous_phase and current_phase "
                "must be different."
            )

        if self.event_type != "equipment.phase.changed":
            raise RuntimeModelError(
                "PendingTransition event_type must be "
                "'equipment.phase.changed'."
            )

        if self.event_version != "v2":
            raise RuntimeModelError(
                "PendingTransition event_version must be 'v2'."
            )

        if (
            self.batch_id is not None
            and not self.batch_id.strip()
        ):
            raise RuntimeModelError(
                "batch_id must not be empty when provided."
            )

        if (
            self.correlation_id is not None
            and not self.correlation_id.strip()
        ):
            raise RuntimeModelError(
                "correlation_id must not be empty when provided."
            )

        if self.causation_id is not None:
            require_uuid_v7(
                self.causation_id,
                "causation_id",
            )

            if self.causation_id == self.event_id:
                raise RuntimeModelError(
                    "causation_id cannot reference the event itself."
                )

        if (
            self.reason_type is not None
            and not self.reason_type.strip()
        ):
            raise RuntimeModelError(
                "reason_type must not be empty when provided."
            )

        if (
            self.reason_detail is not None
            and not self.reason_detail.strip()
        ):
            raise RuntimeModelError(
                "reason_detail must not be empty when provided."
            )


# ---------------------------------------------------------------------------
# EquipmentPhaseRuntimeState
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class EquipmentPhaseRuntimeState:
    """
    Reconstructable Equipment Phase working state.

    confirmed_phase represents the accepted runtime baseline.

    pending_transition represents a transition that has been
    detected but has not yet been durably committed.
    """

    plant_id: str
    process_id: str
    equipment_id: str

    initialized: bool = False

    confirmed_phase: Optional[str] = None

    last_occurred_at: Optional[datetime] = None
    last_observed_at: Optional[datetime] = None
    last_event_id: Optional[UUID] = None

    batch_id: Optional[str] = None

    pending_transition: Optional[PendingTransition] = None

    def __post_init__(self) -> None:
        require_non_empty(
            self.plant_id,
            "plant_id",
        )

        require_non_empty(
            self.process_id,
            "process_id",
        )

        require_non_empty(
            self.equipment_id,
            "equipment_id",
        )

        if (
            self.confirmed_phase is not None
            and not self.confirmed_phase.strip()
        ):
            raise RuntimeModelError(
                "confirmed_phase must not be empty when provided."
            )

        if self.last_occurred_at is not None:
            require_utc(
                self.last_occurred_at,
                "last_occurred_at",
            )

        if self.last_observed_at is not None:
            require_utc(
                self.last_observed_at,
                "last_observed_at",
            )

        if (
            self.last_occurred_at is not None
            and self.last_observed_at is not None
            and self.last_occurred_at > self.last_observed_at
        ):
            raise RuntimeModelError(
                "last_occurred_at must not be later "
                "than last_observed_at."
            )

        if self.last_event_id is not None:
            require_uuid_v7(
                self.last_event_id,
                "last_event_id",
            )

        if (
            self.batch_id is not None
            and not self.batch_id.strip()
        ):
            raise RuntimeModelError(
                "batch_id must not be empty when provided."
            )

        if not self.initialized:
            if self.confirmed_phase is not None:
                raise RuntimeModelError(
                    "confirmed_phase must be None when "
                    "initialized is False."
                )

            if self.last_event_id is not None:
                raise RuntimeModelError(
                    "last_event_id must be None when "
                    "initialized is False."
                )

        if self.pending_transition is not None:
            self._validate_pending_transition(
                self.pending_transition
            )

    @property
    def state_key(self) -> tuple[str, str]:
        """
        Logical runtime-state identity.

        Multi-plant-safe key:
            plant_id + equipment_id
        """

        return (
            self.plant_id,
            self.equipment_id,
        )

    @property
    def has_pending_transition(self) -> bool:
        """
        Whether an uncommitted transition currently exists.
        """

        return self.pending_transition is not None

    def accepts_observation(
        self,
        observation: Observation,
    ) -> bool:
        """
        Check whether an Observation belongs to this state.

        This checks identity/context only.
        It does not decide whether the observation creates an Event.
        """

        return (
            observation.plant_id == self.plant_id
            and observation.process_id == self.process_id
            and observation.equipment_id == self.equipment_id
        )

    def is_out_of_order(
        self,
        observation: Observation,
    ) -> bool:
        """
        Determine whether an observation belongs to an earlier
        accepted runtime point.

        No timestamp baseline means it cannot be classified
        as out of order yet.
        """

        if self.last_occurred_at is None:
            return False

        return (
            observation.occurred_at
            < self.last_occurred_at
        )

    def set_pending_transition(
        self,
        transition: PendingTransition,
    ) -> None:
        """
        Attach a newly detected transition.

        This method intentionally does NOT advance
        confirmed_phase.
        """

        if self.pending_transition is not None:
            raise RuntimeModelError(
                "A pending transition already exists."
            )

        self._validate_pending_transition(
            transition
        )

        self.pending_transition = transition

    def clear_pending_transition(self) -> None:
        """
        Clear pending delivery state.

        Normally called only after the corresponding Event
        has been successfully committed or explicitly abandoned
        by a future recovery policy.
        """

        self.pending_transition = None

    def commit_initial_observation(
        self,
        *,
        observation: Observation,
        event_id: UUID,
    ) -> None:
        """
        Establish the first confirmed Phase after the
        equipment.phase.observed Event has been successfully
        persisted.

        This must be called only after Event Store commit success.
        """

        if self.initialized:
            raise RuntimeModelError(
                "Runtime state is already initialized."
            )

        if not self.accepts_observation(observation):
            raise RuntimeModelError(
                "Observation does not belong to this runtime state."
            )

        if not observation.is_trusted:
            raise RuntimeModelError(
                "Only GOOD observations may initialize "
                "confirmed runtime state."
            )

        require_uuid_v7(
            event_id,
            "event_id",
        )

        self.confirmed_phase = observation.phase
        self.last_occurred_at = observation.occurred_at
        self.last_observed_at = observation.observed_at
        self.last_event_id = event_id
        self.batch_id = observation.batch_id

        self.initialized = True

    def commit_pending_transition(self) -> None:
        """
        Advance confirmed state after Event Store persistence
        has succeeded.

        Persist Event Before Advancing Confirmed State.
        """

        transition = self.pending_transition

        if transition is None:
            raise RuntimeModelError(
                "No pending transition exists."
            )

        self._validate_pending_transition(
            transition
        )

        self.confirmed_phase = transition.current_phase
        self.last_occurred_at = transition.occurred_at
        self.last_observed_at = transition.observed_at
        self.last_event_id = transition.event_id
        self.batch_id = transition.batch_id

        self.initialized = True
        self.pending_transition = None

    def record_same_phase_observation(
        self,
        observation: Observation,
    ) -> None:
        """
        Update observation metadata when the Equipment Phase
        has not changed.

        No Event is created and confirmed_phase is unchanged.
        """

        if not self.initialized:
            raise RuntimeModelError(
                "Runtime state is not initialized."
            )

        if not self.accepts_observation(observation):
            raise RuntimeModelError(
                "Observation does not belong to this runtime state."
            )

        if not observation.is_trusted:
            raise RuntimeModelError(
                "Only GOOD observations may update accepted "
                "runtime observation metadata."
            )

        if observation.phase != self.confirmed_phase:
            raise RuntimeModelError(
                "Observation phase differs from confirmed_phase."
            )

        if self.is_out_of_order(observation):
            raise RuntimeModelError(
                "Out-of-order observation cannot update "
                "runtime state."
            )

        self.last_observed_at = observation.observed_at

        if observation.occurred_at >= (
            self.last_occurred_at
            or observation.occurred_at
        ):
            self.last_occurred_at = observation.occurred_at

        self.batch_id = observation.batch_id

    def _validate_pending_transition(
        self,
        transition: PendingTransition,
    ) -> None:
        """
        Validate that a pending transition is consistent with
        this runtime-state instance.
        """

        if transition.plant_id != self.plant_id:
            raise RuntimeModelError(
                "Pending transition plant_id does not match "
                "runtime state."
            )

        if transition.process_id != self.process_id:
            raise RuntimeModelError(
                "Pending transition process_id does not match "
                "runtime state."
            )

        if transition.equipment_id != self.equipment_id:
            raise RuntimeModelError(
                "Pending transition equipment_id does not match "
                "runtime state."
            )

        if not self.initialized:
            raise RuntimeModelError(
                "A phase-change PendingTransition requires "
                "initialized runtime state."
            )

        if self.confirmed_phase is None:
            raise RuntimeModelError(
                "Initialized runtime state must have "
                "confirmed_phase before a phase transition."
            )

        if transition.previous_phase != self.confirmed_phase:
            raise RuntimeModelError(
                "Pending transition previous_phase must match "
                "confirmed_phase."
            )

        if (
            self.last_occurred_at is not None
            and transition.occurred_at < self.last_occurred_at
        ):
            raise RuntimeModelError(
                "Pending transition is older than the "
                "confirmed runtime timeline."
            )