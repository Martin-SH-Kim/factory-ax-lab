import json
import random
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from events import publish_event


@dataclass
class ReactorData:
    temperature: float = 72.0
    pressure: float = 2.0
    agitator_rpm: int = 850
    feed_flow: float = 35.0
    valve_position: float = 40.0
    batch_state: str = "IDLE"
    state_seconds: int = 0
    anomaly_mode: str = "NORMAL"
    batch_id: str | None = None


def create_batch_id():
    timestamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )

    return f"BATCH-{timestamp}"


def build_event_payload(data: ReactorData):
    return {
        "batch_state": data.batch_state,
        "state_seconds": data.state_seconds,
        "temperature": round(
            data.temperature,
            2,
        ),
        "pressure": round(
            data.pressure,
            2,
        ),
        "agitator_rpm": data.agitator_rpm,
        "feed_flow": round(
            data.feed_flow,
            2,
        ),
        "valve_position": round(
            data.valve_position,
            2,
        ),
        "anomaly_mode": data.anomaly_mode,
    }


def publish_state_transition_event(
    previous_state,
    current_state,
    data: ReactorData,
):
    transition_events = {
        ("IDLE", "FILLING"): {
            "event_type": "BATCH_STARTED",
            "message": (
                f"Batch {data.batch_id} started"
            ),
        },
        ("FILLING", "HEATING"): {
            "event_type": "HEATING_STARTED",
            "message": (
                f"Heating started for "
                f"batch {data.batch_id}"
            ),
        },
        ("HEATING", "REACTION"): {
            "event_type": "REACTION_STARTED",
            "message": (
                f"Reaction started for "
                f"batch {data.batch_id}"
            ),
        },
        ("REACTION", "COOLING"): {
            "event_type": "COOLING_STARTED",
            "message": (
                f"Cooling started for "
                f"batch {data.batch_id}"
            ),
        },
        ("COOLING", "COMPLETE"): {
            "event_type": "BATCH_COMPLETED",
            "message": (
                f"Batch {data.batch_id} completed"
            ),
        },
    }

    transition = (
        previous_state,
        current_state,
    )

    event_config = transition_events.get(
        transition
    )

    if event_config is None:
        return

    publish_event(
        event_type=event_config["event_type"],
        event_category="PROCESS_LIFECYCLE",
        message=event_config["message"],
        severity="INFO",
        batch_id=data.batch_id,
        correlation_id=data.batch_id,
        payload=build_event_payload(data),
    )


def publish_anomaly_transition_event(
    previous_anomaly_mode,
    current_anomaly_mode,
    data: ReactorData,
):
    if (
        previous_anomaly_mode == "NORMAL"
        and current_anomaly_mode
        == "PROCESS_ANOMALY"
    ):
        publish_event(
            event_type=(
                "PROCESS_ANOMALY_DETECTED"
            ),
            event_category="PROCESS_ANOMALY",
            message=(
                f"Process anomaly detected "
                f"during {data.batch_state}"
            ),
            severity="WARNING",
            batch_id=data.batch_id,
            correlation_id=data.batch_id,
            payload=build_event_payload(data),
        )

    elif (
        previous_anomaly_mode
        == "PROCESS_ANOMALY"
        and current_anomaly_mode == "NORMAL"
    ):
        publish_event(
            event_type=(
                "PROCESS_ANOMALY_CLEARED"
            ),
            event_category="PROCESS_ANOMALY",
            message=(
                f"Process anomaly cleared "
                f"during {data.batch_state}"
            ),
            severity="INFO",
            batch_id=data.batch_id,
            correlation_id=data.batch_id,
            payload=build_event_payload(data),
        )


def update_batch_state(
    data: ReactorData,
) -> None:
    data.state_seconds += 1

    durations = {
        "IDLE": 5,
        "FILLING": 10,
        "HEATING": 15,
        "REACTION": 20,
        "COOLING": 15,
        "COMPLETE": 5,
    }

    next_states = {
        "IDLE": "FILLING",
        "FILLING": "HEATING",
        "HEATING": "REACTION",
        "REACTION": "COOLING",
        "COOLING": "COMPLETE",
        "COMPLETE": "IDLE",
    }

    if (
        data.state_seconds
        >= durations[data.batch_state]
    ):
        data.batch_state = next_states[
            data.batch_state
        ]

        data.state_seconds = 0


def update_process(
    data: ReactorData,
) -> ReactorData:
    state = data.batch_state

    if state == "IDLE":
        data.temperature += (
            25.0 - data.temperature
        ) * 0.15

        data.pressure += (
            1.0 - data.pressure
        ) * 0.2

        data.agitator_rpm = max(
            0,
            data.agitator_rpm - 100,
        )

        data.feed_flow = max(
            0.0,
            data.feed_flow - 5.0,
        )

        data.valve_position = max(
            0.0,
            data.valve_position - 10.0,
        )

    elif state == "FILLING":
        data.temperature += (
            25.0 - data.temperature
        ) * 0.1

        data.pressure += (
            1.2 - data.pressure
        ) * 0.2

        data.agitator_rpm += int(
            (
                100 - data.agitator_rpm
            )
            * 0.4
        )

        data.feed_flow += (
            35.0 - data.feed_flow
        ) * 0.4

        data.valve_position += (
            70.0 - data.valve_position
        ) * 0.4

    elif state == "HEATING":
        data.temperature += (
            4.0
            + random.uniform(-0.2, 0.2)
        )

        data.temperature = min(
            data.temperature,
            80.0,
        )

        data.pressure = (
            1.2
            + (
                data.temperature - 25.0
            )
            * 0.025
            + random.uniform(-0.02, 0.02)
        )

        data.agitator_rpm += int(
            (
                500 - data.agitator_rpm
            )
            * 0.4
        )

        data.feed_flow = max(
            0.0,
            data.feed_flow - 8.0,
        )

        data.valve_position = max(
            0.0,
            data.valve_position - 15.0,
        )

    elif state == "REACTION":
        data.temperature += (
            80.0 - data.temperature
        ) * 0.3

        data.temperature += random.uniform(
            -0.2,
            0.2,
        )

        data.pressure = (
            3.0
            + (
                data.temperature - 80.0
            )
            * 0.03
            + random.uniform(-0.03, 0.03)
        )

        data.agitator_rpm += int(
            (
                850 - data.agitator_rpm
            )
            * 0.4
        )

        data.feed_flow = 0.0
        data.valve_position = 10.0

    elif state == "COOLING":
        data.temperature -= (
            3.0
            + random.uniform(-0.2, 0.2)
        )

        data.temperature = max(
            data.temperature,
            35.0,
        )

        data.pressure = (
            1.0
            + max(
                data.temperature - 35.0,
                0,
            )
            * 0.02
            + random.uniform(-0.02, 0.02)
        )

        data.agitator_rpm += int(
            (
                300 - data.agitator_rpm
            )
            * 0.4
        )

        data.feed_flow = 0.0
        data.valve_position = 30.0

    elif state == "COMPLETE":
        data.temperature += (
            35.0 - data.temperature
        ) * 0.2

        data.pressure += (
            1.0 - data.pressure
        ) * 0.2

        data.agitator_rpm = max(
            0,
            data.agitator_rpm - 150,
        )

        data.feed_flow = 0.0
        data.valve_position = 0.0

    return data


def inject_anomaly(
    data: ReactorData,
) -> None:
    if (
        data.batch_state == "REACTION"
        and 8 <= data.state_seconds <= 12
    ):
        data.anomaly_mode = (
            "PROCESS_ANOMALY"
        )

        data.temperature += 2.0
        data.pressure += 0.3

    else:
        data.anomaly_mode = "NORMAL"


def write_reactor_data(
    data: ReactorData,
) -> None:
    output_path = (
        Path(__file__).parent.parent
        / "data"
        / "reactor_data.json"
    )

    reactor_data = {
        "batch_id": data.batch_id,
        "temperature": round(
            data.temperature,
            2,
        ),
        "pressure": round(
            data.pressure,
            2,
        ),
        "agitator_rpm": (
            data.agitator_rpm
        ),
        "feed_flow": round(
            data.feed_flow,
            2,
        ),
        "valve_position": round(
            data.valve_position,
            2,
        ),
        "batch_state": (
            data.batch_state
        ),
        "state_seconds": (
            data.state_seconds
        ),
        "anomaly_mode": (
            data.anomaly_mode
        ),
    }

    with open(
        output_path,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            reactor_data,
            file,
            indent=4,
        )


def main():
    reactor = ReactorData()

    while True:
        previous_batch_state = (
            reactor.batch_state
        )

        previous_anomaly_mode = (
            reactor.anomaly_mode
        )

        update_batch_state(reactor)

        if (
            previous_batch_state == "IDLE"
            and reactor.batch_state
            == "FILLING"
        ):
            reactor.batch_id = (
                create_batch_id()
            )

        update_process(reactor)
        inject_anomaly(reactor)

        if (
            previous_batch_state
            != reactor.batch_state
        ):
            publish_state_transition_event(
                previous_state=(
                    previous_batch_state
                ),
                current_state=(
                    reactor.batch_state
                ),
                data=reactor,
            )

        if (
            previous_anomaly_mode
            != reactor.anomaly_mode
        ):
            publish_anomaly_transition_event(
                previous_anomaly_mode=(
                    previous_anomaly_mode
                ),
                current_anomaly_mode=(
                    reactor.anomaly_mode
                ),
                data=reactor,
            )

        write_reactor_data(reactor)

        print(
            f"BATCH={reactor.batch_id} | "
            f"TEMP={reactor.temperature:.2f} C | "
            f"PRESS={reactor.pressure:.2f} bar | "
            f"RPM={reactor.agitator_rpm} | "
            f"FLOW={reactor.feed_flow:.2f} L/min | "
            f"VALVE={reactor.valve_position:.2f}% | "
            f"STATE={reactor.batch_state} | "
            f"SEC={reactor.state_seconds} | "
            f"ANOMALY={reactor.anomaly_mode}"
        )

        time.sleep(1)


if __name__ == "__main__":
    main()