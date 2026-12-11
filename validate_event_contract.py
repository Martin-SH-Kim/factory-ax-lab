import json
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path.cwd()
SCHEMA_PATH = ROOT / "config" / "event.schema.json"

# Factory AX Lab Event identity namespace.
# Once Event Contract v2.0 is adopted in runtime data, do not change this value.
FACTORY_AX_EVENT_NAMESPACE = uuid.UUID(
    "7fd8aa98-33c8-5d97-b04e-e936355fb006"
)


def load_schema() -> dict:
    with SCHEMA_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def canonical_timestamp(value: str) -> str:
    if not value:
        raise ValueError("timestamp is empty")

    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"

    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include timezone information")

    utc = parsed.astimezone(timezone.utc)
    return utc.isoformat(timespec="microseconds").replace("+00:00", "Z")


def make_event_id(
    plant_id: str,
    source: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    timestamp: str,
    transition_identity: str,
) -> tuple[str, str]:
    canonical_key = "|".join(
        [
            plant_id,
            source,
            event_type,
            subject_type,
            subject_id,
            canonical_timestamp(timestamp),
            transition_identity,
        ]
    )
    event_id = str(uuid.uuid5(FACTORY_AX_EVENT_NAMESPACE, canonical_key))
    return event_id, canonical_key


def schema_errors(validator, event: dict) -> list[str]:
    errors = sorted(
        validator.iter_errors(event),
        key=lambda error: [str(item) for item in error.absolute_path],
    )
    return [
        f"{'.'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
        for error in errors
    ]


def semantic_errors(event: dict) -> list[str]:
    errors = []

    if event.get("causation_id") is not None:
        if event.get("causation_id") == event.get("event_id"):
            errors.append("causation_id must not equal event_id")

    subject_type = event.get("subject_type")
    subject_id = event.get("subject_id")

    context_map = {
        "PLANT": "plant_id",
        "PROCESS": "process_id",
        "EQUIPMENT": "equipment_id",
        "TAG": "tag_id",
        "BATCH": "batch_id",
    }
    context_field = context_map.get(subject_type)
    if context_field and event.get(context_field) != subject_id:
        errors.append(
            f"subject_id must equal {context_field} for subject_type={subject_type}"
        )

    if event.get("event_category") == "PROCESS_LIFECYCLE":
        if event.get("correlation_id") != event.get("batch_id"):
            errors.append(
                "PROCESS_LIFECYCLE correlation_id must equal batch_id"
            )

    return errors


def validate_event(validator, event: dict) -> list[str]:
    return schema_errors(validator, event) + semantic_errors(event)


def batch_started_event() -> dict:
    timestamp = "2026-12-11T06:30:15.123456+00:00"
    event_id, _ = make_event_id(
        "PLANT-001",
        "PLC_SIMULATOR",
        "BATCH_STARTED",
        "BATCH",
        "BATCH-20261211-063015",
        timestamp,
        "BATCH_STARTED",
    )
    return {
        "event_schema_version": "2.0",
        "event_id": event_id,
        "event_type": "BATCH_STARTED",
        "event_category": "PROCESS_LIFECYCLE",
        "subject_type": "BATCH",
        "subject_id": "BATCH-20261211-063015",
        "timestamp": timestamp,
        "severity": "INFO",
        "source": "PLC_SIMULATOR",
        "plant_id": "PLANT-001",
        "plc_id": None,
        "process_id": None,
        "equipment_id": None,
        "tag_id": None,
        "batch_id": "BATCH-20261211-063015",
        "correlation_id": "BATCH-20261211-063015",
        "causation_id": None,
        "sequence_number": 1,
        "message": "Batch BATCH-20261211-063015 started",
        "payload": {"factory_state": "FILLING"},
    }


def data_quality_event() -> dict:
    timestamp = "2026-12-11T06:31:00.100000Z"
    event_id, _ = make_event_id(
        "PLANT-001",
        "OPC_UA_COLLECTOR",
        "DATA_QUALITY_STALE_DETECTED",
        "TAG",
        "TAG-00001",
        timestamp,
        "GOOD|STALE",
    )
    return {
        "event_schema_version": "2.0",
        "event_id": event_id,
        "event_type": "DATA_QUALITY_STALE_DETECTED",
        "event_category": "DATA_QUALITY",
        "subject_type": "TAG",
        "subject_id": "TAG-00001",
        "timestamp": timestamp,
        "severity": "WARNING",
        "source": "OPC_UA_COLLECTOR",
        "plant_id": "PLANT-001",
        "plc_id": "PLC-001",
        "process_id": "PROC-101",
        "equipment_id": "EQ-101",
        "tag_id": "TAG-00001",
        "batch_id": "BATCH-20261211-063015",
        "correlation_id": "QUALITY-EPISODE-0001",
        "causation_id": None,
        "sequence_number": 1,
        "message": "TAG-00001 data became stale",
        "payload": {
            "previous_status": "GOOD",
            "current_status": "STALE",
            "age_seconds": 6.2,
            "stale_threshold_sec": 5,
            "opcua_quality": "GOOD",
        },
    }


def equipment_phase_event() -> dict:
    timestamp = "2026-12-11T06:31:10.000000Z"
    event_id, _ = make_event_id(
        "PLANT-001",
        "PLC_SIMULATOR",
        "EQUIPMENT_PHASE_CHANGED",
        "EQUIPMENT",
        "EQ-401",
        timestamp,
        "RAMPING|STABLE",
    )
    return {
        "event_schema_version": "2.0",
        "event_id": event_id,
        "event_type": "EQUIPMENT_PHASE_CHANGED",
        "event_category": "EQUIPMENT_CONTEXT",
        "subject_type": "EQUIPMENT",
        "subject_id": "EQ-401",
        "timestamp": timestamp,
        "severity": "INFO",
        "source": "PLC_SIMULATOR",
        "plant_id": "PLANT-001",
        "plc_id": "PLC-003",
        "process_id": "PROC-104",
        "equipment_id": "EQ-401",
        "tag_id": None,
        "batch_id": "BATCH-20261211-063015",
        "correlation_id": "BATCH-20261211-063015",
        "causation_id": None,
        "sequence_number": 2,
        "message": "EQ-401 operating phase changed from RAMPING to STABLE",
        "payload": {
            "previous_phase": "RAMPING",
            "current_phase": "STABLE",
        },
    }


def run_case(validator, name, event, expected_valid):
    errors = validate_event(validator, event)
    actual_valid = not errors
    passed = actual_valid == expected_valid
    print(
        f"{name:<42} EXPECTED={'PASS' if expected_valid else 'FAIL':<4} "
        f"ACTUAL={'PASS' if actual_valid else 'FAIL':<4} "
        f"TEST={'OK' if passed else 'FAILED'}"
    )
    if not passed:
        for error in errors:
            print("  ", error)
    return passed


def main() -> int:
    print("=== Factory AX Lab V2 Event Contract Validator ===")
    print("Schema =", SCHEMA_PATH)
    print("Namespace =", FACTORY_AX_EVENT_NAMESPACE)

    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )

    results = []
    results.append(run_case(validator, "batch lifecycle event", batch_started_event(), True))
    results.append(run_case(validator, "data quality event", data_quality_event(), True))
    results.append(run_case(validator, "equipment phase event", equipment_phase_event(), True))

    event = equipment_phase_event()
    event["subject_id"] = "BAD-EQUIPMENT"
    results.append(run_case(validator, "invalid equipment subject", event, False))

    event = data_quality_event()
    event["subject_type"] = "EQUIPMENT"
    event["subject_id"] = "EQ-101"
    results.append(run_case(validator, "data quality requires TAG subject", event, False))

    event = equipment_phase_event()
    event["equipment_id"] = None
    results.append(run_case(validator, "equipment context requires equipment", event, False))

    event = batch_started_event()
    event["batch_id"] = None
    results.append(run_case(validator, "process lifecycle requires batch", event, False))

    event = data_quality_event()
    event["causation_id"] = event["event_id"]
    results.append(run_case(validator, "self causation forbidden", event, False))

    utc = canonical_timestamp("2026-12-11T15:30:15.123456+09:00")
    utc_ok = utc == "2026-12-11T06:30:15.123456Z"
    print(
        "UTC timestamp canonicalization               "
        f"TEST={'OK' if utc_ok else 'FAILED'}"
    )
    print("  canonical_timestamp =", utc)
    results.append(utc_ok)

    id1, key1 = make_event_id(
        "PLANT-001", "PLC_SIMULATOR", "EQUIPMENT_PHASE_CHANGED",
        "EQUIPMENT", "EQ-401",
        "2026-12-11T06:31:10.000000Z", "RAMPING|STABLE",
    )
    id2, key2 = make_event_id(
        "PLANT-001", "PLC_SIMULATOR", "EQUIPMENT_PHASE_CHANGED",
        "EQUIPMENT", "EQ-401",
        "2026-12-11T15:31:10.000000+09:00", "RAMPING|STABLE",
    )
    deterministic_ok = id1 == id2 and key1 == key2
    print(
        "deterministic UUIDv5                         "
        f"TEST={'OK' if deterministic_ok else 'FAILED'}"
    )
    print("  event_id      =", id1)
    print("  canonical_key =", key1)
    results.append(deterministic_ok)

    retry_id, _ = make_event_id(
        "PLANT-001", "PLC_SIMULATOR", "EQUIPMENT_PHASE_CHANGED",
        "EQUIPMENT", "EQ-401",
        "2026-12-11T06:31:10.000000Z", "RAMPING|STABLE",
    )
    retry_ok = retry_id == id1
    print(
        "retry identity stability                     "
        f"TEST={'OK' if retry_ok else 'FAILED'}"
    )
    results.append(retry_ok)

    next_id, _ = make_event_id(
        "PLANT-001", "PLC_SIMULATOR", "EQUIPMENT_PHASE_CHANGED",
        "EQUIPMENT", "EQ-401",
        "2026-12-11T06:35:00.000000Z", "STABLE|RAMPING",
    )
    followup_ok = next_id != id1
    print(
        "follow-up event gets different identity      "
        f"TEST={'OK' if followup_ok else 'FAILED'}"
    )
    results.append(followup_ok)

    event = batch_started_event()
    event["correlation_id"] = "OTHER-CORRELATION"
    results.append(run_case(
        validator,
        "batch correlation must equal batch_id",
        event,
        False,
    ))

    event = data_quality_event()
    event["tag_id"] = "TAG-00002"
    results.append(run_case(
        validator,
        "TAG subject/context mismatch",
        event,
        False,
    ))

    total = len(results)
    passed = sum(bool(item) for item in results)
    print()
    print("TESTS =", total)
    print("PASSED =", passed)
    print("FAILED =", total - passed)
    print("CONTRACT_VALID =", passed == total)

    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
