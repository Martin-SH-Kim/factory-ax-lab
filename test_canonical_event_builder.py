import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path.cwd()
SCHEMA_PATH = ROOT / "config" / "event.schema.json"
EVENTS_DIR = ROOT / "events"

if str(EVENTS_DIR) not in sys.path:
    sys.path.insert(0, str(EVENTS_DIR))

from canonical_event import (  # noqa: E402
    FACTORY_AX_EVENT_NAMESPACE,
    build_data_quality_event,
    canonical_timestamp,
)


def load_schema():
    with SCHEMA_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def validate(validator, event):
    return list(validator.iter_errors(event))


def main():
    print("=== Factory AX Lab V2 Canonical Event Builder Self-Test ===")
    print("SCHEMA =", SCHEMA_PATH)
    print("NAMESPACE =", FACTORY_AX_EVENT_NAMESPACE)

    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    episode_id = "QUALITY-EPISODE-TEST-0001"

    detected = build_data_quality_event(
        event_type="DATA_QUALITY_STALE_DETECTED",
        tag_id="TAG-00001",
        timestamp="2026-12-11T06:31:00.100000+00:00",
        plant_id="PLANT-001",
        plc_id="PLC-001",
        process_id="PROC-101",
        equipment_id="EQ-101",
        batch_id="BATCH-20261211-063015",
        previous_status="GOOD",
        current_status="STALE",
        correlation_id=episode_id,
        sequence_number=1,
        payload={
            "measurement_type": "Temperature",
            "quality_profile": "FAST",
            "age_seconds": 6.2,
            "stale_threshold_sec": 5,
            "opcua_quality": "GOOD",
        },
    )

    cleared = build_data_quality_event(
        event_type="DATA_QUALITY_STALE_CLEARED",
        tag_id="TAG-00001",
        timestamp="2026-12-11T06:31:05.100000Z",
        plant_id="PLANT-001",
        plc_id="PLC-001",
        process_id="PROC-101",
        equipment_id="EQ-101",
        batch_id="BATCH-20261211-063015",
        previous_status="STALE",
        current_status="GOOD",
        correlation_id=episode_id,
        sequence_number=2,
        payload={
            "measurement_type": "Temperature",
            "quality_profile": "FAST",
            "age_seconds": 0.3,
            "stale_threshold_sec": 5,
            "opcua_quality": "GOOD",
        },
        causation_id=detected["event_id"],
    )

    detected_retry = build_data_quality_event(
        event_type="DATA_QUALITY_STALE_DETECTED",
        tag_id="TAG-00001",
        timestamp="2026-12-11T15:31:00.100000+09:00",
        plant_id="PLANT-001",
        plc_id="PLC-001",
        process_id="PROC-101",
        equipment_id="EQ-101",
        batch_id="BATCH-20261211-063015",
        previous_status="GOOD",
        current_status="STALE",
        correlation_id=episode_id,
        sequence_number=1,
        payload={
            "measurement_type": "Temperature",
            "quality_profile": "FAST",
            "age_seconds": 6.9,
            "stale_threshold_sec": 5,
            "opcua_quality": "GOOD",
        },
    )

    detected_errors = validate(validator, detected)
    cleared_errors = validate(validator, cleared)

    checks = {
        "detected_schema_valid": not detected_errors,
        "cleared_schema_valid": not cleared_errors,
        "same_episode_correlation": (
            detected["correlation_id"] == cleared["correlation_id"] == episode_id
        ),
        "different_event_ids": detected["event_id"] != cleared["event_id"],
        "cleared_caused_by_detected": (
            cleared["causation_id"] == detected["event_id"]
        ),
        "detected_warning": detected["severity"] == "WARNING",
        "cleared_info": cleared["severity"] == "INFO",
        "subject_is_tag": (
            detected["subject_type"] == "TAG"
            and detected["subject_id"] == "TAG-00001"
            and detected["tag_id"] == "TAG-00001"
        ),
        "detected_transition_payload": (
            detected["payload"]["previous_status"] == "GOOD"
            and detected["payload"]["current_status"] == "STALE"
        ),
        "cleared_transition_payload": (
            cleared["payload"]["previous_status"] == "STALE"
            and cleared["payload"]["current_status"] == "GOOD"
        ),
        "utc_canonicalization": (
            detected["timestamp"] == "2026-12-11T06:31:00.100000Z"
            and canonical_timestamp("2026-12-11T15:31:00.100000+09:00")
            == "2026-12-11T06:31:00.100000Z"
        ),
        "retry_same_event_id": detected_retry["event_id"] == detected["event_id"],
        "payload_does_not_change_identity": (
            detected_retry["payload"]["age_seconds"] != detected["payload"]["age_seconds"]
            and detected_retry["event_id"] == detected["event_id"]
        ),
    }

    print("\nDETECTED_EVENT:")
    print(json.dumps(detected, ensure_ascii=False, indent=2))
    print("\nCLEARED_EVENT:")
    print(json.dumps(cleared, ensure_ascii=False, indent=2))

    if detected_errors:
        print("\nDETECTED_SCHEMA_ERRORS:")
        for error in detected_errors:
            print(" ", error.message)
    if cleared_errors:
        print("\nCLEARED_SCHEMA_ERRORS:")
        for error in cleared_errors:
            print(" ", error.message)

    print("\nCHECKS:")
    for name, ok in checks.items():
        print(f"  {name} = {'PASS' if ok else 'FAIL'}")

    passed = all(checks.values())
    print("\nTESTS =", len(checks))
    print("PASSED =", sum(bool(v) for v in checks.values()))
    print("FAILED =", sum(not v for v in checks.values()))
    print("BUILDER_VALID =", passed)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
