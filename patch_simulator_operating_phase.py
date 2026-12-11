from pathlib import Path
import shutil

TARGET = Path('plc-simulator/simulator.py')
BACKUP = Path('plc-simulator/simulator.before_operating_phase.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

# Add shared phase tracking fields to FactoryState. This keeps the runtime SoR
# in the simulator without duplicating phase state inside every process dataclass.
marker = '''    simulation_seconds: int = 0\n'''
addition = '''    simulation_seconds: int = 0\n    equipment_phase: dict[str, str] = field(\n        default_factory=dict\n    )\n    equipment_phase_seconds: dict[str, int] = field(\n        default_factory=dict\n    )\n    equipment_stable_cycles: dict[str, int] = field(\n        default_factory=dict\n    )\n    equipment_previous_state: dict[str, str] = field(\n        default_factory=dict\n    )\n'''
if marker not in text:
    raise SystemExit('FactoryState insertion point not found.')
text = text.replace(marker, addition, 1)

# Add phase model helpers before build_equipment_context_entry.
marker = '''def build_equipment_context_entry(\n'''
helpers = r'''def is_inactive_equipment_state(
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


'''
if marker not in text:
    raise SystemExit('Equipment Context builder insertion point not found.')
text = text.replace(marker, helpers + marker, 1)

# Expand the context entry contract to schema v1.1.
old_sig = '''def build_equipment_context_entry(\n    equipment_id: str,\n    operating_state: str,\n    source_id: str,\n    observed_at: str,\n    availability_state: str | None = None,\n    service_demand: dict | None = None,\n    control_targets: dict | None = None,\n) -> dict:\n'''
new_sig = '''def build_equipment_context_entry(\n    equipment_id: str,\n    operating_state: str,\n    operating_phase: str,\n    phase_seconds: int,\n    source_id: str,\n    observed_at: str,\n    availability_state: str | None = None,\n    service_demand: dict | None = None,\n    control_targets: dict | None = None,\n) -> dict:\n'''
if old_sig not in text:
    raise SystemExit('build_equipment_context_entry signature not found.')
text = text.replace(old_sig, new_sig, 1)

old_body = '''        "schema_version": "1.0",\n        "equipment_id": equipment_id,\n        "operating_state": normalized_state,\n        "operating_mode": "UNKNOWN",\n'''
new_body = '''        "schema_version": "1.1",\n        "equipment_id": equipment_id,\n        "operating_state": normalized_state,\n        "operating_phase": operating_phase,\n        "phase_seconds": phase_seconds,\n        "operating_mode": "UNKNOWN",\n'''
if old_body not in text:
    raise SystemExit('Equipment Context entry body not found.')
text = text.replace(old_body, new_body, 1)

# Locate build_equipment_context and inject a local wrapper so all 15 existing
# entry calls automatically receive phase data without hand-editing each call.
marker = '''    utility_availability = (\n        availability_from_status(\n            utility_state\n        )\n    )\n\n    return {\n'''
wrapper = '''    utility_availability = (\n        availability_from_status(\n            utility_state\n        )\n    )\n\n    original_context_entry_builder = (\n        build_equipment_context_entry\n    )\n\n    def context_entry(\n        equipment_id: str,\n        operating_state: str,\n        source_id: str,\n        observed_at_value: str,\n        availability_state: str | None = None,\n        service_demand: dict | None = None,\n        control_targets: dict | None = None,\n    ) -> dict:\n        (\n            operating_phase,\n            phase_seconds,\n        ) = update_equipment_phase(\n            factory,\n            equipment_id,\n            str(operating_state).strip().upper(),\n        )\n\n        return original_context_entry_builder(\n            equipment_id,\n            operating_state,\n            operating_phase,\n            phase_seconds,\n            source_id,\n            observed_at_value,\n            availability_state,\n            service_demand,\n            control_targets,\n        )\n\n    return {\n'''
if marker not in text:
    raise SystemExit('build_equipment_context return marker not found.')
text = text.replace(marker, wrapper, 1)

# Only within build_equipment_context, change builder calls to the wrapper.
start = text.find('def build_equipment_context(\n')
end = text.find('\ndef build_factory_data(', start)
if start < 0 or end < 0:
    raise SystemExit('build_equipment_context block not found.')
block = text[start:end]
block = block.replace(
    'build_equipment_context_entry(',
    'context_entry(',
)
text = text[:start] + block + text[end:]

# Restore the wrapper reference assignment if the scoped replacement changed it.
text = text.replace(
    'original_context_entry_builder = (\n        context_entry\n    )',
    'original_context_entry_builder = (\n        build_equipment_context_entry\n    )',
    1,
)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('EQUIPMENT_CONTEXT_SCHEMA_VERSION = 1.1')
print('OPERATING_PHASE = ENABLED')
print('PHASE_SECONDS = ENABLED')
print('STABLE_CONFIRMATION_CYCLES = 3')
print('PY_COMPILE = OK')
