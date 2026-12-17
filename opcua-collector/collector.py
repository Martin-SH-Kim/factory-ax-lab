import asyncio
import json
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from asyncua import Client
from asyncua.ua.uaerrors import UaStatusCodeError


PROJECT_ROOT = Path(__file__).parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rtdb.database_v2 import insert_tag_telemetry_batch
from rtdb.database_v21 import insert_canonical_telemetry_batch
from influxdb.database_v2 import write_tag_telemetry_batch
from influxdb.database_v21 import write_canonical_telemetry_batch

EVENTS_DIR = PROJECT_ROOT / "events"
if str(EVENTS_DIR) not in sys.path:
    sys.path.insert(0, str(EVENTS_DIR))

from canonical_event import build_data_quality_event
from event_publisher import EventPublisher
from quality_episode_manager import DataQualityEpisodeManager
from events.publisher_v2 import publish_event
from aas.adapter_v2 import sync_data_quality_snapshot
from ax_analyzer.analyzer_v2 import analyze_snapshot

# ---------------------------------------------------------------------------
# Equipment Phase Runtime Core
# ---------------------------------------------------------------------------

EVENT_RUNTIME_DIR = PROJECT_ROOT / "event-runtime"
if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(EVENT_RUNTIME_DIR))

from models import (
    Observation,
    ObservationQuality,
    SourceType,
)
from state_machine import (
    EquipmentPhaseStateMachine,
    ProcessStatus,
)

from transition_policy import (
    TransitionPolicyEvaluator,
    compile_transition_policy_set,
)

from validate_transition_policy import (
    validate_policy_against_schema,
    validate_policy_semantics,
    validate_schema_document,
)

from sqlite_event_store import (
    SQLiteEquipmentPhaseEventStore,
)
from equipment_phase_recovery import (
    rebuild_equipment_phase_states,
)
from recovery_policy import (
    RecoveryPolicyValidator,
    filter_events_for_recovery,
    format_recovery_policy_summary,
)


PLANT_REGISTRY_FILE = PROJECT_ROOT / "config" / "plant_registry.json"

EQUIPMENT_PHASE_POLICY_FILE = (
    PROJECT_ROOT
    / "config"
    / "equipment_phase_transition_policy.json"
)

EQUIPMENT_PHASE_POLICY_SCHEMA_FILE = (
    PROJECT_ROOT
    / "event-runtime"
    / "schemas"
    / "equipment_phase_transition_policy.schema.json"
)

COLLECTION_INTERVAL_SEC = 1

BATCH_STATE_NODE_ID = "PlantContext.BatchState"
BATCH_ID_NODE_ID = "PlantContext.BatchId"
UNKNOWN_BATCH_STATE = "UNKNOWN"
UNKNOWN_BATCH_ID = "UNKNOWN"

TELEMETRY_SCHEMA_VERSION = "2.1"
FACTORY_AX_TELEMETRY_NAMESPACE = uuid.UUID(
    "2f30b405-2d7b-5c3d-b7d3-89be8cdf6773"
)

EQUIPMENT_CONTEXT_PREFIX = "EquipmentContext"
EQUIPMENT_CONTEXT_SCALAR_FIELDS = {
    "operating_state": "OperatingState",
    "operating_phase": "OperatingPhase",
    "phase_seconds": "PhaseSeconds",
    "operating_mode": "OperatingMode",
    "commanded_state": "CommandedState",
    "availability_state": "AvailabilityState",
    "observed_at": "ObservedAt",
}
EQUIPMENT_CONTEXT_SOURCE_FIELDS = {
    "source_type": "SourceType",
    "source_id": "SourceId",
}
EQUIPMENT_CONTEXT_SERVICE_FIELDS = {
    "steam": "Steam",
    "cooling_water": "CoolingWater",
    "compressed_air": "CompressedAir",
}
EQUIPMENT_CONTEXT_TARGET_FIELDS = {
    "steam_flow": "SteamFlow",
    "cooling_water_flow": "CoolingWaterFlow",
}


# Equipment Phase Runtime integration.
#
# OperatingPhase is not treated as a normal telemetry tag.  It is equipment
# runtime evidence and therefore carries its own OPC UA provenance into the
# Equipment Phase Runtime Core.
EQUIPMENT_PHASE_FIELD = "operating_phase"

# Phase freshness is intentionally not inferred from an unrelated telemetry
# tag quality profile.  For the first integration boundary, an OPC UA Phase
# observation is trusted when:
#   1. StatusCode is GOOD, and
#   2. SourceTimestamp exists.
#
# A formal Equipment Context freshness policy can be introduced later without
# coupling Equipment Phase to the telemetry-tag quality model.


def load_plant_registry() -> dict:
    with open(PLANT_REGISTRY_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def load_json_object(
    path: Path,
    *,
    label: str,
) -> dict:
    """
    Load one JSON configuration document as an object.

    Collector bootstrap treats configuration load failures as startup
    failures. No empty or synthetic fallback configuration is created.
    """
    if not path.exists():
        raise RuntimeError(
            f"{label} does not exist: {path}"
        )

    if not path.is_file():
        raise RuntimeError(
            f"{label} is not a file: {path}"
        )

    try:
        with path.open(
            "r",
            encoding="utf-8",
        ) as file:
            document = json.load(file)

    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"{label} contains invalid JSON: "
            f"line {error.lineno}, "
            f"column {error.colno}: "
            f"{error.msg}"
        ) from error

    except OSError as error:
        raise RuntimeError(
            f"Unable to read {label}: {error}"
        ) from error

    if not isinstance(document, dict):
        raise RuntimeError(
            f"{label} root must be a JSON object."
        )

    return document


def build_equipment_phase_policy_evaluator(
    registry: dict,
) -> TransitionPolicyEvaluator:
    """
    Build the validated Equipment Phase Transition Policy evaluator.

    Bootstrap sequence
    ------------------
    1. Load Policy JSON.
    2. Load Policy JSON Schema.
    3. Validate the Schema definition itself.
    4. Validate Policy structure against the Schema.
    5. Validate Policy semantics against Plant Registry.
    6. Compile immutable runtime Policy indexes.
    7. Construct TransitionPolicyEvaluator.

    Failure behavior
    ----------------
    Equipment Phase Runtime is fail-closed.

    Invalid or inconsistent Policy configuration must never silently
    fall back to ungoverned Phase transitions.
    """
    policy_document = load_json_object(
        EQUIPMENT_PHASE_POLICY_FILE,
        label=(
            "Equipment Phase Transition Policy"
        ),
    )

    policy_schema = load_json_object(
        EQUIPMENT_PHASE_POLICY_SCHEMA_FILE,
        label=(
            "Equipment Phase Transition Policy Schema"
        ),
    )

    schema_definition_errors = (
        validate_schema_document(
            policy_schema
        )
    )

    if schema_definition_errors:
        raise RuntimeError(
            "Equipment Phase Transition Policy "
            "Schema definition is invalid:\n"
            + "\n".join(
                f"  - {error}"
                for error
                in schema_definition_errors
            )
        )

    schema_errors = (
        validate_policy_against_schema(
            policy_document,
            policy_schema,
        )
    )

    if schema_errors:
        raise RuntimeError(
            "Equipment Phase Transition Policy "
            "failed Schema validation:\n"
            + "\n".join(
                f"  - {error}"
                for error in schema_errors
            )
        )

    semantic_errors, semantic_warnings = (
        validate_policy_semantics(
            policy=policy_document,
            registry=registry,
        )
    )

    for warning in semantic_warnings:
        print(
            "TRANSITION POLICY WARNING: "
            f"{warning}"
        )

    if semantic_errors:
        raise RuntimeError(
            "Equipment Phase Transition Policy "
            "failed semantic validation:\n"
            + "\n".join(
                f"  - {error}"
                for error in semantic_errors
            )
        )

    compiled_policy_set = (
        compile_transition_policy_set(
            policy_document
        )
    )

    evaluator = TransitionPolicyEvaluator(
        compiled_policy_set
    )

    registry_plant = registry.get("plant")

    if not isinstance(
        registry_plant,
        dict,
    ):
        raise RuntimeError(
            "Plant Registry does not define "
            "plant configuration."
        )

    registry_plant_id = registry_plant.get(
        "plant_id"
    )

    if (
        not isinstance(
            registry_plant_id,
            str,
        )
        or not registry_plant_id.strip()
    ):
        raise RuntimeError(
            "Plant Registry does not define "
            "a valid plant.plant_id."
        )

    if (
        evaluator.plant_id
        != registry_plant_id
    ):
        raise RuntimeError(
            "Compiled Equipment Phase "
            "Transition Policy plant_id does "
            "not match Plant Registry: "
            f"policy={evaluator.plant_id!r}, "
            f"registry={registry_plant_id!r}"
        )

    return evaluator


def canonical_timestamp(value) -> str:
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


def get_opcua_quality(status_code) -> str:
    value = int(status_code.value)
    severity = value & 0xC0000000

    if severity == 0x80000000:
        return "BAD"
    if severity == 0x40000000:
        return "UNCERTAIN"
    return "GOOD"


def evaluate_data_quality(
    data_value,
    tag: dict,
    registry: dict,
    collected_at: datetime,
) -> dict:
    opcua_quality = get_opcua_quality(data_value.StatusCode)
    profile = tag["quality_profile"]
    threshold = registry["data_quality_policy"]["profiles"][profile][
        "stale_threshold_sec"
    ]
    source_timestamp = data_value.SourceTimestamp

    if source_timestamp is None:
        age_seconds = None
        freshness = "STALE"
    else:
        age_seconds = max(
            0.0,
            (collected_at - source_timestamp).total_seconds(),
        )
        freshness = "STALE" if age_seconds > threshold else "FRESH"

    if opcua_quality == "BAD":
        quality_status = "BAD"
    elif opcua_quality == "UNCERTAIN":
        quality_status = "STALE"
    elif freshness == "STALE":
        quality_status = "STALE"
    else:
        quality_status = "GOOD"

    return {
        "opcua_quality": opcua_quality,
        "freshness": freshness,
        "quality_status": quality_status,
        "age_seconds": age_seconds,
        "quality_profile": profile,
        "stale_threshold_sec": threshold,
    }


def evaluate_quality_transition(previous_status, current_status):
    if previous_status is None or previous_status == current_status:
        return None

    transitions = {
        "BAD": {
            "event_type": "DATA_QUALITY_BAD_DETECTED",
            "severity": "ERROR",
        },
        "STALE": {
            "event_type": "DATA_QUALITY_STALE_DETECTED",
            "severity": "WARNING",
        },
        "GOOD": {
            "event_type": "DATA_QUALITY_RECOVERED",
            "severity": "INFO",
        },
    }
    return transitions.get(current_status)


def build_node_id(namespace_index: int, string_identifier: str) -> str:
    return f"ns={namespace_index};s={string_identifier}"


def create_tag_nodes(client: Client, namespace_index: int, tags: list) -> dict:
    nodes = {}
    for tag in tags:
        tag_id = tag["tag_id"]
        node_id = build_node_id(namespace_index, tag["opcua_node"])
        nodes[tag_id] = {
            "node": client.get_node(node_id),
            "config": tag,
        }
    return nodes


def create_context_nodes(client: Client, namespace_index: int) -> dict:
    return {
        "batch_state": client.get_node(
            build_node_id(namespace_index, BATCH_STATE_NODE_ID)
        ),
        "batch_id": client.get_node(
            build_node_id(namespace_index, BATCH_ID_NODE_ID)
        ),
    }


def build_equipment_context_node_id(
    equipment_id: str,
    *parts: str,
) -> str:
    return ".".join(
        (
            EQUIPMENT_CONTEXT_PREFIX,
            equipment_id,
            *parts,
        )
    )


def create_equipment_context_nodes(
    client: Client,
    namespace_index: int,
    equipment: list[dict],
) -> dict:
    nodes = {}

    for item in equipment:
        equipment_id = item["equipment_id"]

        scalar_nodes = {
            field_name: client.get_node(
                build_node_id(
                    namespace_index,
                    build_equipment_context_node_id(
                        equipment_id,
                        browse_name,
                    ),
                )
            )
            for field_name, browse_name
            in EQUIPMENT_CONTEXT_SCALAR_FIELDS.items()
        }

        source_nodes = {
            field_name: client.get_node(
                build_node_id(
                    namespace_index,
                    build_equipment_context_node_id(
                        equipment_id,
                        "Source",
                        browse_name,
                    ),
                )
            )
            for field_name, browse_name
            in EQUIPMENT_CONTEXT_SOURCE_FIELDS.items()
        }

        service_nodes = {}
        target_nodes = {}

        if equipment_id == "EQ-801":
            service_nodes = {
                field_name: client.get_node(
                    build_node_id(
                        namespace_index,
                        build_equipment_context_node_id(
                            equipment_id,
                            "ServiceDemand",
                            browse_name,
                        ),
                    )
                )
                for field_name, browse_name
                in EQUIPMENT_CONTEXT_SERVICE_FIELDS.items()
            }

            target_nodes = {
                field_name: client.get_node(
                    build_node_id(
                        namespace_index,
                        build_equipment_context_node_id(
                            equipment_id,
                            "ControlTargets",
                            browse_name,
                        ),
                    )
                )
                for field_name, browse_name
                in EQUIPMENT_CONTEXT_TARGET_FIELDS.items()
            }

        nodes[equipment_id] = {
            "scalar": scalar_nodes,
            "source": source_nodes,
            "service_demand": service_nodes,
            "control_targets": target_nodes,
        }

    return nodes



def build_equipment_registry_index(
    registry: dict,
) -> dict[str, dict]:
    """
    Build the authoritative Equipment identity lookup.

    plant_registry.json remains the System of Record for Equipment identity.
    """
    return {
        item["equipment_id"]: item
        for item in registry["equipment"]
    }


def normalize_phase_source_timestamp(
    source_timestamp,
) -> datetime | None:
    """
    Normalize an OPC UA SourceTimestamp to UTC.

    None is preserved because missing source provenance must not be fabricated.
    """
    if source_timestamp is None:
        return None

    if not isinstance(source_timestamp, datetime):
        raise TypeError(
            "OperatingPhase SourceTimestamp must be datetime or None."
        )

    if source_timestamp.tzinfo is None:
        return source_timestamp.replace(
            tzinfo=timezone.utc
        )

    return source_timestamp.astimezone(
        timezone.utc
    )


def get_phase_observation_quality(
    data_value,
) -> ObservationQuality:
    """
    Convert OPC UA OperatingPhase provenance to Runtime Observation quality.

    This intentionally does NOT reuse telemetry Tag quality profiles.
    """
    opcua_quality = get_opcua_quality(
        data_value.StatusCode
    )

    if opcua_quality == "BAD":
        return ObservationQuality.BAD

    if opcua_quality == "UNCERTAIN":
        return ObservationQuality.UNKNOWN

    if data_value.SourceTimestamp is None:
        return ObservationQuality.STALE

    return ObservationQuality.GOOD


def build_equipment_phase_observation(
    *,
    registry: dict,
    equipment_index: dict[str, dict],
    equipment_id: str,
    phase_data_value,
    observed_at: datetime,
    batch_id,
    namespace_index: int,
) -> Observation:
    """
    Convert one OPC UA OperatingPhase DataValue into the Runtime Core's
    canonical Observation input.

    Identity:
        Plant / Process / Equipment -> Plant Registry

    Runtime evidence:
        phase       -> OPC UA OperatingPhase value
        occurred_at -> OPC UA SourceTimestamp
        observed_at -> Collector cycle timestamp
        quality     -> OPC UA StatusCode + timestamp provenance
    """
    equipment = equipment_index[equipment_id]

    phase_value = phase_data_value.Value.Value

    if phase_value is None:
        phase = "UNKNOWN"
    else:
        phase = str(phase_value).strip() or "UNKNOWN"

    source_timestamp = normalize_phase_source_timestamp(
        phase_data_value.SourceTimestamp
    )

    quality = get_phase_observation_quality(
        phase_data_value
    )

    # Observation requires occurred_at.  When OPC UA supplied no
    # SourceTimestamp we preserve that loss of provenance through STALE
    # quality, while observed_at becomes the only defensible timestamp.
    #
    # Runtime Core will reject STALE from advancing confirmed Phase state.
    occurred_at = (
        source_timestamp
        if source_timestamp is not None
        else observed_at
    )

    normalized_batch_id = batch_id
    if normalized_batch_id in {
        None,
        "",
        UNKNOWN_BATCH_ID,
    }:
        normalized_batch_id = None

    source_id = build_node_id(
        namespace_index,
        build_equipment_context_node_id(
            equipment_id,
            "OperatingPhase",
        ),
    )

    return Observation(
        plant_id=registry["plant"]["plant_id"],
        process_id=equipment["process_id"],
        equipment_id=equipment_id,
        phase=phase,
        occurred_at=occurred_at,
        observed_at=observed_at,
        quality=quality,
        source_type=SourceType.OPCUA,
        source_id=source_id,
        batch_id=normalized_batch_id,
    )


async def read_equipment_phase_data_values(
    equipment_nodes: dict,
) -> tuple[dict, list]:
    """
    Read OperatingPhase as OPC UA DataValue.

    read_equipment_context() deliberately remains unchanged and continues to
    expose simple scalar values to existing Analyzer/Context consumers.

    This second, narrow read exists only to preserve Phase provenance for the
    Runtime Core.
    """
    phase_values = {}
    errors = []

    for equipment_id, groups in equipment_nodes.items():
        phase_node = groups["scalar"].get(
            EQUIPMENT_PHASE_FIELD
        )

        if phase_node is None:
            errors.append(
                (
                    equipment_id,
                    "scalar",
                    EQUIPMENT_PHASE_FIELD,
                    "OperatingPhase node is not mapped.",
                )
            )
            continue

        try:
            phase_values[equipment_id] = (
                await phase_node.read_data_value()
            )

        except UaStatusCodeError as error:
            errors.append(
                (
                    equipment_id,
                    "scalar",
                    EQUIPMENT_PHASE_FIELD,
                    str(error),
                )
            )

    return phase_values, errors


def process_equipment_phase_observations(
    *,
    state_machine: EquipmentPhaseStateMachine,
    registry: dict,
    equipment_index: dict[str, dict],
    phase_data_values: dict,
    observed_at: datetime,
    batch_id,
    namespace_index: int,
) -> tuple[Counter, list]:
    """
    Feed all successfully-read Equipment Phase observations into Runtime Core.

    One equipment failure is isolated from other equipment observations and
    from the existing telemetry pipeline.
    """
    result_counts = Counter()
    errors = []

    for equipment_id, data_value in phase_data_values.items():
        try:
            observation = (
                build_equipment_phase_observation(
                    registry=registry,
                    equipment_index=equipment_index,
                    equipment_id=equipment_id,
                    phase_data_value=data_value,
                    observed_at=observed_at,
                    batch_id=batch_id,
                    namespace_index=namespace_index,
                )
            )

            result = state_machine.process(
                observation
            )

            result_counts[result.status.value] += 1

        except Exception as error:
            # Runtime integration must not bring down the telemetry collector.
            #
            # The exception is surfaced in Collector diagnostics instead of
            # being silently swallowed.
            errors.append(
                (
                    equipment_id,
                    type(error).__name__,
                    str(error),
                )
            )

    return result_counts, errors


async def read_context_node_group(
    equipment_id: str,
    group_name: str,
    nodes: dict,
) -> tuple[dict, list]:
    values = {}
    errors = []

    for field_name, node in nodes.items():
        try:
            values[field_name] = (
                await node.read_value()
            )

        except UaStatusCodeError as error:
            errors.append(
                (
                    equipment_id,
                    group_name,
                    field_name,
                    str(error),
                )
            )

    return values, errors


async def read_equipment_context(
    equipment_nodes: dict,
) -> tuple[dict, list]:
    equipment_context = {}
    errors = []

    for equipment_id, groups in (
        equipment_nodes.items()
    ):
        scalar, scalar_errors = (
            await read_context_node_group(
                equipment_id,
                "scalar",
                groups["scalar"],
            )
        )

        source, source_errors = (
            await read_context_node_group(
                equipment_id,
                "source",
                groups["source"],
            )
        )

        service_demand, service_errors = (
            await read_context_node_group(
                equipment_id,
                "service_demand",
                groups["service_demand"],
            )
        )

        control_targets, target_errors = (
            await read_context_node_group(
                equipment_id,
                "control_targets",
                groups["control_targets"],
            )
        )

        errors.extend(scalar_errors)
        errors.extend(source_errors)
        errors.extend(service_errors)
        errors.extend(target_errors)

        equipment_context[equipment_id] = {
            **scalar,
            "source": source,
            "service_demand": service_demand,
            "control_targets": control_targets,
        }

    return equipment_context, errors


def normalize_context_value(value, default_value: str) -> str:
    if value is None:
        return default_value
    normalized_value = str(value).strip()
    return normalized_value or default_value


async def read_plant_context(
    context_nodes: dict,
    collected_at: datetime,
) -> tuple[dict, list]:
    context = {
        "batch_id": UNKNOWN_BATCH_ID,
        "batch_state": UNKNOWN_BATCH_STATE,
        "collected_at": collected_at.isoformat(timespec="milliseconds"),
    }
    context_errors = []

    try:
        value = await context_nodes["batch_id"].read_value()
        context["batch_id"] = normalize_context_value(
            value,
            UNKNOWN_BATCH_ID,
        )
    except UaStatusCodeError as error:
        context_errors.append((BATCH_ID_NODE_ID, str(error)))

    try:
        value = await context_nodes["batch_state"].read_value()
        context["batch_state"] = normalize_context_value(
            value,
            UNKNOWN_BATCH_STATE,
        )
    except UaStatusCodeError as error:
        context_errors.append((BATCH_STATE_NODE_ID, str(error)))

    return context, context_errors


def publish_quality_transition(
    registry: dict,
    tag_id: str,
    tag: dict,
    quality: dict,
    previous_status,
    current_status: str,
    transition: dict,
) -> None:
    publish_event(
        event_type=transition["event_type"],
        event_category="DATA_QUALITY",
        message=(
            f"{tag_id} data quality changed "
            f"from {previous_status} to {current_status}"
        ),
        source="OPC_UA_COLLECTOR",
        plant_id=registry["plant"]["plant_id"],
        severity=transition["severity"],
        plc_id=tag["plc_id"],
        process_id=tag["process_id"],
        equipment_id=tag["equipment_id"],
        tag_id=tag_id,
        correlation_id=tag_id,
        payload={
            "measurement_type": tag["measurement_type"],
            "quality_profile": quality["quality_profile"],
            "previous_status": previous_status,
            "current_status": current_status,
            "age_seconds": quality["age_seconds"],
            "stale_threshold_sec": quality["stale_threshold_sec"],
            "opcua_quality": quality["opcua_quality"],
            "freshness": quality["freshness"],
        },
    )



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


def build_telemetry_record(
    timestamp: datetime,
    tag_id: str,
    tag: dict,
    data_value,
    quality: dict,
) -> dict:
    return {
        "timestamp": timestamp.isoformat(timespec="seconds"),
        "tag_id": tag_id,
        "plc_id": tag["plc_id"],
        "process_id": tag["process_id"],
        "equipment_id": tag["equipment_id"],
        "measurement_type": tag["measurement_type"],
        "value": data_value.Value.Value,
        "source_timestamp": data_value.SourceTimestamp,
        "status_code": str(data_value.StatusCode),
        "opcua_quality": quality["opcua_quality"],
        "freshness": quality["freshness"],
        "quality_status": quality["quality_status"],
        "age_seconds": quality["age_seconds"],
        "quality_profile": quality["quality_profile"],
        "stale_threshold_sec": quality["stale_threshold_sec"],
    }


async def collect_once(registry: dict) -> None:
    endpoint = registry["opcua"]["endpoint"]
    namespace_uri = registry["opcua"]["namespace"]
    tags = registry["tags"]

    print(f"Connecting to: {endpoint}")

    async with Client(url=endpoint, timeout=10) as client:
        namespace_index = await client.get_namespace_index(namespace_uri)

        print("Connected.")
        print(f"Namespace index: {namespace_index}")
        print(f"Registry tags  : {len(tags)}")

        tag_nodes = create_tag_nodes(client, namespace_index, tags)
        context_nodes = create_context_nodes(client, namespace_index)
        equipment_context_nodes = create_equipment_context_nodes(
            client,
            namespace_index,
            registry["equipment"],
        )
        previous_quality_status = {tag_id: None for tag_id in tag_nodes}
        quality_episode_manager = DataQualityEpisodeManager()
        event_v2_publisher = EventPublisher(
            schema_path=PROJECT_ROOT / "config" / "event.schema.json",
            event_store_path=PROJECT_ROOT / "data" / "events_v2.jsonl",
        )
        event_v2_published_count = 0

        # Equipment Phase Runtime Core lives for the entire OPC UA session.
        # It must not be recreated on every collection cycle because the
        # machine owns the confirmed online Phase baseline.
        equipment_phase_event_store = (
            SQLiteEquipmentPhaseEventStore(
                PROJECT_ROOT
                / "data"
                / "equipment_phase_events.db"
            )
        )

        equipment_phase_verified_events = (
            equipment_phase_event_store.verify_integrity()
        )

        equipment_phase_all_events = (
            equipment_phase_event_store.all_events()
        )

        equipment_phase_recovery_report = (
            RecoveryPolicyValidator().validate(
                registry=registry,
                events=equipment_phase_all_events,
            )
        )

        if equipment_phase_recovery_report.has_block:
            print()
            print(
                "RECOVERY POLICY BLOCK:"
            )

            for recovery_result in (
                equipment_phase_recovery_report.blocked_results()
            ):
                print(
                    "  "
                    f"{recovery_result.equipment_id} | "
                    f"{recovery_result.reason.value} | "
                    f"EVENTS={recovery_result.event_count} | "
                    f"{recovery_result.detail}"
                )

            raise RuntimeError(
                "Equipment Phase startup recovery was "
                "blocked by Recovery Policy validation."
            )

        equipment_phase_restore_events = (
            filter_events_for_recovery(
                equipment_phase_all_events,
                equipment_phase_recovery_report,
            )
        )

        equipment_phase_recovered_states = (
            rebuild_equipment_phase_states(
                equipment_phase_restore_events
            )
        )

        equipment_phase_policy_evaluator = (
            build_equipment_phase_policy_evaluator(
                registry
            )
        )

        equipment_phase_state_machine = EquipmentPhaseStateMachine(
            event_store=equipment_phase_event_store,
            transition_policy_evaluator=(
                equipment_phase_policy_evaluator
            ),
        )

        equipment_phase_restored_count = (
            equipment_phase_state_machine.restore_states(
                equipment_phase_recovered_states
            )
        )

        equipment_registry_index = build_equipment_registry_index(
            registry
        )

        print(f"Mapped nodes   : {len(tag_nodes)}")
        print(f"Context nodes  : {len(context_nodes)}")
        print(
            "Equipment ctx  : "
            f"{len(equipment_context_nodes)}"
        )
        print(
            "Equipment phase: OperatingPhase + PhaseSeconds"
        )
        print(f"BatchState ID  : {BATCH_STATE_NODE_ID}")
        print(f"BatchId ID     : {BATCH_ID_NODE_ID}")
        print(
            "Phase Event DB : "
            f"{equipment_phase_event_store.database_path}"
        )
        print(
            "Phase Recovery : "
            f"EVENTS={equipment_phase_verified_events} "
            f"| STATES={equipment_phase_restored_count}"
        )
        print(
            "Recovery Policy: "
            f"{format_recovery_policy_summary(equipment_phase_recovery_report)}"
        )
        print(
            "Phase Policy    : "
            f"{equipment_phase_policy_evaluator.policy_set_id}"
        )
        print(
            "Policy Plant    : "
            f"{equipment_phase_policy_evaluator.plant_id}"
        )

        for recovery_result in (
            equipment_phase_recovery_report.quarantined_results()
        ):
            print(
                "RECOVERY QUARANTINE: "
                f"{recovery_result.equipment_id} | "
                f"{recovery_result.reason.value} | "
                f"EVENTS={recovery_result.event_count}"
            )

        for recovery_result in (
            equipment_phase_recovery_report.inactive_results()
        ):
            print(
                "RECOVERY INACTIVE: "
                f"{recovery_result.equipment_id} | "
                f"STATUS={recovery_result.registry_status} | "
                f"EVENTS={recovery_result.event_count}"
            )

        print()

        while True:
            timestamp = datetime.now(timezone.utc)
            values = {}
            tag_errors = []
            process_counts = Counter()
            plc_counts = Counter()
            quality_counts = Counter()

            context, context_errors = await read_plant_context(
                context_nodes,
                timestamp,
            )

            (
                equipment_context,
                equipment_context_errors,
            ) = await read_equipment_context(
                equipment_context_nodes
            )

            # Read OperatingPhase again as DataValue for provenance-aware
            # Runtime Observation processing.  Existing Equipment Context
            # consumers continue to receive their original simple values.
            (
                equipment_phase_data_values,
                equipment_phase_read_errors,
            ) = await read_equipment_phase_data_values(
                equipment_context_nodes
            )

            # Observation time belongs to the Phase read boundary,
            # not to the beginning of the overall collection cycle.
            equipment_phase_observed_at = datetime.now(
                timezone.utc
            )

            (
                equipment_phase_result_counts,
                equipment_phase_runtime_errors,
            ) = process_equipment_phase_observations(
                state_machine=equipment_phase_state_machine,
                registry=registry,
                equipment_index=equipment_registry_index,
                phase_data_values=equipment_phase_data_values,
                observed_at=equipment_phase_observed_at,
                batch_id=context["batch_id"],
                namespace_index=namespace_index,
            )

            phase_counts = Counter(
                context.get(
                    "operating_phase",
                    "UNKNOWN",
                )
                for context in equipment_context.values()
            )

            for tag_id, item in tag_nodes.items():
                tag = item["config"]
                node = item["node"]

                try:
                    data_value = await node.read_data_value()
                    quality = evaluate_data_quality(
                        data_value=data_value,
                        tag=tag,
                        registry=registry,
                        collected_at=timestamp,
                    )
                    previous_status = previous_quality_status[tag_id]
                    current_status = quality["quality_status"]
                    transition = evaluate_quality_transition(
                        previous_status,
                        current_status,
                    )

                    if transition is not None:
                        publish_quality_transition(
                            registry=registry,
                            tag_id=tag_id,
                            tag=tag,
                            quality=quality,
                            previous_status=previous_status,
                            current_status=current_status,
                            transition=transition,
                        )

                    if publish_quality_transition_v2(
                        episode_manager=quality_episode_manager,
                        event_publisher=event_v2_publisher,
                        registry=registry,
                        tag_id=tag_id,
                        tag=tag,
                        quality=quality,
                        current_status=current_status,
                        timestamp=timestamp,
                        batch_id=context["batch_id"],
                    ):
                        event_v2_published_count += 1

                    previous_quality_status[tag_id] = current_status
                    values[tag_id] = build_telemetry_record(
                        timestamp=timestamp,
                        tag_id=tag_id,
                        tag=tag,
                        data_value=data_value,
                        quality=quality,
                    )

                    quality_counts[current_status] += 1
                    process_counts[tag["process_id"]] += 1
                    plc_counts[tag["plc_id"]] += 1

                except UaStatusCodeError as error:
                    tag_errors.append(
                        (tag_id, tag["opcua_node"], str(error))
                    )

            canonical_records = (
                build_canonical_telemetry_batch(
                    registry["plant"]["plant_id"],
                    context["batch_id"],
                    values.values(),
                )
            )
            canonical_mode_counts = Counter(
                record["observation_identity_mode"]
                for record in canonical_records
            )

            saved_count = insert_tag_telemetry_batch(values.values())
            v21_saved_count = insert_canonical_telemetry_batch(
                canonical_records
            )
            influx_saved_count = write_tag_telemetry_batch(
                registry["plant"]["plant_id"],
                values.values(),
            )
            v21_influx_saved_count = write_canonical_telemetry_batch(
                canonical_records
            )
            evaluated_at = timestamp.isoformat(timespec="milliseconds")
            aas_result = sync_data_quality_snapshot(
                values.values(),
                evaluated_at=evaluated_at,
                strict=True,
            )

            # Telemetry, Batch Context, and Equipment Context remain
            # logically separate, but share one analysis cycle.
            analysis_context = {
                **context,
                "equipment": equipment_context,
            }
            
            analysis_result = analyze_snapshot(
                values.values(),
                analysis_context=analysis_context,
                evaluated_at=evaluated_at,
            )
            analysis_summary = analysis_result["summary"]

            for equipment_id, equipment_result in analysis_result[
                "equipment"
            ].items():
                if equipment_result["overall_condition"] == "NORMAL":
                    continue

                print(
                    "AX EQUIPMENT   : "
                    f"{equipment_id} | "
                    f"{equipment_result['overall_condition']} | "
                    f"{equipment_result['severity']} | "
                    f"{equipment_result['current_decision']}"
                )
                for reason in equipment_result["reasons"]:
                    print(
                        "  AX REASON    : "
                        f"{reason['reason_code']} | "
                        f"{reason['detail']}"
                    )

            print(
                f"[{timestamp.isoformat(timespec='seconds')}] "
                f"BATCH={context['batch_id']} | "
                f"STATE={context['batch_state']} | "
                f"READ={len(values)}/{len(tags)} | "
                f"TAG_ERRORS={len(tag_errors)} | "
                f"CONTEXT_ERRORS={len(context_errors)} | "
                f"EQUIPMENT_CTX={len(equipment_context)} | "
                f"EQUIPMENT_CTX_ERRORS="
                f"{len(equipment_context_errors)} | "
                f"DB_SAVED={saved_count} | "
                f"V21_DB_SAVED={v21_saved_count} | "
                f"INFLUX_SAVED={influx_saved_count} | "
                f"V21_INFLUX_SAVED={v21_influx_saved_count} | "
                f"EVENT_V2={event_v2_published_count} | "
                f"AAS_UPDATED={aas_result['updated_properties']} | "
                f"RULES="
                f"{analysis_summary['rules_triggered']}/"
                f"{analysis_summary['rules_evaluated']} | "
                f"APPLICABLE={analysis_summary['rules_applicable']} | "
                f"SKIPPED={analysis_summary['rules_skipped_context']}"
            )
            print(f"PLC COUNTS     : {dict(plc_counts)}")
            print(f"PROCESS COUNTS : {dict(process_counts)}")
            print(f"QUALITY COUNTS : {dict(quality_counts)}")
            print(f"PHASE COUNTS   : {dict(phase_counts)}")
            print(
                "PHASE RUNTIME  : "
                f"STATES={equipment_phase_state_machine.state_count()} "
                f"| EVENTS={equipment_phase_event_store.count()} "
                f"| RESULT={dict(equipment_phase_result_counts)}"
            )
            print(
                "CANONICAL       : "
                f"{len(canonical_records)}/{len(values)} "
                f"| IDENTITY={dict(canonical_mode_counts)}"
            )

            if tag_errors:
                print("TAG READ ERRORS:")
                for error in tag_errors:
                    print(f"  {error}")

            if context_errors:
                print("CONTEXT READ ERRORS:")
                for error in context_errors:
                    print(f"  {error}")

            if equipment_context_errors:
                print("EQUIPMENT CONTEXT READ ERRORS:")
                for error in equipment_context_errors:
                    print(f"  {error}")

            if equipment_phase_read_errors:
                print("EQUIPMENT PHASE READ ERRORS:")
                for error in equipment_phase_read_errors:
                    print(f"  {error}")

            if equipment_phase_runtime_errors:
                print("EQUIPMENT PHASE RUNTIME ERRORS:")
                for error in equipment_phase_runtime_errors:
                    print(f"  {error}")

            await asyncio.sleep(COLLECTION_INTERVAL_SEC)


async def main() -> None:
    registry = load_plant_registry()

    print("=== Factory AX Lab V2 OPC UA Collector ===")
    print(f"Registry : {registry['registry_id']}")
    print(f"Plant    : {registry['plant']['plant_id']}")
    print(f"Tags     : {len(registry['tags'])}")

    while True:
        try:
            await collect_once(registry)
        except (
            ConnectionError,
            OSError,
            asyncio.TimeoutError,
            UaStatusCodeError,
        ) as error:
            print()
            print(
                "OPC UA session lost: "
                f"{type(error).__name__}: {error}"
            )
            print("Reconnecting in 3 seconds...")
            await asyncio.sleep(3)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print()
        print(
            "Shutdown requested by user. "
            "OPC UA Collector stopped gracefully."
        )
