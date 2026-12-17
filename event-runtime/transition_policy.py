from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping


class TransitionPolicyError(Exception):
    """Base exception for Transition Policy runtime errors."""


class TransitionPolicyConfigurationError(
    TransitionPolicyError
):
    """
    Raised when a policy document cannot be compiled into a safe
    runtime representation.

    The offline validator should normally prevent these errors.
    Runtime compilation remains defensive so an invalid policy
    cannot silently weaken transition enforcement.
    """


class TransitionPolicyAssignmentError(
    TransitionPolicyError
):
    """
    Raised when an Equipment has no compiled policy assignment.

    For an ACTIVE Equipment this indicates a configuration error,
    not a normal DENY decision.
    """


class SamePhaseEvaluationError(
    TransitionPolicyError
):
    """
    Raised when evaluate() is called for a same-phase observation.

    Same-phase observations belong to the State Machine NO_EVENT
    gate and must not reach the Transition Policy Evaluator.
    """


class TransitionDecision(str, Enum):
    ALLOW = "ALLOW"
    WARN = "WARN"
    DENY = "DENY"


@dataclass(
    frozen=True,
    slots=True,
)
class TransitionRule:
    from_phase: str
    to_phase: str
    decision: TransitionDecision
    reason_code: str
    description: str | None = None


@dataclass(
    frozen=True,
    slots=True,
)
class CompiledTransitionPolicy:
    policy_id: str
    version: str
    allowed_phases: frozenset[str]
    transitions: Mapping[
        tuple[str, str],
        TransitionRule,
    ]


@dataclass(
    frozen=True,
    slots=True,
)
class TransitionPolicyDefaults:
    undefined_transition: TransitionDecision
    unknown_phase: TransitionDecision
    same_phase: str


@dataclass(
    frozen=True,
    slots=True,
)
class CompiledTransitionPolicySet:
    schema_version: str
    policy_set_id: str
    plant_id: str
    defaults: TransitionPolicyDefaults
    policies: Mapping[
        str,
        CompiledTransitionPolicy,
    ]
    assignments: Mapping[str, str]


@dataclass(
    frozen=True,
    slots=True,
)
class TransitionPolicyResult:
    decision: TransitionDecision

    policy_id: str
    policy_version: str

    equipment_id: str
    previous_phase: str
    current_phase: str

    reason_code: str
    detail: str

    explicit_rule: bool


def _require_nonempty_string(
    value: Any,
    *,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise TransitionPolicyConfigurationError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise TransitionPolicyConfigurationError(
            f"{field_name} must not be empty."
        )

    return normalized


def _compile_decision(
    value: Any,
    *,
    field_name: str,
) -> TransitionDecision:
    normalized = _require_nonempty_string(
        value,
        field_name=field_name,
    )

    try:
        return TransitionDecision(
            normalized
        )

    except ValueError as error:
        raise TransitionPolicyConfigurationError(
            f"{field_name} has unsupported decision "
            f"{normalized!r}."
        ) from error


def _compile_defaults(
    document: Mapping[str, Any],
) -> TransitionPolicyDefaults:
    defaults = document.get("defaults")

    if not isinstance(defaults, Mapping):
        raise TransitionPolicyConfigurationError(
            "defaults must be an object."
        )

    undefined_transition = _compile_decision(
        defaults.get(
            "undefined_transition"
        ),
        field_name=(
            "defaults.undefined_transition"
        ),
    )

    unknown_phase = _compile_decision(
        defaults.get(
            "unknown_phase"
        ),
        field_name="defaults.unknown_phase",
    )

    same_phase = _require_nonempty_string(
        defaults.get("same_phase"),
        field_name="defaults.same_phase",
    )

    if same_phase != "NO_EVENT":
        raise TransitionPolicyConfigurationError(
            "defaults.same_phase must be "
            "'NO_EVENT'."
        )

    return TransitionPolicyDefaults(
        undefined_transition=(
            undefined_transition
        ),
        unknown_phase=unknown_phase,
        same_phase=same_phase,
    )


def _compile_transition_rule(
    *,
    policy_id: str,
    transition_index: int,
    document: Mapping[str, Any],
) -> TransitionRule:
    prefix = (
        f"policies[{policy_id}]."
        f"transitions[{transition_index}]"
    )

    from_phase = _require_nonempty_string(
        document.get("from"),
        field_name=f"{prefix}.from",
    )

    to_phase = _require_nonempty_string(
        document.get("to"),
        field_name=f"{prefix}.to",
    )

    if from_phase == to_phase:
        raise TransitionPolicyConfigurationError(
            f"{prefix} defines a same-phase "
            f"transition: {from_phase} -> {to_phase}"
        )

    decision = _compile_decision(
        document.get("decision"),
        field_name=f"{prefix}.decision",
    )

    reason_code = _require_nonempty_string(
        document.get("reason_code"),
        field_name=f"{prefix}.reason_code",
    )

    raw_description = document.get(
        "description"
    )

    description: str | None

    if raw_description is None:
        description = None
    else:
        description = (
            _require_nonempty_string(
                raw_description,
                field_name=(
                    f"{prefix}.description"
                ),
            )
        )

    return TransitionRule(
        from_phase=from_phase,
        to_phase=to_phase,
        decision=decision,
        reason_code=reason_code,
        description=description,
    )


def _compile_policy(
    *,
    policy_index: int,
    document: Mapping[str, Any],
) -> CompiledTransitionPolicy:
    policy_id = _require_nonempty_string(
        document.get("policy_id"),
        field_name=(
            f"policies[{policy_index}].policy_id"
        ),
    )

    version = _require_nonempty_string(
        document.get("version"),
        field_name=(
            f"policies[{policy_index}].version"
        ),
    )

    raw_allowed_phases = document.get(
        "allowed_phases"
    )

    if not isinstance(
        raw_allowed_phases,
        list,
    ):
        raise TransitionPolicyConfigurationError(
            f"Policy {policy_id}: "
            "allowed_phases must be an array."
        )

    allowed_phases: set[str] = set()

    for phase_index, raw_phase in enumerate(
        raw_allowed_phases
    ):
        phase = _require_nonempty_string(
            raw_phase,
            field_name=(
                f"Policy {policy_id} "
                f"allowed_phases[{phase_index}]"
            ),
        )

        if phase in allowed_phases:
            raise TransitionPolicyConfigurationError(
                f"Policy {policy_id}: "
                "duplicate allowed phase "
                f"{phase!r}."
            )

        allowed_phases.add(phase)

    if not allowed_phases:
        raise TransitionPolicyConfigurationError(
            f"Policy {policy_id}: "
            "allowed_phases must not be empty."
        )

    raw_transitions = document.get(
        "transitions"
    )

    if not isinstance(
        raw_transitions,
        list,
    ):
        raise TransitionPolicyConfigurationError(
            f"Policy {policy_id}: "
            "transitions must be an array."
        )

    transition_map: dict[
        tuple[str, str],
        TransitionRule,
    ] = {}

    for transition_index, raw_transition in enumerate(
        raw_transitions
    ):
        if not isinstance(
            raw_transition,
            Mapping,
        ):
            raise TransitionPolicyConfigurationError(
                f"Policy {policy_id}: "
                f"transition[{transition_index}] "
                "must be an object."
            )

        rule = _compile_transition_rule(
            policy_id=policy_id,
            transition_index=transition_index,
            document=raw_transition,
        )

        if (
            rule.from_phase
            not in allowed_phases
        ):
            raise TransitionPolicyConfigurationError(
                f"Policy {policy_id}: "
                f"transition "
                f"{rule.from_phase} -> "
                f"{rule.to_phase} "
                "references a from phase not "
                "present in allowed_phases."
            )

        if (
            rule.to_phase
            not in allowed_phases
        ):
            raise TransitionPolicyConfigurationError(
                f"Policy {policy_id}: "
                f"transition "
                f"{rule.from_phase} -> "
                f"{rule.to_phase} "
                "references a to phase not "
                "present in allowed_phases."
            )

        key = (
            rule.from_phase,
            rule.to_phase,
        )

        if key in transition_map:
            raise TransitionPolicyConfigurationError(
                f"Policy {policy_id}: "
                "duplicate transition "
                f"{rule.from_phase} -> "
                f"{rule.to_phase}."
            )

        transition_map[key] = rule

    return CompiledTransitionPolicy(
        policy_id=policy_id,
        version=version,
        allowed_phases=frozenset(
            allowed_phases
        ),
        transitions=MappingProxyType(
            transition_map
        ),
    )


def _compile_policies(
    document: Mapping[str, Any],
) -> Mapping[
    str,
    CompiledTransitionPolicy,
]:
    raw_policies = document.get("policies")

    if not isinstance(
        raw_policies,
        list,
    ):
        raise TransitionPolicyConfigurationError(
            "policies must be an array."
        )

    if not raw_policies:
        raise TransitionPolicyConfigurationError(
            "policies must not be empty."
        )

    policies: dict[
        str,
        CompiledTransitionPolicy,
    ] = {}

    for policy_index, raw_policy in enumerate(
        raw_policies
    ):
        if not isinstance(
            raw_policy,
            Mapping,
        ):
            raise TransitionPolicyConfigurationError(
                f"policies[{policy_index}] "
                "must be an object."
            )

        policy = _compile_policy(
            policy_index=policy_index,
            document=raw_policy,
        )

        if policy.policy_id in policies:
            raise TransitionPolicyConfigurationError(
                "Duplicate policy_id: "
                f"{policy.policy_id}"
            )

        policies[policy.policy_id] = (
            policy
        )

    return MappingProxyType(policies)


def _compile_assignments(
    *,
    document: Mapping[str, Any],
    policies: Mapping[
        str,
        CompiledTransitionPolicy,
    ],
) -> Mapping[str, str]:
    raw_assignments = document.get(
        "assignments"
    )

    if not isinstance(
        raw_assignments,
        list,
    ):
        raise TransitionPolicyConfigurationError(
            "assignments must be an array."
        )

    assignments: dict[str, str] = {}

    for assignment_index, raw_assignment in enumerate(
        raw_assignments
    ):
        if not isinstance(
            raw_assignment,
            Mapping,
        ):
            raise TransitionPolicyConfigurationError(
                f"assignments[{assignment_index}] "
                "must be an object."
            )

        equipment_id = (
            _require_nonempty_string(
                raw_assignment.get(
                    "equipment_id"
                ),
                field_name=(
                    f"assignments["
                    f"{assignment_index}"
                    f"].equipment_id"
                ),
            )
        )

        policy_id = (
            _require_nonempty_string(
                raw_assignment.get(
                    "policy_id"
                ),
                field_name=(
                    f"assignments["
                    f"{assignment_index}"
                    f"].policy_id"
                ),
            )
        )

        if equipment_id in assignments:
            raise TransitionPolicyConfigurationError(
                "Duplicate Equipment "
                "assignment: "
                f"{equipment_id}"
            )

        if policy_id not in policies:
            raise TransitionPolicyConfigurationError(
                f"Equipment {equipment_id} "
                "references unknown policy "
                f"{policy_id!r}."
            )

        assignments[equipment_id] = (
            policy_id
        )

    return MappingProxyType(
        assignments
    )


def compile_transition_policy_set(
    document: Mapping[str, Any],
) -> CompiledTransitionPolicySet:
    """
    Compile an already validated Transition Policy document into
    an immutable runtime representation.

    This function intentionally does not read files, validate JSON
    Schema, or inspect the Plant Registry.  Those responsibilities
    belong to configuration loading and semantic validation.

    Defensive checks remain here so malformed runtime configuration
    cannot silently weaken policy enforcement.
    """
    if not isinstance(document, Mapping):
        raise TransitionPolicyConfigurationError(
            "Transition Policy document "
            "must be an object."
        )

    schema_version = (
        _require_nonempty_string(
            document.get(
                "schema_version"
            ),
            field_name="schema_version",
        )
    )

    policy_set_id = (
        _require_nonempty_string(
            document.get(
                "policy_set_id"
            ),
            field_name="policy_set_id",
        )
    )

    plant_id = _require_nonempty_string(
        document.get("plant_id"),
        field_name="plant_id",
    )

    defaults = _compile_defaults(
        document
    )

    policies = _compile_policies(
        document
    )

    assignments = _compile_assignments(
        document=document,
        policies=policies,
    )

    return CompiledTransitionPolicySet(
        schema_version=schema_version,
        policy_set_id=policy_set_id,
        plant_id=plant_id,
        defaults=defaults,
        policies=policies,
        assignments=assignments,
    )


class TransitionPolicyEvaluator:
    """
    Pure Equipment Phase transition policy evaluator.

    The evaluator owns no runtime state and performs no I/O.

    It does not:
      - evaluate Observation quality,
      - evaluate observation ordering,
      - persist Events,
      - mutate confirmed Phase state,
      - perform Recovery,
      - read Plant Registry data.

    The Equipment Phase State Machine must perform the Quality,
    Ordering, and Same-Phase gates before calling evaluate().
    """

    def __init__(
        self,
        policy_set: CompiledTransitionPolicySet,
    ) -> None:
        if not isinstance(
            policy_set,
            CompiledTransitionPolicySet,
        ):
            raise TypeError(
                "policy_set must be "
                "CompiledTransitionPolicySet."
            )

        self._policy_set = policy_set

    @property
    def policy_set_id(self) -> str:
        return self._policy_set.policy_set_id

    @property
    def plant_id(self) -> str:
        return self._policy_set.plant_id

    def assigned_policy_id(
        self,
        equipment_id: str,
    ) -> str:
        normalized_equipment_id = (
            _require_nonempty_string(
                equipment_id,
                field_name="equipment_id",
            )
        )

        policy_id = (
            self._policy_set.assignments.get(
                normalized_equipment_id
            )
        )

        if policy_id is None:
            raise TransitionPolicyAssignmentError(
                "No Transition Policy "
                "assignment exists for Equipment "
                f"{normalized_equipment_id}."
            )

        return policy_id

    def assigned_policy(
        self,
        equipment_id: str,
    ) -> CompiledTransitionPolicy:
        policy_id = self.assigned_policy_id(
            equipment_id
        )

        policy = self._policy_set.policies.get(
            policy_id
        )

        if policy is None:
            raise TransitionPolicyConfigurationError(
                "Compiled assignment references "
                "missing policy "
                f"{policy_id!r}."
            )

        return policy

    def evaluate(
        self,
        *,
        equipment_id: str,
        previous_phase: str,
        current_phase: str,
    ) -> TransitionPolicyResult:
        normalized_equipment_id = (
            _require_nonempty_string(
                equipment_id,
                field_name="equipment_id",
            )
        )

        normalized_previous_phase = (
            _require_nonempty_string(
                previous_phase,
                field_name="previous_phase",
            )
        )

        normalized_current_phase = (
            _require_nonempty_string(
                current_phase,
                field_name="current_phase",
            )
        )

        if (
            normalized_previous_phase
            == normalized_current_phase
        ):
            raise SamePhaseEvaluationError(
                "TransitionPolicyEvaluator "
                "must not evaluate same-phase "
                "observations: "
                f"{normalized_previous_phase} "
                "-> "
                f"{normalized_current_phase}"
            )

        policy = self.assigned_policy(
            normalized_equipment_id
        )

        unknown_phases = tuple(
            phase
            for phase in (
                normalized_previous_phase,
                normalized_current_phase,
            )
            if phase not in (
                policy.allowed_phases
            )
        )

        if unknown_phases:
            distinct_unknown_phases = tuple(
                dict.fromkeys(
                    unknown_phases
                )
            )

            unknown_text = ", ".join(
                distinct_unknown_phases
            )

            decision = (
                self._policy_set
                .defaults
                .unknown_phase
            )

            return TransitionPolicyResult(
                decision=decision,
                policy_id=policy.policy_id,
                policy_version=policy.version,
                equipment_id=(
                    normalized_equipment_id
                ),
                previous_phase=(
                    normalized_previous_phase
                ),
                current_phase=(
                    normalized_current_phase
                ),
                reason_code="UNKNOWN_PHASE",
                detail=(
                    "Transition contains phase "
                    "not declared by policy "
                    f"{policy.policy_id}: "
                    f"{unknown_text}"
                ),
                explicit_rule=False,
            )

        transition_key = (
            normalized_previous_phase,
            normalized_current_phase,
        )

        rule = policy.transitions.get(
            transition_key
        )

        if rule is not None:
            if rule.description is None:
                detail = (
                    "Explicit Transition Policy "
                    "rule matched."
                )
            else:
                detail = rule.description

            return TransitionPolicyResult(
                decision=rule.decision,
                policy_id=policy.policy_id,
                policy_version=policy.version,
                equipment_id=(
                    normalized_equipment_id
                ),
                previous_phase=(
                    normalized_previous_phase
                ),
                current_phase=(
                    normalized_current_phase
                ),
                reason_code=rule.reason_code,
                detail=detail,
                explicit_rule=True,
            )

        decision = (
            self._policy_set
            .defaults
            .undefined_transition
        )

        return TransitionPolicyResult(
            decision=decision,
            policy_id=policy.policy_id,
            policy_version=policy.version,
            equipment_id=(
                normalized_equipment_id
            ),
            previous_phase=(
                normalized_previous_phase
            ),
            current_phase=(
                normalized_current_phase
            ),
            reason_code="UNDEFINED_TRANSITION",
            detail=(
                "No explicit Transition Policy "
                "rule exists for "
                f"{normalized_previous_phase} "
                "-> "
                f"{normalized_current_phase} "
                f"under policy "
                f"{policy.policy_id}."
            ),
            explicit_rule=False,
        )