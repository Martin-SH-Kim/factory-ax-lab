from pathlib import Path
import shutil


TARGET = Path("plc-simulator/simulator.py")
BACKUP = Path(
    "plc-simulator/"
    "simulator.before_product_tank_batch_ownership.py"
)

RECEIVING_BATCH_STATES = (
    "REACTION",
    "COOLING",
    "TRANSFER",
)


NEW_UPDATE_FINAL_PRODUCT = r'''def update_final_product(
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
'''


def patch_initial_level(text: str) -> str:
    class_start = text.find("class ProductData:")
    class_end = text.find("\n\n\n@dataclass", class_start)

    if class_start < 0 or class_end < 0:
        raise SystemExit("ProductData block not found.")

    block = text[class_start:class_end]

    if "tank_level: float = 0.0" in block:
        return text

    if "tank_level: float = 10.0" not in block:
        raise SystemExit(
            "ProductData tank_level default was not found."
        )

    block = block.replace(
        "tank_level: float = 10.0",
        "tank_level: float = 0.0",
        1,
    )

    return text[:class_start] + block + text[class_end:]


def main() -> None:
    if not TARGET.exists():
        raise SystemExit(
            f"Simulator not found: {TARGET.resolve()}"
        )

    text = TARGET.read_text(encoding="utf-8")
    original = text

    required_fields = (
        "held_batch_id: str | None",
        "completed_batch_id: str | None",
        "release_status: str",
        "state_seconds: int",
    )

    for field in required_fields:
        if field not in text:
            raise SystemExit(
                "Product Tank Lifecycle field missing: "
                + field
            )

    text = patch_initial_level(text)

    start = text.find("def update_final_product(")
    end = text.find("\ndef update_factory_processes(", start)

    if start < 0 or end < 0:
        raise SystemExit(
            "update_final_product block not found."
        )

    text = (
        text[:start]
        + NEW_UPDATE_FINAL_PRODUCT
        + text[end:]
    )

    if text == original:
        raise SystemExit("No changes were made.")

    compile(text, str(TARGET), "exec")

    if not BACKUP.exists():
        shutil.copy2(TARGET, BACKUP)

    TARGET.write_text(text, encoding="utf-8")

    print("UPDATED =", TARGET)
    print("BACKUP =", BACKUP)
    print("INITIAL_TANK_LEVEL = 0.0")
    print(
        "RECEIVING_BATCH_STATES =",
        list(RECEIVING_BATCH_STATES),
    )
    print("BATCH_OWNERSHIP = ENABLED")
    print("QUALITY_FREEZE_IN_HOLDING = ENABLED")
    print("NEXT_BATCH_MIXING = BLOCKED")
    print("PY_COMPILE = OK")


if __name__ == "__main__":
    main()
