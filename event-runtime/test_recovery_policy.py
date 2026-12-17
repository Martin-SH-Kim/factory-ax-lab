from __future__ import annotations

import sys
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(
        0,
        str(EVENT_RUNTIME_DIR),
    )


from recovery_policy import (
    RecoveryDecision,
    RecoveryPolicyValidator,
    RecoveryReason,
    filter_events_for_recovery,
    format_recovery_policy_summary,
)


# ============================================================================
# Test helpers
# ============================================================================


def assert_equal(
    actual,
    expected,
    message: str,
) -> None:
    if actual != expected:
        raise AssertionError(
            f"{message}\n"
            f"EXPECTED = {expected!r}\n"
            f"ACTUAL   = {actual!r}"
        )

    print(
        f"[PASS] {message}"
    )


def build_registry(
    equipment_items: list[dict],
) -> dict:
    return {
        "plant": {
            "plant_id": "PLANT-001",
        },
        "equipment": equipment_items,
    }


def build_equipment(
    *,
    equipment_id: str,
    process_id: str,
    status: str = "ACTIVE",
) -> dict:
    return {
        "equipment_id": equipment_id,
        "process_id": process_id,
        "status": status,
    }


def build_event(
    *,
    plant_id: str = "PLANT-001",
    process_id: str = "PROC-101",
    equipment_id: str = "EQ-101",
    current_phase: str = "HEATING",
    event_version: str = "v2",
    event_type: str = "equipment.phase.observed",
    event_id: str = (
        "019b1f68-7f00-7000-8000-000000000001"
    ),
) -> dict:
    return {
        "eventId": event_id,
        "eventType": event_type,
        "eventVersion": event_version,
        "occurredAt": (
            "2026-12-14T00:00:00.000000Z"
        ),
        "observedAt": (
            "2026-12-14T00:00:00.100000Z"
        ),
        "plantId": plant_id,
        "source": {
            "type": "OPCUA",
            "id": (
                "ns=2;s=EquipmentContext."
                f"{equipment_id}.OperatingPhase"
            ),
        },
        "correlationId": "BATCH-POLICY-TEST-001",
        "causationId": None,
        "payload": {
            "processId": process_id,
            "equipmentId": equipment_id,
            "currentPhase": current_phase,
            "batchId": "BATCH-POLICY-TEST-001",
        },
    }


def one_result(
    report,
    equipment_id: str,
):
    matches = [
        result
        for result in report.results
        if result.equipment_id == equipment_id
    ]

    if len(matches) != 1:
        raise AssertionError(
            f"Expected exactly one result for "
            f"{equipment_id}, found {len(matches)}."
        )

    return matches[0]


# ============================================================================
# TEST 1
# Normal ACTIVE Equipment + matching history -> RESTORE
# ============================================================================


def test_restore() -> None:
    print()
    print(
        "--- TEST 1: RESTORE ---"
    )

    event = build_event()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                )
            ]
        ),
        events=[
            event
        ],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.RESTORE,
        "Matching ACTIVE Equipment is RESTORE.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.VALID_RECOVERY,
        "RESTORE uses VALID_RECOVERY.",
    )

    assert_equal(
        result.event_count,
        1,
        "RESTORE result reports one durable Event.",
    )

    assert_equal(
        result.recovered_phase,
        "HEATING",
        "RESTORE result exposes recovered Phase.",
    )

    filtered = filter_events_for_recovery(
        [
            event
        ],
        report,
    )

    assert_equal(
        len(filtered),
        1,
        "RESTORE history remains in Rebuilder input.",
    )


# ============================================================================
# TEST 2
# ACTIVE Equipment + no history -> NEW_RUNTIME
# ============================================================================


def test_new_runtime() -> None:
    print()
    print(
        "--- TEST 2: NEW_RUNTIME ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                )
            ]
        ),
        events=[],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.NEW_RUNTIME,
        "ACTIVE Equipment without history is NEW_RUNTIME.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.NO_EVENT_HISTORY,
        "NEW_RUNTIME uses NO_EVENT_HISTORY.",
    )

    assert_equal(
        result.event_count,
        0,
        "NEW_RUNTIME reports zero durable Events.",
    )


# ============================================================================
# TEST 3
# INACTIVE Equipment -> SKIP_INACTIVE
# ============================================================================


def test_skip_inactive() -> None:
    print()
    print(
        "--- TEST 3: SKIP_INACTIVE ---"
    )

    event = build_event()

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                    status="INACTIVE",
                )
            ]
        ),
        events=[
            event
        ],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.SKIP_INACTIVE,
        "INACTIVE Equipment is SKIP_INACTIVE.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.EQUIPMENT_INACTIVE,
        "SKIP_INACTIVE uses EQUIPMENT_INACTIVE.",
    )

    filtered = filter_events_for_recovery(
        [
            event
        ],
        report,
    )

    assert_equal(
        len(filtered),
        0,
        "INACTIVE history is excluded from Rebuilder input.",
    )


# ============================================================================
# TEST 4
# Historical Equipment removed from current Registry -> QUARANTINE
# ============================================================================


def test_quarantine() -> None:
    print()
    print(
        "--- TEST 4: QUARANTINE ---"
    )

    orphan_event = build_event(
        equipment_id="EQ-999",
        process_id="PROC-999",
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                )
            ]
        ),
        events=[
            orphan_event
        ],
    )

    result = one_result(
        report,
        "EQ-999",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.QUARANTINE,
        "Unregistered historical Equipment is QUARANTINE.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.EQUIPMENT_NOT_REGISTERED,
        "QUARANTINE uses EQUIPMENT_NOT_REGISTERED.",
    )

    assert_equal(
        result.event_count,
        1,
        "QUARANTINE preserves historical Event count.",
    )

    filtered = filter_events_for_recovery(
        [
            orphan_event
        ],
        report,
    )

    assert_equal(
        len(filtered),
        0,
        "QUARANTINE history is not passed to Rebuilder.",
    )


# ============================================================================
# TEST 5
# Current Registry process differs from durable identity -> BLOCK
# ============================================================================


def test_process_mismatch() -> None:
    print()
    print(
        "--- TEST 5: PROCESS_ID_MISMATCH ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-999",
                )
            ]
        ),
        events=[
            build_event(
                process_id="PROC-101",
            )
        ],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.BLOCK,
        "Process identity mismatch is BLOCK.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.PROCESS_ID_MISMATCH,
        "Process mismatch uses PROCESS_ID_MISMATCH.",
    )

    assert_equal(
        report.has_block,
        True,
        "Process mismatch marks the report as blocked.",
    )


# ============================================================================
# TEST 6
# Same Equipment identity appears under another Plant -> BLOCK
# ============================================================================


def test_plant_mismatch() -> None:
    print()
    print(
        "--- TEST 6: PLANT_ID_MISMATCH ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                )
            ]
        ),
        events=[
            build_event(
                plant_id="PLANT-999",
            )
        ],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.BLOCK,
        "Plant identity mismatch is BLOCK.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.PLANT_ID_MISMATCH,
        "Plant mismatch uses PLANT_ID_MISMATCH.",
    )

    assert_equal(
        report.has_block,
        True,
        "Plant mismatch marks the report as blocked.",
    )


# ============================================================================
# TEST 7
# Duplicate Equipment IDs in current Registry -> BLOCK
# ============================================================================


def test_duplicate_equipment() -> None:
    print()
    print(
        "--- TEST 7: DUPLICATE_EQUIPMENT_ID ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                ),
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                ),
            ]
        ),
        events=[],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.BLOCK,
        "Duplicate Registry Equipment ID is BLOCK.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.DUPLICATE_EQUIPMENT_ID,
        "Duplicate identity uses DUPLICATE_EQUIPMENT_ID.",
    )


# ============================================================================
# TEST 8
# Unsupported Event version -> BLOCK
# ============================================================================


def test_unsupported_version() -> None:
    print()
    print(
        "--- TEST 8: EVENT_VERSION_UNSUPPORTED ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                )
            ]
        ),
        events=[
            build_event(
                event_version="v999",
            )
        ],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.BLOCK,
        "Unsupported Event version is BLOCK.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.EVENT_VERSION_UNSUPPORTED,
        "Unsupported version has a stable reason code.",
    )


# ============================================================================
# TEST 9
# Unsupported Equipment Phase Event type -> BLOCK
# ============================================================================


def test_unsupported_type() -> None:
    print()
    print(
        "--- TEST 9: EVENT_TYPE_UNSUPPORTED ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                )
            ]
        ),
        events=[
            build_event(
                event_type="equipment.phase.deleted",
            )
        ],
    )

    result = one_result(
        report,
        "EQ-101",
    )

    assert_equal(
        result.decision,
        RecoveryDecision.BLOCK,
        "Unsupported Event type is BLOCK.",
    )

    assert_equal(
        result.reason,
        RecoveryReason.EVENT_TYPE_UNSUPPORTED,
        "Unsupported Event type has a stable reason code.",
    )


# ============================================================================
# TEST 10
# Mixed report and deterministic summary
# ============================================================================


def test_summary() -> None:
    print()
    print(
        "--- TEST 10: Recovery summary ---"
    )

    report = RecoveryPolicyValidator().validate(
        registry=build_registry(
            [
                build_equipment(
                    equipment_id="EQ-101",
                    process_id="PROC-101",
                ),
                build_equipment(
                    equipment_id="EQ-102",
                    process_id="PROC-101",
                ),
            ]
        ),
        events=[
            build_event(
                equipment_id="EQ-101",
            )
        ],
    )

    summary = (
        format_recovery_policy_summary(
            report
        )
    )

    assert_equal(
        summary,
        (
            "RESTORE=1 "
            "| NEW_RUNTIME=1 "
            "| SKIP_INACTIVE=0 "
            "| QUARANTINE=0 "
            "| BLOCK=0"
        ),
        "Recovery summary is deterministic.",
    )


# ============================================================================
# Main
# ============================================================================


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Recovery Policy Validator Self-Test ==="
    )

    test_restore()
    test_new_runtime()
    test_skip_inactive()
    test_quarantine()

    test_process_mismatch()
    test_plant_mismatch()
    test_duplicate_equipment()

    test_unsupported_version()
    test_unsupported_type()

    test_summary()

    print()
    print(
        "=== Recovery Policy Test Summary ==="
    )

    print(
        "RESTORE                   = PASS"
    )
    print(
        "NEW_RUNTIME               = PASS"
    )
    print(
        "SKIP_INACTIVE             = PASS"
    )
    print(
        "QUARANTINE                = PASS"
    )
    print(
        "PROCESS_ID_MISMATCH       = PASS"
    )
    print(
        "PLANT_ID_MISMATCH         = PASS"
    )
    print(
        "DUPLICATE_EQUIPMENT_ID    = PASS"
    )
    print(
        "EVENT_VERSION_UNSUPPORTED = PASS"
    )
    print(
        "EVENT_TYPE_UNSUPPORTED    = PASS"
    )
    print(
        "SUMMARY                   = PASS"
    )

    print()
    print(
        "RESULT = PASS"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )