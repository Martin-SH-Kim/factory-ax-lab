import json
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path.cwd()
SCHEMA_PATH = ROOT / "config" / "telemetry.schema.json"

# Fixed forever once Telemetry Contract v2.1 is adopted.
FACTORY_AX_TELEMETRY_NAMESPACE = uuid.UUID(
    "2f30b405-2d7b-5c3d-b7d3-89be8cdf6773"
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


def make_observation_identity(
    plant_id: str,
    source_id: str,
    tag_id: str,
    source_timestamp: str | None,
    collected_at: str,
) -> tuple[str, str, str]:
    if source_timestamp:
        identity_mode = "SOURCE_TIMESTAMP"
        identity_time = canonical_timestamp(source_timestamp)
    else:
        identity_mode = "COLLECTION_FALLBACK"
        identity_time = canonical_timestamp(collected_at)

    canonical_key = "|".join(
        [plant_id, source_id, tag_id, identity_time]
    )
    observation_id = str(
        uuid.uuid5(
            FACTORY_AX_TELEMETRY_NAMESPACE,
            canonical_key,
        )
    )
    return observation_id, identity_mode, canonical_key


def validate_record(validator, record: dict) -> list[str]:
    errors = sorted(
        validator.iter_errors(record),
        key=lambda error: list(error.absolute_path),
    )
    return [
        f"{'.'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
        for error in errors
    ]


def numeric_record() -> dict:
    observation_id, mode, _ = make_observation_identity(
        "PLANT-001",
        "PLC-001",
        "TAG-00001",
        "2026-12-11T05:08:09.291454+00:00",
        "2026-12-11T05:08:10+00:00",
    )
    return {
        "telemetry_schema_version": "2.1",
        "observation_id": observation_id,
        "observation_identity_mode": mode,
        "plant_id": "PLANT-001",
        "tag_id": "TAG-00001",
        "plc_id": "PLC-001",
        "process_id": "PROC-101",
        "equipment_id": "EQ-101",
        "measurement_type": "Temperature",
        "batch_id": "BATCH-20261211-045957",
        "value_numeric": 27.89,
        "value_text": None,
        "source_timestamp": "2026-12-11T05:08:09.291454+00:00",
        "collected_at": "2026-12-11T05:08:10+00:00",
        "opcua_good": True,
        "status_code_value": 0,
        "quality_status": "GOOD",
    }


def text_record() -> dict:
    record = numeric_record()
    observation_id, mode, _ = make_observation_identity(
        "PLANT-001",
        "PLC-005",
        "TAG-00070",
        "2026-12-11T05:14:54.257727+00:00",
        "2026-12-11T05:14:55+00:00",
    )
    record.update(
        {
            "observation_id": observation_id,
            "observation_identity_mode": mode,
            "tag_id": "TAG-00070",
            "plc_id": "PLC-005",
            "process_id": "PROC-900",
            "equipment_id": "EQ-801",
            "measurement_type": "UtilityStatus",
            "value_numeric": None,
            "value_text": "NORMAL",
            "source_timestamp": "2026-12-11T05:14:54.257727+00:00",
            "collected_at": "2026-12-11T05:14:55+00:00",
        }
    )
    return record


def run_case(validator, name, record, expected_valid):
    errors = validate_record(validator, record)
    actual_valid = not errors
    passed = actual_valid == expected_valid
    print(
        f"{name:<38} EXPECTED={'PASS' if expected_valid else 'FAIL':<4} "
        f"ACTUAL={'PASS' if actual_valid else 'FAIL':<4} "
        f"TEST={'OK' if passed else 'FAILED'}"
    )
    if errors and (actual_valid != expected_valid or expected_valid):
        for error in errors:
            print("  ", error)
    return passed


def main() -> int:
    print("=== Factory AX Lab V2 Telemetry Contract Validator ===")
    print("Schema =", SCHEMA_PATH)
    print("Namespace =", FACTORY_AX_TELEMETRY_NAMESPACE)

    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )

    results = []
    results.append(run_case(validator, "numeric observation", numeric_record(), True))
    results.append(run_case(validator, "text observation", text_record(), True))

    record = numeric_record()
    record["batch_id"] = None
    results.append(run_case(validator, "batch_id null", record, True))

    record = numeric_record()
    record["observation_identity_mode"] = "SOURCE_TIMESTAMP"
    record["source_timestamp"] = None
    results.append(run_case(validator, "source timestamp required", record, False))

    record = numeric_record()
    record["value_text"] = "27.89"
    results.append(run_case(validator, "numeric and text simultaneously", record, False))

    record = numeric_record()
    record["tag_id"] = "BAD-TAG"
    results.append(run_case(validator, "invalid tag_id", record, False))

    record = numeric_record()
    record["equipment_id"] = "EQUIPMENT-101"
    results.append(run_case(validator, "invalid equipment_id", record, False))

    record = numeric_record()
    record["observation_id"] = "not-a-uuid"
    results.append(run_case(validator, "invalid observation UUID", record, False))

    fallback = numeric_record()
    fallback_id, fallback_mode, _ = make_observation_identity(
        fallback["plant_id"],
        fallback["plc_id"],
        fallback["tag_id"],
        None,
        fallback["collected_at"],
    )
    fallback["observation_id"] = fallback_id
    fallback["observation_identity_mode"] = fallback_mode
    fallback["source_timestamp"] = None
    results.append(run_case(validator, "collection fallback", fallback, True))

    first_id, first_mode, first_key = make_observation_identity(
        "PLANT-001",
        "PLC-001",
        "TAG-00001",
        "2026-12-11T05:08:09.291454+00:00",
        "2026-12-11T05:08:10+00:00",
    )
    second_id, second_mode, second_key = make_observation_identity(
        "PLANT-001",
        "PLC-001",
        "TAG-00001",
        "2026-12-11T14:08:09.291454+09:00",
        "2026-12-11T05:08:15+00:00",
    )
    deterministic_ok = (
        first_id == second_id
        and first_mode == second_mode == "SOURCE_TIMESTAMP"
        and first_key == second_key
    )
    print(
        "deterministic UUIDv5                    "
        f"TEST={'OK' if deterministic_ok else 'FAILED'}"
    )
    print("  observation_id =", first_id)
    print("  canonical_key  =", first_key)
    results.append(deterministic_ok)

    canonical_utc = canonical_timestamp(
        "2026-12-11T14:08:09.291454+09:00"
    )
    canonical_ok = canonical_utc == "2026-12-11T05:08:09.291454Z"
    print(
        "UTC timestamp canonicalization           "
        f"TEST={'OK' if canonical_ok else 'FAILED'}"
    )
    print("  canonical_timestamp =", canonical_utc)
    results.append(canonical_ok)

    # Verify retry/replay does not change identity when collected_at changes
    # but source identity is unchanged.
    retry_id, _, _ = make_observation_identity(
        "PLANT-001",
        "PLC-001",
        "TAG-00001",
        "2026-12-11T05:08:09.291454Z",
        "2026-12-11T06:00:00+00:00",
    )
    retry_ok = retry_id == first_id
    print(
        "retry/replay identity stability           "
        f"TEST={'OK' if retry_ok else 'FAILED'}"
    )
    results.append(retry_ok)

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
