import json
import shutil
from pathlib import Path

TARGET = Path("config/analytics_policy.schema.json")
BACKUP = Path(
    "config/analytics_policy.schema.before_equipment_phases.json"
)

PHASE_VALUES = [
    "INACTIVE",
    "STARTING",
    "RAMPING",
    "STABLE",
    "STOPPING",
    "UNKNOWN",
]


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def write_json_atomic(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
        file.write("\n")
    temporary.replace(path)


def find_applicable_when_property_sets(value) -> list[dict]:
    matches = []

    if isinstance(value, dict):
        properties = value.get("properties")

        if (
            isinstance(properties, dict)
            and "batch_states" in properties
        ):
            matches.append(properties)

        for child in value.values():
            matches.extend(
                find_applicable_when_property_sets(child)
            )

    elif isinstance(value, list):
        for child in value:
            matches.extend(
                find_applicable_when_property_sets(child)
            )

    return matches


def main() -> None:
    if not TARGET.exists():
        raise SystemExit(
            f"Schema not found: {TARGET.resolve()}"
        )

    schema = load_json(TARGET)
    property_sets = find_applicable_when_property_sets(
        schema
    )

    if not property_sets:
        raise SystemExit(
            "No applicable_when schema containing "
            "batch_states was found."
        )

    equipment_phase_schema = {
        "type": "array",
        "items": {
            "type": "string",
            "enum": PHASE_VALUES,
        },
        "uniqueItems": True,
        "minItems": 1,
    }

    changed = 0
    already_present = 0

    for properties in property_sets:
        existing = properties.get(
            "equipment_phases"
        )

        if existing is None:
            properties[
                "equipment_phases"
            ] = equipment_phase_schema
            changed += 1
            continue

        if existing != equipment_phase_schema:
            raise SystemExit(
                "equipment_phases already exists with "
                "a different contract. No changes written."
            )

        already_present += 1

    if changed == 0:
        print("NO_CHANGE = equipment_phases already present")
        print("MATCHED_APPLICABILITY_SCHEMAS =", len(property_sets))
        print("JSON_VALID = True")
        return

    if not BACKUP.exists():
        shutil.copy2(TARGET, BACKUP)

    write_json_atomic(TARGET, schema)

    check = load_json(TARGET)
    checked_property_sets = (
        find_applicable_when_property_sets(check)
    )

    if not checked_property_sets:
        raise SystemExit(
            "Post-write verification failed: no "
            "applicability schemas found."
        )

    for properties in checked_property_sets:
        contract = properties.get(
            "equipment_phases"
        )

        if contract != equipment_phase_schema:
            raise SystemExit(
                "Post-write verification failed for "
                "equipment_phases."
            )

    print("UPDATED =", TARGET)
    print("BACKUP =", BACKUP)
    print(
        "MATCHED_APPLICABILITY_SCHEMAS =",
        len(checked_property_sets),
    )
    print("UPDATED_SCHEMAS =", changed)
    print("ALREADY_PRESENT =", already_present)
    print("EQUIPMENT_PHASES =", PHASE_VALUES)
    print("MIN_ITEMS = 1")
    print("UNIQUE_ITEMS = True")
    print("JSON_VALID = True")


if __name__ == "__main__":
    main()
