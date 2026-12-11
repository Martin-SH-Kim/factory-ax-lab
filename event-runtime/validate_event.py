"""
Factory AX Lab V2
Event V2 Validator

Validation layers
-----------------
1. JSON Schema Validation
   - Event envelope structure
   - Required fields
   - UUIDv7 format
   - RFC 3339 UTC timestamp format
   - Typed payload structure

2. Business Invariant Validation
   - Equipment phase transition validity
   - Event time relationship
   - Event-type-specific semantic rules

Usage
-----
Validate one event file:

    python validate_event.py event.json

Specify schema explicitly:

    python validate_event.py event.json --schema event_v2.schema.json

When --schema is omitted, the validator looks for:

    event_v2.schema.json

in the same directory as this script.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_SCHEMA_NAME = "event_v2.schema.json"

EVENT_TYPE_PHASE_CHANGED = "equipment.phase.changed"
EVENT_TYPE_PHASE_OBSERVED = "equipment.phase.observed"

UUID_V7_PATTERN = re.compile(
    r"^[0-9a-f]{8}-"
    r"[0-9a-f]{4}-"
    r"7[0-9a-f]{3}-"
    r"[89ab][0-9a-f]{3}-"
    r"[0-9a-f]{12}$"
)

UTC_TIMESTAMP_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}"
    r"T"
    r"\d{2}:\d{2}:\d{2}"
    r"(?:\.\d+)?"
    r"Z$"
)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class EventValidationError(Exception):
    """Base exception for Event V2 validation."""


class BusinessValidationError(EventValidationError):
    """Raised when Event V2 business invariants are violated."""


# ---------------------------------------------------------------------------
# File helpers
# ---------------------------------------------------------------------------

def load_json(path: Path) -> dict[str, Any]:
    """
    Load a JSON object from disk.
    """

    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    if not path.is_file():
        raise ValueError(f"Path is not a file: {path}")

    try:
        with path.open("r", encoding="utf-8") as file:
            data = json.load(file)

    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON in {path}: "
            f"line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError(
            f"JSON root must be an object: {path}"
        )

    return data


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_json_path(path: Any) -> str:
    """
    Convert a jsonschema error path into a readable JSON path.

    Example:
        ["payload", "equipmentId"]

    becomes:
        $.payload.equipmentId
    """

    result = "$"

    for item in path:
        if isinstance(item, int):
            result += f"[{item}]"
        else:
            result += f".{item}"

    return result


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------

def validate_schema_definition(
    schema: dict[str, Any],
) -> None:
    """
    Validate that event_v2.schema.json itself is a valid
    JSON Schema Draft 2020-12 document.
    """

    try:
        Draft202012Validator.check_schema(schema)

    except SchemaError as exc:
        raise EventValidationError(
            f"Invalid JSON Schema: {exc.message}"
        ) from exc


def validate_against_schema(
    event: dict[str, Any],
    schema: dict[str, Any],
) -> list[str]:
    """
    Validate an Event V2 document against its JSON Schema.

    Returns:
        List of validation error messages.
    """

    validator = Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )

    errors = sorted(
        validator.iter_errors(event),
        key=lambda error: list(error.absolute_path),
    )

    result: list[str] = []

    for error in errors:
        json_path = format_json_path(
            error.absolute_path
        )

        result.append(
            f"{json_path}: {error.message}"
        )

    return result


# ---------------------------------------------------------------------------
# UUIDv7 validation
# ---------------------------------------------------------------------------

def is_uuid_v7(value: Any) -> bool:
    """
    Check whether a value is a canonical lowercase UUIDv7 string.

    JSON Schema already performs this validation.
    This function is kept for business/runtime safety and
    future direct use outside JSON Schema validation.
    """

    if not isinstance(value, str):
        return False

    return UUID_V7_PATTERN.fullmatch(value) is not None


# ---------------------------------------------------------------------------
# Timestamp validation
# ---------------------------------------------------------------------------

def is_utc_timestamp(value: Any) -> bool:
    """
    Check Factory AX Lab V2 timestamp normalization.

    Required representation:

        YYYY-MM-DDTHH:MM:SS[.fraction]Z
    """

    if not isinstance(value, str):
        return False

    if UTC_TIMESTAMP_PATTERN.fullmatch(value) is None:
        return False

    try:
        parse_utc_timestamp(value)

    except ValueError:
        return False

    return True


def parse_utc_timestamp(value: str) -> datetime:
    """
    Parse an RFC 3339-style UTC timestamp ending in Z.

    Python's datetime parser uses +00:00 instead of Z
    internally, so Z is normalized before parsing.
    """

    if UTC_TIMESTAMP_PATTERN.fullmatch(value) is None:
        raise ValueError(
            f"Timestamp is not normalized UTC: {value}"
        )

    normalized = value[:-1] + "+00:00"

    return datetime.fromisoformat(normalized)


# ---------------------------------------------------------------------------
# Business validation
# ---------------------------------------------------------------------------

def validate_event_identity(
    event: dict[str, Any],
) -> list[str]:
    """
    Validate Event V2 identity invariants.
    """

    errors: list[str] = []

    event_id = event.get("eventId")

    if event_id is not None and not is_uuid_v7(event_id):
        errors.append(
            "$.eventId must be a canonical lowercase UUIDv7."
        )

    causation_id = event.get("causationId")

    if (
        causation_id is not None
        and not is_uuid_v7(causation_id)
    ):
        errors.append(
            "$.causationId must be a canonical lowercase UUIDv7 "
            "when provided."
        )

    if (
        event_id is not None
        and causation_id is not None
        and event_id == causation_id
    ):
        errors.append(
            "$.causationId cannot reference the event itself."
        )

    return errors


def validate_event_times(
    event: dict[str, Any],
) -> list[str]:
    """
    Validate semantic relationships between Event V2 timestamps.
    """

    errors: list[str] = []

    occurred_at = event.get("occurredAt")
    observed_at = event.get("observedAt")

    if occurred_at is not None:
        if not is_utc_timestamp(occurred_at):
            errors.append(
                "$.occurredAt must be a valid UTC timestamp "
                "using the Z suffix."
            )

    if observed_at is not None:
        if not is_utc_timestamp(observed_at):
            errors.append(
                "$.observedAt must be a valid UTC timestamp "
                "using the Z suffix."
            )

    if (
        isinstance(occurred_at, str)
        and isinstance(observed_at, str)
        and is_utc_timestamp(occurred_at)
        and is_utc_timestamp(observed_at)
    ):
        occurred = parse_utc_timestamp(occurred_at)
        observed = parse_utc_timestamp(observed_at)

        if occurred > observed:
            errors.append(
                "$.occurredAt cannot be later than $.observedAt."
            )

    return errors


def validate_phase_changed(
    event: dict[str, Any],
) -> list[str]:
    """
    Validate equipment.phase.changed business invariants.
    """

    errors: list[str] = []

    payload = event.get("payload")

    if not isinstance(payload, dict):
        return errors

    previous_phase = payload.get("previousPhase")
    current_phase = payload.get("currentPhase")

    if (
        isinstance(previous_phase, str)
        and isinstance(current_phase, str)
        and previous_phase == current_phase
    ):
        errors.append(
            "$.payload.previousPhase and "
            "$.payload.currentPhase must be different for "
            "equipment.phase.changed."
        )

    return errors


def validate_phase_observed(
    event: dict[str, Any],
) -> list[str]:
    """
    Validate equipment.phase.observed business invariants.

    The observed event represents an initial observation where
    no trusted previous phase exists.
    """

    errors: list[str] = []

    payload = event.get("payload")

    if not isinstance(payload, dict):
        return errors

    if "previousPhase" in payload:
        errors.append(
            "$.payload.previousPhase must not exist for "
            "equipment.phase.observed."
        )

    return errors


def validate_business_rules(
    event: dict[str, Any],
) -> list[str]:
    """
    Execute all Event V2 semantic/business validations.
    """

    errors: list[str] = []

    errors.extend(
        validate_event_identity(event)
    )

    errors.extend(
        validate_event_times(event)
    )

    event_type = event.get("eventType")

    if event_type == EVENT_TYPE_PHASE_CHANGED:
        errors.extend(
            validate_phase_changed(event)
        )

    elif event_type == EVENT_TYPE_PHASE_OBSERVED:
        errors.extend(
            validate_phase_observed(event)
        )

    return errors


# ---------------------------------------------------------------------------
# Complete validation
# ---------------------------------------------------------------------------

def validate_event(
    event: dict[str, Any],
    schema: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """
    Run complete Event V2 validation.

    Returns:
        (
            schema_errors,
            business_errors
        )
    """

    schema_errors = validate_against_schema(
        event=event,
        schema=schema,
    )

    # Business rules are evaluated only after structural
    # validation succeeds. This keeps responsibilities clear
    # and prevents misleading secondary errors.
    if schema_errors:
        return schema_errors, []

    business_errors = validate_business_rules(event)

    return schema_errors, business_errors


# ---------------------------------------------------------------------------
# Console output
# ---------------------------------------------------------------------------

def print_header() -> None:
    print(
        "=== Factory AX Lab V2 Event Validator ==="
    )


def print_errors(
    title: str,
    errors: list[str],
) -> None:
    print()
    print(title)

    for index, error in enumerate(errors, start=1):
        print(
            f"  [{index}] {error}"
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_arguments() -> argparse.Namespace:
    script_directory = Path(__file__).resolve().parent

    default_schema = (
        script_directory 
        / "schemas"
        / DEFAULT_SCHEMA_NAME
    )

    parser = argparse.ArgumentParser(
        description=(
            "Validate a Factory AX Lab V2 runtime event "
            "against the Event V2 JSON Schema and "
            "business invariants."
        )
    )

    parser.add_argument(
        "event",
        type=Path,
        help="Path to the Event V2 JSON document.",
    )

    parser.add_argument(
        "--schema",
        type=Path,
        default=default_schema,
        help=(
            "Path to event_v2.schema.json. "
            f"Default: {default_schema}"
        ),
    )

    return parser.parse_args()


def main() -> int:
    args = parse_arguments()

    print_header()

    print(
        f"SCHEMA = {args.schema}"
    )

    print(
        f"EVENT  = {args.event}"
    )

    try:
        schema = load_json(args.schema)

        validate_schema_definition(schema)

        event = load_json(args.event)

    except (
        FileNotFoundError,
        ValueError,
        EventValidationError,
    ) as exc:
        print()
        print("RESULT = ERROR")
        print(f"ERROR  = {exc}")

        return 2

    schema_errors, business_errors = validate_event(
        event=event,
        schema=schema,
    )

    print(
        f"TYPE   = {event.get('eventType', '<missing>')}"
    )

    print(
        f"ID     = {event.get('eventId', '<missing>')}"
    )

    if schema_errors:
        print_errors(
            "Schema validation errors:",
            schema_errors,
        )

        print()
        print("RESULT = FAILED")
        print("STAGE  = SCHEMA")

        return 1

    print()
    print("SCHEMA = PASS")

    if business_errors:
        print_errors(
            "Business validation errors:",
            business_errors,
        )

        print()
        print("RESULT = FAILED")
        print("STAGE  = BUSINESS")

        return 1

    print(
        "BUSINESS = PASS"
    )

    print()
    print("RESULT = PASS")

    return 0


if __name__ == "__main__":
    sys.exit(main())