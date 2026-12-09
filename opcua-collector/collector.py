import json
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

from asyncua import Client
from asyncua.ua.uaerrors import UaStatusCodeError


PROJECT_ROOT = Path(__file__).parent.parent
sys.path.append(str(PROJECT_ROOT))

TAG_REGISTRY_FILE = (
    PROJECT_ROOT
    / "config"
    / "tag_registry.json"
)

from events.publisher import publish_event
from aas.adapter import sync_data_quality
from rtdb.database import (
    insert_process_data,
    create_batch_summary,
)

from influxdb.database import (
    write_process_telemetry,
)


def load_tag_registry():
    with open(
        TAG_REGISTRY_FILE,
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


async def collect_once(registry):
    endpoint = registry["opcua"]["endpoint"]
    namespace_uri = registry["opcua"]["namespace"]

    print(f"Connecting to: {endpoint}")

    async with Client(
        url=endpoint,
        timeout=10,
    ) as client:
        namespace_index = (
            await client.get_namespace_index(
                namespace_uri
            )
        )

        print("Connected.")
        print(
            f"Namespace index: "
            f"{namespace_index}"
        )

        nodes = {}
        tag_configs = {}

        for tag in registry["tags"]:
            source_field = tag["source_field"]

            node_id = (
                f"ns={namespace_index};"
                f"s={tag['opcua_node']}"
            )

            nodes[source_field] = (
                client.get_node(node_id)
            )

            tag_configs[source_field] = tag

            print(
                f"Tag mapped: "
                f"{tag['tag_id']} -> "
                f"{tag['opcua_node']} -> "
                f"{tag['aas_submodel']}."
                f"{tag['aas_property']}"
            )

        previous_batch_state = None


        # 각 태그의 SourceTimestamp 상태를 독립적으로 관리
        stale_trackers = {}

        for source_field in nodes:
            stale_trackers[source_field] = {
                "previous_source_timestamp": None,
                "last_source_update": None,
                "is_stale": False,
            }

        while True:
            timestamp = datetime.now(
                timezone.utc
            )

            values = {}
            source_timestamps = {}
            status_codes = {}

            # 모든 태그의 DataValue를 읽는다.
            for source_field, node in nodes.items():
                data_value = (
                    await node.read_data_value()
                )

                values[source_field] = (
                    data_value.Value.Value
                )

                source_timestamps[source_field] = (
                    data_value.SourceTimestamp
                )

                status_codes[source_field] = (
                    data_value.StatusCode
                )

            stale_tags = []
            tag_quality_items = []

            # 등록된 모든 태그에 공통 Stale 판정 적용
            for source_field in nodes:
                tracker = stale_trackers[
                    source_field
                ]

                tag_config = tag_configs[
                    source_field
                ]

                stale_config = tag_config[
                    "stale_detection"
                ]

                source_timestamp = (
                    source_timestamps[
                        source_field
                    ]
                )

                # 최초 수집 시점
                if (
                    tracker["last_source_update"]
                    is None
                ):
                    tracker[
                        "previous_source_timestamp"
                    ] = source_timestamp

                    tracker[
                        "last_source_update"
                    ] = timestamp

                # SourceTimestamp가 변경된 경우
                elif (
                    source_timestamp
                    != tracker[
                        "previous_source_timestamp"
                    ]
                ):
                    tracker[
                        "previous_source_timestamp"
                    ] = source_timestamp

                    tracker[
                        "last_source_update"
                    ] = timestamp

                stale_duration_sec = (
                    timestamp
                    - tracker[
                        "last_source_update"
                    ]
                ).total_seconds()

                stale_threshold_sec = (
                    stale_config[
                        "threshold_sec"
                    ]
                )

                is_stale = (
                    stale_config["enabled"]
                    and stale_duration_sec
                    >= stale_threshold_sec
                )

                previous_is_stale = (
                    tracker["is_stale"]
                )

                source_timestamp_text = (
                    source_timestamp.isoformat()
                    if source_timestamp
                    else None
                )

                # 정상 → Stale 전이
                if (
                    is_stale
                    and not previous_is_stale
                ):
                    publish_event(
                        event_type=(
                            "STALE_DATA_DETECTED"
                        ),
                        event_category=(
                            "DATA_QUALITY"
                        ),
                        source=registry[
                            "source"
                        ]["id"],
                        asset_id=registry[
                            "asset_id"
                        ],
                        message=(
                            f"{source_field} "
                            f"SourceTimestamp "
                            f"stopped updating"
                        ),
                        severity="WARNING",
                        batch_id=values.get(
                            "batch_id"
                        ),
                        correlation_id=values.get(
                            "batch_id"
                        ),
                        payload={
                            "asset_id": registry[
                                "asset_id"
                            ],
                            "tag_id": tag_config[
                                "tag_id"
                            ],
                            "source_field": (
                                source_field
                            ),
                            "opcua_node": tag_config[
                                "opcua_node"
                            ],
                            "value": values[
                                source_field
                            ],
                            "source_timestamp": (
                                source_timestamp_text
                            ),
                            "stale_duration_sec": (
                                round(
                                    stale_duration_sec,
                                    1,
                                )
                            ),
                            "batch_state": (
                                values.get(
                                    "batch_state"
                                )
                            ),
                            "status_code": str(
                                status_codes[
                                    source_field
                                ]
                            ),
                        },
                    )

                # Stale → 정상 전이
                elif (
                    not is_stale
                    and previous_is_stale
                ):
                    publish_event(
                        event_type=(
                            "STALE_DATA_CLEARED"
                        ),
                        event_category=(
                            "DATA_QUALITY"
                        ),
                        source=registry[
                            "source"
                        ]["id"],
                        asset_id=registry[
                            "asset_id"
                        ],
                        message=(
                            f"{source_field} "
                            f"SourceTimestamp "
                            f"is updating again"
                        ),
                        severity="INFO",
                        batch_id=values.get(
                            "batch_id"
                        ),
                        correlation_id=values.get(
                            "batch_id"
                        ),
                        payload={
                            "asset_id": registry[
                                "asset_id"
                            ],
                            "tag_id": tag_config[
                                "tag_id"
                            ],
                            "source_field": (
                                source_field
                            ),
                            "opcua_node": tag_config[
                                "opcua_node"
                            ],
                            "value": values[
                                source_field
                            ],
                            "source_timestamp": (
                                source_timestamp_text
                            ),
                            "batch_state": (
                                values.get(
                                    "batch_state"
                                )
                            ),
                            "status_code": str(
                                status_codes[
                                    source_field
                                ]
                            ),
                        },
                    )

                tracker["is_stale"] = is_stale

                if is_stale:
                    stale_tags.append(
                        source_field
                    )

                tag_status = (
                    "STALE"
                    if is_stale
                    else "GOOD"
                )

                tag_quality_items.append(
                    {
                        "tag_id": tag_config[
                            "tag_id"
                        ],
                        "source_field": (
                            source_field
                        ),
                        "status": tag_status,
                        "source_timestamp": (
                            source_timestamp_text
                            if source_timestamp_text
                            else ""
                        ),
                        "age_seconds": round(
                            stale_duration_sec,
                            1,
                        ),
                        "stale_threshold_seconds": (
                            stale_threshold_sec
                        ),
                        "opcua_status": str(
                            status_codes[
                                source_field
                            ]
                        ),
                    }
                )

            insert_process_data(
                timestamp.isoformat(
                    timespec="seconds"
                ),
                values["temperature"],
                values["pressure"],
                values["agitator_rpm"],
                values["feed_flow"],
                values["valve_position"],
                values["batch_state"],
                values["anomaly_mode"],
                values["batch_id"],
            )

            if (
                values["batch_state"]
                == "COMPLETE"
                and values["batch_id"]
                and previous_batch_state
                != "COMPLETE"
            ):
                summary = create_batch_summary(
                    values["batch_id"],
                    registry["asset_id"],
                )

                if summary:
                    print(
                        "BATCH SUMMARY CREATED | "
                        f"BATCH="
                        f"{summary['batch_id']} | "
                        f"DURATION="
                        f"{summary['duration_sec']} sec | "
                        f"SAMPLES="
                        f"{summary['sample_count']} | "
                        f"ANOMALIES="
                        f"{summary['anomaly_count']} | "
                        f"RESULT="
                        f"{summary['result']}"
                    )

            previous_batch_state = (
                values["batch_state"]
            )

            write_process_telemetry(
                timestamp=timestamp,
                asset_id=registry["asset_id"],
                batch_id=values["batch_id"],
                batch_state=values[
                    "batch_state"
                ],
                temperature=values[
                    "temperature"
                ],
                pressure=values["pressure"],
                agitator_rpm=values[
                    "agitator_rpm"
                ],
                feed_flow=values["feed_flow"],
                valve_position=values[
                    "valve_position"
                ],
                anomaly_mode=values[
                    "anomaly_mode"
                ],
            )

            overall_status = (
                "DEGRADED"
                if stale_tags
                else "GOOD"
            )

            sync_data_quality(
                overall_status=overall_status,
                stale_tags=stale_tags,
                evaluation_timestamp=timestamp,
                tag_quality_items=(
                    tag_quality_items
                ),
            )

            stale_tags_text = (
                ",".join(stale_tags)
                if stale_tags
                else "NONE"
            )

            print(
                f"STATE="
                f"{values['batch_state']} | "
                f"TEMP="
                f"{values['temperature']:.2f} C | "
                f"PRESS="
                f"{values['pressure']:.2f} bar | "
                f"RPM="
                f"{values['agitator_rpm']} | "
                f"FLOW="
                f"{values['feed_flow']:.2f} L/min | "
                f"VALVE="
                f"{values['valve_position']:.2f}% | "
                f"ANOMALY="
                f"{values['anomaly_mode']} | "
                f"STALE_TAGS="
                f"{stale_tags_text}"
            )

            await asyncio.sleep(1)


async def main():
    registry = load_tag_registry()

    print(
        "=== Factory AX Lab "
        "OPC UA Collector ==="
    )

    print(
        f"Asset      : "
        f"{registry['asset_id']}"
    )

    print(
        f"Source     : "
        f"{registry['source']['id']}"
    )

    print(
        f"Tag count  : "
        f"{len(registry['tags'])}"
    )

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
                f"OPC UA session lost: "
                f"{type(error).__name__}: "
                f"{error}"
            )

            print(
                "Reconnecting in "
                "3 seconds..."
            )

            await asyncio.sleep(3)


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print(
            "\nOPC UA Collector stopped."
        )