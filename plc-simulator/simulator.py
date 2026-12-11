import json
import math
import os
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from events import publish_event


SIMULATION_INTERVAL_SEC = 1
FACTORY_DATA_WRITE_RETRY_COUNT = 20
FACTORY_DATA_WRITE_RETRY_DELAY_SEC = 0.05

PRODUCT_TANK_EMPTY_LEVEL = 2.0
PRODUCT_TANK_RECEIVING_STOP_LEVEL = 88.0
PRODUCT_TANK_WARNING_LEVEL = 90.0
PRODUCT_TANK_CRITICAL_LEVEL = 95.0
PRODUCT_TANK_DISCHARGE_FLOW = 30.0
PRODUCT_TANK_INLET_FACTOR = 0.025
PRODUCT_TANK_OUTLET_FACTOR = 0.30
PRODUCT_TANK_RELEASE_DELAY_SEC = 2

OUTPUT_FILE = (
    Path(__file__).parent.parent
    / "data"
    / "factory_data.json"
)


@dataclass
class FermentationData:
    temperature: float = 25.0
    pressure: float = 1.0
    ph: float = 6.5
    dissolved_oxygen: float = 85.0
    agitator_speed: int = 0
    feed_amount: float = 0.0
    culture_level: float = 10.0
    residual_sugar: float = 12.0
    equipment_status: str = "IDLE"


@dataclass
class CentrifugationData:
    feed_flow_rate: float = 0.0
    feed_temperature: float = 25.0
    bowl_speed: int = 0
    differential_speed: float = 0.0
    torque: float = 0.0
    vibration: float = 0.0
    liquid_turbidity: float = 10.0
    liquid_flow_rate: float = 0.0
    solids_discharge_rate: float = 0.0
    solids_moisture: float = 40.0
    motor_current: float = 0.0
    motor_power: float = 0.0
    bearing_temperature: float = 25.0
    equipment_status: str = "STOPPED"
    alarm_status: str = "NORMAL"


@dataclass
class IsomerizationData:
    inlet_flow_rate: float = 0.0
    inlet_temperature: float = 25.0
    column_temperature: float = 25.0
    column_pressure: float = 1.0
    differential_pressure: float = 0.05
    ph: float = 6.5
    outlet_allulose_concentration: float = 0.0
    conversion_rate: float = 0.0
    equipment_status: str = "IDLE"


@dataclass
class SeparationData:
    feed_flow_rate: float = 0.0
    feed_temperature: float = 25.0
    column_pressure: float = 1.0
    differential_pressure: float = 0.05
    product_flow_rate: float = 0.0
    allulose_concentration: float = 0.0
    purity: float = 0.0
    equipment_status: str = "IDLE"
    cleaning_status: str = "NOT_REQUIRED"


@dataclass
class ConcentrationData:
    feed_flow_rate: float = 0.0
    temperature: float = 25.0
    pressure: float = 1.0
    product_concentration: float = 0.0
    product_flow_rate: float = 0.0
    equipment_status: str = "IDLE"


@dataclass
class ProductData:
    allulose_concentration: float = 0.0
    purity: float = 0.0
    moisture: float = 0.0
    product_temperature: float = 25.0
    tank_level: float = 0.0
    quality_status: str = "PENDING"
    equipment_status: str = "AVAILABLE"
    receiving_enabled: bool = False
    discharge_enabled: bool = False
    release_status: str = "NOT_READY"
    inlet_flow_rate: float = 0.0
    outlet_flow_rate: float = 0.0
    held_batch_id: str | None = None
    completed_batch_id: str | None = None
    state_seconds: int = 0


@dataclass
class UtilityData:
    steam_pressure: float = 3.5
    steam_flow: float = 0.0
    target_steam_flow: float = 0.0
    cooling_water_temperature: float = 20.0
    cooling_water_flow: float = 0.0
    target_cooling_water_flow: float = 15.0
    compressed_air_pressure: float = 6.0
    utility_status: str = "NORMAL"


@dataclass
class FactoryState:
    batch_id: str | None = None
    batch_state: str = "IDLE"
    state_seconds: int = 0
    anomaly_mode: str = "NORMAL"
    simulation_seconds: int = 0
    equipment_phase: dict[str, str] = field(
        default_factory=dict
    )
    equipment_phase_seconds: dict[str, int] = field(
        default_factory=dict
    )
    equipment_stable_cycles: dict[str, int] = field(
        default_factory=dict
    )
    equipment_previous_state: dict[str, str] = field(
        default_factory=dict
    )

    fermentation: FermentationData = field(
        default_factory=FermentationData
    )

    main_fermentation: FermentationData = field(
        default_factory=FermentationData
    )

    centrifugation: CentrifugationData = field(
        default_factory=CentrifugationData
    )

    isomerization: IsomerizationData = field(
        default_factory=IsomerizationData
    )

    separation: SeparationData = field(
        default_factory=SeparationData
    )

    concentration: ConcentrationData = field(
        default_factory=ConcentrationData
    )

    product: ProductData = field(
        default_factory=ProductData
    )

    utility: UtilityData = field(
        default_factory=UtilityData
    )


def create_batch_id() -> str:
    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d-%H%M%S")

    return f"BATCH-{timestamp}"


def move_toward(
    current: float,
    target: float,
    rate: float,
) -> float:
    return current + (
        target - current
    ) * rate


def clamp(
    value: float,
    minimum: float,
    maximum: float,
) -> float:
    return max(
        minimum,
        min(value, maximum),
    )


def batch_progress(
    factory: FactoryState,
) -> float:
    durations = {
        "IDLE": 5,
        "FILLING": 10,
        "HEATING": 15,
        "REACTION": 25,
        "COOLING": 15,
        "TRANSFER": 10,
        "COMPLETE": 5,
    }

    duration = durations[
        factory.batch_state
    ]

    return clamp(
        factory.state_seconds / duration,
        0.0,
        1.0,
    )


def build_event_payload(
    factory: FactoryState,
) -> dict:
    return {
        "factory_state": (
            factory.batch_state
        ),
        "state_seconds": (
            factory.state_seconds
        ),
        "simulation_seconds": (
            factory.simulation_seconds
        ),
        "anomaly_mode": (
            factory.anomaly_mode
        ),
        "plc_001": {
            "seed_temperature": round(
                factory.fermentation.temperature,
                2,
            ),
            "main_temperature": round(
                factory.main_fermentation.temperature,
                2,
            ),
        },
        "plc_002": {
            "bowl_speed": (
                factory.centrifugation.bowl_speed
            ),
            "torque": round(
                factory.centrifugation.torque,
                2,
            ),
            "vibration": round(
                factory.centrifugation.vibration,
                2,
            ),
        },
        "plc_003": {
            "column_temperature": round(
                factory.isomerization.column_temperature,
                2,
            ),
            "conversion_rate": round(
                factory.isomerization.conversion_rate,
                2,
            ),
        },
        "plc_004": {
            "separation_purity": round(
                factory.separation.purity,
                2,
            ),
            "product_concentration": round(
                factory.concentration.product_concentration,
                2,
            ),
        },
        "plc_005": {
            "product_tank_level": round(
                factory.product.tank_level,
                2,
            ),
            "quality_status": (
                factory.product.quality_status
            ),
        },
    }


def publish_state_transition_event(
    previous_state: str,
    current_state: str,
    factory: FactoryState,
) -> None:
    transition_events = {
        ("IDLE", "FILLING"): {
            "event_type": "BATCH_STARTED",
            "message": (
                f"Batch {factory.batch_id} started"
            ),
        },
        ("FILLING", "HEATING"): {
            "event_type": "HEATING_STARTED",
            "message": (
                f"Heating started for "
                f"batch {factory.batch_id}"
            ),
        },
        ("HEATING", "REACTION"): {
            "event_type": "REACTION_STARTED",
            "message": (
                f"Reaction started for "
                f"batch {factory.batch_id}"
            ),
        },
        ("REACTION", "COOLING"): {
            "event_type": "COOLING_STARTED",
            "message": (
                f"Cooling started for "
                f"batch {factory.batch_id}"
            ),
        },
        ("COOLING", "TRANSFER"): {
            "event_type": "TRANSFER_STARTED",
            "message": (
                f"Downstream transfer started "
                f"for batch {factory.batch_id}"
            ),
        },
        ("TRANSFER", "COMPLETE"): {
            "event_type": "BATCH_COMPLETED",
            "message": (
                f"Batch {factory.batch_id} completed"
            ),
        },
    }

    event_config = transition_events.get(
        (
            previous_state,
            current_state,
        )
    )

    if event_config is None:
        return

    publish_event(
        event_type=event_config[
            "event_type"
        ],
        event_category="PROCESS_LIFECYCLE",
        message=event_config["message"],
        severity="INFO",
        batch_id=factory.batch_id,
        correlation_id=factory.batch_id,
        payload=build_event_payload(factory),
    )


def publish_anomaly_transition_event(
    previous_anomaly_mode: str,
    current_anomaly_mode: str,
    factory: FactoryState,
) -> None:
    if (
        previous_anomaly_mode == "NORMAL"
        and current_anomaly_mode
        == "UTILITY_COOLING_ANOMALY"
    ):
        publish_event(
            event_type=(
                "UTILITY_COOLING_ANOMALY_DETECTED"
            ),
            event_category="PROCESS_ANOMALY",
            message=(
                "Cooling-water temperature "
                "anomaly detected"
            ),
            severity="WARNING",
            batch_id=factory.batch_id,
            correlation_id=factory.batch_id,
            payload=build_event_payload(factory),
        )

    elif (
        previous_anomaly_mode
        == "UTILITY_COOLING_ANOMALY"
        and current_anomaly_mode == "NORMAL"
    ):
        publish_event(
            event_type=(
                "UTILITY_COOLING_ANOMALY_CLEARED"
            ),
            event_category="PROCESS_ANOMALY",
            message=(
                "Cooling-water temperature "
                "returned to normal"
            ),
            severity="INFO",
            batch_id=factory.batch_id,
            correlation_id=factory.batch_id,
            payload=build_event_payload(factory),
        )


def update_batch_state(
    factory: FactoryState,
) -> None:
    factory.state_seconds += 1
    factory.simulation_seconds += 1

    durations = {
        "IDLE": 5,
        "FILLING": 10,
        "HEATING": 15,
        "REACTION": 25,
        "COOLING": 15,
        "TRANSFER": 10,
        "COMPLETE": 5,
    }

    next_states = {
        "IDLE": "FILLING",
        "FILLING": "HEATING",
        "HEATING": "REACTION",
        "REACTION": "COOLING",
        "COOLING": "TRANSFER",
        "TRANSFER": "COMPLETE",
        "COMPLETE": "IDLE",
    }

    if (
        factory.state_seconds
        >= durations[factory.batch_state]
    ):
        factory.batch_state = next_states[
            factory.batch_state
        ]

        factory.state_seconds = 0


def inject_anomaly(
    factory: FactoryState,
) -> None:
    if (
        factory.batch_state == "REACTION"
        and 10
        <= factory.state_seconds
        <= 15
    ):
        factory.anomaly_mode = (
            "UTILITY_COOLING_ANOMALY"
        )

        factory.utility.cooling_water_temperature = (
            move_toward(
                factory.utility.cooling_water_temperature,
                34.0,
                0.35,
            )
        )

        factory.utility.utility_status = (
            "DEGRADED"
        )

    else:
        factory.anomaly_mode = "NORMAL"

        factory.utility.cooling_water_temperature = (
            move_toward(
                factory.utility.cooling_water_temperature,
                20.0,
                0.2,
            )
        )

        factory.utility.utility_status = "NORMAL"


def update_utility(
    factory: FactoryState,
) -> None:
    utility = factory.utility
    state = factory.batch_state

    if state == "IDLE":
        target_steam_flow = 0.0
        target_cooling_flow = 15.0

    elif state == "HEATING":
        target_steam_flow = 80.0
        target_cooling_flow = 20.0

    elif state in {
        "REACTION",
        "COOLING",
    }:
        target_steam_flow = 30.0
        target_cooling_flow = 85.0

    else:
        target_steam_flow = 15.0
        target_cooling_flow = 40.0

    utility.target_steam_flow = (
        target_steam_flow
    )

    utility.target_cooling_water_flow = (
        target_cooling_flow
    )

    utility.steam_flow = move_toward(
        utility.steam_flow,
        utility.target_steam_flow,
        0.25,
    )

    utility.cooling_water_flow = move_toward(
        utility.cooling_water_flow,
        utility.target_cooling_water_flow,
        0.25,
    )

    utility.steam_pressure = (
        3.5
        - utility.steam_flow * 0.003
        + random.uniform(-0.02, 0.02)
    )

    utility.compressed_air_pressure = (
        6.0
        + random.uniform(-0.05, 0.05)
    )


def update_seed_fermentation(
    factory: FactoryState,
) -> None:
    data = factory.fermentation
    state = factory.batch_state
    progress = batch_progress(factory)

    if state == "IDLE":
        data.temperature = move_toward(
            data.temperature,
            25.0,
            0.2,
        )

        data.pressure = move_toward(
            data.pressure,
            1.0,
            0.2,
        )

        data.agitator_speed = max(
            0,
            data.agitator_speed - 100,
        )

        data.feed_amount = 0.0

        data.culture_level = move_toward(
            data.culture_level,
            10.0,
            0.15,
        )

        data.equipment_status = "IDLE"

    elif state == "FILLING":
        data.temperature = move_toward(
            data.temperature,
            27.0,
            0.2,
        )

        data.pressure = move_toward(
            data.pressure,
            1.2,
            0.2,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                180.0,
                0.4,
            )
        )

        data.feed_amount = (
            20.0
            + progress * 45.0
        )

        data.culture_level = (
            10.0
            + progress * 55.0
        )

        data.equipment_status = "FILLING"

    elif state == "HEATING":
        data.temperature = move_toward(
            data.temperature,
            34.0,
            0.3,
        )

        data.pressure = move_toward(
            data.pressure,
            1.5,
            0.25,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                450.0,
                0.3,
            )
        )

        data.equipment_status = "HEATING"

    elif state == "REACTION":
        cooling_penalty = max(
            factory.utility.cooling_water_temperature
            - 24.0,
            0.0,
        ) * 0.08

        data.temperature = (
            move_toward(
                data.temperature,
                36.0 + cooling_penalty,
                0.3,
            )
            + random.uniform(-0.1, 0.1)
        )

        data.pressure = (
            1.6
            + (
                data.temperature - 36.0
            ) * 0.05
            + random.uniform(-0.02, 0.02)
        )

        data.ph = clamp(
            6.4 - progress * 1.3,
            4.8,
            6.5,
        )

        data.dissolved_oxygen = clamp(
            65.0
            - progress * 45.0
            + random.uniform(-1.0, 1.0),
            10.0,
            90.0,
        )

        data.residual_sugar = clamp(
            12.0 - progress * 7.0,
            3.5,
            12.0,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                650.0,
                0.3,
            )
        )

        data.equipment_status = "RUNNING"

    elif state == "COOLING":
        data.temperature = move_toward(
            data.temperature,
            28.0,
            0.25,
        )

        data.pressure = move_toward(
            data.pressure,
            1.1,
            0.25,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                250.0,
                0.3,
            )
        )

        data.equipment_status = "COOLING"

    elif state in {
        "TRANSFER",
        "COMPLETE",
    }:
        data.temperature = move_toward(
            data.temperature,
            27.0,
            0.2,
        )

        data.pressure = move_toward(
            data.pressure,
            1.0,
            0.2,
        )

        data.agitator_speed = max(
            0,
            data.agitator_speed - 100,
        )

        data.equipment_status = (
            "TRANSFER"
            if state == "TRANSFER"
            else "COMPLETE"
        )


def update_main_fermentation(
    factory: FactoryState,
) -> None:
    seed = factory.fermentation
    data = factory.main_fermentation
    state = factory.batch_state
    progress = batch_progress(factory)

    if state == "IDLE":
        data.temperature = move_toward(
            data.temperature,
            25.0,
            0.2,
        )

        data.pressure = move_toward(
            data.pressure,
            1.0,
            0.2,
        )

        data.agitator_speed = max(
            0,
            data.agitator_speed - 120,
        )

        data.feed_amount = 0.0
        data.equipment_status = "IDLE"

    elif state == "FILLING":
        data.temperature = move_toward(
            data.temperature,
            seed.temperature,
            0.25,
        )

        data.pressure = move_toward(
            data.pressure,
            1.2,
            0.2,
        )

        data.feed_amount = (
            40.0
            + progress * 120.0
        )

        data.culture_level = (
            15.0
            + progress * 65.0
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                220.0,
                0.35,
            )
        )

        data.equipment_status = "FILLING"

    elif state == "HEATING":
        data.temperature = move_toward(
            data.temperature,
            35.0,
            0.25,
        )

        data.pressure = move_toward(
            data.pressure,
            1.6,
            0.25,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                550.0,
                0.3,
            )
        )

        data.equipment_status = "HEATING"

    elif state == "REACTION":
        cooling_penalty = max(
            factory.utility.cooling_water_temperature
            - 24.0,
            0.0,
        ) * 0.1

        data.temperature = (
            move_toward(
                data.temperature,
                37.0 + cooling_penalty,
                0.3,
            )
            + random.uniform(-0.12, 0.12)
        )

        data.pressure = (
            1.8
            + (
                data.temperature - 37.0
            ) * 0.06
            + random.uniform(-0.02, 0.02)
        )

        data.ph = clamp(
            6.3 - progress * 1.5,
            4.6,
            6.4,
        )

        data.dissolved_oxygen = clamp(
            60.0
            - progress * 48.0
            + random.uniform(-1.0, 1.0),
            8.0,
            85.0,
        )

        data.residual_sugar = clamp(
            seed.residual_sugar
            - progress * 3.5,
            1.5,
            10.0,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                850.0,
                0.3,
            )
        )

        data.equipment_status = "RUNNING"

    elif state == "COOLING":
        data.temperature = move_toward(
            data.temperature,
            30.0,
            0.25,
        )

        data.pressure = move_toward(
            data.pressure,
            1.1,
            0.25,
        )

        data.agitator_speed = int(
            move_toward(
                float(data.agitator_speed),
                300.0,
                0.3,
            )
        )

        data.equipment_status = "COOLING"

    elif state in {
        "TRANSFER",
        "COMPLETE",
    }:
        data.temperature = move_toward(
            data.temperature,
            28.0,
            0.2,
        )

        data.pressure = move_toward(
            data.pressure,
            1.0,
            0.2,
        )

        data.agitator_speed = max(
            0,
            data.agitator_speed - 120,
        )

        data.equipment_status = (
            "TRANSFER"
            if state == "TRANSFER"
            else "COMPLETE"
        )


def update_centrifugation(
    factory: FactoryState,
) -> None:
    upstream = factory.main_fermentation
    data = factory.centrifugation
    state = factory.batch_state

    running = state in {
        "REACTION",
        "COOLING",
        "TRANSFER",
    }

    if running:
        target_flow = (
            42.0
            if state == "TRANSFER"
            else 24.0
        )

        data.feed_flow_rate = move_toward(
            data.feed_flow_rate,
            target_flow,
            0.3,
        )

        data.feed_temperature = move_toward(
            data.feed_temperature,
            upstream.temperature,
            0.25,
        )

        data.bowl_speed = int(
            move_toward(
                float(data.bowl_speed),
                4800.0,
                0.25,
            )
        )

        data.differential_speed = (
            move_toward(
                data.differential_speed,
                18.0,
                0.25,
            )
        )

        solids_load = clamp(
            (
                12.0
                - upstream.residual_sugar
            ) / 10.0,
            0.1,
            1.0,
        )

        data.torque = (
            28.0
            + data.feed_flow_rate * 0.45
            + solids_load * 18.0
            + random.uniform(-0.5, 0.5)
        )

        data.motor_current = (
            14.0
            + data.torque * 0.35
        )

        data.motor_power = (
            data.motor_current * 0.72
        )

        data.vibration = (
            1.4
            + data.torque * 0.025
            + random.uniform(-0.08, 0.08)
        )

        data.bearing_temperature = (
            move_toward(
                data.bearing_temperature,
                42.0 + data.torque * 0.18,
                0.2,
            )
        )

        data.liquid_flow_rate = (
            data.feed_flow_rate * 0.88
        )

        data.solids_discharge_rate = (
            data.feed_flow_rate * 0.12
        )

        data.liquid_turbidity = clamp(
            6.0
            - data.bowl_speed / 1500.0
            + solids_load * 1.5,
            0.5,
            10.0,
        )

        data.solids_moisture = clamp(
            38.0
            - data.differential_speed * 0.25,
            25.0,
            45.0,
        )

        data.equipment_status = "RUNNING"

        if (
            data.vibration >= 3.5
            or data.bearing_temperature
            >= 65.0
        ):
            data.alarm_status = "WARNING"
        else:
            data.alarm_status = "NORMAL"

    else:
        data.feed_flow_rate = move_toward(
            data.feed_flow_rate,
            0.0,
            0.35,
        )

        data.bowl_speed = int(
            move_toward(
                float(data.bowl_speed),
                0.0,
                0.25,
            )
        )

        data.differential_speed = (
            move_toward(
                data.differential_speed,
                0.0,
                0.25,
            )
        )

        data.torque = move_toward(
            data.torque,
            0.0,
            0.3,
        )

        data.motor_current = move_toward(
            data.motor_current,
            0.0,
            0.3,
        )

        data.motor_power = move_toward(
            data.motor_power,
            0.0,
            0.3,
        )

        data.vibration = move_toward(
            data.vibration,
            0.2,
            0.3,
        )

        data.bearing_temperature = (
            move_toward(
                data.bearing_temperature,
                25.0,
                0.1,
            )
        )

        data.liquid_flow_rate = 0.0
        data.solids_discharge_rate = 0.0
        data.equipment_status = "STOPPED"
        data.alarm_status = "NORMAL"


def update_isomerization(
    factory: FactoryState,
) -> None:
    upstream = factory.centrifugation
    data = factory.isomerization
    running = upstream.liquid_flow_rate > 1.0

    if running:
        data.inlet_flow_rate = move_toward(
            data.inlet_flow_rate,
            upstream.liquid_flow_rate,
            0.3,
        )

        data.inlet_temperature = (
            move_toward(
                data.inlet_temperature,
                upstream.feed_temperature,
                0.25,
            )
        )

        data.column_temperature = (
            move_toward(
                data.column_temperature,
                58.0,
                0.2,
            )
            + random.uniform(-0.1, 0.1)
        )

        data.column_pressure = (
            1.8
            + data.inlet_flow_rate * 0.012
            + random.uniform(-0.02, 0.02)
        )

        data.differential_pressure = (
            0.25
            + data.inlet_flow_rate * 0.008
            + random.uniform(-0.01, 0.01)
        )

        data.ph = move_toward(
            data.ph,
            7.3,
            0.15,
        )

        temperature_efficiency = clamp(
            1.0
            - abs(
                data.column_temperature - 58.0
            ) / 20.0,
            0.0,
            1.0,
        )

        ph_efficiency = clamp(
            1.0
            - abs(data.ph - 7.3) / 3.0,
            0.0,
            1.0,
        )

        flow_efficiency = clamp(
            1.0
            - abs(
                data.inlet_flow_rate - 22.0
            ) / 45.0,
            0.0,
            1.0,
        )

        data.conversion_rate = clamp(
            (
                temperature_efficiency
                * ph_efficiency
                * flow_efficiency
                * 47.0
            ),
            0.0,
            48.0,
        )

        data.outlet_allulose_concentration = (
            data.conversion_rate * 0.72
        )

        data.equipment_status = "RUNNING"

    else:
        data.inlet_flow_rate = move_toward(
            data.inlet_flow_rate,
            0.0,
            0.3,
        )

        data.column_temperature = (
            move_toward(
                data.column_temperature,
                25.0,
                0.1,
            )
        )

        data.column_pressure = move_toward(
            data.column_pressure,
            1.0,
            0.15,
        )

        data.differential_pressure = (
            move_toward(
                data.differential_pressure,
                0.05,
                0.15,
            )
        )

        data.conversion_rate = move_toward(
            data.conversion_rate,
            0.0,
            0.2,
        )

        data.equipment_status = "IDLE"


def update_separation(
    factory: FactoryState,
) -> None:
    upstream = factory.isomerization
    data = factory.separation
    running = upstream.inlet_flow_rate > 1.0

    if running:
        data.feed_flow_rate = move_toward(
            data.feed_flow_rate,
            upstream.inlet_flow_rate,
            0.3,
        )

        data.feed_temperature = move_toward(
            data.feed_temperature,
            upstream.column_temperature,
            0.25,
        )

        data.column_pressure = (
            2.2
            + data.feed_flow_rate * 0.015
            + random.uniform(-0.02, 0.02)
        )

        fouling_factor = (
            0.15
            + 0.1
            * math.sin(
                factory.simulation_seconds / 15.0
            )
        )

        data.differential_pressure = (
            0.35
            + data.feed_flow_rate * 0.01
            + fouling_factor
        )

        data.product_flow_rate = (
            data.feed_flow_rate * 0.72
        )

        data.allulose_concentration = (
            upstream.outlet_allulose_concentration
            * 1.55
        )

        data.purity = clamp(
            80.0
            + upstream.conversion_rate * 0.35
            - data.differential_pressure * 1.5,
            75.0,
            98.0,
        )

        data.cleaning_status = (
            "REQUIRED"
            if data.differential_pressure
            >= 1.0
            else "NOT_REQUIRED"
        )

        data.equipment_status = "RUNNING"

    else:
        data.feed_flow_rate = move_toward(
            data.feed_flow_rate,
            0.0,
            0.3,
        )

        data.product_flow_rate = move_toward(
            data.product_flow_rate,
            0.0,
            0.3,
        )

        data.column_pressure = move_toward(
            data.column_pressure,
            1.0,
            0.15,
        )

        data.differential_pressure = (
            move_toward(
                data.differential_pressure,
                0.05,
                0.15,
            )
        )

        data.equipment_status = "IDLE"


def update_concentration(
    factory: FactoryState,
) -> None:
    upstream = factory.separation
    data = factory.concentration
    running = upstream.product_flow_rate > 1.0

    if running:
        data.feed_flow_rate = move_toward(
            data.feed_flow_rate,
            upstream.product_flow_rate,
            0.3,
        )

        data.temperature = (
            move_toward(
                data.temperature,
                68.0,
                0.2,
            )
            + random.uniform(-0.1, 0.1)
        )

        data.pressure = move_toward(
            data.pressure,
            0.65,
            0.2,
        )

        concentration_factor = clamp(
            1.0
            + (
                data.temperature - 25.0
            ) / 90.0,
            1.0,
            1.6,
        )

        data.product_concentration = clamp(
            upstream.allulose_concentration
            * concentration_factor,
            0.0,
            95.0,
        )

        data.product_flow_rate = (
            data.feed_flow_rate * 0.68
        )

        data.equipment_status = "RUNNING"

    else:
        data.feed_flow_rate = move_toward(
            data.feed_flow_rate,
            0.0,
            0.3,
        )

        data.temperature = move_toward(
            data.temperature,
            25.0,
            0.1,
        )

        data.pressure = move_toward(
            data.pressure,
            1.0,
            0.15,
        )

        data.product_flow_rate = (
            move_toward(
                data.product_flow_rate,
                0.0,
                0.3,
            )
        )

        data.equipment_status = "IDLE"


def publish_product_tank_transition_event(
    previous_state: str,
    current_state: str,
    factory: FactoryState,
) -> None:
    event_types = {
        "RECEIVING": (
            "PRODUCT_TANK_RECEIVING_STARTED"
        ),
        "HOLDING": (
            "PRODUCT_TANK_HOLD_STARTED"
        ),
        "RELEASING": "PRODUCT_RELEASED",
        "DISCHARGING": (
            "PRODUCT_TANK_DISCHARGE_STARTED"
        ),
        "EMPTY": "PRODUCT_TANK_EMPTIED",
        "AVAILABLE": (
            "PRODUCT_TANK_AVAILABLE"
        ),
        "FAULT": (
            "PRODUCT_TANK_HIGH_HIGH_LEVEL"
        ),
    }

    event_type = event_types.get(
        current_state
    )

    if event_type is None:
        return

    severity = (
        "ERROR"
        if current_state == "FAULT"
        else "INFO"
    )

    product = factory.product

    publish_event(
        event_type=event_type,
        event_category=(
            "EQUIPMENT_LIFECYCLE"
        ),
        message=(
            "Product tank state changed "
            f"from {previous_state} "
            f"to {current_state}"
        ),
        severity=severity,
        batch_id=(
            product.held_batch_id
            or factory.batch_id
        ),
        correlation_id=(
            product.held_batch_id
            or factory.batch_id
            or "EQ-701"
        ),
        payload={
            "previous_state": (
                previous_state
            ),
            "current_state": (
                current_state
            ),
            "tank_level": round(
                product.tank_level,
                2,
            ),
            "quality_status": (
                product.quality_status
            ),
            "release_status": (
                product.release_status
            ),
            "inlet_flow_rate": round(
                product.inlet_flow_rate,
                2,
            ),
            "outlet_flow_rate": round(
                product.outlet_flow_rate,
                2,
            ),
        },
    )


def set_product_tank_state(
    factory: FactoryState,
    new_state: str,
) -> None:
    data = factory.product
    previous_state = data.equipment_status

    if previous_state == new_state:
        data.state_seconds += 1
        return

    data.equipment_status = new_state
    data.state_seconds = 0

    publish_product_tank_transition_event(
        previous_state,
        new_state,
        factory,
    )


def update_product_quality(
    factory: FactoryState,
) -> None:
    upstream = factory.concentration
    separation = factory.separation
    data = factory.product

    data.allulose_concentration = (
        move_toward(
            data.allulose_concentration,
            upstream.product_concentration,
            0.25,
        )
    )

    data.purity = move_toward(
        data.purity,
        separation.purity,
        0.25,
    )

    data.moisture = clamp(
        12.0
        - data.allulose_concentration
        * 0.08,
        2.0,
        12.0,
    )

    data.product_temperature = (
        move_toward(
            data.product_temperature,
            32.0,
            0.2,
        )
    )

    if (
        data.allulose_concentration
        >= 45.0
        and data.purity >= 90.0
    ):
        data.quality_status = "PASS"
        data.release_status = "RELEASED"
    else:
        data.quality_status = "HOLD"
        data.release_status = "HELD"


def update_final_product(
    factory: FactoryState,
) -> None:
    upstream = factory.concentration
    data = factory.product

    # Count residence time in the current tank state.
    data.state_seconds += 1

    upstream_flow = max(
        0.0,
        upstream.product_flow_rate,
    )

    batch_allows_receiving = (
        factory.batch_state
        in {
            "REACTION",
            "COOLING",
            "TRANSFER",
        }
    )

    batch_ownership_valid = (
        data.held_batch_id is None
        or data.held_batch_id
        == factory.batch_id
    )

    can_receive = (
        batch_allows_receiving
        and batch_ownership_valid
        and factory.batch_id is not None
        and upstream_flow > 0.5
        and data.tank_level
        < PRODUCT_TANK_RECEIVING_STOP_LEVEL
        and data.equipment_status
        not in {
            "RELEASING",
            "DISCHARGING",
            "FAULT",
        }
    )

    data.receiving_enabled = False
    data.discharge_enabled = False
    data.inlet_flow_rate = 0.0
    data.outlet_flow_rate = 0.0

    if data.tank_level >= (
        PRODUCT_TANK_CRITICAL_LEVEL
    ):
        data.release_status = "HELD"
        set_product_tank_state(
            factory,
            "FAULT",
        )
        return

    if data.equipment_status == "FAULT":
        # Automatic recovery is allowed only after
        # the level has returned below the warning limit.
        if data.tank_level < (
            PRODUCT_TANK_WARNING_LEVEL
        ):
            set_product_tank_state(
                factory,
                "HOLDING",
            )
        else:
            return

    if data.equipment_status == "EMPTY":
        data.tank_level = 0.0
        data.held_batch_id = None
        data.release_status = "NOT_READY"
        data.quality_status = "PENDING"
        set_product_tank_state(
            factory,
            "AVAILABLE",
        )
        return

    if data.equipment_status == "AVAILABLE":
        if data.tank_level <= (
            PRODUCT_TANK_EMPTY_LEVEL
        ):
            data.tank_level = 0.0
            data.held_batch_id = None
            data.release_status = "NOT_READY"
            data.quality_status = "PENDING"

        if can_receive:
            data.held_batch_id = (
                factory.batch_id
            )
            set_product_tank_state(
                factory,
                "RECEIVING",
            )
        else:
            data.product_temperature = (
                move_toward(
                    data.product_temperature,
                    25.0,
                    0.1,
                )
            )
            return

    if data.equipment_status == "RECEIVING":
        # A tank may receive only the batch it owns and
        # only during the downstream production window.
        if not can_receive:
            set_product_tank_state(
                factory,
                "HOLDING",
            )
            return

        data.receiving_enabled = True
        data.inlet_flow_rate = upstream_flow

        # Quality is updated only while receiving.
        # Once the tank enters HOLDING, the final result
        # is frozen and no longer follows decaying upstream values.
        update_product_quality(factory)

        data.tank_level = clamp(
            data.tank_level
            + data.inlet_flow_rate
            * PRODUCT_TANK_INLET_FACTOR,
            0.0,
            100.0,
        )

        if data.tank_level >= (
            PRODUCT_TANK_RECEIVING_STOP_LEVEL
        ):
            data.tank_level = (
                PRODUCT_TANK_RECEIVING_STOP_LEVEL
            )
            data.receiving_enabled = False
            data.inlet_flow_rate = 0.0
            set_product_tank_state(
                factory,
                "HOLDING",
            )
        return

    if data.equipment_status == "HOLDING":
        data.product_temperature = (
            move_toward(
                data.product_temperature,
                25.0,
                0.1,
            )
        )

        # The same batch may resume reception only while
        # its downstream production window is still active.
        if can_receive:
            set_product_tank_state(
                factory,
                "RECEIVING",
            )
            return

        # The frozen PASS result authorizes release.
        # HOLD remains in HOLDING and blocks the next batch,
        # which is intentional until a future disposition flow exists.
        if (
            factory.batch_state == "COMPLETE"
            and data.release_status
            == "RELEASED"
            and data.state_seconds
            >= PRODUCT_TANK_RELEASE_DELAY_SEC
        ):
            data.completed_batch_id = (
                data.held_batch_id
            )
            set_product_tank_state(
                factory,
                "RELEASING",
            )
        return

    if data.equipment_status == "RELEASING":
        data.discharge_enabled = True
        set_product_tank_state(
            factory,
            "DISCHARGING",
        )
        return

    if data.equipment_status == "DISCHARGING":
        data.discharge_enabled = True
        data.outlet_flow_rate = (
            PRODUCT_TANK_DISCHARGE_FLOW
        )

        data.tank_level = clamp(
            data.tank_level
            - data.outlet_flow_rate
            * PRODUCT_TANK_OUTLET_FACTOR,
            0.0,
            100.0,
        )

        if data.tank_level <= (
            PRODUCT_TANK_EMPTY_LEVEL
        ):
            data.tank_level = 0.0
            data.discharge_enabled = False
            data.outlet_flow_rate = 0.0
            data.held_batch_id = None
            data.release_status = "NOT_READY"
            data.quality_status = "PENDING"
            set_product_tank_state(
                factory,
                "EMPTY",
            )
        return

def update_factory_processes(
    factory: FactoryState,
) -> None:
    update_utility(factory)
    update_seed_fermentation(factory)
    update_main_fermentation(factory)
    update_centrifugation(factory)
    update_isomerization(factory)
    update_separation(factory)
    update_concentration(factory)
    update_final_product(factory)


def demand_from_target(
    target_value: float,
) -> str:
    return (
        "REQUIRED"
        if target_value > 0.0
        else "NOT_REQUIRED"
    )


def normalize_commanded_state(
    operating_state: str,
) -> str:
    running_states = {
        "FILLING",
        "HEATING",
        "RUNNING",
        "COOLING",
        "TRANSFER",
        "RECEIVING",
    }

    stopped_states = {
        "IDLE",
        "STOPPED",
        "COMPLETE",
    }

    if operating_state in running_states:
        return "RUNNING"

    if operating_state in stopped_states:
        return "STOPPED"

    return "UNKNOWN"


def availability_from_status(
    status: str,
) -> str:
    normalized_status = str(
        status
    ).strip().upper()

    if normalized_status in {
        "FAULT",
        "FAILED",
        "TRIP",
        "TRIPPED",
        "UNAVAILABLE",
    }:
        return "UNAVAILABLE"

    if normalized_status in {
        "WARNING",
        "DEGRADED",
        "HOLD",
    }:
        return "DEGRADED"

    if normalized_status:
        return "AVAILABLE"

    return "UNKNOWN"


def is_inactive_equipment_state(
    operating_state: str,
) -> bool:
    return operating_state in {
        "IDLE",
        "STOPPED",
        "EMPTY",
        "AVAILABLE",
        "COMPLETE",
    }


def is_stopping_equipment_state(
    operating_state: str,
) -> bool:
    return operating_state in {
        "STOPPING",
        "RELEASING",
        "DISCHARGING",
    }


def equipment_stability_condition(
    factory: FactoryState,
    equipment_id: str,
    operating_state: str,
) -> bool:
    if is_inactive_equipment_state(
        operating_state
    ):
        return True

    if equipment_id in {
        "EQ-101",
        "EQ-201",
    }:
        data = (
            factory.fermentation
            if equipment_id == "EQ-101"
            else factory.main_fermentation
        )
        if operating_state == "FILLING":
            return data.agitator_speed >= 150
        if operating_state == "HEATING":
            return data.temperature >= 33.0
        if operating_state == "RUNNING":
            return data.agitator_speed >= 500
        if operating_state == "COOLING":
            return data.temperature <= 31.0
        if operating_state == "TRANSFER":
            return True

    if equipment_id in {
        "EQ-102",
        "EQ-202",
    }:
        data = (
            factory.fermentation
            if equipment_id == "EQ-102"
            else factory.main_fermentation
        )
        return data.feed_amount > 0.0

    if equipment_id == "EQ-301":
        return (
            factory.centrifugation.bowl_speed >= 4200
            and factory.centrifugation.feed_flow_rate >= 15.0
        )

    if equipment_id == "EQ-302":
        return factory.centrifugation.feed_flow_rate >= 15.0

    if equipment_id == "EQ-401":
        return (
            factory.isomerization.inlet_flow_rate >= 15.0
            and factory.isomerization.column_temperature >= 52.0
        )

    if equipment_id == "EQ-402":
        return factory.isomerization.inlet_flow_rate >= 15.0

    if equipment_id == "EQ-501":
        return (
            factory.separation.feed_flow_rate >= 15.0
            and factory.separation.column_pressure >= 2.0
        )

    if equipment_id == "EQ-502":
        return factory.separation.feed_flow_rate >= 15.0

    if equipment_id == "EQ-601":
        return (
            factory.concentration.feed_flow_rate >= 10.0
            and factory.concentration.temperature >= 60.0
        )

    if equipment_id == "EQ-602":
        return factory.concentration.feed_flow_rate >= 10.0

    if equipment_id == "EQ-701":
        return operating_state in {
            "RECEIVING",
            "HOLDING",
        }

    if equipment_id == "EQ-702":
        return factory.product.quality_status in {
            "PASS",
            "HOLD",
        }

    if equipment_id == "EQ-801":
        steam_target = (
            factory.utility.target_steam_flow
        )
        cooling_target = (
            factory.utility.target_cooling_water_flow
        )

        steam_tolerance = max(
            3.0,
            abs(steam_target) * 0.15,
        )
        cooling_tolerance = max(
            5.0,
            abs(cooling_target) * 0.15,
        )

        return (
            abs(
                factory.utility.steam_flow
                - steam_target
            ) <= steam_tolerance
            and abs(
                factory.utility.cooling_water_flow
                - cooling_target
            ) <= cooling_tolerance
        )

    return False


def update_equipment_phase(
    factory: FactoryState,
    equipment_id: str,
    operating_state: str,
) -> tuple[str, int]:
    previous_state = (
        factory.equipment_previous_state.get(
            equipment_id
        )
    )
    previous_phase = (
        factory.equipment_phase.get(
            equipment_id,
            "UNKNOWN",
        )
    )
    previous_seconds = (
        factory.equipment_phase_seconds.get(
            equipment_id,
            0,
        )
    )
    stable_cycles = (
        factory.equipment_stable_cycles.get(
            equipment_id,
            0,
        )
    )

    state_changed = (
        previous_state is not None
        and previous_state != operating_state
    )

    if is_inactive_equipment_state(
        operating_state
    ):
        phase = "INACTIVE"
        stable_cycles = 0

    elif is_stopping_equipment_state(
        operating_state
    ):
        phase = "STOPPING"
        stable_cycles = 0

    else:
        stable = equipment_stability_condition(
            factory,
            equipment_id,
            operating_state,
        )

        if state_changed:
            phase = "STARTING"
            stable_cycles = 1 if stable else 0

        elif previous_phase in {
            "UNKNOWN",
            "INACTIVE",
            "STOPPING",
        }:
            phase = "STARTING"
            stable_cycles = 1 if stable else 0

        else:
            if stable:
                stable_cycles += 1
            else:
                stable_cycles = 0

            if stable_cycles >= 3:
                phase = "STABLE"
            elif previous_phase == "STARTING":
                phase = "RAMPING"
            else:
                phase = "RAMPING"

    if phase == previous_phase:
        phase_seconds = previous_seconds + 1
    else:
        phase_seconds = 0

    factory.equipment_previous_state[
        equipment_id
    ] = operating_state
    factory.equipment_phase[
        equipment_id
    ] = phase
    factory.equipment_phase_seconds[
        equipment_id
    ] = phase_seconds
    factory.equipment_stable_cycles[
        equipment_id
    ] = stable_cycles

    return phase, phase_seconds


def build_equipment_context_entry(
    equipment_id: str,
    operating_state: str,
    operating_phase: str,
    phase_seconds: int,
    source_id: str,
    observed_at: str,
    availability_state: str | None = None,
    service_demand: dict | None = None,
    control_targets: dict | None = None,
) -> dict:
    normalized_state = str(
        operating_state
    ).strip().upper() or "UNKNOWN"

    if availability_state is None:
        availability_state = (
            availability_from_status(
                normalized_state
            )
        )

    return {
        "schema_version": "1.1",
        "equipment_id": equipment_id,
        "operating_state": normalized_state,
        "operating_phase": operating_phase,
        "phase_seconds": phase_seconds,
        "operating_mode": "UNKNOWN",
        "commanded_state": (
            normalize_commanded_state(
                normalized_state
            )
        ),
        "availability_state": (
            availability_state
        ),
        "service_demand": (
            service_demand or {}
        ),
        "control_targets": (
            control_targets or {}
        ),
        "source": {
            "source_type": "SIMULATOR",
            "source_id": source_id,
        },
        "observed_at": observed_at,
    }


def build_equipment_context(
    factory: FactoryState,
    observed_at: str,
) -> dict:
    fermentation_state = (
        factory.fermentation.equipment_status
    )

    main_fermentation_state = (
        factory.main_fermentation.equipment_status
    )

    centrifugation_state = (
        factory.centrifugation.equipment_status
    )

    isomerization_state = (
        factory.isomerization.equipment_status
    )

    separation_state = (
        factory.separation.equipment_status
    )

    concentration_state = (
        factory.concentration.equipment_status
    )

    product_state = (
        factory.product.equipment_status
    )

    utility_state = (
        factory.utility.utility_status
    )

    seed_feed_state = (
        "RUNNING"
        if fermentation_state == "FILLING"
        else "STOPPED"
    )

    main_feed_state = (
        "RUNNING"
        if main_fermentation_state == "FILLING"
        else "STOPPED"
    )

    centrifuge_feed_state = (
        "RUNNING"
        if factory.centrifugation.feed_flow_rate > 1.0
        else "STOPPED"
    )

    isomerization_feed_state = (
        "RUNNING"
        if factory.isomerization.inlet_flow_rate > 1.0
        else "STOPPED"
    )

    separation_feed_state = (
        "RUNNING"
        if factory.separation.feed_flow_rate > 1.0
        else "STOPPED"
    )

    concentration_feed_state = (
        "RUNNING"
        if factory.concentration.feed_flow_rate > 1.0
        else "STOPPED"
    )

    quality_analyzer_state = (
        "RUNNING"
        if product_state in {
            "RECEIVING",
            "COMPLETE",
        }
        else "IDLE"
    )

    utility_availability = (
        availability_from_status(
            utility_state
        )
    )

    original_context_entry_builder = (
        build_equipment_context_entry
    )

    def context_entry(
        equipment_id: str,
        operating_state: str,
        source_id: str,
        observed_at_value: str,
        availability_state: str | None = None,
        service_demand: dict | None = None,
        control_targets: dict | None = None,
    ) -> dict:
        (
            operating_phase,
            phase_seconds,
        ) = update_equipment_phase(
            factory,
            equipment_id,
            str(operating_state).strip().upper(),
        )

        return original_context_entry_builder(
            equipment_id,
            operating_state,
            operating_phase,
            phase_seconds,
            source_id,
            observed_at_value,
            availability_state,
            service_demand,
            control_targets,
        )

    return {
        "EQ-101": context_entry(
            "EQ-101",
            fermentation_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-102": context_entry(
            "EQ-102",
            seed_feed_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-201": context_entry(
            "EQ-201",
            main_fermentation_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-202": context_entry(
            "EQ-202",
            main_feed_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-301": context_entry(
            "EQ-301",
            centrifugation_state,
            "PLC-002",
            observed_at,
            availability_from_status(
                factory.centrifugation.alarm_status
            ),
        ),
        "EQ-302": context_entry(
            "EQ-302",
            centrifuge_feed_state,
            "PLC-002",
            observed_at,
        ),
        "EQ-401": context_entry(
            "EQ-401",
            isomerization_state,
            "PLC-003",
            observed_at,
        ),
        "EQ-402": context_entry(
            "EQ-402",
            isomerization_feed_state,
            "PLC-003",
            observed_at,
        ),
        "EQ-501": context_entry(
            "EQ-501",
            separation_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-502": context_entry(
            "EQ-502",
            separation_feed_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-601": context_entry(
            "EQ-601",
            concentration_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-602": context_entry(
            "EQ-602",
            concentration_feed_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-701": context_entry(
            "EQ-701",
            product_state,
            "PLC-005",
            observed_at,
            control_targets={
                "receiving_stop_level": (
                    PRODUCT_TANK_RECEIVING_STOP_LEVEL
                ),
                "discharge_flow": (
                    PRODUCT_TANK_DISCHARGE_FLOW
                ),
            },
        ),
        "EQ-702": context_entry(
            "EQ-702",
            quality_analyzer_state,
            "PLC-005",
            observed_at,
            availability_from_status(
                factory.product.quality_status
            ),
        ),
        "EQ-801": context_entry(
            "EQ-801",
            (
                "RUNNING"
                if utility_state
                in {
                    "NORMAL",
                    "DEGRADED",
                }
                else utility_state
            ),
            "PLC-005",
            observed_at,
            utility_availability,
            service_demand={
                "steam": demand_from_target(
                    factory.utility.target_steam_flow
                ),
                "cooling_water": demand_from_target(
                    factory.utility.target_cooling_water_flow
                ),
                "compressed_air": "REQUIRED",
            },
            control_targets={
                "steam_flow": round(
                    factory.utility.target_steam_flow,
                    2,
                ),
                "cooling_water_flow": round(
                    factory.utility.target_cooling_water_flow,
                    2,
                ),
            },
        ),
    }


def build_factory_data(
    factory: FactoryState,
) -> dict:
    generated_at = datetime.now(
        timezone.utc
    ).isoformat(
        timespec="seconds"
    )

    equipment_context = (
        build_equipment_context(
            factory,
            generated_at,
        )
    )

    return {
        "schema_version": "2.1",
        "generated_at": generated_at,
        "plant_id": "PLANT-001",
        "batch_id": factory.batch_id,
        "factory_state": (
            factory.batch_state
        ),
        "state_seconds": (
            factory.state_seconds
        ),
        "simulation_seconds": (
            factory.simulation_seconds
        ),
        "anomaly_mode": (
            factory.anomaly_mode
        ),
        "equipment_context": (
            equipment_context
        ),
        "plcs": {
            "PLC-001": {
                "plc_name": (
                    "Fermentation PLC"
                ),
                "status": "RUNNING",
                "processes": {
                    "PROC-101": {
                        "process_name": (
                            "Fermentation"
                        ),
                        "equipment_id": (
                            "EQ-101"
                        ),
                        "values": {
                            "Temperature": round(
                                factory.fermentation.temperature,
                                2,
                            ),
                            "Pressure": round(
                                factory.fermentation.pressure,
                                2,
                            ),
                            "pH": round(
                                factory.fermentation.ph,
                                2,
                            ),
                            "DissolvedOxygen": round(
                                factory.fermentation.dissolved_oxygen,
                                2,
                            ),
                            "ResidualSugar": round(
                                factory.fermentation.residual_sugar,
                                2,
                            ),
                            "AgitatorSpeed": (
                                factory.fermentation.agitator_speed
                            ),
                            "FeedAmount": round(
                                factory.fermentation.feed_amount,
                                2,
                            ),
                            "CultureLevel": round(
                                factory.fermentation.culture_level,
                                2,
                            ),
                            "EquipmentStatus": (
                                factory.fermentation.equipment_status
                            ),
                        },
                    },
                    "PROC-102": {
                        "process_name": (
                            "Main Fermentation"
                        ),
                        "equipment_id": (
                            "EQ-201"
                        ),
                        "values": {
                            "Temperature": round(
                                factory.main_fermentation.temperature,
                                2,
                            ),
                            "Pressure": round(
                                factory.main_fermentation.pressure,
                                2,
                            ),
                            "pH": round(
                                factory.main_fermentation.ph,
                                2,
                            ),
                            "DissolvedOxygen": round(
                                factory.main_fermentation.dissolved_oxygen,
                                2,
                            ),
                            "ResidualSugar": round(
                                factory.main_fermentation.residual_sugar,
                                2,
                            ),
                            "AgitatorSpeed": (
                                factory.main_fermentation.agitator_speed
                            ),
                            "FeedAmount": round(
                                factory.main_fermentation.feed_amount,
                                2,
                            ),
                            "CultureLevel": round(
                                factory.main_fermentation.culture_level,
                                2,
                            ),
                            "EquipmentStatus": (
                                factory.main_fermentation.equipment_status
                            ),
                        },
                    },
                },
            },
            "PLC-002": {
                "plc_name": (
                    "Centrifugation PLC"
                ),
                "status": "RUNNING",
                "processes": {
                    "PROC-103": {
                        "process_name": (
                            "Centrifugation"
                        ),
                        "equipment_id": (
                            "EQ-301"
                        ),
                        "values": {
                            "FeedFlowRate": round(
                                factory.centrifugation.feed_flow_rate,
                                2,
                            ),
                            "FeedTemperature": round(
                                factory.centrifugation.feed_temperature,
                                2,
                            ),
                            "BowlSpeed": (
                                factory.centrifugation.bowl_speed
                            ),
                            "DifferentialSpeed": round(
                                factory.centrifugation.differential_speed,
                                2,
                            ),
                            "Torque": round(
                                factory.centrifugation.torque,
                                2,
                            ),
                            "Vibration": round(
                                factory.centrifugation.vibration,
                                2,
                            ),
                            "MotorCurrent": round(
                                factory.centrifugation.motor_current,
                                2,
                            ),
                            "MotorPower": round(
                                factory.centrifugation.motor_power,
                                2,
                            ),
                            "BearingTemperature": round(
                                factory.centrifugation.bearing_temperature,
                                2,
                            ),
                            "LiquidFlowRate": round(
                                factory.centrifugation.liquid_flow_rate,
                                2,
                            ),
                            "SolidsDischargeRate": round(
                                factory.centrifugation.solids_discharge_rate,
                                2,
                            ),
                            "LiquidTurbidity": round(
                                factory.centrifugation.liquid_turbidity,
                                2,
                            ),
                            "SolidsMoisture": round(
                                factory.centrifugation.solids_moisture,
                                2,
                            ),
                            "EquipmentStatus": (
                                factory.centrifugation.equipment_status
                            ),
                            "AlarmStatus": (
                                factory.centrifugation.alarm_status
                            ),
                        },
                    }
                },
            },
            "PLC-003": {
                "plc_name": (
                    "Isomerization PLC"
                ),
                "status": "RUNNING",
                "processes": {
                    "PROC-104": {
                        "process_name": (
                            "Isomerization"
                        ),
                        "equipment_id": (
                            "EQ-401"
                        ),
                        "values": {
                            "InletFlowRate": round(
                                factory.isomerization.inlet_flow_rate,
                                2,
                            ),
                            "InletTemperature": round(
                                factory.isomerization.inlet_temperature,
                                2,
                            ),
                            "ColumnTemperature": round(
                                factory.isomerization.column_temperature,
                                2,
                            ),
                            "ColumnPressure": round(
                                factory.isomerization.column_pressure,
                                2,
                            ),
                            "DifferentialPressure": round(
                                factory.isomerization.differential_pressure,
                                2,
                            ),
                            "pH": round(
                                factory.isomerization.ph,
                                2,
                            ),
                            "OutletAlluloseConcentration": round(
                                factory.isomerization.outlet_allulose_concentration,
                                2,
                            ),
                            "ConversionRate": round(
                                factory.isomerization.conversion_rate,
                                2,
                            ),
                            "EquipmentStatus": (
                                factory.isomerization.equipment_status
                            ),
                        },
                    }
                },
            },
            "PLC-004": {
                "plc_name": (
                    "Separation and Concentration PLC"
                ),
                "status": "RUNNING",
                "processes": {
                    "PROC-105": {
                        "process_name": (
                            "Separation"
                        ),
                        "equipment_id": (
                            "EQ-501"
                        ),
                        "values": {
                            "FeedFlowRate": round(
                                factory.separation.feed_flow_rate,
                                2,
                            ),
                            "FeedTemperature": round(
                                factory.separation.feed_temperature,
                                2,
                            ),
                            "ColumnPressure": round(
                                factory.separation.column_pressure,
                                2,
                            ),
                            "DifferentialPressure": round(
                                factory.separation.differential_pressure,
                                2,
                            ),
                            "ProductFlowRate": round(
                                factory.separation.product_flow_rate,
                                2,
                            ),
                            "AlluloseConcentration": round(
                                factory.separation.allulose_concentration,
                                2,
                            ),
                            "Purity": round(
                                factory.separation.purity,
                                2,
                            ),
                            "EquipmentStatus": (
                                factory.separation.equipment_status
                            ),
                            "CleaningStatus": (
                                factory.separation.cleaning_status
                            ),
                        },
                    },
                    "PROC-106": {
                        "process_name": (
                            "Concentration"
                        ),
                        "equipment_id": (
                            "EQ-601"
                        ),
                        "values": {
                            "FeedFlowRate": round(
                                factory.concentration.feed_flow_rate,
                                2,
                            ),
                            "Temperature": round(
                                factory.concentration.temperature,
                                2,
                            ),
                            "Pressure": round(
                                factory.concentration.pressure,
                                2,
                            ),
                            "ProductConcentration": round(
                                factory.concentration.product_concentration,
                                2,
                            ),
                            "ProductFlowRate": round(
                                factory.concentration.product_flow_rate,
                                2,
                            ),
                            "EquipmentStatus": (
                                factory.concentration.equipment_status
                            ),
                        },
                    },
                },
            },
            "PLC-005": {
                "plc_name": (
                    "Product and Utility PLC"
                ),
                "status": (
                    factory.utility.utility_status
                ),
                "processes": {
                    "PROC-107": {
                        "process_name": (
                            "Final Product QC"
                        ),
                        "equipment_id": (
                            "EQ-701"
                        ),
                        "values": {
                            "AlluloseConcentration": round(
                                factory.product.allulose_concentration,
                                2,
                            ),
                            "Purity": round(
                                factory.product.purity,
                                2,
                            ),
                            "Moisture": round(
                                factory.product.moisture,
                                2,
                            ),
                            "ProductTemperature": round(
                                factory.product.product_temperature,
                                2,
                            ),
                            "TankLevel": round(
                                factory.product.tank_level,
                                2,
                            ),
                            "QualityStatus": (
                                factory.product.quality_status
                            ),
                            "EquipmentStatus": (
                                factory.product.equipment_status
                            ),
                        },
                    },
                    "PROC-900": {
                        "process_name": "Plant Utility",
                        "equipment_id": (
                            "EQ-801"
                        ),
                        "values": {
                            "SteamPressure": round(
                                factory.utility.steam_pressure,
                                2,
                            ),
                            "SteamFlow": round(
                                factory.utility.steam_flow,
                                2,
                            ),
                            "CoolingWaterTemperature": round(
                                factory.utility.cooling_water_temperature,
                                2,
                            ),
                            "CoolingWaterFlow": round(
                                factory.utility.cooling_water_flow,
                                2,
                            ),
                            "CompressedAirPressure": round(
                                factory.utility.compressed_air_pressure,
                                2,
                            ),
                            "UtilityStatus": (
                                factory.utility.utility_status
                            ),
                        },
                    },
                },
            },
        },
    }


def write_factory_data(
    factory: FactoryState,
) -> None:
    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_file = OUTPUT_FILE.with_suffix(
        ".tmp"
    )

    factory_data = build_factory_data(
        factory
    )

    with open(
        temporary_file,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            factory_data,
            file,
            indent=4,
            ensure_ascii=False,
        )
        file.flush()
        os.fsync(file.fileno())

    last_error = None

    for attempt in range(
        1,
        FACTORY_DATA_WRITE_RETRY_COUNT + 1,
    ):
        try:
            os.replace(
                temporary_file,
                OUTPUT_FILE,
            )
            return

        except PermissionError as error:
            last_error = error

            if (
                attempt
                >= FACTORY_DATA_WRITE_RETRY_COUNT
            ):
                break

            time.sleep(
                FACTORY_DATA_WRITE_RETRY_DELAY_SEC
            )

    raise PermissionError(
        "Could not replace factory_data.json after "
        f"{FACTORY_DATA_WRITE_RETRY_COUNT} attempts. "
        "Close programs that keep the file open and retry."
    ) from last_error

def print_factory_status(
    factory: FactoryState,
) -> None:
    print(
        f"BATCH={factory.batch_id} | "
        f"STATE={factory.batch_state} | "
        f"SEC={factory.state_seconds} | "
        f"FERM_TEMP="
        f"{factory.main_fermentation.temperature:.2f} C | "
        f"CENT_RPM="
        f"{factory.centrifugation.bowl_speed} | "
        f"ISO_CONV="
        f"{factory.isomerization.conversion_rate:.2f}% | "
        f"SEP_PURITY="
        f"{factory.separation.purity:.2f}% | "
        f"PRODUCT_CONC="
        f"{factory.product.allulose_concentration:.2f}% | "
        f"QUALITY="
        f"{factory.product.quality_status} | "
        f"ANOMALY="
        f"{factory.anomaly_mode}"
    )


def main() -> None:
    factory = FactoryState()

    print(
        "=== Factory AX Lab V2 "
        "Factory Simulator ==="
    )

    print(
        f"Output: {OUTPUT_FILE}"
    )

    print(
        "PLC count: 5"
    )

    print(
        "Process count: 7"
    )

    print(
        "Press Ctrl+C to stop."
    )

    while True:
        previous_batch_state = (
            factory.batch_state
        )

        previous_anomaly_mode = (
            factory.anomaly_mode
        )

        update_batch_state(factory)

        if (
            previous_batch_state == "IDLE"
            and factory.batch_state
            == "FILLING"
        ):
            factory.batch_id = (
                create_batch_id()
            )

        inject_anomaly(factory)
        update_factory_processes(factory)

        if (
            previous_batch_state
            != factory.batch_state
        ):
            publish_state_transition_event(
                previous_state=(
                    previous_batch_state
                ),
                current_state=(
                    factory.batch_state
                ),
                factory=factory,
            )

        if (
            previous_anomaly_mode
            != factory.anomaly_mode
        ):
            publish_anomaly_transition_event(
                previous_anomaly_mode=(
                    previous_anomaly_mode
                ),
                current_anomaly_mode=(
                    factory.anomaly_mode
                ),
                factory=factory,
            )

        write_factory_data(factory)
        print_factory_status(factory)

        time.sleep(
            SIMULATION_INTERVAL_SEC
        )


if __name__ == "__main__":
    try:
        main()

    except KeyboardInterrupt:
        print(
            "\nFactory Simulator stopped."
        )