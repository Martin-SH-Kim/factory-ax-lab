import asyncio
import json
from pathlib import Path
from typing import Any

from asyncua import Server, ua


PROJECT_ROOT = Path(__file__).parent.parent
DATA_FILE = PROJECT_ROOT / "data" / "factory_data.json"
ENDPOINT = "opc.tcp://0.0.0.0:4840/factory-ax-lab/server/"
NAMESPACE_URI = "urn:factory-ax-lab:plant"
UPDATE_INTERVAL_SEC = 1

PLANT_CONTEXT_OBJECT_ID = "PlantContext"
BATCH_STATE_NODE_ID = "PlantContext.BatchState"
BATCH_ID_NODE_ID = "PlantContext.BatchId"
EQUIPMENT_CONTEXT_OBJECT_ID = "EquipmentContext"

UNKNOWN_BATCH_STATE = "UNKNOWN"
UNKNOWN_BATCH_ID = "UNKNOWN"

EQUIPMENT_SCALAR_FIELDS = {
    "operating_state": "OperatingState",
    "operating_phase": "OperatingPhase",
    "phase_seconds": "PhaseSeconds",
    "operating_mode": "OperatingMode",
    "commanded_state": "CommandedState",
    "availability_state": "AvailabilityState",
    "observed_at": "ObservedAt",
}

SOURCE_FIELDS = {
    "source_type": "SourceType",
    "source_id": "SourceId",
}


def read_factory_data() -> dict | None:
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            return json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def normalize_plc_id(plc_id: str) -> str:
    return plc_id.replace("-", "")


def normalize_process_id(process_id: str) -> str:
    return process_id.replace("-", "")


def build_node_id(plc_id: str, process_id: str, field_name: str) -> str:
    return (
        f"{normalize_plc_id(plc_id)}."
        f"{normalize_process_id(process_id)}."
        f"{field_name}"
    )


def equipment_node_id(equipment_id: str, *parts: str) -> str:
    return ".".join((EQUIPMENT_CONTEXT_OBJECT_ID, equipment_id, *parts))


def initial_value_for(value: Any) -> Any:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 0
    if isinstance(value, float):
        return 0.0
    if value is None:
        return ""
    return str(value)


def normalized_text(value: Any, default: str = "UNKNOWN") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def get_batch_state(factory_data: dict) -> str:
    return normalized_text(factory_data.get("factory_state"), UNKNOWN_BATCH_STATE)


def get_batch_id(factory_data: dict) -> str:
    return normalized_text(factory_data.get("batch_id"), UNKNOWN_BATCH_ID)


async def add_object(parent, namespace_index: int, node_id: str, browse_name: str):
    return await parent.add_object(
        ua.NodeId(node_id, namespace_index),
        ua.QualifiedName(browse_name, namespace_index),
    )


async def add_variable(
    parent,
    namespace_index: int,
    node_id: str,
    browse_name: str,
    initial_value: Any,
):
    return await parent.add_variable(
        ua.NodeId(node_id, namespace_index),
        ua.QualifiedName(browse_name, namespace_index),
        initial_value_for(initial_value),
    )


async def create_plant_context(objects_node, namespace_index: int, factory_data: dict) -> dict:
    context_object = await add_object(
        objects_node,
        namespace_index,
        PLANT_CONTEXT_OBJECT_ID,
        PLANT_CONTEXT_OBJECT_ID,
    )
    batch_state = get_batch_state(factory_data)
    batch_id = get_batch_id(factory_data)
    nodes = {
        "BatchState": await add_variable(
            context_object,
            namespace_index,
            BATCH_STATE_NODE_ID,
            "BatchState",
            batch_state,
        ),
        "BatchId": await add_variable(
            context_object,
            namespace_index,
            BATCH_ID_NODE_ID,
            "BatchId",
            batch_id,
        ),
    }
    print(f"Context node created: {BATCH_STATE_NODE_ID} = {batch_state}")
    print(f"Context node created: {BATCH_ID_NODE_ID} = {batch_id}")
    return nodes


async def create_named_value_group(
    parent,
    namespace_index: int,
    equipment_id: str,
    group_name: str,
    values: dict,
) -> dict:
    group_id = equipment_node_id(equipment_id, group_name)
    group_object = await add_object(
        parent,
        namespace_index,
        group_id,
        group_name,
    )
    nodes = {}
    for key, value in values.items():
        browse_name = "".join(part.capitalize() for part in key.split("_"))
        node_id = equipment_node_id(equipment_id, group_name, browse_name)
        nodes[key] = await add_variable(
            group_object,
            namespace_index,
            node_id,
            browse_name,
            value,
        )
    return nodes


async def create_equipment_context_nodes(
    objects_node,
    namespace_index: int,
    factory_data: dict,
) -> dict:
    root = await add_object(
        objects_node,
        namespace_index,
        EQUIPMENT_CONTEXT_OBJECT_ID,
        EQUIPMENT_CONTEXT_OBJECT_ID,
    )
    result = {}
    contexts = factory_data.get("equipment_context", {})

    for equipment_id, context in contexts.items():
        equipment_object = await add_object(
            root,
            namespace_index,
            equipment_node_id(equipment_id),
            equipment_id,
        )
        scalar_nodes = {}
        for source_key, browse_name in EQUIPMENT_SCALAR_FIELDS.items():
            scalar_nodes[source_key] = await add_variable(
                equipment_object,
                namespace_index,
                equipment_node_id(equipment_id, browse_name),
                browse_name,
                context.get(source_key, "UNKNOWN"),
            )

        source_nodes = await create_named_value_group(
            equipment_object,
            namespace_index,
            equipment_id,
            "Source",
            context.get("source", {}),
        )
        demand_nodes = await create_named_value_group(
            equipment_object,
            namespace_index,
            equipment_id,
            "ServiceDemand",
            context.get("service_demand", {}),
        )
        target_nodes = await create_named_value_group(
            equipment_object,
            namespace_index,
            equipment_id,
            "ControlTargets",
            context.get("control_targets", {}),
        )

        result[equipment_id] = {
            "scalar": scalar_nodes,
            "source": source_nodes,
            "service_demand": demand_nodes,
            "control_targets": target_nodes,
        }
        print(f"Equipment context created: {equipment_id}")

    return result


async def create_measurement_nodes(
    objects_node,
    namespace_index: int,
    factory_data: dict,
) -> dict:
    measurement_nodes = {}
    for plc_id, plc_data in factory_data["plcs"].items():
        plc_name = normalize_plc_id(plc_id)
        plc_object = await add_object(
            objects_node,
            namespace_index,
            plc_name,
            plc_name,
        )
        measurement_nodes[plc_id] = {}
        for process_id, process_data in plc_data.get("processes", {}).items():
            process_name = normalize_process_id(process_id)
            process_object = await add_object(
                plc_object,
                namespace_index,
                f"{plc_name}.{process_name}",
                process_name,
            )
            measurement_nodes[plc_id][process_id] = {}
            for field_name, field_value in process_data.get("values", {}).items():
                node_id = build_node_id(plc_id, process_id, field_name)
                node = await add_variable(
                    process_object,
                    namespace_index,
                    node_id,
                    field_name,
                    field_value,
                )
                measurement_nodes[plc_id][process_id][field_name] = node
                print(f"Node created: {node_id}")
    return measurement_nodes


async def create_opcua_structure(
    server: Server,
    namespace_index: int,
    factory_data: dict,
) -> dict:
    objects_node = server.nodes.objects
    return {
        "context": await create_plant_context(
            objects_node,
            namespace_index,
            factory_data,
        ),
        "equipment_context": await create_equipment_context_nodes(
            objects_node,
            namespace_index,
            factory_data,
        ),
        "measurements": await create_measurement_nodes(
            objects_node,
            namespace_index,
            factory_data,
        ),
    }


async def write_typed_value(node, value: Any) -> None:
    if isinstance(value, bool):
        await node.write_value(bool(value))
    elif isinstance(value, int):
        await node.write_value(int(value))
    elif isinstance(value, float):
        await node.write_value(float(value))
    elif value is None:
        await node.write_value("")
    else:
        await node.write_value(str(value))


async def update_plant_context(context_nodes: dict, factory_data: dict) -> None:
    await context_nodes["BatchState"].write_value(get_batch_state(factory_data))
    await context_nodes["BatchId"].write_value(get_batch_id(factory_data))


async def update_node_group(nodes: dict, values: dict) -> None:
    for key, node in nodes.items():
        if key in values:
            await write_typed_value(node, values[key])


async def update_equipment_context_values(
    equipment_nodes: dict,
    factory_data: dict,
) -> list[str]:
    missing = []
    contexts = factory_data.get("equipment_context", {})

    for equipment_id, groups in equipment_nodes.items():
        context = contexts.get(equipment_id)
        if context is None:
            missing.append(equipment_id)
            continue
        await update_node_group(groups["scalar"], context)
        await update_node_group(groups["source"], context.get("source", {}))
        await update_node_group(
            groups["service_demand"],
            context.get("service_demand", {}),
        )
        await update_node_group(
            groups["control_targets"],
            context.get("control_targets", {}),
        )

    return missing


async def update_measurement_values(measurement_nodes: dict, factory_data: dict) -> None:
    for plc_id, plc_data in factory_data["plcs"].items():
        if plc_id not in measurement_nodes:
            continue
        for process_id, process_data in plc_data.get("processes", {}).items():
            if process_id not in measurement_nodes[plc_id]:
                continue
            for field_name, value in process_data.get("values", {}).items():
                node = measurement_nodes[plc_id][process_id].get(field_name)
                if node is not None:
                    await write_typed_value(node, value)


async def update_opcua_values(nodes: dict, factory_data: dict) -> list[str]:
    await update_plant_context(nodes["context"], factory_data)
    missing = await update_equipment_context_values(
        nodes["equipment_context"],
        factory_data,
    )
    await update_measurement_values(nodes["measurements"], factory_data)
    return missing


def count_measurement_nodes(measurement_nodes: dict) -> int:
    return sum(
        len(process_data)
        for plc_data in measurement_nodes.values()
        for process_data in plc_data.values()
    )


def count_equipment_context_nodes(equipment_nodes: dict) -> int:
    return sum(
        len(group)
        for equipment in equipment_nodes.values()
        for group in equipment.values()
    )


def print_factory_status(factory_data: dict, missing_contexts: list[str]) -> None:
    message = (
        f"BATCH={get_batch_id(factory_data)} | "
        f"STATE={get_batch_state(factory_data)} | "
        f"ANOMALY={factory_data.get('anomaly_mode', 'UNKNOWN')} | "
        f"EQUIPMENT_CONTEXT={len(factory_data.get('equipment_context', {}))}"
    )
    if missing_contexts:
        message += " | MISSING_CONTEXT=" + ",".join(missing_contexts)
    print(message)


async def wait_for_factory_data() -> dict:
    while True:
        factory_data = read_factory_data()
        equipment_context = (
            factory_data.get("equipment_context", {})
            if factory_data is not None
            else {}
        )

        phase_contract_ready = (
            bool(equipment_context)
            and all(
                context.get("schema_version") == "1.1"
                and "operating_phase" in context
                and "phase_seconds" in context
                for context in equipment_context.values()
            )
        )

        if (
            factory_data is not None
            and factory_data.get("plcs")
            and phase_contract_ready
        ):
            return factory_data

        print(
            "Waiting for factory_data.json "
            "Equipment Context schema 1.1..."
        )
        await asyncio.sleep(1)


async def main() -> None:
    print("=== Factory AX Lab V2 OPC UA Server ===")
    print(f"Data file : {DATA_FILE}")
    print("Waiting for Factory Simulator data...")

    initial_data = await wait_for_factory_data()
    server = Server()
    await server.init()
    server.set_endpoint(ENDPOINT)
    server.set_server_name("Factory AX Lab V2 OPC UA Server")
    namespace_index = await server.register_namespace(NAMESPACE_URI)
    nodes = await create_opcua_structure(server, namespace_index, initial_data)

    measurement_count = count_measurement_nodes(nodes["measurements"])
    equipment_count = len(nodes["equipment_context"])
    equipment_node_count = count_equipment_context_nodes(
        nodes["equipment_context"]
    )

    print()
    print("=== OPC UA Structure Ready ===")
    print(f"Endpoint                : {ENDPOINT}")
    print(f"Namespace               : {NAMESPACE_URI}")
    print(f"NS index                : {namespace_index}")
    print(f"PLC count               : {len(nodes['measurements'])}")
    print(f"Tag nodes               : {measurement_count}")
    print(f"Plant context nodes     : {len(nodes['context'])}")
    print(f"Equipment count         : {equipment_count}")
    print(f"Equipment context nodes : {equipment_node_count}")
    print(f"BatchState ID           : {BATCH_STATE_NODE_ID}")
    print(f"BatchId ID              : {BATCH_ID_NODE_ID}")
    print("Server started. Press Ctrl+C to stop.")
    print()

    async with server:
        while True:
            factory_data = read_factory_data()
            if factory_data is None:
                print("factory_data.json temporarily unavailable")
                await asyncio.sleep(UPDATE_INTERVAL_SEC)
                continue
            try:
                missing = await update_opcua_values(nodes, factory_data)
                print_factory_status(factory_data, missing)
            except (KeyError, TypeError, ValueError) as error:
                print(
                    "Factory data update error: "
                    f"{type(error).__name__}: {error}"
                )
            await asyncio.sleep(UPDATE_INTERVAL_SEC)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nOPC UA Server stopped.")
