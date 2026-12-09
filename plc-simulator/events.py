import json
import uuid
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).parent.parent

EVENT_LOG_FILE = (
    PROJECT_ROOT
    / "data"
    / "plc_events.jsonl"
)

ASSET_ID = "Reactor001"
SOURCE_ID = "PLC_SIM_001"

_sequence_number = 0


def next_sequence_number():
    global _sequence_number

    _sequence_number += 1

    return _sequence_number


def create_event(
    event_type,
    event_category,
    message,
    severity="INFO",
    batch_id=None,
    correlation_id=None,
    payload=None,
):
    event_id = str(uuid.uuid4())

    if correlation_id is None:
        correlation_id = batch_id

    event = {
        "event_id": event_id,
        "event_type": event_type,
        "event_category": event_category,
        "source": SOURCE_ID,
        "asset_id": ASSET_ID,
        "timestamp": datetime.now().astimezone().isoformat(
            timespec="milliseconds"
        ),
        "severity": severity,
        "message": message,
        "batch_id": batch_id,
        "correlation_id": correlation_id,
        "sequence_number": next_sequence_number(),
        "payload": payload or {},
    }

    return event


def write_event(event):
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
    severity="INFO",
    batch_id=None,
    correlation_id=None,
    payload=None,
):
    event = create_event(
        event_type=event_type,
        event_category=event_category,
        message=message,
        severity=severity,
        batch_id=batch_id,
        correlation_id=correlation_id,
        payload=payload,
    )

    write_event(event)

    print(
        f"[EVENT] "
        f"{event['event_type']} | "
        f"SEQ={event['sequence_number']} | "
        f"SEVERITY={event['severity']}"
    )

    return event