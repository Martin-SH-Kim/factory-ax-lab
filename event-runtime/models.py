"""
Factory AX Lab V2
Event Runtime Data Models

Runtime models
--------------
1. Observation
2. TransitionPolicySnapshot
3. PendingTransition
4. PendingRejectedTransition
5. EquipmentPhaseRuntimeState

Architecture principles
-----------------------
- Persist Fact, Rebuild State.
- Persist Event Before Advancing Confirmed State.
- Event Store is the System of Record for committed event history.
- Runtime state is reconstructable working state.
- Transition Policy decisions are frozen before Event Store delivery.
- A rejected transition never advances confirmed runtime state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EVENT_VERSION = "v2"

EVENT_TYPE_PHASE_CHANGED = "equipment.phase.changed"

EVENT_TYPE_PHASE_TRANSITION_REJECTED = (
    "equipment.phase.transition.rejected"
)

POLICY_DECISION_ALLOW = "ALLOW"
POLICY_DECISION_WARN = "WARN"
POLICY_DECISION_DENY = "DENY"

COMMITTABLE_POLICY_DECISIONS = frozenset(
    {
        POLICY_DECISION_ALLOW,
        POLICY_DECISION_WARN,
    }
)

SUPPORTED_POLICY_DECISIONS = frozenset(
    {
        POLICY_DECISION_ALLOW,
        POLICY_DECISION_WARN,
        POLICY_DECISION_DENY,
    }
)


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


def require_optional_non_empty(
    value: Optional[str],
    field_name: str,
) -> None:
    """
    Validate an optional non-empty string.
    """

    if value is None:
        return

    require_non_empty(
        value,
        field_name,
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

    if (
        offset is None
        or offset.total_seconds() != 0
    ):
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


def require_source_type(
    value: SourceType,
    field_name: str,
) -> None:
    """
    Ensure a runtime source type is a SourceType member.
    """

    if not isinstance(value, SourceType):
        raise RuntimeModelError(
            f"{field_name} must be a SourceType."
        )


def require_observation_quality(
    value: ObservationQuality,
    field_name: str,
) -> None:
    """
    Ensure an observation quality is an ObservationQuality member.
    """

    if not isinstance(
        value,
        ObservationQuality,
    ):
        raise RuntimeModelError(
            f"{field_name} must be an ObservationQuality."
        )


def validate_observation_timestamps(
    *,
    occurred_at: datetime,
    observed_at: datetime,
) -> None:
    """
    Validate the shared Observation/Event timestamp invariant.
    """

    require_utc(
        occurred_at,
        "occurred_at",
    )

    require_utc(
        observed_at,
        "observed_at",
    )

    if occurred_at > observed_at:
        raise RuntimeModelError(
            "occurred_at must not be later than observed_at."
        )


# ---------------------------------------------------------------------------
# Observation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Observation:
    """
    Runtime evidence observed from a source.

    An Observation is input to the Phase State Machine.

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

        require_observation_quality(
            self.quality,
            "quality",
        )

        require_source_type(
            self.source_type,
            "source_type",
        )

        validate_observation_timestamps(
            occurred_at=self.occurred_at,
            observed_at=self.observed_at,
        )

        require_optional_non_empty(
            self.batch_id,
            "batch_id",
        )

    @property
    def is_trusted(self) -> bool:
        """
        Whether this observation is allowed to participate
        in confirmed Phase-state transitions.
        """

        return (
            self.quality
            == ObservationQuality.GOOD
        )


# ---------------------------------------------------------------------------
# Transition Policy snapshot
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TransitionPolicySnapshot:
    """
    Immutable Transition Policy decision captured at detection time.

    The snapshot is retained with pending delivery state so Event Store
    retries do not re-evaluate the same Observation against a different
    policy configuration.

    This model intentionally stores the decision as a string instead of
    importing TransitionDecision from transition_policy.py. This keeps
    runtime data models independent from the policy evaluator module.
    """

    policy_id: str
    policy_version: str
    decision: str

    reason_code: str
    detail: str

    explicit_rule: bool

    def __post_init__(self) -> None:
        require_non_empty(
            self.policy_id,
            "policy_id",
        )

        require_non_empty(
            self.policy_version,
            "policy_version",
        )

        require_non_empty(
            self.decision,
            "decision",
        )

        require_non_empty(
            self.reason_code,
            "reason_code",
        )

        require_non_empty(
            self.detail,
            "detail",
        )

        if (
            self.decision
            not in SUPPORTED_POLICY_DECISIONS
        ):
            raise RuntimeModelError(
                "decision must be one of "
                f"{sorted(SUPPORTED_POLICY_DECISIONS)}."
            )

        if not isinstance(
            self.explicit_rule,
            bool,
        ):
            raise RuntimeModelError(
                "explicit_rule must be a bool."
            )

    @property
    def permits_state_advance(self) -> bool:
        """
        Whether the decision permits a Phase Changed Event and,
        after successful persistence, confirmed-state advancement.
        """

        return (
            self.decision
            in COMMITTABLE_POLICY_DECISIONS
        )

    @property
    def is_rejected(self) -> bool:
        """
        Whether the policy rejected the transition.
        """

        return (
            self.decision
            == POLICY_DECISION_DENY
        )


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

    transition_policy is optional for backward compatibility with
    legacy tests and transition Events created before Policy
    integration. New policy-aware live transitions should supply it.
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

    event_type: str = EVENT_TYPE_PHASE_CHANGED
    event_version: str = EVENT_VERSION

    batch_id: Optional[str] = None
    correlation_id: Optional[str] = None
    causation_id: Optional[UUID] = None

    reason_type: Optional[str] = None
    reason_detail: Optional[str] = None

    transition_policy: Optional[
        TransitionPolicySnapshot
    ] = None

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

        require_source_type(
            self.source_type,
            "source_type",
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

        validate_observation_timestamps(
            occurred_at=self.occurred_at,
            observed_at=self.observed_at,
        )

        if (
            self.previous_phase
            == self.current_phase
        ):
            raise RuntimeModelError(
                "previous_phase and current_phase "
                "must be different."
            )

        if (
            self.event_type
            != EVENT_TYPE_PHASE_CHANGED
        ):
            raise RuntimeModelError(
                "PendingTransition event_type must be "
                f"{EVENT_TYPE_PHASE_CHANGED!r}."
            )

        if self.event_version != EVENT_VERSION:
            raise RuntimeModelError(
                "PendingTransition event_version must be "
                f"{EVENT_VERSION!r}."
            )

        require_optional_non_empty(
            self.batch_id,
            "batch_id",
        )

        require_optional_non_empty(
            self.correlation_id,
            "correlation_id",
        )

        if self.causation_id is not None:
            require_uuid_v7(
                self.causation_id,
                "causation_id",
            )

            if (
                self.causation_id
                == self.event_id
            ):
                raise RuntimeModelError(
                    "causation_id cannot reference "
                    "the event itself."
                )

        require_optional_non_empty(
            self.reason_type,
            "reason_type",
        )

        require_optional_non_empty(
            self.reason_detail,
            "reason_detail",
        )

        if (
            self.transition_policy
            is not None
        ):
            if not isinstance(
                self.transition_policy,
                TransitionPolicySnapshot,
            ):
                raise RuntimeModelError(
                    "transition_policy must be a "
                    "TransitionPolicySnapshot when provided."
                )

            if not (
                self.transition_policy
                .permits_state_advance
            ):
                raise RuntimeModelError(
                    "PendingTransition requires an "
                    "ALLOW or WARN policy decision. "
                    "DENY must use "
                    "PendingRejectedTransition."
                )


# ---------------------------------------------------------------------------
# PendingRejectedTransition
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PendingRejectedTransition:
    """
    Policy-rejected Equipment Phase Observation awaiting durable
    Event Store persistence.

    A rejected transition is delivery state only. It never advances
    confirmed runtime state and must never be attached to
    EquipmentPhaseRuntimeState.pending_transition.

    The event ID and Policy snapshot are created once and retained
    across Event Store retries.
    """

    event_id: UUID

    plant_id: str
    process_id: str
    equipment_id: str

    confirmed_phase: str
    observed_phase: str

    occurred_at: datetime
    observed_at: datetime

    source_type: SourceType
    source_id: str

    transition_policy: TransitionPolicySnapshot

    event_type: str = (
        EVENT_TYPE_PHASE_TRANSITION_REJECTED
    )
    event_version: str = EVENT_VERSION

    batch_id: Optional[str] = None
    correlation_id: Optional[str] = None
    causation_id: Optional[UUID] = None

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
            self.confirmed_phase,
            "confirmed_phase",
        )

        require_non_empty(
            self.observed_phase,
            "observed_phase",
        )

        if (
            self.confirmed_phase
            == self.observed_phase
        ):
            raise RuntimeModelError(
                "confirmed_phase and observed_phase "
                "must be different for a rejected transition."
            )

        validate_observation_timestamps(
            occurred_at=self.occurred_at,
            observed_at=self.observed_at,
        )

        require_source_type(
            self.source_type,
            "source_type",
        )

        require_non_empty(
            self.source_id,
            "source_id",
        )

        if not isinstance(
            self.transition_policy,
            TransitionPolicySnapshot,
        ):
            raise RuntimeModelError(
                "transition_policy must be a "
                "TransitionPolicySnapshot."
            )

        if not (
            self.transition_policy.is_rejected
        ):
            raise RuntimeModelError(
                "PendingRejectedTransition requires "
                "a DENY policy decision."
            )

        require_non_empty(
            self.event_type,
            "event_type",
        )

        if (
            self.event_type
            != EVENT_TYPE_PHASE_TRANSITION_REJECTED
        ):
            raise RuntimeModelError(
                "PendingRejectedTransition event_type "
                "must be "
                f"{EVENT_TYPE_PHASE_TRANSITION_REJECTED!r}."
            )

        require_non_empty(
            self.event_version,
            "event_version",
        )

        if self.event_version != EVENT_VERSION:
            raise RuntimeModelError(
                "PendingRejectedTransition event_version "
                f"must be {EVENT_VERSION!r}."
            )

        require_optional_non_empty(
            self.batch_id,
            "batch_id",
        )

        require_optional_non_empty(
            self.correlation_id,
            "correlation_id",
        )

        if self.causation_id is not None:
            require_uuid_v7(
                self.causation_id,
                "causation_id",
            )

            if (
                self.causation_id
                == self.event_id
            ):
                raise RuntimeModelError(
                    "causation_id cannot reference "
                    "the rejected event itself."
                )


# ---------------------------------------------------------------------------
# EquipmentPhaseRuntimeState
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class EquipmentPhaseRuntimeState:
    """
    Reconstructable Equipment Phase working state.

    confirmed_phase represents the accepted runtime baseline.

    pending_transition represents an ALLOW or WARN transition that
    has been detected but has not yet been durably committed.

    Policy-rejected delivery state does not belong to this model
    because it can never advance confirmed runtime state.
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

    pending_transition: Optional[
        PendingTransition
    ] = None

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

        require_optional_non_empty(
            self.confirmed_phase,
            "confirmed_phase",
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
            and self.last_occurred_at
            > self.last_observed_at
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

        require_optional_non_empty(
            self.batch_id,
            "batch_id",
        )

        if not isinstance(
            self.initialized,
            bool,
        ):
            raise RuntimeModelError(
                "initialized must be a bool."
            )

        if not self.initialized:
            if self.confirmed_phase is not None:
                raise RuntimeModelError(
                    "confirmed_phase must be None when "
                    "initialized is False."
                )

            if self.last_occurred_at is not None:
                raise RuntimeModelError(
                    "last_occurred_at must be None when "
                    "initialized is False."
                )

            if self.last_observed_at is not None:
                raise RuntimeModelError(
                    "last_observed_at must be None when "
                    "initialized is False."
                )

            if self.last_event_id is not None:
                raise RuntimeModelError(
                    "last_event_id must be None when "
                    "initialized is False."
                )

            if self.batch_id is not None:
                raise RuntimeModelError(
                    "batch_id must be None when "
                    "initialized is False."
                )

        if self.initialized:
            if self.confirmed_phase is None:
                raise RuntimeModelError(
                    "confirmed_phase is required when "
                    "initialized is True."
                )

            if self.last_occurred_at is None:
                raise RuntimeModelError(
                    "last_occurred_at is required when "
                    "initialized is True."
                )

            if self.last_observed_at is None:
                raise RuntimeModelError(
                    "last_observed_at is required when "
                    "initialized is True."
                )

            if self.last_event_id is None:
                raise RuntimeModelError(
                    "last_event_id is required when "
                    "initialized is True."
                )

        if self.pending_transition is not None:
            if not isinstance(
                self.pending_transition,
                PendingTransition,
            ):
                raise RuntimeModelError(
                    "pending_transition must be a "
                    "PendingTransition when provided."
                )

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
        Whether an uncommitted state-advancing transition exists.
        """

        return (
            self.pending_transition
            is not None
        )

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
            observation.plant_id
            == self.plant_id
            and observation.process_id
            == self.process_id
            and observation.equipment_id
            == self.equipment_id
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
        Attach a newly detected state-advancing transition.

        This method intentionally does NOT advance
        confirmed_phase.
        """

        if not isinstance(
            transition,
            PendingTransition,
        ):
            raise RuntimeModelError(
                "transition must be a PendingTransition."
            )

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

        Normally called only after the corresponding Event has been
        successfully committed or explicitly abandoned because a
        generated Event failed validation.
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

        if self.pending_transition is not None:
            raise RuntimeModelError(
                "Initial observation cannot be committed "
                "while a pending transition exists."
            )

        if not self.accepts_observation(
            observation
        ):
            raise RuntimeModelError(
                "Observation does not belong to this "
                "runtime state."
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

        self.confirmed_phase = (
            observation.phase
        )

        self.last_occurred_at = (
            observation.occurred_at
        )

        self.last_observed_at = (
            observation.observed_at
        )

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

        self.confirmed_phase = (
            transition.current_phase
        )

        self.last_occurred_at = (
            transition.occurred_at
        )

        self.last_observed_at = (
            transition.observed_at
        )

        self.last_event_id = (
            transition.event_id
        )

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

        if self.pending_transition is not None:
            raise RuntimeModelError(
                "Same-phase metadata cannot be updated "
                "while a pending transition exists."
            )

        if not self.accepts_observation(
            observation
        ):
            raise RuntimeModelError(
                "Observation does not belong to this "
                "runtime state."
            )

        if not observation.is_trusted:
            raise RuntimeModelError(
                "Only GOOD observations may update accepted "
                "runtime observation metadata."
            )

        if (
            observation.phase
            != self.confirmed_phase
        ):
            raise RuntimeModelError(
                "Observation phase differs from "
                "confirmed_phase."
            )

        if self.is_out_of_order(
            observation
        ):
            raise RuntimeModelError(
                "Out-of-order observation cannot update "
                "runtime state."
            )

        self.last_observed_at = (
            observation.observed_at
        )

        if (
            self.last_occurred_at is None
            or observation.occurred_at
            >= self.last_occurred_at
        ):
            self.last_occurred_at = (
                observation.occurred_at
            )

        self.batch_id = observation.batch_id

    def _validate_pending_transition(
        self,
        transition: PendingTransition,
    ) -> None:
        """
        Validate that a state-advancing pending transition is
        consistent with this runtime-state instance.
        """

        if (
            transition.plant_id
            != self.plant_id
        ):
            raise RuntimeModelError(
                "Pending transition plant_id does not "
                "match runtime state."
            )

        if (
            transition.process_id
            != self.process_id
        ):
            raise RuntimeModelError(
                "Pending transition process_id does not "
                "match runtime state."
            )

        if (
            transition.equipment_id
            != self.equipment_id
        ):
            raise RuntimeModelError(
                "Pending transition equipment_id does not "
                "match runtime state."
            )

        if not self.initialized:
            raise RuntimeModelError(
                "A phase-change PendingTransition requires "
                "initialized runtime state."
            )

        if self.confirmed_phase is None:
            raise RuntimeModelError(
                "Initialized runtime state must have "
                "confirmed_phase before a Phase transition."
            )

        if (
            transition.previous_phase
            != self.confirmed_phase
        ):
            raise RuntimeModelError(
                "Pending transition previous_phase must "
                "match confirmed_phase."
            )

        if (
            self.last_occurred_at is not None
            and transition.occurred_at
            < self.last_occurred_at
        ):
            raise RuntimeModelError(
                "Pending transition is older than the "
                "confirmed runtime timeline."
            )

        if (
            transition.transition_policy
            is not None
            and not (
                transition.transition_policy
                .permits_state_advance
            )
        ):
            raise RuntimeModelError(
                "Runtime state cannot attach a transition "
                "whose Policy decision is DENY."
            )