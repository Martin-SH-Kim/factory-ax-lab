import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).parent.parent

EVENT_LOG_FILE = (
    PROJECT_ROOT
    / "data"
    / "events_v2.jsonl"
)

_sequence_number = 0


def next_sequence_number() -> int:
    global _sequence_number

    _sequence_number += 1

    return _sequence_number


def create_event(
    event_type,
    event_category,
    message,
    source,
    plant_id,
    severity="INFO",
    plc_id=None,
    process_id=None,
    equipment_id=None,
    tag_id=None,
    correlation_id=None,
    payload=None,
):
    event = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "event_category": event_category,
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(
            timespec="milliseconds"
        ),
        "severity": severity,
        "message": message,
        "source": source,
        "plant_id": plant_id,
        "plc_id": plc_id,
        "process_id": process_id,
        "equipment_id": equipment_id,
        "tag_id": tag_id,
        "correlation_id": correlation_id,
        "sequence_number": (
            next_sequence_number()
        ),
        "payload": payload or {},
    }

    return event


def write_event(event) -> None:
    EVENT_LOG_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with open(
        EVENT_LOG_FILE,
        "a",
        encoding="utf-8",
    ) as file:
        file.write(
            json.dumps(
                event,
                ensure_ascii=False,
            )
            + "\n"
        )


def publish_event(
    event_type,
    event_category,
    message,
    source,
    plant_id,
    severity="INFO",
    plc_id=None,
    process_id=None,
    equipment_id=None,
    tag_id=None,
    correlation_id=None,
    payload=None,
):
    event = create_event(
        event_type=event_type,
        event_category=event_category,
        message=message,
        source=source,
        plant_id=plant_id,
        severity=severity,
        plc_id=plc_id,
        process_id=process_id,
        equipment_id=equipment_id,
        tag_id=tag_id,
        correlation_id=correlation_id,
        payload=payload,
    )

    write_event(event)

    print(
        f"[EVENT] "
        f"{event['event_type']} | "
        f"TAG={event['tag_id']} | "
        f"SEQ={event['sequence_number']} | "
        f"SEVERITY={event['severity']}"
    )

    return event