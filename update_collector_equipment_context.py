from pathlib import Path
import shutil

TARGET = Path('opcua-collector/collector.py')
BACKUP = Path('opcua-collector/collector.before_equipment_context.py')

if not TARGET.exists():
    raise SystemExit(f'File not found: {TARGET.resolve()}')

text = TARGET.read_text(encoding='utf-8')
original = text

# Add Equipment Context constants.
marker = 'UNKNOWN_BATCH_ID = "UNKNOWN"\n'
addition = '''UNKNOWN_BATCH_ID = "UNKNOWN"\n\nEQUIPMENT_CONTEXT_PREFIX = "EquipmentContext"\nEQUIPMENT_CONTEXT_SCALAR_FIELDS = {\n    "operating_state": "OperatingState",\n    "operating_mode": "OperatingMode",\n    "commanded_state": "CommandedState",\n    "availability_state": "AvailabilityState",\n    "observed_at": "ObservedAt",\n}\nEQUIPMENT_CONTEXT_SOURCE_FIELDS = {\n    "source_type": "SourceType",\n    "source_id": "SourceId",\n}\nEQUIPMENT_CONTEXT_SERVICE_FIELDS = {\n    "steam": "Steam",\n    "cooling_water": "CoolingWater",\n    "compressed_air": "CompressedAir",\n}\nEQUIPMENT_CONTEXT_TARGET_FIELDS = {\n    "steam_flow": "SteamFlow",\n    "cooling_water_flow": "CoolingWaterFlow",\n}\n'''
if marker not in text:
    raise SystemExit('Constant insertion point not found.')
text = text.replace(marker, addition, 1)

# Add Equipment Context helper functions before normalize_context_value().
marker = '''def normalize_context_value(value, default_value: str) -> str:\n'''
helpers = '''def build_equipment_context_node_id(\n    equipment_id: str,\n    *parts: str,\n) -> str:\n    return ".".join(\n        (\n            EQUIPMENT_CONTEXT_PREFIX,\n            equipment_id,\n            *parts,\n        )\n    )\n\n\ndef create_equipment_context_nodes(\n    client: Client,\n    namespace_index: int,\n    equipment: list[dict],\n) -> dict:\n    nodes = {}\n\n    for item in equipment:\n        equipment_id = item["equipment_id"]\n\n        scalar_nodes = {\n            field_name: client.get_node(\n                build_node_id(\n                    namespace_index,\n                    build_equipment_context_node_id(\n                        equipment_id,\n                        browse_name,\n                    ),\n                )\n            )\n            for field_name, browse_name\n            in EQUIPMENT_CONTEXT_SCALAR_FIELDS.items()\n        }\n\n        source_nodes = {\n            field_name: client.get_node(\n                build_node_id(\n                    namespace_index,\n                    build_equipment_context_node_id(\n                        equipment_id,\n                        "Source",\n                        browse_name,\n                    ),\n                )\n            )\n            for field_name, browse_name\n            in EQUIPMENT_CONTEXT_SOURCE_FIELDS.items()\n        }\n\n        service_nodes = {}\n        target_nodes = {}\n\n        if equipment_id == "EQ-801":\n            service_nodes = {\n                field_name: client.get_node(\n                    build_node_id(\n                        namespace_index,\n                        build_equipment_context_node_id(\n                            equipment_id,\n                            "ServiceDemand",\n                            browse_name,\n                        ),\n                    )\n                )\n                for field_name, browse_name\n                in EQUIPMENT_CONTEXT_SERVICE_FIELDS.items()\n            }\n\n            target_nodes = {\n                field_name: client.get_node(\n                    build_node_id(\n                        namespace_index,\n                        build_equipment_context_node_id(\n                            equipment_id,\n                            "ControlTargets",\n                            browse_name,\n                        ),\n                    )\n                )\n                for field_name, browse_name\n                in EQUIPMENT_CONTEXT_TARGET_FIELDS.items()\n            }\n\n        nodes[equipment_id] = {\n            "scalar": scalar_nodes,\n            "source": source_nodes,\n            "service_demand": service_nodes,\n            "control_targets": target_nodes,\n        }\n\n    return nodes\n\n\nasync def read_context_node_group(\n    equipment_id: str,\n    group_name: str,\n    nodes: dict,\n) -> tuple[dict, list]:\n    values = {}\n    errors = []\n\n    for field_name, node in nodes.items():\n        try:\n            values[field_name] = (\n                await node.read_value()\n            )\n\n        except UaStatusCodeError as error:\n            errors.append(\n                (\n                    equipment_id,\n                    group_name,\n                    field_name,\n                    str(error),\n                )\n            )\n\n    return values, errors\n\n\nasync def read_equipment_context(\n    equipment_nodes: dict,\n) -> tuple[dict, list]:\n    equipment_context = {}\n    errors = []\n\n    for equipment_id, groups in (\n        equipment_nodes.items()\n    ):\n        scalar, scalar_errors = (\n            await read_context_node_group(\n                equipment_id,\n                "scalar",\n                groups["scalar"],\n            )\n        )\n\n        source, source_errors = (\n            await read_context_node_group(\n                equipment_id,\n                "source",\n                groups["source"],\n            )\n        )\n\n        service_demand, service_errors = (\n            await read_context_node_group(\n                equipment_id,\n                "service_demand",\n                groups["service_demand"],\n            )\n        )\n\n        control_targets, target_errors = (\n            await read_context_node_group(\n                equipment_id,\n                "control_targets",\n                groups["control_targets"],\n            )\n        )\n\n        errors.extend(scalar_errors)\n        errors.extend(source_errors)\n        errors.extend(service_errors)\n        errors.extend(target_errors)\n\n        equipment_context[equipment_id] = {\n            **scalar,\n            "source": source,\n            "service_demand": service_demand,\n            "control_targets": control_targets,\n        }\n\n    return equipment_context, errors\n\n\n'''
if marker not in text:
    raise SystemExit('normalize_context_value insertion point not found.')
text = text.replace(marker, helpers + marker, 1)

# Create Equipment Context node mappings during connection setup.
marker = '''        context_nodes = create_context_nodes(client, namespace_index)\n        previous_quality_status = {tag_id: None for tag_id in tag_nodes}\n'''
replacement = '''        context_nodes = create_context_nodes(client, namespace_index)\n        equipment_context_nodes = create_equipment_context_nodes(\n            client,\n            namespace_index,\n            registry["equipment"],\n        )\n        previous_quality_status = {tag_id: None for tag_id in tag_nodes}\n'''
if marker not in text:
    raise SystemExit('Connection node mapping block not found.')
text = text.replace(marker, replacement, 1)

# Add startup counts.
marker = '''        print(f"Context nodes  : {len(context_nodes)}")\n        print(f"BatchState ID  : {BATCH_STATE_NODE_ID}")\n'''
replacement = '''        print(f"Context nodes  : {len(context_nodes)}")\n        print(\n            "Equipment ctx  : "\n            f"{len(equipment_context_nodes)}"\n        )\n        print(f"BatchState ID  : {BATCH_STATE_NODE_ID}")\n'''
if marker not in text:
    raise SystemExit('Startup output block not found.')
text = text.replace(marker, replacement, 1)

# Read Equipment Context in each collection cycle.
marker = '''            context, context_errors = await read_plant_context(\n                context_nodes,\n                timestamp,\n            )\n\n            for tag_id, item in tag_nodes.items():\n'''
replacement = '''            context, context_errors = await read_plant_context(\n                context_nodes,\n                timestamp,\n            )\n\n            (\n                equipment_context,\n                equipment_context_errors,\n            ) = await read_equipment_context(\n                equipment_context_nodes\n            )\n\n            for tag_id, item in tag_nodes.items():\n'''
if marker not in text:
    raise SystemExit('Collection context block not found.')
text = text.replace(marker, replacement, 1)

# Pass a structured analysis context to Analyzer.
marker = '''            # Batch Context is passed separately from the 70 telemetry records.\n            analysis_result = analyze_snapshot(\n                values.values(),\n                analysis_context=context,\n                evaluated_at=evaluated_at,\n            )\n'''
replacement = '''            # Telemetry, Batch Context, and Equipment Context remain\n            # logically separate, but share one analysis cycle.\n            analysis_context = {\n                **context,\n                "equipment": equipment_context,\n            }\n\n            analysis_result = analyze_snapshot(\n                values.values(),\n                analysis_context=analysis_context,\n                evaluated_at=evaluated_at,\n            )\n'''
if marker not in text:
    raise SystemExit('Analyzer call block not found.')
text = text.replace(marker, replacement, 1)

# Extend operational log.
marker = '''                f"CONTEXT_ERRORS={len(context_errors)} | "\n                f"DB_SAVED={saved_count} | "\n'''
replacement = '''                f"CONTEXT_ERRORS={len(context_errors)} | "\n                f"EQUIPMENT_CTX={len(equipment_context)} | "\n                f"EQUIPMENT_CTX_ERRORS="\n                f"{len(equipment_context_errors)} | "\n                f"DB_SAVED={saved_count} | "\n'''
if marker not in text:
    raise SystemExit('Summary log block not found.')
text = text.replace(marker, replacement, 1)

# Print Equipment Context read errors separately.
marker = '''            if context_errors:\n                print("CONTEXT READ ERRORS:")\n                for error in context_errors:\n                    print(f"  {error}")\n\n            await asyncio.sleep(COLLECTION_INTERVAL_SEC)\n'''
replacement = '''            if context_errors:\n                print("CONTEXT READ ERRORS:")\n                for error in context_errors:\n                    print(f"  {error}")\n\n            if equipment_context_errors:\n                print("EQUIPMENT CONTEXT READ ERRORS:")\n                for error in equipment_context_errors:\n                    print(f"  {error}")\n\n            await asyncio.sleep(COLLECTION_INTERVAL_SEC)\n'''
if marker not in text:
    raise SystemExit('Error output block not found.')
text = text.replace(marker, replacement, 1)

if text == original:
    raise SystemExit('No changes were made.')

compile(text, str(TARGET), 'exec')

if not BACKUP.exists():
    shutil.copy2(TARGET, BACKUP)

TARGET.write_text(text, encoding='utf-8')

print('UPDATED =', TARGET)
print('BACKUP =', BACKUP)
print('EQUIPMENT_CONTEXT = 15')
print('ANALYSIS_CONTEXT = BATCH + EQUIPMENT')
