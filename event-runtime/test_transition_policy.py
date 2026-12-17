from __future__ import annotations

import json
from pathlib import Path

import pytest

from transition_policy import (
    SamePhaseEvaluationError,
    TransitionDecision,
    TransitionPolicyAssignmentError,
    TransitionPolicyEvaluator,
    compile_transition_policy_set,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent

POLICY_PATH = (
    PROJECT_ROOT
    / "config"
    / "equipment_phase_transition_policy.json"
)


def load_policy_document() -> dict:
    with POLICY_PATH.open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


@pytest.fixture
def evaluator() -> TransitionPolicyEvaluator:
    document = load_policy_document()

    policy_set = compile_transition_policy_set(
        document
    )

    return TransitionPolicyEvaluator(
        policy_set
    )


def test_standard_normal_start_is_allowed(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-101",
        previous_phase="INACTIVE",
        current_phase="STARTING",
    )

    assert result.decision is TransitionDecision.ALLOW
    assert result.policy_id == "EPTP-STANDARD"
    assert result.policy_version == "1.0.0"

    assert result.equipment_id == "EQ-101"
    assert result.previous_phase == "INACTIVE"
    assert result.current_phase == "STARTING"

    assert result.reason_code == "NORMAL_START"
    assert result.explicit_rule is True


def test_standard_stable_to_ramping_is_warn(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-101",
        previous_phase="STABLE",
        current_phase="RAMPING",
    )

    assert result.decision is TransitionDecision.WARN
    assert result.policy_id == "EPTP-STANDARD"

    assert (
        result.reason_code
        == "PROCESS_READJUSTMENT"
    )

    assert result.explicit_rule is True


def test_proc900_stable_to_ramping_is_allowed(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-801",
        previous_phase="STABLE",
        current_phase="RAMPING",
    )

    assert result.decision is TransitionDecision.ALLOW
    assert (
        result.policy_id
        == "EPTP-PROC900-CYCLIC"
    )

    assert (
        result.reason_code
        == "PROCESS_READJUSTMENT"
    )

    assert result.explicit_rule is True


def test_undefined_transition_is_denied(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-101",
        previous_phase="STOPPING",
        current_phase="RAMPING",
    )

    assert result.decision is TransitionDecision.DENY
    assert result.policy_id == "EPTP-STANDARD"

    assert (
        result.reason_code
        == "UNDEFINED_TRANSITION"
    )

    assert result.explicit_rule is False

    assert (
        "STOPPING -> RAMPING"
        in result.detail
    )


def test_unknown_phase_is_denied(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-101",
        previous_phase="STABLE",
        current_phase="CLEANING",
    )

    assert result.decision is TransitionDecision.DENY
    assert result.policy_id == "EPTP-STANDARD"

    assert result.reason_code == "UNKNOWN_PHASE"
    assert result.explicit_rule is False

    assert "CLEANING" in result.detail


def test_same_phase_must_not_reach_evaluator(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    with pytest.raises(
        SamePhaseEvaluationError
    ):
        evaluator.evaluate(
            equipment_id="EQ-101",
            previous_phase="STABLE",
            current_phase="STABLE",
        )


def test_unassigned_equipment_is_configuration_error(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    with pytest.raises(
        TransitionPolicyAssignmentError
    ):
        evaluator.evaluate(
            equipment_id="EQ-999",
            previous_phase="INACTIVE",
            current_phase="STARTING",
        )


def test_standard_and_proc900_can_decide_differently_for_same_transition(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    standard_result = evaluator.evaluate(
        equipment_id="EQ-101",
        previous_phase="STABLE",
        current_phase="RAMPING",
    )

    proc900_result = evaluator.evaluate(
        equipment_id="EQ-801",
        previous_phase="STABLE",
        current_phase="RAMPING",
    )

    assert (
        standard_result.decision
        is TransitionDecision.WARN
    )

    assert (
        proc900_result.decision
        is TransitionDecision.ALLOW
    )

    assert (
        standard_result.policy_id
        != proc900_result.policy_id
    )


def test_explicit_warn_transition_remains_committable_policy_decision(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-701",
        previous_phase="STARTING",
        current_phase="STOPPING",
    )

    assert result.decision is TransitionDecision.WARN
    assert result.policy_id == "EPTP-STANDARD"

    assert result.reason_code == "START_ABORTED"
    assert result.explicit_rule is True


def test_proc900_unknown_phase_is_denied(
    evaluator: TransitionPolicyEvaluator,
) -> None:
    result = evaluator.evaluate(
        equipment_id="EQ-801",
        previous_phase="STABLE",
        current_phase="INACTIVE",
    )

    assert result.decision is TransitionDecision.DENY

    assert (
        result.policy_id
        == "EPTP-PROC900-CYCLIC"
    )

    assert result.reason_code == "UNKNOWN_PHASE"
    assert result.explicit_rule is False