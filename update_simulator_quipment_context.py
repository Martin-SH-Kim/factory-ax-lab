from pathlib import Path
import re
import shutil

TARGET = Path('plc-simulator/simulator.py')
BACKUP = Path('plc-simulator/simulator.before_equipment_context.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

# 1. Add Utility control-intent fields.
old = '''class UtilityData:\n    steam_pressure: float = 3.5\n    steam_flow: float = 0.0\n    cooling_water_temperature: float = 20.0\n    cooling_water_flow: float = 0.0\n    compressed_air_pressure: float = 6.0\n    utility_status: str = "NORMAL"'''
new = '''class UtilityData:\n    steam_pressure: float = 3.5\n    steam_flow: float = 0.0\n    target_steam_flow: float = 0.0\n    cooling_water_temperature: float = 20.0\n    cooling_water_flow: float = 0.0\n    target_cooling_water_flow: float = 15.0\n    compressed_air_pressure: float = 6.0\n    utility_status: str = "NORMAL"'''
if old not in text:
    raise SystemExit('UtilityData block not found or already changed.')
text = text.replace(old, new, 1)

# 2. Persist the target flows calculated by update_utility().
marker = '''    utility.steam_flow = move_toward(\n        utility.steam_flow,\n        target_steam_flow,\n        0.25,\n    )'''
replacement = '''    utility.target_steam_flow = (\n        target_steam_flow\n    )\n\n    utility.target_cooling_water_flow = (\n        target_cooling_flow\n    )\n\n    utility.steam_flow = move_toward(\n        utility.steam_flow,\n        utility.target_steam_flow,\n        0.25,\n    )'''
if marker not in text:
    raise SystemExit('update_utility steam-flow block not found.')
text = text.replace(marker, replacement, 1)

marker = '''    utility.cooling_water_flow = move_toward(\n        utility.cooling_water_flow,\n        target_cooling_flow,\n        0.25,\n    )'''
replacement = '''    utility.cooling_water_flow = move_toward(\n        utility.cooling_water_flow,\n        utility.target_cooling_water_flow,\n        0.25,\n    )'''
if marker not in text:
    raise SystemExit('update_utility cooling-flow block not found.')
text = text.replace(marker, replacement, 1)

# 3. Add Equipment Context builders before build_factory_data().
insert_marker = '''def build_factory_data(\n    factory: FactoryState,\n) -> dict:\n'''
if insert_marker not in text:
    raise SystemExit('build_factory_data() marker not found.')

helpers = r'''def demand_from_target(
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


def build_equipment_context_entry(
    equipment_id: str,
    operating_state: str,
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
        "schema_version": "1.0",
        "equipment_id": equipment_id,
        "operating_state": normalized_state,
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

    return {
        "EQ-101": build_equipment_context_entry(
            "EQ-101",
            fermentation_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-102": build_equipment_context_entry(
            "EQ-102",
            seed_feed_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-201": build_equipment_context_entry(
            "EQ-201",
            main_fermentation_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-202": build_equipment_context_entry(
            "EQ-202",
            main_feed_state,
            "PLC-001",
            observed_at,
        ),
        "EQ-301": build_equipment_context_entry(
            "EQ-301",
            centrifugation_state,
            "PLC-002",
            observed_at,
            availability_from_status(
                factory.centrifugation.alarm_status
            ),
        ),
        "EQ-302": build_equipment_context_entry(
            "EQ-302",
            centrifuge_feed_state,
            "PLC-002",
            observed_at,
        ),
        "EQ-401": build_equipment_context_entry(
            "EQ-401",
            isomerization_state,
            "PLC-003",
            observed_at,
        ),
        "EQ-402": build_equipment_context_entry(
            "EQ-402",
            isomerization_feed_state,
            "PLC-003",
            observed_at,
        ),
        "EQ-501": build_equipment_context_entry(
            "EQ-501",
            separation_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-502": build_equipment_context_entry(
            "EQ-502",
            separation_feed_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-601": build_equipment_context_entry(
            "EQ-601",
            concentration_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-602": build_equipment_context_entry(
            "EQ-602",
            concentration_feed_state,
            "PLC-004",
            observed_at,
        ),
        "EQ-701": build_equipment_context_entry(
            "EQ-701",
            product_state,
            "PLC-005",
            observed_at,
        ),
        "EQ-702": build_equipment_context_entry(
            "EQ-702",
            quality_analyzer_state,
            "PLC-005",
            observed_at,
            availability_from_status(
                factory.product.quality_status
            ),
        ),
        "EQ-801": build_equipment_context_entry(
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


'''
text = text.replace(insert_marker, helpers + insert_marker, 1)

# 4. Build generated_at once, then add equipment_context at the top level.
old = '''def build_factory_data(\n    factory: FactoryState,\n) -> dict:\n    return {\n        "schema_version": "2.0",\n        "generated_at": datetime.now(\n            timezone.utc\n        ).isoformat(\n            timespec="seconds"\n        ),'''
new = '''def build_factory_data(\n    factory: FactoryState,\n) -> dict:\n    generated_at = datetime.now(\n        timezone.utc\n    ).isoformat(\n        timespec="seconds"\n    )\n\n    equipment_context = (\n        build_equipment_context(\n            factory,\n            generated_at,\n        )\n    )\n\n    return {\n        "schema_version": "2.1",\n        "generated_at": generated_at,'''
if old not in text:
    raise SystemExit('build_factory_data() header block not found.')
text = text.replace(old, new, 1)

old = '''        "anomaly_mode": (\n            factory.anomaly_mode\n        ),\n        "plcs": {'''
new = '''        "anomaly_mode": (\n            factory.anomaly_mode\n        ),\n        "equipment_context": (\n            equipment_context\n        ),\n        "plcs": {'''
if old not in text:
    raise SystemExit('build_factory_data() anomaly/plcs block not found.')
text = text.replace(old, new, 1)

if text == original:
    raise SystemExit('No changes were made.')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

compile(text, str(TARGET), 'exec')
TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP  =', BACKUP)
print('TARGET_FIELDS =', 2)
print('EQUIPMENT_CONTEXT =', 15)
print('SCHEMA_VERSION = 2.1')
