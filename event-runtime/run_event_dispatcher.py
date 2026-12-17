from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aas_phase_projector import (
    AASPhaseProjector,
)
from basyx_adapter_contracts import (
    EquipmentIdentityContext,
)
from basyx_http_client import (
    UrllibBaSyxHttpClient,
)
from basyx_phase_adapter import (
    BaSyxPhaseProjectionAdapter,
)
from basyx_phase_mapping import (
    BaSyxPhaseIdentityResolver,
)
from event_dispatcher import (
    DispatchResult,
    DispatchStopReason,
    EquipmentPhaseEventDispatcher,
    get_event_cursor,
)
from sqlite_checkpoint_store import (
    SQLiteConsumerCheckpointStore,
)
from sqlite_event_store import (
    SQLiteEquipmentPhaseEventStore,
)


# ============================================================================
# Factory AX Lab V2
# Event Dispatcher Operational Runner
#
# Responsibilities
# ----------------------------------------------------------------------------
# - Bootstrap durable Event Store.
# - Verify Event Store integrity.
# - Bootstrap durable Consumer Checkpoint Store.
# - Bootstrap real BaSyx AAS projection stack.
# - Bootstrap AASPhaseProjector.
# - Bootstrap EquipmentPhaseEventDispatcher.
# - Execute one-shot or continuous dispatch cycles.
# - Bound each cycle by batch-size.
# - Report operational diagnostics.
# - Preserve Dispatcher / Consumer / Checkpoint contracts.
#
# This Runner does NOT:
# - create Equipment Phase Events
# - modify Event history
# - evaluate Transition Policy
# - rebuild Equipment Phase Runtime State
# - reinterpret ConsumerResult semantics
# - automatically skip failed Events
# - reset Consumer checkpoints
#
# Delivery semantics:
#   At-least-once + idempotent Consumer + durable per-consumer checkpoint
# ============================================================================


# ============================================================================
# Paths
# ============================================================================

EVENT_RUNTIME_DIR = Path(
    __file__
).resolve().parent

PROJECT_ROOT = (
    EVENT_RUNTIME_DIR.parent
)

DEFAULT_EVENT_DATABASE_PATH = (
    PROJECT_ROOT
    / "data"
    / "equipment_phase_events.db"
)

DEFAULT_CHECKPOINT_DATABASE_PATH = (
    PROJECT_ROOT
    / "data"
    / "event_consumer_checkpoints.db"
)

DEFAULT_PLANT_REGISTRY_PATH = (
    PROJECT_ROOT
    / "config"
    / "plant_registry.json"
)


# ============================================================================
# Operational defaults
# ============================================================================

DEFAULT_BASYX_BASE_URL = (
    "http://localhost:8082"
)

DEFAULT_STREAM_ID = (
    "equipment-phase-events"
)

DEFAULT_CONSUMER_ID = (
    "aas-phase-projector"
)

DEFAULT_BATCH_SIZE = 100

DEFAULT_POLL_INTERVAL_SECONDS = 2.0

DEFAULT_HTTP_TIMEOUT_SECONDS = 5.0


# ============================================================================
# Exit codes
# ============================================================================

EXIT_SUCCESS = 0
EXIT_DISPATCH_FAILURE = 1
EXIT_BOOTSTRAP_FAILURE = 2
EXIT_INTERRUPTED = 130


# ============================================================================
# Errors
# ============================================================================


class DispatcherRunnerError(RuntimeError):
    """
    Base error for Dispatcher Runner failures.
    """


class DispatcherBootstrapError(
    DispatcherRunnerError
):
    """
    Runner bootstrap or configuration failed.
    """


class DispatcherConfigurationError(
    DispatcherBootstrapError
):
    """
    CLI or configuration contract is invalid.
    """


# ============================================================================
# Configuration model
# ============================================================================


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    once: bool

    batch_size: int
    poll_interval_seconds: float

    event_database_path: Path
    checkpoint_database_path: Path
    plant_registry_path: Path

    basyx_base_url: str
    http_timeout_seconds: float

    stream_id: str
    consumer_id: str

    def __post_init__(
        self,
    ) -> None:
        if (
            not isinstance(
                self.once,
                bool,
            )
        ):
            raise DispatcherConfigurationError(
                "once must be bool."
            )

        if (
            not isinstance(
                self.batch_size,
                int,
            )
            or isinstance(
                self.batch_size,
                bool,
            )
            or self.batch_size <= 0
        ):
            raise DispatcherConfigurationError(
                "batch_size must be an integer > 0."
            )

        if (
            not isinstance(
                self.poll_interval_seconds,
                (int, float),
            )
            or isinstance(
                self.poll_interval_seconds,
                bool,
            )
            or self.poll_interval_seconds < 0
        ):
            raise DispatcherConfigurationError(
                "poll_interval_seconds must be >= 0."
            )

        if (
            not isinstance(
                self.http_timeout_seconds,
                (int, float),
            )
            or isinstance(
                self.http_timeout_seconds,
                bool,
            )
            or self.http_timeout_seconds <= 0
        ):
            raise DispatcherConfigurationError(
                "http_timeout_seconds must be > 0."
            )

        for (
            field_name,
            value,
        ) in (
            (
                "basyx_base_url",
                self.basyx_base_url,
            ),
            (
                "stream_id",
                self.stream_id,
            ),
            (
                "consumer_id",
                self.consumer_id,
            ),
        ):
            if (
                not isinstance(value, str)
                or not value.strip()
            ):
                raise DispatcherConfigurationError(
                    f"{field_name} must be a "
                    "non-empty string."
                )


# ============================================================================
# Plant Registry identity resolver
# ============================================================================


class PlantRegistryIdentityContextResolver:
    """
    Resolve Equipment identity context from Plant Registry.

    Plant Registry remains the System of Record for:
      - plant_id
      - process_id
      - equipment_id

    This resolver does not infer or manufacture Equipment identity.
    """

    def __init__(
        self,
        registry: dict[str, Any],
    ) -> None:
        plant = registry.get(
            "plant"
        )

        if not isinstance(
            plant,
            dict,
        ):
            raise DispatcherBootstrapError(
                "registry.plant must be an object."
            )

        plant_id = plant.get(
            "plant_id"
        )

        if (
            not isinstance(
                plant_id,
                str,
            )
            or not plant_id.strip()
        ):
            raise DispatcherBootstrapError(
                "registry.plant.plant_id must "
                "be a non-empty string."
            )

        equipment_items = registry.get(
            "equipment"
        )

        if not isinstance(
            equipment_items,
            list,
        ):
            raise DispatcherBootstrapError(
                "registry.equipment must be a list."
            )

        self._plant_id = (
            plant_id.strip()
        )

        equipment_index: dict[
            str,
            dict[str, Any],
        ] = {}

        for item in equipment_items:
            if not isinstance(
                item,
                dict,
            ):
                raise DispatcherBootstrapError(
                    "Every Registry Equipment "
                    "entry must be an object."
                )

            equipment_id = item.get(
                "equipment_id"
            )

            process_id = item.get(
                "process_id"
            )

            if (
                not isinstance(
                    equipment_id,
                    str,
                )
                or not equipment_id.strip()
            ):
                raise DispatcherBootstrapError(
                    "Equipment entry has invalid "
                    "equipment_id."
                )

            if (
                not isinstance(
                    process_id,
                    str,
                )
                or not process_id.strip()
            ):
                raise DispatcherBootstrapError(
                    f"Equipment {equipment_id!r} "
                    "has invalid process_id."
                )

            normalized_equipment_id = (
                equipment_id.strip()
            )

            if (
                normalized_equipment_id
                in equipment_index
            ):
                raise DispatcherBootstrapError(
                    "Duplicate equipment_id in "
                    "Plant Registry: "
                    f"{normalized_equipment_id}"
                )

            equipment_index[
                normalized_equipment_id
            ] = item

        self._equipment_index = (
            equipment_index
        )

    @property
    def plant_id(
        self,
    ) -> str:
        return self._plant_id

    @property
    def equipment_count(
        self,
    ) -> int:
        return len(
            self._equipment_index
        )

    def resolve(
        self,
        *,
        plant_id: str,
        equipment_id: str,
    ) -> EquipmentIdentityContext:
        normalized_plant_id = (
            plant_id.strip()
            if isinstance(
                plant_id,
                str,
            )
            else ""
        )

        normalized_equipment_id = (
            equipment_id.strip()
            if isinstance(
                equipment_id,
                str,
            )
            else ""
        )

        if (
            normalized_plant_id
            != self._plant_id
        ):
            raise ValueError(
                "Requested plant_id does not "
                "match Plant Registry."
            )

        item = self._equipment_index.get(
            normalized_equipment_id
        )

        if item is None:
            raise ValueError(
                "Equipment is not registered: "
                f"{normalized_equipment_id}"
            )

        process_id = item[
            "process_id"
        ].strip()

        return EquipmentIdentityContext(
            plant_id=self._plant_id,
            process_id=process_id,
            equipment_id=(
                normalized_equipment_id
            ),
        )


# ============================================================================
# Runtime composition
# ============================================================================


@dataclass(slots=True)
class DispatcherRuntime:
    config: RunnerConfig

    event_store: (
        SQLiteEquipmentPhaseEventStore
    )

    checkpoint_store: (
        SQLiteConsumerCheckpointStore
    )

    projector: AASPhaseProjector

    dispatcher: (
        EquipmentPhaseEventDispatcher
    )

    identity_context_resolver: (
        PlantRegistryIdentityContextResolver
    )

    def close(
        self,
    ) -> None:
        """
        Close owned resources when supported.

        Current SQLite implementations use short-lived connections,
        so close() is intentionally a lifecycle symmetry operation.
        """

        errors: list[
            Exception
        ] = []

        try:
            self.event_store.close()
        except Exception as error:
            errors.append(error)

        try:
            self.checkpoint_store.close()
        except Exception as error:
            errors.append(error)

        if errors:
            joined = "; ".join(
                (
                    f"{type(error).__name__}: "
                    f"{error}"
                )
                for error in errors
            )

            raise DispatcherRunnerError(
                "One or more Dispatcher "
                "resources failed to close: "
                f"{joined}"
            )


# ============================================================================
# Configuration loading
# ============================================================================


def load_json_object(
    path: Path,
    *,
    label: str,
) -> dict[str, Any]:
    resolved = (
        path
        .expanduser()
        .resolve()
    )

    if not resolved.is_file():
        raise DispatcherBootstrapError(
            f"{label} does not exist: "
            f"{resolved}"
        )

    try:
        with resolved.open(
            "r",
            encoding="utf-8",
        ) as file:
            document = json.load(
                file
            )

    except json.JSONDecodeError as error:
        raise DispatcherBootstrapError(
            f"{label} contains invalid JSON: "
            f"line={error.lineno}, "
            f"column={error.colno}, "
            f"message={error.msg}"
        ) from error

    except OSError as error:
        raise DispatcherBootstrapError(
            f"Unable to read {label}: "
            f"{error}"
        ) from error

    if not isinstance(
        document,
        dict,
    ):
        raise DispatcherBootstrapError(
            f"{label} root must be "
            "a JSON object."
        )

    return document


# ============================================================================
# CLI
# ============================================================================


def positive_int(
    value: str,
) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "must be an integer"
        ) from error

    if parsed <= 0:
        raise argparse.ArgumentTypeError(
            "must be greater than zero"
        )

    return parsed


def non_negative_float(
    value: str,
) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "must be a number"
        ) from error

    if parsed < 0:
        raise argparse.ArgumentTypeError(
            "must be greater than or "
            "equal to zero"
        )

    return parsed


def positive_float(
    value: str,
) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "must be a number"
        ) from error

    if parsed <= 0:
        raise argparse.ArgumentTypeError(
            "must be greater than zero"
        )

    return parsed


def parse_args(
    argv: list[str] | None = None,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Factory AX Lab V2 "
            "Equipment Phase Event Dispatcher"
        )
    )

    parser.add_argument(
        "--once",
        action="store_true",
        help=(
            "Process one dispatch cycle "
            "and exit."
        ),
    )

    parser.add_argument(
        "--batch-size",
        type=positive_int,
        default=DEFAULT_BATCH_SIZE,
        help=(
            "Maximum eligible Events sent "
            "to Dispatcher per cycle. "
            f"Default: {DEFAULT_BATCH_SIZE}."
        ),
    )

    parser.add_argument(
        "--poll-interval",
        type=non_negative_float,
        default=(
            DEFAULT_POLL_INTERVAL_SECONDS
        ),
        help=(
            "Continuous-mode delay between "
            "cycles in seconds. "
            "Default: "
            f"{DEFAULT_POLL_INTERVAL_SECONDS}."
        ),
    )

    parser.add_argument(
        "--event-db",
        type=Path,
        default=(
            DEFAULT_EVENT_DATABASE_PATH
        ),
        help=(
            "Equipment Phase Event Store "
            "SQLite database path."
        ),
    )

    parser.add_argument(
        "--checkpoint-db",
        type=Path,
        default=(
            DEFAULT_CHECKPOINT_DATABASE_PATH
        ),
        help=(
            "Consumer Checkpoint Store "
            "SQLite database path."
        ),
    )

    parser.add_argument(
        "--registry",
        type=Path,
        default=(
            DEFAULT_PLANT_REGISTRY_PATH
        ),
        help=(
            "Plant Registry JSON path."
        ),
    )

    parser.add_argument(
        "--basyx-url",
        default=(
            DEFAULT_BASYX_BASE_URL
        ),
        help=(
            "BaSyx AAS Environment base URL. "
            "Default: "
            f"{DEFAULT_BASYX_BASE_URL}."
        ),
    )

    parser.add_argument(
        "--http-timeout",
        type=positive_float,
        default=(
            DEFAULT_HTTP_TIMEOUT_SECONDS
        ),
        help=(
            "BaSyx HTTP timeout in seconds. "
            "Default: "
            f"{DEFAULT_HTTP_TIMEOUT_SECONDS}."
        ),
    )

    parser.add_argument(
        "--stream-id",
        default=DEFAULT_STREAM_ID,
        help=(
            "Dispatcher Event stream identity. "
            f"Default: {DEFAULT_STREAM_ID}."
        ),
    )

    parser.add_argument(
        "--consumer-id",
        default=DEFAULT_CONSUMER_ID,
        help=(
            "AAS Phase Projector Consumer ID. "
            f"Default: {DEFAULT_CONSUMER_ID}."
        ),
    )

    return parser.parse_args(
        argv
    )


def build_config(
    args: argparse.Namespace,
) -> RunnerConfig:
    return RunnerConfig(
        once=bool(args.once),
        batch_size=args.batch_size,
        poll_interval_seconds=(
            args.poll_interval
        ),
        event_database_path=(
            args.event_db
            .expanduser()
            .resolve()
        ),
        checkpoint_database_path=(
            args.checkpoint_db
            .expanduser()
            .resolve()
        ),
        plant_registry_path=(
            args.registry
            .expanduser()
            .resolve()
        ),
        basyx_base_url=(
            args.basyx_url.strip()
        ),
        http_timeout_seconds=(
            args.http_timeout
        ),
        stream_id=(
            args.stream_id.strip()
        ),
        consumer_id=(
            args.consumer_id.strip()
        ),
    )


# ============================================================================
# Bootstrap
# ============================================================================


def build_runtime(
    config: RunnerConfig,
) -> DispatcherRuntime:
    """
    Assemble the operational Dispatcher stack.

    Composition:
        Event Store
        Checkpoint Store
        Plant Registry identity context
        BaSyx HTTP client
        BaSyx identity resolver
        BaSyx Phase Projection Adapter
        AAS Phase Projector
        Equipment Phase Event Dispatcher
    """

    if (
        not config
        .event_database_path
        .is_file()
    ):
        raise DispatcherBootstrapError(
            "Equipment Phase Event Store "
            "does not exist: "
            f"{config.event_database_path}"
        )

    registry = load_json_object(
        config.plant_registry_path,
        label="Plant Registry",
    )

    identity_context_resolver = (
        PlantRegistryIdentityContextResolver(
            registry
        )
    )

    event_store = (
        SQLiteEquipmentPhaseEventStore(
            database_path=(
                config.event_database_path
            )
        )
    )

    verified_count = (
        event_store.verify_integrity()
    )

    event_count = (
        event_store.count()
    )

    if verified_count != event_count:
        raise DispatcherBootstrapError(
            "Event Store integrity count "
            "does not match Event count: "
            f"verified={verified_count}, "
            f"events={event_count}"
        )

    checkpoint_store = (
        SQLiteConsumerCheckpointStore(
            database_path=(
                config
                .checkpoint_database_path
            )
        )
    )

    http_client = (
        UrllibBaSyxHttpClient(
            timeout_seconds=(
                config
                .http_timeout_seconds
            )
        )
    )

    identity_resolver = (
        BaSyxPhaseIdentityResolver()
    )

    adapter = (
        BaSyxPhaseProjectionAdapter(
            base_url=(
                config.basyx_base_url
            ),
            http_client=http_client,
            identity_resolver=(
                identity_resolver
            ),
            identity_context_resolver=(
                identity_context_resolver
            ),
        )
    )

    projector = AASPhaseProjector(
        port=adapter,
        consumer_id=(
            config.consumer_id
        ),
    )

    dispatcher = (
        EquipmentPhaseEventDispatcher(
            stream_id=(
                config.stream_id
            ),
            checkpoint_store=(
                checkpoint_store
            ),
        )
    )

    return DispatcherRuntime(
        config=config,
        event_store=event_store,
        checkpoint_store=(
            checkpoint_store
        ),
        projector=projector,
        dispatcher=dispatcher,
        identity_context_resolver=(
            identity_context_resolver
        ),
    )


# ============================================================================
# Event backlog
# ============================================================================


def select_cycle_events(
    *,
    events: list[dict[str, Any]],
    checkpoint,
    batch_size: int,
) -> list[dict[str, Any]]:
    """
    Select at most batch_size eligible Events for one dispatch cycle.

    Dispatcher still owns authoritative checkpoint filtering.

    This pre-selection only prevents a continuous Runner from passing
    an unbounded backlog into one dispatch call.
    """

    ordered_events = sorted(
        events,
        key=get_event_cursor,
    )

    if checkpoint is None:
        eligible = ordered_events
    else:
        checkpoint_cursor = (
            checkpoint.replay_cursor
        )

        if checkpoint_cursor is None:
            eligible = ordered_events
        else:
            eligible = [
                event
                for event in ordered_events
                if (
                    get_event_cursor(
                        event
                    )
                    > checkpoint_cursor
                )
            ]

    return eligible[
        :batch_size
    ]


# ============================================================================
# Diagnostics
# ============================================================================


def print_startup(
    runtime: DispatcherRuntime,
) -> None:
    config = runtime.config

    checkpoint = (
        runtime
        .checkpoint_store
        .get(
            consumer_id=(
                runtime
                .projector
                .consumer_id
            ),
            stream_id=(
                config.stream_id
            ),
        )
    )

    mode = (
        "ONCE"
        if config.once
        else "CONTINUOUS"
    )

    print(
        "=== Factory AX Lab V2 "
        "Event Dispatcher ==="
    )

    print(
        f"Event DB       : "
        f"{runtime.event_store.database_path}"
    )

    print(
        f"Checkpoint DB  : "
        f"{runtime.checkpoint_store.database_path}"
    )

    print(
        f"Registry       : "
        f"{config.plant_registry_path}"
    )

    print(
        f"Plant          : "
        f"{runtime.identity_context_resolver.plant_id}"
    )

    print(
        "Equipment      : "
        f"{runtime.identity_context_resolver.equipment_count}"
    )

    print(
        f"BaSyx          : "
        f"{config.basyx_base_url}"
    )

    print(
        f"Stream         : "
        f"{config.stream_id}"
    )

    print(
        f"Consumer       : "
        f"{runtime.projector.consumer_id}"
    )

    print(
        f"Mode           : {mode}"
    )

    print(
        f"Batch Size     : "
        f"{config.batch_size}"
    )

    print(
        f"Poll Interval  : "
        f"{config.poll_interval_seconds}"
    )

    print(
        "Event Integrity: "
        f"{runtime.event_store.count()}"
    )

    if checkpoint is None:
        print(
            "Checkpoint     : <none>"
        )

    else:
        print(
            "Checkpoint     : "
            f"{checkpoint.last_event_id}"
        )

        print(
            f"Version        : "
            f"{checkpoint.version}"
        )

        print(
            f"Processed      : "
            f"{checkpoint.processed_count}"
        )

    print()


def print_cycle_result(
    *,
    result: DispatchResult,
    checkpoint,
) -> None:
    print(
        f"CONSUMER   : "
        f"{result.consumer_id}"
    )

    print(
        f"STREAM     : "
        f"{result.stream_id}"
    )

    print(
        f"AVAILABLE  : "
        f"{result.events_available}"
    )

    print(
        f"ATTEMPTED  : "
        f"{result.events_attempted}"
    )

    print(
        f"SUCCEEDED  : "
        f"{result.events_succeeded}"
    )

    print(
        "CHECKPOINT : "
        + (
            str(
                checkpoint.last_event_id
            )
            if checkpoint is not None
            else "<none>"
        )
    )

    print(
        f"STATUS     : "
        f"{result.stop_reason.value}"
    )

    if (
        result.failed_event_id
        is not None
    ):
        print(
            "FAILED     : "
            f"{result.failed_event_id}"
        )

    if result.detail:
        print(
            f"DETAIL     : "
            f"{result.detail}"
        )

    print()


# ============================================================================
# Dispatch cycle
# ============================================================================


def dispatch_once(
    runtime: DispatcherRuntime,
) -> DispatchResult:
    """
    Run one bounded dispatch cycle.
    """

    checkpoint = (
        runtime
        .checkpoint_store
        .get(
            consumer_id=(
                runtime
                .projector
                .consumer_id
            ),
            stream_id=(
                runtime
                .config
                .stream_id
            ),
        )
    )

    all_events = (
        runtime
        .event_store
        .all_events()
    )

    cycle_events = (
        select_cycle_events(
            events=all_events,
            checkpoint=checkpoint,
            batch_size=(
                runtime
                .config
                .batch_size
            ),
        )
    )

    result = (
        runtime
        .dispatcher
        .dispatch(
            consumer=(
                runtime.projector
            ),
            events=cycle_events,
        )
    )

    after_checkpoint = (
        runtime
        .checkpoint_store
        .get(
            consumer_id=(
                runtime
                .projector
                .consumer_id
            ),
            stream_id=(
                runtime
                .config
                .stream_id
            ),
        )
    )

    print_cycle_result(
        result=result,
        checkpoint=after_checkpoint,
    )

    return result


# ============================================================================
# Exit policy
# ============================================================================


def dispatch_result_is_failure(
    result: DispatchResult,
) -> bool:
    return (
        result.stopped
        or result.stop_reason
        != DispatchStopReason.END_OF_STREAM
    )


def dispatch_result_exit_code(
    result: DispatchResult,
) -> int:
    if dispatch_result_is_failure(
        result
    ):
        return EXIT_DISPATCH_FAILURE

    return EXIT_SUCCESS


# ============================================================================
# Runner modes
# ============================================================================


def run_once(
    runtime: DispatcherRuntime,
) -> int:
    result = dispatch_once(
        runtime
    )

    return dispatch_result_exit_code(
        result
    )


def run_continuous(
    runtime: DispatcherRuntime,
) -> int:
    """
    Run bounded dispatch cycles until interruption or non-retryable
    operational failure.

    Current V1 policy:
    - END_OF_STREAM:
        continue polling.
    - RETRYABLE_FAILURE:
        retain checkpoint, wait, retry in next cycle.
    - other failure:
        exit with dispatch failure.
    """

    while True:
        result = dispatch_once(
            runtime
        )

        if not result.stopped:
            time.sleep(
                runtime
                .config
                .poll_interval_seconds
            )
            continue

        if (
            result.stop_reason
            is DispatchStopReason
            .RETRYABLE_FAILURE
        ):
            print(
                "Retryable Consumer failure. "
                "Checkpoint was not advanced. "
                "Retrying after poll interval."
            )
            print()

            time.sleep(
                runtime
                .config
                .poll_interval_seconds
            )

            continue

        return EXIT_DISPATCH_FAILURE


# ============================================================================
# Main
# ============================================================================


def main(
    argv: list[str] | None = None,
) -> int:
    runtime: (
        DispatcherRuntime | None
    ) = None

    try:
        args = parse_args(
            argv
        )

        config = build_config(
            args
        )

        runtime = build_runtime(
            config
        )

        print_startup(
            runtime
        )

        if config.once:
            return run_once(
                runtime
            )

        return run_continuous(
            runtime
        )

    except KeyboardInterrupt:
        print()
        print(
            "Shutdown requested by user. "
            "Event Dispatcher stopped "
            "gracefully."
        )

        return EXIT_INTERRUPTED

    except (
        DispatcherBootstrapError,
        DispatcherConfigurationError,
    ) as error:
        print()
        print(
            "RESULT = BOOTSTRAP_FAILURE"
        )
        print(
            "ERROR  = "
            f"{type(error).__name__}: "
            f"{error}"
        )

        return EXIT_BOOTSTRAP_FAILURE

    except Exception as error:
        print()
        print(
            "RESULT = DISPATCH_FAILURE"
        )
        print(
            "ERROR  = "
            f"{type(error).__name__}: "
            f"{error}"
        )

        return EXIT_DISPATCH_FAILURE

    finally:
        if runtime is not None:
            try:
                runtime.close()

            except Exception as error:
                print(
                    "WARNING: Dispatcher resource "
                    "cleanup failed: "
                    f"{type(error).__name__}: "
                    f"{error}"
                )


if __name__ == "__main__":
    raise SystemExit(
        main()
    )