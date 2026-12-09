import asyncio
import json
from pathlib import Path

from asyncua import Server, ua


DATA_FILE = (
    Path(__file__).parent.parent
    / "data"
    / "reactor_data.json"
)

ENDPOINT = "opc.tcp://0.0.0.0:4840/factory-ax-lab/server/"
NAMESPACE_URI = "urn:factory-ax-lab:reactor"


def read_reactor_data():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            return json.load(file)

    except (FileNotFoundError, json.JSONDecodeError):
        return None


async def main():
    server = Server()

    await server.init()

    server.set_endpoint(ENDPOINT)
    server.set_server_name("Factory AX Lab OPC UA Server")

    namespace_index = await server.register_namespace(
        NAMESPACE_URI
    )

    reactor = await server.nodes.objects.add_object(
        ua.NodeId("Reactor001", namespace_index),
        ua.QualifiedName("Reactor001", namespace_index),
    )

    temperature_node = await reactor.add_variable(
        ua.NodeId("Reactor001.Temperature", namespace_index),
        ua.QualifiedName("Temperature", namespace_index),
        0.0,
    )

    pressure_node = await reactor.add_variable(
        ua.NodeId("Reactor001.Pressure", namespace_index),
        ua.QualifiedName("Pressure", namespace_index),
        0.0,
    )

    rpm_node = await reactor.add_variable(
        ua.NodeId("Reactor001.AgitatorRPM", namespace_index),
        ua.QualifiedName("AgitatorRPM", namespace_index),
        0,
    )

    flow_node = await reactor.add_variable(
        ua.NodeId("Reactor001.FeedFlow", namespace_index),
        ua.QualifiedName("FeedFlow", namespace_index),
        0.0,
    )

    valve_node = await reactor.add_variable(
        ua.NodeId("Reactor001.ValvePosition", namespace_index),
        ua.QualifiedName("ValvePosition", namespace_index),
        0.0,
    )

    batch_id_node = await reactor.add_variable(
        ua.NodeId("Reactor001.BatchID", namespace_index),
        ua.QualifiedName("BatchID", namespace_index),
        "",
    )

    state_node = await reactor.add_variable(
        ua.NodeId("Reactor001.BatchState", namespace_index),
        ua.QualifiedName("BatchState", namespace_index),
        "IDLE",
    )

    anomaly_node = await reactor.add_variable(
        ua.NodeId("Reactor001.AnomalyMode", namespace_index),
        ua.QualifiedName("AnomalyMode", namespace_index),
        "NORMAL",
    )

    print("=== Factory AX Lab OPC UA Server ===")
    print(f"Endpoint  : {ENDPOINT}")
    print(f"Namespace : {NAMESPACE_URI}")
    print("Server started. Press Ctrl+C to stop.")

    async with server:
        while True:
            data = read_reactor_data()

            if data is not None:
                await temperature_node.write_value(
                    float(data["temperature"])
                )

                await pressure_node.write_value(
                    float(data["pressure"])
                )

                await rpm_node.write_value(
                    int(data["agitator_rpm"])
                )

                await flow_node.write_value(
                    float(data["feed_flow"])
                )

                await valve_node.write_value(
                    float(data["valve_position"])
                )

                await batch_id_node.write_value(
                   str(data["batch_id"])
                )


                await state_node.write_value(
                    str(data["batch_state"])
                )

                await anomaly_node.write_value(
                    str(data["anomaly_mode"])
                )

                print(
                    f"STATE={data['batch_state']} | "
                    f"TEMP={data['temperature']} C | "
                    f"PRESS={data['pressure']} bar | "
                    f"ANOMALY={data['anomaly_mode']}"
                )

            await asyncio.sleep(1)


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\nOPC UA Server stopped.")