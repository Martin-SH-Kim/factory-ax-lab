from pathlib import Path
import shutil

TARGET = Path('opcua-collector/collector.py')
BACKUP = Path('opcua-collector/collector.before_canonical_builder.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

# Minimal import additions.
if 'import uuid\n' not in text:
    anchor = 'import sys\n'
    if anchor not in text:
        raise SystemExit('Import anchor not found.')
    text = text.replace(anchor, anchor + 'import uuid\n', 1)

if 'from datetime import datetime, timezone\n' not in text:
    # Preserve an existing datetime import if present.
    if 'from datetime import datetime\n' in text:
        text = text.replace(
            'from datetime import datetime\n',
            'from datetime import datetime, timezone\n',
            1,
        )
    else:
        anchor = 'import uuid\n'
        text = text.replace(
            anchor,
            anchor + 'from datetime import datetime, timezone\n',
            1,
        )

# Add immutable telemetry identity constants near Batch constants.
anchor = 'UNKNOWN_BATCH_ID = "UNKNOWN"\n'
constants = '''UNKNOWN_BATCH_ID = "UNKNOWN"\n\nTELEMETRY_SCHEMA_VERSION = "2.1"\nFACTORY_AX_TELEMETRY_NAMESPACE = uuid.UUID(\n    "2f30b405-2d7b-5c3d-b7d3-89be8cdf6773"\n)\n'''
if 'FACTORY_AX_TELEMETRY_NAMESPACE' not in text:
    if anchor not in text:
        raise SystemExit('Batch constant anchor not found.')
    text = text.replace(anchor, constants, 1)

# Add builder immediately before get_opcua_quality to avoid touching existing read/write code.
anchor = 'def get_opcua_quality(status_code) -> str:\n'
helpers = r'''def canonical_timestamp(value) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        normalized = str(value).strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        parsed = datetime.fromisoformat(normalized)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return (
        parsed.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def get_status_code_value(record: dict) -> int:
    status_code = str(record.get("status_code", ""))
    if "value=0" in status_code:
        return 0
    return -1


def build_canonical_telemetry_record(
    plant_id: str,
    batch_id: str | None,
    record: dict,
) -> dict:
    collected_at = canonical_timestamp(
        record["timestamp"]
    )

    source_timestamp = record.get(
        "source_timestamp"
    )

    if source_timestamp is not None:
        identity_mode = "SOURCE_TIMESTAMP"
        source_timestamp = canonical_timestamp(
            source_timestamp
        )
        identity_timestamp = source_timestamp
    else:
        identity_mode = "COLLECTION_FALLBACK"
        identity_timestamp = collected_at

    normalized_batch_id = batch_id
    if normalized_batch_id in {
        None,
        "",
        UNKNOWN_BATCH_ID,
    }:
        normalized_batch_id = None

    canonical_key = "|".join(
        [
            plant_id,
            record["plc_id"],
            record["tag_id"],
            identity_timestamp,
        ]
    )

    observation_id = str(
        uuid.uuid5(
            FACTORY_AX_TELEMETRY_NAMESPACE,
            canonical_key,
        )
    )

    value = record.get("value")
    value_numeric = None
    value_text = None

    if isinstance(value, bool):
        value_text = str(value)
    elif isinstance(value, (int, float)):
        value_numeric = float(value)
    elif value is not None:
        value_text = str(value)

    status_code_value = get_status_code_value(
        record
    )

    return {
        "telemetry_schema_version": (
            TELEMETRY_SCHEMA_VERSION
        ),
        "observation_id": observation_id,
        "observation_identity_mode": identity_mode,
        "plant_id": plant_id,
        "tag_id": record["tag_id"],
        "plc_id": record["plc_id"],
        "process_id": record["process_id"],
        "equipment_id": record["equipment_id"],
        "measurement_type": record[
            "measurement_type"
        ],
        "batch_id": normalized_batch_id,
        "value_numeric": value_numeric,
        "value_text": value_text,
        "source_timestamp": source_timestamp,
        "collected_at": collected_at,
        "opcua_good": status_code_value == 0,
        "status_code_value": status_code_value,
        "quality_status": record.get(
            "quality_status",
            "UNKNOWN",
        ),
    }


def build_canonical_telemetry_batch(
    plant_id: str,
    batch_id: str | None,
    records,
) -> list[dict]:
    return [
        build_canonical_telemetry_record(
            plant_id,
            batch_id,
            record,
        )
        for record in records
    ]


'''
if 'def build_canonical_telemetry_record(' not in text:
    if anchor not in text:
        raise SystemExit('get_opcua_quality anchor not found.')
    text = text.replace(anchor, helpers + anchor, 1)

# Generate canonical records immediately before existing storage writes.
anchor = '            saved_count = insert_tag_telemetry_batch(values.values())\n'
insert = '''            canonical_records = (\n                build_canonical_telemetry_batch(\n                    PLANT_ID,\n                    context["batch_id"],\n                    values.values(),\n                )\n            )\n            canonical_mode_counts = Counter(\n                record["observation_identity_mode"]\n                for record in canonical_records\n            )\n\n            saved_count = insert_tag_telemetry_batch(values.values())\n'''
if 'canonical_records = (' not in text:
    if anchor not in text:
        raise SystemExit('SQLite write anchor not found.')
    text = text.replace(anchor, insert, 1)

# Minimal log visibility. Existing writes and counters remain unchanged.
anchor = '            print(f"PHASE COUNTS   : {dict(phase_counts)}")\n'
log = '''            print(f"PHASE COUNTS   : {dict(phase_counts)}")\n            print(\n                "CANONICAL       : "\n                f"{len(canonical_records)}/{len(values)} "\n                f"| IDENTITY={dict(canonical_mode_counts)}"\n            )\n'''
if 'CANONICAL       :' not in text:
    if anchor not in text:
        raise SystemExit('Collector summary log anchor not found.')
    text = text.replace(anchor, log, 1)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('TELEMETRY_SCHEMA_VERSION = 2.1')
print('CANONICAL_BUILDER = ENABLED')
print('STORAGE_WRITES_CHANGED = False')
print('SQLITE_V21_WRITE_CHANGED = False')
print('INFLUX_V21_WRITE_CHANGED = False')
print('PY_COMPILE = OK')
