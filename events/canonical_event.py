import uuid
from datetime import datetime, timezone

EVENT_SCHEMA_VERSION = "2.0"
FACTORY_AX_EVENT_NAMESPACE = uuid.UUID(
    "7fd8aa98-33c8-5d97-b04e-e936355fb006"
)


def canonical_timestamp(value) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        normalized = str(value).strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        parsed = datetime.fromisoformat(normalized)

    if parsed.tzinfo is None:
        raise ValueError("event timestamp must include timezone information")

    return (
        parsed.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def make_event_id(
    *,
    plant_id: str,
    source: str,
    event_type: str,
    subject_type: str,
    subject_id: str,
    timestamp,
    transition_identity: str,
) -> tuple[str, str]:
    event_time = canonical_timestamp(timestamp)
    canonical_key = "|".join(
        [
            plant_id,
            source,
            event_type,
            subject_type,
            subject_id,
            event_time,
            transition_identity,
        ]
    )
    return (
        str(uuid.uuid5(FACTORY_AX_EVENT_NAMESPACE, canonical_key)),
        canonical_key,
    )


def build_canonical_event(
    *,
    event_type: str,
    event_category: str,
    subject_type: str,
    subject_id: str,
    timestamp,
    severity: str,
    source: str,
    plant_id: str,
    message: str,
    payload: dict,
    transition_identity: str,
    sequence_number: int,
    plc_id: str | None = None,
    process_id: str | None = None,
    equipment_id: str | None = None,
    tag_id: str | None = None,
    batch_id: str | None = None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
) -> dict:
    event_time = canonical_timestamp(timestamp)
    event_id, _ = make_event_id(
        plant_id=plant_id,
        source=source,
        event_type=event_type,
        subject_type=subject_type,
        subject_id=subject_id,
        timestamp=event_time,
        transition_identity=transition_identity,
    )

    if causation_id == event_id:
        raise ValueError("causation_id must not equal event_id")

    return {
        "event_schema_version": EVENT_SCHEMA_VERSION,
        "event_id": event_id,
        "event_type": event_type,
        "event_category": event_category,
        "subject_type": subject_type,
        "subject_id": subject_id,
        "timestamp": event_time,
        "severity": severity,
        "source": source,
        "plant_id": plant_id,
        "plc_id": plc_id,
        "process_id": process_id,
        "equipment_id": equipment_id,
        "tag_id": tag_id,
        "batch_id": batch_id,
        "correlation_id": correlation_id,
        "causation_id": causation_id,
        "sequence_number": sequence_number,
        "message": message,
        "payload": dict(payload),
    }


def build_data_quality_event(
    *,
    event_type: str,
    tag_id: str,
    timestamp,
    plant_id: str,
    plc_id: str,
    process_id: str,
    equipment_id: str,
    batch_id: str | None,
    previous_status: str,
    current_status: str,
    correlation_id: str,
    sequence_number: int,
    payload: dict,
    causation_id: str | None = None,
) -> dict:
    severity = "WARNING" if current_status in {"STALE", "BAD"} else "INFO"
    transition_identity = f"{previous_status}|{current_status}"

    if current_status == "STALE":
        message = f"{tag_id} data became stale"
    elif current_status == "BAD":
        message = f"{tag_id} data quality became bad"
    else:
        message = f"{tag_id} data quality recovered to {current_status}"

    return build_canonical_event(
        event_type=event_type,
        event_category="DATA_QUALITY",
        subject_type="TAG",
        subject_id=tag_id,
        timestamp=timestamp,
        severity=severity,
        source="OPC_UA_COLLECTOR",
        plant_id=plant_id,
        plc_id=plc_id,
        process_id=process_id,
        equipment_id=equipment_id,
        tag_id=tag_id,
        batch_id=batch_id,
        correlation_id=correlation_id,
        causation_id=causation_id,
        sequence_number=sequence_number,
        message=message,
        payload={
            "previous_status": previous_status,
            "current_status": current_status,
            **payload,
        },
        transition_identity=transition_identity,
    )
