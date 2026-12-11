import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd()
EVENTS_DIR = ROOT / "events"
SCHEMA_PATH = ROOT / "config" / "event.schema.json"

if str(EVENTS_DIR) not in sys.path:
    sys.path.insert(0, str(EVENTS_DIR))

from canonical_event import build_data_quality_event  # noqa: E402
from event_publisher import EventPublisher, EventValidationError  # noqa: E402


def check(name, condition, details=""):
    ok = bool(condition)
    print(f"  {name} = {'PASS' if ok else 'FAIL'}")
    if not ok and details:
        print("   ", details)
    return ok


def read_jsonl(path):
    if not path.exists():
        return []
    result = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if line:
                result.append(json.loads(line))
    return result


def main():
    print("=== Factory AX Lab V2 Event Publisher Self-Test ===")
    print("SCHEMA =", SCHEMA_PATH)
    print("TEST_STORE = temporary JSONL")

    results = []
    temp_dir = Path(tempfile.mkdtemp(prefix="factory_ax_event_publisher_"))
    store = temp_dir / "events_v2_test.jsonl"

    try:
        publisher = EventPublisher(
            schema_path=SCHEMA_PATH,
            event_store_path=store,
        )

        episode_id = "QUALITY-EPISODE-PUBLISHER-TEST-0001"

        detected = build_data_quality_event(
            event_type="DATA_QUALITY_STALE_DETECTED",
            tag_id="TAG-00001",
            timestamp="2026-12-11T06:31:00.100000Z",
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

        retry = build_data_quality_event(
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

        first = publisher.publish(detected)
        second = publisher.publish(retry)
        third = publisher.publish(cleared)
        events = read_jsonl(store)

        print("\nPUBLISH_RESULTS:")
        print("  DETECTED =", first)
        print("  RETRY =", second)
        print("  CLEARED =", third)
        print("  JSONL_LINES =", len(events))

        results.append(check("detected_appended", first is True))
        results.append(check("retry_not_appended", second is False))
        results.append(check("cleared_appended", third is True))
        results.append(check("jsonl_exactly_two_lines", len(events) == 2))
        results.append(check(
            "event_ids_in_order",
            len(events) == 2
            and events[0]["event_id"] == detected["event_id"]
            and events[1]["event_id"] == cleared["event_id"],
        ))
        results.append(check(
            "same_episode_correlation",
            len(events) == 2
            and events[0]["correlation_id"] == episode_id
            and events[1]["correlation_id"] == episode_id,
        ))
        results.append(check(
            "cleared_causation_preserved",
            len(events) == 2
            and events[1]["causation_id"] == detected["event_id"],
        ))
        results.append(check("known_event_count_two", publisher.known_event_count() == 2))
        results.append(check("contains_detected", publisher.contains(detected["event_id"])))
        results.append(check("contains_cleared", publisher.contains(cleared["event_id"])))

        # Reopen the existing JSONL store. Idempotency must survive process restart.
        restarted = EventPublisher(
            schema_path=SCHEMA_PATH,
            event_store_path=store,
        )
        replay_after_restart = restarted.publish(detected)
        events_after_restart = read_jsonl(store)
        results.append(check("restart_loaded_two_ids", restarted.known_event_count() == 2))
        results.append(check("replay_after_restart_suppressed", replay_after_restart is False))
        results.append(check("restart_keeps_two_lines", len(events_after_restart) == 2))

        # Invalid semantic relation must be rejected before append.
        invalid = dict(cleared)
        invalid["causation_id"] = invalid["event_id"]
        rejected = False
        try:
            restarted.publish(invalid)
        except EventValidationError:
            rejected = True
        results.append(check("invalid_self_causation_rejected", rejected))
        results.append(check("invalid_event_not_appended", len(read_jsonl(store)) == 2))

        # Batch publisher should append no duplicates for already-known events.
        batch_result = restarted.publish_batch([detected, cleared])
        results.append(check(
            "batch_duplicate_count_two",
            batch_result == {"appended": 0, "duplicates": 2},
            str(batch_result),
        ))
        results.append(check("batch_keeps_two_lines", len(read_jsonl(store)) == 2))

        print("\nFINAL_STORE:")
        for event in read_jsonl(store):
            print(
                " ",
                event["event_type"],
                "|", event["event_id"],
                "|", event["correlation_id"],
                "| cause=", event["causation_id"],
            )

        total = len(results)
        passed = sum(results)
        print("\nTESTS =", total)
        print("PASSED =", passed)
        print("FAILED =", total - passed)
        print("PUBLISHER_VALID =", passed == total)
        print("PRODUCTION_EVENT_STORE_MODIFIED = False")
        return 0 if passed == total else 1
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
