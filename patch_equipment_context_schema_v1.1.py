import json
import shutil
from pathlib import Path

TARGET = Path("config/equipment_context.schema.json")
BACKUP = Path("config/equipment_context.schema.before_startup_phase.json")

if not TARGET.exists():
    raise SystemExit(f"Schema not found: {TARGET.resolve()}")

with TARGET.open("r", encoding="utf-8") as file:
    schema = json.load(file)

properties = schema.get("properties")
required = schema.get("required")
if not isinstance(properties, dict) or not isinstance(required, list):
    raise SystemExit("Invalid Equipment Context schema structure.")

# Version this contract because new fields become required.
if properties.get("schema_version", {}).get("const") not in {"1.0", "1.1"}:
    raise SystemExit("Unexpected schema_version contract.")

schema["$id"] = "urn:factory-ax-lab:schema:equipment-context:1.1"
schema["title"] = "Factory AX Lab V2 Equipment Context v1.1"
properties["schema_version"] = {
    "type": "string",
    "const": "1.1"
}

# Insert the phase fields directly after operating_state while preserving order.
new_properties = {}
for key, value in properties.items():
    new_properties[key] = value
    if key == "operating_state":
        new_properties["operating_phase"] = {
            "type": "string",
            "enum": [
                "INACTIVE",
                "STARTING",
                "RAMPING",
                "STABLE",
                "STOPPING",
                "UNKNOWN"
            ]
        }
        new_properties["phase_seconds"] = {
            "type": "integer",
            "minimum": 0
        }

schema["properties"] = new_properties

for field in ("operating_phase", "phase_seconds"):
    if field not in required:
        state_index = required.index("operating_state") + 1
        required.insert(state_index, field)

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

temporary = TARGET.with_suffix(TARGET.suffix + ".tmp")
with temporary.open("w", encoding="utf-8") as file:
    json.dump(schema, file, indent=2, ensure_ascii=False)
    file.write("\n")
temporary.replace(TARGET)

# Reload to verify persisted JSON and contract.
with TARGET.open("r", encoding="utf-8") as file:
    check = json.load(file)

assert check["properties"]["schema_version"]["const"] == "1.1"
assert "operating_phase" in check["required"]
assert "phase_seconds" in check["required"]
assert check["properties"]["phase_seconds"]["minimum"] == 0

print("UPDATED =", TARGET)
print("BACKUP =", BACKUP)
print("SCHEMA_VERSION = 1.1")
print("OPERATING_PHASE = REQUIRED")
print("PHASE_SECONDS = REQUIRED")
print("JSON_VALID = True")
