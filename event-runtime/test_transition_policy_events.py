from __future__ import annotations

import copy
from pathlib import Path

import pytest

from validate_event import (
    load_json,
    validate_event,
    validate_schema_definition,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent

SCHEMA_PATH = (
    PROJECT_ROOT
    / "event-runtime"
    / "schemas"
    / "event_v2.schema.json"
)


EVENT_ID = (
    "019b1f68-7f00-7000-8000-000000000101"
)

CAUSATION_ID = (
    "019b1f68-7f00-7000-8000-000000000100"
)

OCCURRED_AT = "2026-12-15T00:00:00.000000Z"
OBSERVED_AT = "2026-12-15T00:00:00.100000Z"


@pytest.fixture(scope="module")
def schema() -> dict:
    loaded = load_json(
        SCHEMA_PATH
    )

    validate_schema_definition(
        loaded
    )

    return loaded


def validate(
    event: dict,
    schema: dict,
) -> tuple[list[str], list[str]]:
    return validate_event(
        event=event,
        schema=schema,
    )


def assert_valid(
    event: dict,
    schema: dict,
) -> None:
    schema_errors, business_errors = validate(
        event,
        schema,
    )

    assert schema_errors == []
    assert business_errors == []


def assert_invalid(
    event: dict,
    schema: dict,
) -> None:
    schema_errors, business_errors = validate(
        event,
        schema,
    )

    assert (
        schema_errors
        or business_errors
    ), (
        "Expected Event validation to fail, "
        "but no validation errors were returned."
    )


def build_base_event(
    *,
    event_type: str,
    payload: dict,
) -> dict:
    return {
        "eventId": EVENT_ID,
        "eventType": event_type,
        "eventVersion": "v2",
        "occurredAt": OCCURRED_AT,
        "observedAt": OBSERVED_AT,
        "plantId": "PLANT-001",
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                "EQ-101.OperatingPhase"
            ),
        },
        "correlationId": (
            "BATCH-20261215-000001"
        ),
        "causationId": CAUSATION_ID,
        "payload": payload,
    }


def build_transition_policy(
    *,
    decision: str,
    reason_code: str,
    explicit_rule: bool = True,
) -> dict:
    return {
        "policyId": "EPTP-STANDARD",
        "policyVersion": "1.0.0",
        "decision": decision,
        "reasonCode": reason_code,
        "detail": (
            "Transition Policy test decision."
        ),
        "explicitRule": explicit_rule,
    }


def build_changed_event(
    *,
    transition_policy: dict | None,
) -> dict:
    payload = {
        "processId": "PROC-101",
        "equipmentId": "EQ-101",
        "previousPhase": "INACTIVE",
        "currentPhase": "STARTING",
        "batchId": (
            "BATCH-20261215-000001"
        ),
        "reason": {
            "type": "NORMAL",
            "detail": (
                "Equipment Phase transition "
                "detected."
            ),
        },
    }

    if transition_policy is not None:
        payload["transitionPolicy"] = (
            transition_policy
        )

    return build_base_event(
        event_type="equipment.phase.changed",
        payload=payload,
    )


def build_rejected_event(
    *,
    transition_policy: dict,
) -> dict:
    return build_base_event(
        event_type=(
            "equipment.phase.transition.rejected"
        ),
        payload={
            "processId": "PROC-101",
            "equipmentId": "EQ-101",
            "confirmedPhase": "STOPPING",
            "observedPhase": "RAMPING",
            "batchId": (
                "BATCH-20261215-000001"
            ),
            "transitionPolicy": (
                transition_policy
            ),
        },
    )


def test_legacy_changed_event_without_policy_is_valid(
    schema: dict,
) -> None:
    """
    Existing committed Phase Changed Events predate Transition Policy
    provenance and must remain valid.
    """

    event = build_changed_event(
        transition_policy=None,
    )

    assert_valid(
        event,
        schema,
    )


def test_policy_aware_changed_allow_is_valid(
    schema: dict,
) -> None:
    event = build_changed_event(
        transition_policy=(
            build_transition_policy(
                decision="ALLOW",
                reason_code="NORMAL_START",
            )
        ),
    )

    assert_valid(
        event,
        schema,
    )


def test_policy_aware_changed_warn_is_valid(
    schema: dict,
) -> None:
    event = build_changed_event(
        transition_policy=(
            build_transition_policy(
                decision="WARN",
                reason_code=(
                    "PROCESS_READJUSTMENT"
                ),
            )
        ),
    )

    assert_valid(
        event,
        schema,
    )


def test_changed_event_deny_is_invalid(
    schema: dict,
) -> None:
    """
    A DENY decision must never be represented as a committed
    equipment.phase.changed Event.
    """

    event = build_changed_event(
        transition_policy=(
            build_transition_policy(
                decision="DENY",
                reason_code=(
                    "UNDEFINED_TRANSITION"
                ),
                explicit_rule=False,
            )
        ),
    )

    assert_invalid(
        event,
        schema,
    )


def test_rejected_event_deny_is_valid(
    schema: dict,
) -> None:
    event = build_rejected_event(
        transition_policy=(
            build_transition_policy(
                decision="DENY",
                reason_code=(
                    "UNDEFINED_TRANSITION"
                ),
                explicit_rule=False,
            )
        ),
    )

    assert_valid(
        event,
        schema,
    )


@pytest.mark.parametrize(
    "decision",
    [
        "ALLOW",
        "WARN",
    ],
)
def test_rejected_event_non_deny_is_invalid(
    schema: dict,
    decision: str,
) -> None:
    """
    A rejected Event must carry a DENY policy decision.
    """

    event = build_rejected_event(
        transition_policy=(
            build_transition_policy(
                decision=decision,
                reason_code="TEST_REASON",
            )
        ),
    )

    assert_invalid(
        event,
        schema,
    )


def test_rejected_event_requires_transition_policy(
    schema: dict,
) -> None:
    event = build_rejected_event(
        transition_policy=(
            build_transition_policy(
                decision="DENY",
                reason_code=(
                    "UNDEFINED_TRANSITION"
                ),
                explicit_rule=False,
            )
        ),
    )

    broken = copy.deepcopy(
        event
    )

    del broken["payload"][
        "transitionPolicy"
    ]

    assert_invalid(
        broken,
        schema,
    )