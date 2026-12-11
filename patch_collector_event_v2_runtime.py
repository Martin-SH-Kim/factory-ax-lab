from pathlib import Path
import shutil

TARGET = Path('opcua-collector/collector.py')
BACKUP = Path('opcua-collector/collector.before_event_v2_runtime.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

# 1) Imports: events/ modules are already expected to be under PROJECT_ROOT/events.
anchor = 'from influxdb.database_v21 import write_canonical_telemetry_batch\n'
imports = anchor + '''\nEVENTS_DIR = PROJECT_ROOT / "events"\nif str(EVENTS_DIR) not in sys.path:\n    sys.path.insert(0, str(EVENTS_DIR))\n\nfrom canonical_event import build_data_quality_event\nfrom event_publisher import EventPublisher\nfrom quality_episode_manager import DataQualityEpisodeManager\n'''
if 'from quality_episode_manager import DataQualityEpisodeManager' not in text:
    if anchor not in text:
        raise SystemExit('Import anchor not found.')
    text = text.replace(anchor, imports, 1)

# 2) Add one focused helper beside the existing legacy quality publisher.
anchor = '\n\ndef build_telemetry_record(\n'
helper = r'''


def publish_quality_transition_v2(
    *,
    episode_manager,
    event_publisher,
    registry: dict,
    tag_id: str,
    tag: dict,
    quality: dict,
    current_status: str,
    timestamp,
    batch_id,
) -> bool:
    episode_transition = episode_manager.observe(
        tag_id=tag_id,
        current_status=current_status,
        timestamp=timestamp.isoformat(),
    )

    if episode_transition.action == "NONE":
        return False

    if episode_transition.action not in {
        "DETECTED",
        "CHANGED",
        "CLEARED",
    }:
        return False

    previous_status = episode_transition.previous_status

    if episode_transition.action == "DETECTED":
        event_type = (
            "DATA_QUALITY_BAD_DETECTED"
            if current_status == "BAD"
            else "DATA_QUALITY_STALE_DETECTED"
        )
    elif episode_transition.action == "CLEARED":
        event_type = (
            "DATA_QUALITY_STALE_CLEARED"
            if previous_status == "STALE"
            else "DATA_QUALITY_RECOVERED"
        )
    else:
        event_type = (
            "DATA_QUALITY_BAD_DETECTED"
            if current_status == "BAD"
            else "DATA_QUALITY_STALE_DETECTED"
        )

    event = build_data_quality_event(
        event_type=event_type,
        tag_id=tag_id,
        timestamp=timestamp,
        plant_id=registry["plant"]["plant_id"],
        plc_id=tag["plc_id"],
        process_id=tag["process_id"],
        equipment_id=tag["equipment_id"],
        batch_id=(
            None
            if batch_id in {None, "", UNKNOWN_BATCH_ID}
            else batch_id
        ),
        previous_status=previous_status,
        current_status=current_status,
        correlation_id=episode_transition.correlation_id,
        sequence_number=episode_transition.sequence_number,
        causation_id=episode_transition.causation_id,
        payload={
            "measurement_type": tag["measurement_type"],
            "quality_profile": quality["quality_profile"],
            "age_seconds": quality["age_seconds"],
            "stale_threshold_sec": quality["stale_threshold_sec"],
            "opcua_quality": quality["opcua_quality"],
            "freshness": quality["freshness"],
        },
    )

    appended = event_publisher.publish(event)

    if (
        appended
        and episode_transition.action == "DETECTED"
    ):
        episode_manager.register_detected_event(
            tag_id,
            event["event_id"],
        )

    return appended
'''
if 'def publish_quality_transition_v2(' not in text:
    if anchor not in text:
        raise SystemExit('build_telemetry_record anchor not found.')
    text = text.replace(anchor, helper + anchor, 1)

# 3) Runtime objects: create once, next to previous_quality_status initialization.
anchor = '        previous_quality_status = {tag_id: None for tag_id in tag_nodes}\n'
init = anchor + '''        quality_episode_manager = DataQualityEpisodeManager()\n        event_v2_publisher = EventPublisher(\n            schema_path=PROJECT_ROOT / "config" / "event.schema.json",\n            event_store_path=PROJECT_ROOT / "data" / "events_v2.jsonl",\n        )\n        event_v2_published_count = 0\n'''
if 'quality_episode_manager = DataQualityEpisodeManager()' not in text:
    if anchor not in text:
        raise SystemExit('previous_quality_status initialization anchor not found.')
    text = text.replace(anchor, init, 1)

# 4) Observe every quality state. Keep legacy transition publishing unchanged.
anchor = '''                    previous_quality_status[tag_id] = current_status\n                    values[tag_id] = build_telemetry_record(\n'''
integration = '''                    if publish_quality_transition_v2(\n                        episode_manager=quality_episode_manager,\n                        event_publisher=event_v2_publisher,\n                        registry=registry,\n                        tag_id=tag_id,\n                        tag=tag,\n                        quality=quality,\n                        current_status=current_status,\n                        timestamp=timestamp,\n                        batch_id=context["batch_id"],\n                    ):\n                        event_v2_published_count += 1\n\n                    previous_quality_status[tag_id] = current_status\n                    values[tag_id] = build_telemetry_record(\n'''
if 'episode_manager=quality_episode_manager' not in text:
    if anchor not in text:
        raise SystemExit('quality integration anchor not found.')
    text = text.replace(anchor, integration, 1)

# 5) Add visibility without changing existing counters.
anchor = '                f"V21_INFLUX_SAVED={v21_influx_saved_count} | "\n'
log = anchor + '                f"EVENT_V2={event_v2_published_count} | "\n'
if 'f"EVENT_V2={event_v2_published_count} | "' not in text:
    if anchor not in text:
        raise SystemExit('V21_INFLUX_SAVED log anchor not found.')
    text = text.replace(anchor, log, 1)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')
if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)
TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('EVENT_V2_RUNTIME = ENABLED')
print('EVENT_V2_STORE = data/events_v2.jsonl')
print('LEGACY_QUALITY_EVENT = PRESERVED')
print('TELEMETRY_WRITES = UNCHANGED')
print('PY_COMPILE = OK')
