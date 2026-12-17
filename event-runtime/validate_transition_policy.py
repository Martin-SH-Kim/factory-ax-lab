from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_POLICY_PATH = (
    PROJECT_ROOT
    / "config"
    / "equipment_phase_transition_policy.json"
)

DEFAULT_SCHEMA_PATH = (
    PROJECT_ROOT
    / "event-runtime"
    / "schemas"
    / "equipment_phase_transition_policy.schema.json"
)

DEFAULT_REGISTRY_PATH = (
    PROJECT_ROOT
    / "config"
    / "plant_registry.json"
)


class TransitionPolicyValidationError(Exception):
    """Raised when Transition Policy validation cannot be performed."""


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise TransitionPolicyValidationError(
            f"File does not exist: {path}"
        )

    if not path.is_file():
        raise TransitionPolicyValidationError(
            f"Path is not a file: {path}"
        )

    try:
        with path.open(
            "r",
            encoding="utf-8",
        ) as file:
            document = json.load(file)

    except json.JSONDecodeError as error:
        raise TransitionPolicyValidationError(
            f"Invalid JSON in {path}: "
            f"line {error.lineno}, "
            f"column {error.colno}: "
            f"{error.msg}"
        ) from error

    except OSError as error:
        raise TransitionPolicyValidationError(
            f"Unable to read {path}: {error}"
        ) from error

    if not isinstance(document, dict):
        raise TransitionPolicyValidationError(
            f"JSON root must be an object: {path}"
        )

    return document


def format_json_path(path) -> str:
    parts = ["$"]

    for item in path:
        if isinstance(item, int):
            parts.append(f"[{item}]")
        else:
            parts.append(f".{item}")

    return "".join(parts)


def validate_schema_document(
    schema: dict[str, Any],
) -> list[str]:
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        return [
            "Schema itself is invalid: "
            f"{error.message}"
        ]

    return []


def validate_policy_against_schema(
    policy: dict[str, Any],
    schema: dict[str, Any],
) -> list[str]:
    errors: list[str] = []

    validator = Draft202012Validator(schema)

    validation_errors = sorted(
        validator.iter_errors(policy),
        key=lambda error: list(error.absolute_path),
    )

    for error in validation_errors:
        path = format_json_path(
            error.absolute_path
        )
        errors.append(
            f"{path}: {error.message}"
        )

    return errors


def get_registry_plant_id(
    registry: dict[str, Any],
) -> str | None:
    plant = registry.get("plant")

    if not isinstance(plant, dict):
        return None

    plant_id = plant.get("plant_id")

    if not isinstance(plant_id, str):
        return None

    normalized = plant_id.strip()

    return normalized or None


def get_registry_equipment(
    registry: dict[str, Any],
) -> list[dict[str, Any]]:
    equipment = registry.get("equipment")

    if not isinstance(equipment, list):
        return []

    return [
        item
        for item in equipment
        if isinstance(item, dict)
    ]


def get_equipment_status(
    equipment: dict[str, Any],
) -> str:
    """
    Return normalized registry status.

    Current Factory AX Lab registry revisions may not define a status
    field on every Equipment.  Missing status therefore means ACTIVE
    for coverage validation.

    If an explicit status exists, only ACTIVE Equipment is required
    to have a Transition Policy assignment.
    """
    status = equipment.get("status")

    if status is None:
        return "ACTIVE"

    normalized = str(status).strip().upper()

    return normalized or "ACTIVE"


def validate_policy_semantics(
    *,
    policy: dict[str, Any],
    registry: dict[str, Any],
) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    registry_plant_id = get_registry_plant_id(
        registry
    )
    policy_plant_id = policy.get("plant_id")

    if registry_plant_id is None:
        errors.append(
            "Plant Registry does not define "
            "plant.plant_id."
        )

    elif policy_plant_id != registry_plant_id:
        errors.append(
            "Policy plant_id does not match Plant Registry: "
            f"policy={policy_plant_id!r}, "
            f"registry={registry_plant_id!r}"
        )

    registry_equipment = get_registry_equipment(
        registry
    )

    registry_equipment_ids: list[str] = []

    for index, item in enumerate(
        registry_equipment
    ):
        equipment_id = item.get("equipment_id")

        if not isinstance(equipment_id, str):
            errors.append(
                "Plant Registry Equipment at "
                f"index {index} has no valid equipment_id."
            )
            continue

        equipment_id = equipment_id.strip()

        if not equipment_id:
            errors.append(
                "Plant Registry Equipment at "
                f"index {index} has an empty equipment_id."
            )
            continue

        registry_equipment_ids.append(
            equipment_id
        )

    duplicate_registry_ids = sorted(
        equipment_id
        for equipment_id, count
        in Counter(
            registry_equipment_ids
        ).items()
        if count > 1
    )

    for equipment_id in duplicate_registry_ids:
        errors.append(
            "Duplicate equipment_id in Plant Registry: "
            f"{equipment_id}"
        )

    registry_equipment_set = set(
        registry_equipment_ids
    )

    active_equipment_ids = {
        str(item["equipment_id"]).strip()
        for item in registry_equipment
        if isinstance(
            item.get("equipment_id"),
            str,
        )
        and str(
            item["equipment_id"]
        ).strip()
        and get_equipment_status(item)
        == "ACTIVE"
    }

    policies = policy.get("policies", [])

    policy_ids = [
        item.get("policy_id")
        for item in policies
        if isinstance(item, dict)
    ]

    policy_id_counts = Counter(policy_ids)

    duplicate_policy_ids = sorted(
        str(policy_id)
        for policy_id, count
        in policy_id_counts.items()
        if policy_id is not None
        and count > 1
    )

    for policy_id in duplicate_policy_ids:
        errors.append(
            f"Duplicate policy_id: {policy_id}"
        )

    policy_id_set = {
        policy_id
        for policy_id in policy_ids
        if isinstance(policy_id, str)
    }

    for policy_index, policy_item in enumerate(
        policies
    ):
        if not isinstance(policy_item, dict):
            continue

        policy_id = policy_item.get(
            "policy_id",
            f"<policy-index-{policy_index}>",
        )

        allowed_phases = policy_item.get(
            "allowed_phases",
            [],
        )

        allowed_phase_set = {
            phase
            for phase in allowed_phases
            if isinstance(phase, str)
        }

        transitions = policy_item.get(
            "transitions",
            [],
        )

        transition_keys: list[
            tuple[str, str]
        ] = []

        for transition_index, transition in enumerate(
            transitions
        ):
            if not isinstance(
                transition,
                dict,
            ):
                continue

            from_phase = transition.get("from")
            to_phase = transition.get("to")

            if isinstance(
                from_phase,
                str,
            ) and from_phase not in (
                allowed_phase_set
            ):
                errors.append(
                    f"Policy {policy_id}: "
                    f"transition[{transition_index}] "
                    f"from phase {from_phase!r} "
                    "is not present in allowed_phases."
                )

            if isinstance(
                to_phase,
                str,
            ) and to_phase not in (
                allowed_phase_set
            ):
                errors.append(
                    f"Policy {policy_id}: "
                    f"transition[{transition_index}] "
                    f"to phase {to_phase!r} "
                    "is not present in allowed_phases."
                )

            if (
                isinstance(from_phase, str)
                and isinstance(to_phase, str)
            ):
                if from_phase == to_phase:
                    errors.append(
                        f"Policy {policy_id}: "
                        "same-phase transition is not allowed "
                        "inside transitions: "
                        f"{from_phase} -> {to_phase}"
                    )

                transition_keys.append(
                    (
                        from_phase,
                        to_phase,
                    )
                )

        transition_counts = Counter(
            transition_keys
        )

        duplicate_transitions = sorted(
            transition
            for transition, count
            in transition_counts.items()
            if count > 1
        )

        for (
            from_phase,
            to_phase,
        ) in duplicate_transitions:
            errors.append(
                f"Policy {policy_id}: "
                "duplicate transition: "
                f"{from_phase} -> {to_phase}"
            )

    assignments = policy.get(
        "assignments",
        [],
    )

    assignment_equipment_ids: list[str] = []

    for assignment_index, assignment in enumerate(
        assignments
    ):
        if not isinstance(
            assignment,
            dict,
        ):
            continue

        equipment_id = assignment.get(
            "equipment_id"
        )
        assigned_policy_id = assignment.get(
            "policy_id"
        )

        if isinstance(
            equipment_id,
            str,
        ):
            assignment_equipment_ids.append(
                equipment_id
            )

            if (
                equipment_id
                not in registry_equipment_set
            ):
                errors.append(
                    f"Assignment[{assignment_index}] "
                    "references unknown Equipment: "
                    f"{equipment_id}"
                )

        if isinstance(
            assigned_policy_id,
            str,
        ) and (
            assigned_policy_id
            not in policy_id_set
        ):
            errors.append(
                f"Assignment[{assignment_index}] "
                "references unknown Policy: "
                f"{assigned_policy_id}"
            )

    assignment_counts = Counter(
        assignment_equipment_ids
    )

    duplicate_assignments = sorted(
        equipment_id
        for equipment_id, count
        in assignment_counts.items()
        if count > 1
    )

    for equipment_id in duplicate_assignments:
        errors.append(
            "Equipment has more than one "
            "Transition Policy assignment: "
            f"{equipment_id}"
        )

    assigned_equipment_set = set(
        assignment_equipment_ids
    )

    missing_active_assignments = sorted(
        active_equipment_ids
        - assigned_equipment_set
    )

    for equipment_id in (
        missing_active_assignments
    ):
        errors.append(
            "ACTIVE Equipment has no "
            "Transition Policy assignment: "
            f"{equipment_id}"
        )

    inactive_assigned_equipment = sorted(
        assigned_equipment_set
        - active_equipment_ids
    )

    for equipment_id in (
        inactive_assigned_equipment
    ):
        if equipment_id in (
            registry_equipment_set
        ):
            warnings.append(
                "Non-ACTIVE Equipment has a "
                "Transition Policy assignment: "
                f"{equipment_id}"
            )

    used_policy_ids = {
        assignment.get("policy_id")
        for assignment in assignments
        if isinstance(assignment, dict)
        and isinstance(
            assignment.get("policy_id"),
            str,
        )
    }

    unused_policy_ids = sorted(
        policy_id_set - used_policy_ids
    )

    for policy_id in unused_policy_ids:
        warnings.append(
            f"Policy is defined but unused: {policy_id}"
        )

    return errors, warnings


def print_messages(
    title: str,
    messages: list[str],
) -> None:
    if not messages:
        return

    print()
    print(title)

    for message in messages:
        print(f"  - {message}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Validate Factory AX Lab Equipment "
            "Phase Transition Policy."
        )
    )

    parser.add_argument(
        "--policy",
        type=Path,
        default=DEFAULT_POLICY_PATH,
        help=(
            "Transition Policy JSON path. "
            f"Default: {DEFAULT_POLICY_PATH}"
        ),
    )

    parser.add_argument(
        "--schema",
        type=Path,
        default=DEFAULT_SCHEMA_PATH,
        help=(
            "Transition Policy JSON Schema path. "
            f"Default: {DEFAULT_SCHEMA_PATH}"
        ),
    )

    parser.add_argument(
        "--registry",
        type=Path,
        default=DEFAULT_REGISTRY_PATH,
        help=(
            "Plant Registry JSON path. "
            f"Default: {DEFAULT_REGISTRY_PATH}"
        ),
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()

    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Transition Policy Validator ==="
    )
    print(f"Policy   : {args.policy}")
    print(f"Schema   : {args.schema}")
    print(f"Registry : {args.registry}")
    print()

    try:
        schema = load_json(
            args.schema
        )
        policy = load_json(
            args.policy
        )
        registry = load_json(
            args.registry
        )

    except TransitionPolicyValidationError as error:
        print(f"LOAD FAILED: {error}")
        return 2

    schema_document_errors = (
        validate_schema_document(
            schema
        )
    )

    if schema_document_errors:
        print_messages(
            "SCHEMA DEFINITION ERRORS:",
            schema_document_errors,
        )
        print()
        print("RESULT: FAILED")
        return 2

    schema_errors = (
        validate_policy_against_schema(
            policy,
            schema,
        )
    )

    if schema_errors:
        print_messages(
            "POLICY SCHEMA ERRORS:",
            schema_errors,
        )
        print()
        print("RESULT: FAILED")
        return 1

    semantic_errors, warnings = (
        validate_policy_semantics(
            policy=policy,
            registry=registry,
        )
    )

    print("Schema validation   : PASS")

    if semantic_errors:
        print("Semantic validation : FAIL")
    else:
        print("Semantic validation : PASS")

    print(
        "Policies            : "
        f"{len(policy.get('policies', []))}"
    )
    print(
        "Assignments         : "
        f"{len(policy.get('assignments', []))}"
    )

    print_messages(
        "WARNINGS:",
        warnings,
    )

    print_messages(
        "SEMANTIC ERRORS:",
        semantic_errors,
    )

    if semantic_errors:
        print()
        print("RESULT: FAILED")
        return 1

    print()
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())