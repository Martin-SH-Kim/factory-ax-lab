import json
import shutil
from pathlib import Path


ROOT = Path.cwd()
SIMULATOR = ROOT / "plc-simulator" / "simulator.py"
SIMULATOR_BACKUP = (
    ROOT
    / "plc-simulator"
    / "simulator.before_product_tank_lifecycle.py"
)
POLICY = ROOT / "config" / "analytics_policy.json"
POLICY_BACKUP = (
    ROOT
    / "config"
    / "analytics_policy.before_product_tank_lifecycle.json"
)


PRODUCT_TANK_WARNING_LEVEL = 90.0
PRODUCT_TANK_CRITICAL_LEVEL = 95.0


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def write_json_atomic(path: Path, data: dict) -> None:
    temporary_file = path.with_suffix(path.suffix + ".tmp")
    with temporary_file.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
        file.write("\n")
    temporary_file.replace(path)


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"Patch location not found: {label}")
    return text.replace(old, new, 1)


def patch_simulator() -> None:
    if not SIMULATOR.exists():
        raise SystemExit(f"Simulator not found: {SIMULATOR}")

    text = SIMULATOR.read_text(encoding="utf-8")
    original = text

    text = replace_once(
        text,
        "SIMULATION_INTERVAL_SEC = 1\n",
        '''SIMULATION_INTERVAL_SEC = 1\n\nPRODUCT_TANK_EMPTY_LEVEL = 2.0\nPRODUCT_TANK_RECEIVING_STOP_LEVEL = 88.0\nPRODUCT_TANK_WARNING_LEVEL = 90.0\nPRODUCT_TANK_CRITICAL_LEVEL = 95.0\nPRODUCT_TANK_DISCHARGE_FLOW = 30.0\nPRODUCT_TANK_INLET_FACTOR = 0.025\nPRODUCT_TANK_OUTLET_FACTOR = 0.30\nPRODUCT_TANK_RELEASE_DELAY_SEC = 2\n''',
        "product tank constants",
    )

    old_product = '''class ProductData:\n    allulose_concentration: float = 0.0\n    purity: float = 0.0\n    moisture: float = 0.0\n    product_temperature: float = 25.0\n    tank_level: float = 10.0\n    quality_status: str = "PENDING"\n    equipment_status: str = "IDLE"'''

    new_product = '''class ProductData:\n    allulose_concentration: float = 0.0\n    purity: float = 0.0\n    moisture: float = 0.0\n    product_temperature: float = 25.0\n    tank_level: float = 10.0\n    quality_status: str = "PENDING"\n    equipment_status: str = "AVAILABLE"\n    receiving_enabled: bool = False\n    discharge_enabled: bool = False\n    release_status: str = "NOT_READY"\n    inlet_flow_rate: float = 0.0\n    outlet_flow_rate: float = 0.0\n    held_batch_id: str | None = None\n    completed_batch_id: str | None = None\n    state_seconds: int = 0'''

    text = replace_once(
        text,
        old_product,
        new_product,
        "ProductData",
    )

    start = text.find("def update_final_product(")
    end = text.find("\ndef update_factory_processes(", start)
    if start < 0 or end < 0:
        raise SystemExit("update_final_product block not found.")

    lifecycle_code = r'''def publish_product_tank_transition_event(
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
        equipment_id="EQ-701",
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

    upstream_flow = max(
        0.0,
        upstream.product_flow_rate,
    )

    can_receive = (
        upstream_flow > 0.5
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
        set_product_tank_state(
            factory,
            "FAULT",
        )
        data.release_status = "HELD"
        return

    if data.equipment_status == "FAULT":
        if data.tank_level < (
            PRODUCT_TANK_WARNING_LEVEL
        ):
            set_product_tank_state(
                factory,
                "HOLDING",
            )
        else:
            return

    if data.equipment_status in {
        "EMPTY",
        "AVAILABLE",
    }:
        if data.tank_level <= (
            PRODUCT_TANK_EMPTY_LEVEL
        ):
            data.tank_level = 0.0
            data.held_batch_id = None
            data.release_status = "NOT_READY"
            data.quality_status = "PENDING"

            if data.equipment_status == "EMPTY":
                set_product_tank_state(
                    factory,
                    "AVAILABLE",
                )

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
            if data.equipment_status not in {
                "EMPTY",
                "AVAILABLE",
            }:
                set_product_tank_state(
                    factory,
                    "AVAILABLE",
                )
            return

    if data.equipment_status == "RECEIVING":
        if not can_receive:
            set_product_tank_state(
                factory,
                "HOLDING",
            )
        else:
            data.receiving_enabled = True
            data.inlet_flow_rate = (
                upstream_flow
            )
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

        if can_receive:
            set_product_tank_state(
                factory,
                "RECEIVING",
            )
            return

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
'''

    text = text[:start] + lifecycle_code + text[end:]

    old_eq701 = '''        "EQ-701": build_equipment_context_entry(\n            "EQ-701",\n            product_state,\n            "PLC-005",\n            observed_at,\n        ),'''

    new_eq701 = '''        "EQ-701": build_equipment_context_entry(\n            "EQ-701",\n            product_state,\n            "PLC-005",\n            observed_at,\n            control_targets={\n                "receiving_stop_level": (\n                    PRODUCT_TANK_RECEIVING_STOP_LEVEL\n                ),\n                "discharge_flow": (\n                    PRODUCT_TANK_DISCHARGE_FLOW\n                ),\n            },\n        ),'''

    text = replace_once(
        text,
        old_eq701,
        new_eq701,
        "EQ-701 Equipment Context",
    )

    if text == original:
        raise SystemExit("No Simulator changes were made.")

    compile(text, str(SIMULATOR), "exec")

    if not SIMULATOR_BACKUP.exists():
        shutil.copy2(SIMULATOR, SIMULATOR_BACKUP)

    SIMULATOR.write_text(text, encoding="utf-8")


def patch_policy() -> None:
    if not POLICY.exists():
        raise SystemExit(f"Policy not found: {POLICY}")

    policy = load_json(POLICY)
    eq701 = next(
        (
            item
            for item in policy["equipment_policies"]
            if item["equipment_id"] == "EQ-701"
        ),
        None,
    )
    if eq701 is None:
        raise SystemExit("EQ-701 policy not found.")

    rule_38 = next(
        (
            rule
            for rule in eq701.get("rules", [])
            if rule.get("rule_id") == "RULE-00038"
        ),
        None,
    )
    rule_39 = next(
        (
            rule
            for rule in eq701.get("rules", [])
            if rule.get("rule_id") == "RULE-00039"
        ),
        None,
    )

    if rule_38 is None or rule_39 is None:
        raise SystemExit("RULE-00038 or RULE-00039 not found.")

    rule_38["warning_threshold"] = PRODUCT_TANK_WARNING_LEVEL
    rule_38["critical_threshold"] = PRODUCT_TANK_CRITICAL_LEVEL
    rule_38["description"] = (
        "Detects high product tank level while "
        "the tank is receiving product."
    )
    rule_38.setdefault("applicable_when", {})[
        "equipment_states"
    ] = ["RECEIVING"]

    rule_39["expected_values"] = [
        "EMPTY",
        "AVAILABLE",
        "RECEIVING",
        "HOLDING",
        "RELEASING",
        "DISCHARGING",
    ]
    rule_39["description"] = (
        "Checks the product tank lifecycle state."
    )

    if not POLICY_BACKUP.exists():
        shutil.copy2(POLICY, POLICY_BACKUP)

    write_json_atomic(POLICY, policy)


def main() -> None:
    patch_simulator()
    patch_policy()

    print(f"SIMULATOR_UPDATED = {SIMULATOR}")
    print(f"SIMULATOR_BACKUP = {SIMULATOR_BACKUP}")
    print(f"POLICY_UPDATED = {POLICY}")
    print(f"POLICY_BACKUP = {POLICY_BACKUP}")
    print("PRODUCT_TANK_LIFECYCLE = ENABLED")
    print("RECEIVING_STOP_LEVEL = 88.0")
    print("WARNING_LEVEL = 90.0")
    print("CRITICAL_LEVEL = 95.0")
    print("DISCHARGE_FLOW = 30.0")


if __name__ == "__main__":
    main()
