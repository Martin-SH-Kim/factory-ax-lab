from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable


SUPPORTED_EVENT_VERSION = "v2"

EVENT_TYPE_PHASE_OBSERVED = "equipment.phase.observed"
EVENT_TYPE_PHASE_CHANGED = "equipment.phase.changed"
EVENT_TYPE_PHASE_TRANSITION_REJECTED = (
    "equipment.phase.transition.rejected"
)

# These Event types are valid durable Equipment Phase history.
SUPPORTED_DURABLE_EVENT_TYPES = {
    EVENT_TYPE_PHASE_OBSERVED,
    EVENT_TYPE_PHASE_CHANGED,
    EVENT_TYPE_PHASE_TRANSITION_REJECTED,
}

# Only these Event types may rebuild confirmed Runtime State.
STATE_REBUILD_EVENT_TYPES = {
    EVENT_TYPE_PHASE_OBSERVED,
    EVENT_TYPE_PHASE_CHANGED,
}


# ============================================================================
# Recovery Policy model
# ============================================================================


class RecoveryPolicyError(RuntimeError):
    """
    Base error for Equipment Phase startup recovery policy validation.
    """


class RecoveryDecision(str, Enum):
    """
    Final lifecycle decision for one Equipment recovery scope.
    """

    RESTORE = "RESTORE"
    NEW_RUNTIME = "NEW_RUNTIME"
    SKIP_INACTIVE = "SKIP_INACTIVE"
    QUARANTINE = "QUARANTINE"
    BLOCK = "BLOCK"


class RecoveryReason(str, Enum):
    """
    Stable reason codes for Recovery Policy results.
    """

    VALID_RECOVERY = "VALID_RECOVERY"
    NO_EVENT_HISTORY = "NO_EVENT_HISTORY"
    EQUIPMENT_INACTIVE = "EQUIPMENT_INACTIVE"
    EQUIPMENT_NOT_REGISTERED = "EQUIPMENT_NOT_REGISTERED"

    PROCESS_ID_MISMATCH = "PROCESS_ID_MISMATCH"
    PLANT_ID_MISMATCH = "PLANT_ID_MISMATCH"
    DUPLICATE_EQUIPMENT_ID = "DUPLICATE_EQUIPMENT_ID"

    EVENT_INTEGRITY_FAILED = "EVENT_INTEGRITY_FAILED"
    EVENT_VERSION_UNSUPPORTED = "EVENT_VERSION_UNSUPPORTED"
    EVENT_TYPE_UNSUPPORTED = "EVENT_TYPE_UNSUPPORTED"

    NO_STATE_REBUILD_HISTORY = "NO_STATE_REBUILD_HISTORY"


@dataclass(frozen=True, slots=True)
class RecoveryValidationResult:
    """
    One Equipment recovery-policy result.
    """

    decision: RecoveryDecision
    reason: RecoveryReason

    plant_id: str
    equipment_id: str

    process_id: str | None = None
    event_count: int = 0

    recovered_phase: str | None = None
    registry_status: str | None = None

    detail: str = ""


@dataclass(frozen=True, slots=True)
class RecoveryValidationReport:
    """
    Complete startup Recovery Policy report.
    """

    results: tuple[RecoveryValidationResult, ...]

    def count(
        self,
        decision: RecoveryDecision,
    ) -> int:
        return sum(
            1
            for item in self.results
            if item.decision == decision
        )

    @property
    def restore_count(self) -> int:
        return self.count(
            RecoveryDecision.RESTORE
        )

    @property
    def new_runtime_count(self) -> int:
        return self.count(
            RecoveryDecision.NEW_RUNTIME
        )

    @property
    def skip_inactive_count(self) -> int:
        return self.count(
            RecoveryDecision.SKIP_INACTIVE
        )

    @property
    def quarantine_count(self) -> int:
        return self.count(
            RecoveryDecision.QUARANTINE
        )

    @property
    def block_count(self) -> int:
        return self.count(
            RecoveryDecision.BLOCK
        )

    @property
    def has_block(self) -> bool:
        return self.block_count > 0

    def blocked_results(
        self,
    ) -> list[RecoveryValidationResult]:
        return [
            item
            for item in self.results
            if item.decision
            == RecoveryDecision.BLOCK
        ]

    def quarantined_results(
        self,
    ) -> list[RecoveryValidationResult]:
        return [
            item
            for item in self.results
            if item.decision
            == RecoveryDecision.QUARANTINE
        ]

    def inactive_results(
        self,
    ) -> list[RecoveryValidationResult]:
        return [
            item
            for item in self.results
            if item.decision
            == RecoveryDecision.SKIP_INACTIVE
        ]

    def restorable_keys(
        self,
    ) -> set[tuple[str, str]]:
        return {
            (
                item.plant_id,
                item.equipment_id,
            )
            for item in self.results
            if item.decision
            == RecoveryDecision.RESTORE
        }


@dataclass(frozen=True, slots=True)
class EventIdentity:
    """
    Identity projection extracted from one Equipment Phase Event V2.

    current_phase represents only a committed confirmed-state Phase.

    equipment.phase.transition.rejected therefore never contributes
    current_phase.
    """

    plant_id: str
    process_id: str
    equipment_id: str

    event_type: str
    event_version: str

    current_phase: str | None


# ============================================================================
# Validation helpers
# ============================================================================


def require_string(
    value: Any,
    field_name: str,
) -> str:
    if not isinstance(value, str):
        raise RecoveryPolicyError(
            f"{field_name} must be a string."
        )

    normalized = value.strip()

    if not normalized:
        raise RecoveryPolicyError(
            f"{field_name} must not be empty."
        )

    return normalized


def optional_string(
    value: Any,
    field_name: str,
) -> str | None:
    if value is None:
        return None

    return require_string(
        value,
        field_name,
    )


def normalize_registry_status(
    value: Any,
) -> str:
    if value is None:
        return "UNKNOWN"

    normalized = str(
        value
    ).strip().upper()

    if not normalized:
        return "UNKNOWN"

    return normalized


def extract_event_identity(
    event: dict[str, Any],
) -> EventIdentity:
    """
    Extract identity from canonical Event V2.

    All supported Equipment Phase Event types contribute Plant,
    Process, Equipment, version, and Event type identity.

    Only State Rebuild Events contribute current_phase.
    """

    if not isinstance(event, dict):
        raise RecoveryPolicyError(
            "Each durable Event must be an object."
        )

    plant_id = require_string(
        event.get("plantId"),
        "plantId",
    )

    event_type = require_string(
        event.get("eventType"),
        "eventType",
    )

    event_version = require_string(
        event.get("eventVersion"),
        "eventVersion",
    )

    payload = event.get("payload")

    if not isinstance(payload, dict):
        raise RecoveryPolicyError(
            "payload must be an object."
        )

    process_id = require_string(
        payload.get("processId"),
        "payload.processId",
    )

    equipment_id = require_string(
        payload.get("equipmentId"),
        "payload.equipmentId",
    )

    current_phase: str | None = None

    if event_type in STATE_REBUILD_EVENT_TYPES:
        current_phase = optional_string(
            payload.get("currentPhase"),
            "payload.currentPhase",
        )

    return EventIdentity(
        plant_id=plant_id,
        process_id=process_id,
        equipment_id=equipment_id,
        event_type=event_type,
        event_version=event_version,
        current_phase=current_phase,
    )


# ============================================================================
# Recovery Event filtering
# ============================================================================


def is_state_rebuild_event(
    event: dict[str, Any],
) -> bool:
    """
    Return whether an Event participates in confirmed-state replay.
    """

    if not isinstance(event, dict):
        raise RecoveryPolicyError(
            "Each durable Event must be an object."
        )

    event_type = require_string(
        event.get("eventType"),
        "eventType",
    )

    return (
        event_type
        in STATE_REBUILD_EVENT_TYPES
    )


def filter_events_for_recovery(
    events: Iterable[dict[str, Any]],
    report: RecoveryValidationReport,
) -> list[dict[str, Any]]:
    """
    Return only Events eligible for confirmed-state reconstruction.

    An Event is included only when:

    1. Its Equipment is explicitly approved for RESTORE.
    2. Its Event type is state-rebuilding.

    equipment.phase.transition.rejected remains in the Event Store
    as durable history but is intentionally excluded from replay.
    """

    allowed_keys = (
        report.restorable_keys()
    )

    filtered: list[
        dict[str, Any]
    ] = []

    for event in events:
        identity = extract_event_identity(
            event
        )

        key = (
            identity.plant_id,
            identity.equipment_id,
        )

        if key not in allowed_keys:
            continue

        if (
            identity.event_type
            not in STATE_REBUILD_EVENT_TYPES
        ):
            continue

        filtered.append(event)

    return filtered


# ============================================================================
# Recovery Policy Validator
# ============================================================================


class RecoveryPolicyValidator:
    """
    Reconcile durable Equipment Phase history with the current Plant
    Registry.

    Durable-history responsibility
    ------------------------------
    The validator recognizes:

    - equipment.phase.observed
    - equipment.phase.changed
    - equipment.phase.transition.rejected

    State-rebuild responsibility
    ----------------------------
    Only:

    - equipment.phase.observed
    - equipment.phase.changed

    may reconstruct confirmed Runtime State.

    Policy-rejected observations remain historical facts but never
    become confirmed Phase state through Recovery.

    This class does not replace:

    - SQLite content/hash integrity verification
    - Event replay ordering validation
    - previousPhase/currentPhase chain validation
    - causation-chain validation

    Those remain responsibilities of Event Store verification and
    EquipmentPhaseStateRebuilder.
    """

    def validate(
        self,
        *,
        registry: dict[str, Any],
        events: Iterable[dict[str, Any]],
    ) -> RecoveryValidationReport:
        registry_plant_id = (
            self._get_registry_plant_id(
                registry
            )
        )

        equipment_items = (
            self._get_registry_equipment(
                registry
            )
        )

        durable_events = list(events)

        registry_groups = (
            self._group_registry_equipment(
                equipment_items
            )
        )

        duplicate_ids: set[str] = set()

        for equipment_id, items in (
            registry_groups.items()
        ):
            if len(items) > 1:
                duplicate_ids.add(
                    equipment_id
                )

        registry_unique: dict[
            str,
            dict[str, Any],
        ] = {}

        for equipment_id, items in (
            registry_groups.items()
        ):
            if len(items) == 1:
                registry_unique[
                    equipment_id
                ] = items[0]

        (
            events_by_key,
            process_ids_by_key,
            versions_by_key,
            types_by_key,
            current_phase_by_key,
            state_rebuild_count_by_key,
            malformed_results,
        ) = self._index_events(
            durable_events,
            registry_plant_id,
        )

        results: list[
            RecoveryValidationResult
        ] = list(
            malformed_results
        )

        # ------------------------------------------------------------------
        # Current Registry ambiguity is always BLOCK.
        # ------------------------------------------------------------------

        for equipment_id in sorted(
            duplicate_ids
        ):
            duplicate_event_count = 0

            for (
                _plant_id,
                historical_equipment_id,
            ), history in events_by_key.items():
                if (
                    historical_equipment_id
                    == equipment_id
                ):
                    duplicate_event_count += len(
                        history
                    )

            results.append(
                RecoveryValidationResult(
                    decision=(
                        RecoveryDecision.BLOCK
                    ),
                    reason=(
                        RecoveryReason
                        .DUPLICATE_EQUIPMENT_ID
                    ),
                    plant_id=registry_plant_id,
                    equipment_id=equipment_id,
                    event_count=(
                        duplicate_event_count
                    ),
                    registry_status="AMBIGUOUS",
                    detail=(
                        "Plant Registry contains "
                        "duplicate equipment_id "
                        f"{equipment_id}."
                    ),
                )
            )

        # ------------------------------------------------------------------
        # Reconcile every unique current Registry Equipment.
        # ------------------------------------------------------------------

        for equipment_id in sorted(
            registry_unique
        ):
            result = (
                self._validate_registered_equipment(
                    registry_plant_id=(
                        registry_plant_id
                    ),
                    equipment_id=equipment_id,
                    item=registry_unique[
                        equipment_id
                    ],
                    events_by_key=events_by_key,
                    process_ids_by_key=(
                        process_ids_by_key
                    ),
                    versions_by_key=(
                        versions_by_key
                    ),
                    types_by_key=(
                        types_by_key
                    ),
                    current_phase_by_key=(
                        current_phase_by_key
                    ),
                    state_rebuild_count_by_key=(
                        state_rebuild_count_by_key
                    ),
                )
            )

            results.append(result)

        # ------------------------------------------------------------------
        # Durable history without current Registry Equipment is quarantined.
        # ------------------------------------------------------------------

        known_registry_ids = set(
            registry_groups.keys()
        )

        for key in sorted(
            events_by_key
        ):
            (
                historical_plant_id,
                equipment_id,
            ) = key

            if (
                equipment_id
                in known_registry_ids
            ):
                continue

            process_ids = (
                process_ids_by_key[key]
            )

            process_id: str | None = None

            if len(process_ids) == 1:
                process_id = next(
                    iter(process_ids)
                )

            results.append(
                RecoveryValidationResult(
                    decision=(
                        RecoveryDecision
                        .QUARANTINE
                    ),
                    reason=(
                        RecoveryReason
                        .EQUIPMENT_NOT_REGISTERED
                    ),
                    plant_id=(
                        historical_plant_id
                    ),
                    equipment_id=equipment_id,
                    process_id=process_id,
                    event_count=len(
                        events_by_key[key]
                    ),
                    recovered_phase=(
                        current_phase_by_key.get(
                            key
                        )
                    ),
                    registry_status=None,
                    detail=(
                        "Durable Event history exists, "
                        "but Equipment is not present "
                        "in the current Plant Registry."
                    ),
                )
            )

        results.sort(
            key=lambda item: (
                item.decision.value,
                item.plant_id,
                item.equipment_id,
                item.reason.value,
            )
        )

        return RecoveryValidationReport(
            results=tuple(results)
        )

    # ======================================================================
    # Registry helpers
    # ======================================================================

    @staticmethod
    def _get_registry_plant_id(
        registry: dict[str, Any],
    ) -> str:
        plant = registry.get("plant")

        if not isinstance(
            plant,
            dict,
        ):
            raise RecoveryPolicyError(
                "registry.plant must be an object."
            )

        return require_string(
            plant.get("plant_id"),
            "registry.plant.plant_id",
        )

    @staticmethod
    def _get_registry_equipment(
        registry: dict[str, Any],
    ) -> list[dict[str, Any]]:
        equipment_items = registry.get(
            "equipment"
        )

        if not isinstance(
            equipment_items,
            list,
        ):
            raise RecoveryPolicyError(
                "registry.equipment must be a list."
            )

        normalized: list[
            dict[str, Any]
        ] = []

        for item in equipment_items:
            if not isinstance(
                item,
                dict,
            ):
                raise RecoveryPolicyError(
                    "Each Registry equipment item "
                    "must be an object."
                )

            normalized.append(item)

        return normalized

    @staticmethod
    def _group_registry_equipment(
        equipment_items: list[
            dict[str, Any]
        ],
    ) -> dict[
        str,
        list[dict[str, Any]],
    ]:
        groups: dict[
            str,
            list[dict[str, Any]],
        ] = defaultdict(list)

        for item in equipment_items:
            equipment_id = require_string(
                item.get("equipment_id"),
                "equipment_id",
            )

            groups[
                equipment_id
            ].append(item)

        return groups

    # ======================================================================
    # Durable Event indexing
    # ======================================================================

    @staticmethod
    def _index_events(
        events: list[dict[str, Any]],
        registry_plant_id: str,
    ) -> tuple[
        dict[
            tuple[str, str],
            list[dict[str, Any]],
        ],
        dict[
            tuple[str, str],
            set[str],
        ],
        dict[
            tuple[str, str],
            set[str],
        ],
        dict[
            tuple[str, str],
            set[str],
        ],
        dict[
            tuple[str, str],
            str,
        ],
        dict[
            tuple[str, str],
            int,
        ],
        list[RecoveryValidationResult],
    ]:
        events_by_key: dict[
            tuple[str, str],
            list[dict[str, Any]],
        ] = defaultdict(list)

        process_ids_by_key: dict[
            tuple[str, str],
            set[str],
        ] = defaultdict(set)

        versions_by_key: dict[
            tuple[str, str],
            set[str],
        ] = defaultdict(set)

        types_by_key: dict[
            tuple[str, str],
            set[str],
        ] = defaultdict(set)

        current_phase_by_key: dict[
            tuple[str, str],
            str,
        ] = {}

        state_rebuild_count_by_key: dict[
            tuple[str, str],
            int,
        ] = defaultdict(int)

        malformed_results: list[
            RecoveryValidationResult
        ] = []

        for event in events:
            try:
                identity = (
                    extract_event_identity(
                        event
                    )
                )

            except RecoveryPolicyError as error:
                malformed_results.append(
                    RecoveryValidationResult(
                        decision=(
                            RecoveryDecision.BLOCK
                        ),
                        reason=(
                            RecoveryReason
                            .EVENT_INTEGRITY_FAILED
                        ),
                        plant_id=(
                            registry_plant_id
                        ),
                        equipment_id="UNKNOWN",
                        detail=str(error),
                    )
                )

                continue

            key = (
                identity.plant_id,
                identity.equipment_id,
            )

            events_by_key[
                key
            ].append(event)

            process_ids_by_key[
                key
            ].add(
                identity.process_id
            )

            versions_by_key[
                key
            ].add(
                identity.event_version
            )

            types_by_key[
                key
            ].add(
                identity.event_type
            )

            if (
                identity.event_type
                in STATE_REBUILD_EVENT_TYPES
            ):
                state_rebuild_count_by_key[
                    key
                ] += 1

            if (
                identity.current_phase
                is not None
            ):
                current_phase_by_key[
                    key
                ] = identity.current_phase

        return (
            events_by_key,
            process_ids_by_key,
            versions_by_key,
            types_by_key,
            current_phase_by_key,
            state_rebuild_count_by_key,
            malformed_results,
        )

    # ======================================================================
    # Registered Equipment reconciliation
    # ======================================================================

    @staticmethod
    def _validate_registered_equipment(
        *,
        registry_plant_id: str,
        equipment_id: str,
        item: dict[str, Any],
        events_by_key: dict[
            tuple[str, str],
            list[dict[str, Any]],
        ],
        process_ids_by_key: dict[
            tuple[str, str],
            set[str],
        ],
        versions_by_key: dict[
            tuple[str, str],
            set[str],
        ],
        types_by_key: dict[
            tuple[str, str],
            set[str],
        ],
        current_phase_by_key: dict[
            tuple[str, str],
            str,
        ],
        state_rebuild_count_by_key: dict[
            tuple[str, str],
            int,
        ],
    ) -> RecoveryValidationResult:
        process_id = require_string(
            item.get("process_id"),
            (
                f"equipment[{equipment_id}]"
                ".process_id"
            ),
        )

        registry_status = (
            normalize_registry_status(
                item.get("status")
            )
        )

        matching_key = (
            registry_plant_id,
            equipment_id,
        )

        matching_events = (
            events_by_key.get(
                matching_key,
                [],
            )
        )

        # --------------------------------------------------------------
        # Foreign Plant history cannot be silently remapped.
        # --------------------------------------------------------------

        foreign_keys: list[
            tuple[str, str]
        ] = []

        for key in events_by_key:
            if (
                key[1] == equipment_id
                and key[0]
                != registry_plant_id
            ):
                foreign_keys.append(key)

        if foreign_keys:
            foreign_plants = sorted(
                {
                    key[0]
                    for key in foreign_keys
                }
            )

            foreign_event_count = sum(
                len(events_by_key[key])
                for key in foreign_keys
            )

            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision.BLOCK
                ),
                reason=(
                    RecoveryReason
                    .PLANT_ID_MISMATCH
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=(
                    foreign_event_count
                ),
                registry_status=registry_status,
                detail=(
                    "Durable history references "
                    "different Plant IDs: "
                    f"{foreign_plants}."
                ),
            )

        # --------------------------------------------------------------
        # Non-ACTIVE Equipment is not restored.
        # --------------------------------------------------------------

        if registry_status != "ACTIVE":
            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision
                    .SKIP_INACTIVE
                ),
                reason=(
                    RecoveryReason
                    .EQUIPMENT_INACTIVE
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=len(
                    matching_events
                ),
                recovered_phase=(
                    current_phase_by_key.get(
                        matching_key
                    )
                ),
                registry_status=registry_status,
                detail=(
                    "Equipment is not ACTIVE in "
                    "the current Plant Registry."
                ),
            )

        # --------------------------------------------------------------
        # ACTIVE but no history.
        # --------------------------------------------------------------

        if not matching_events:
            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision
                    .NEW_RUNTIME
                ),
                reason=(
                    RecoveryReason
                    .NO_EVENT_HISTORY
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=0,
                registry_status=registry_status,
                detail=(
                    "ACTIVE Equipment has no "
                    "durable Phase Event history."
                ),
            )

        # --------------------------------------------------------------
        # Version validation applies to all durable history.
        # --------------------------------------------------------------

        versions = (
            versions_by_key[
                matching_key
            ]
        )

        if versions != {
            SUPPORTED_EVENT_VERSION
        }:
            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision.BLOCK
                ),
                reason=(
                    RecoveryReason
                    .EVENT_VERSION_UNSUPPORTED
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=len(
                    matching_events
                ),
                recovered_phase=(
                    current_phase_by_key.get(
                        matching_key
                    )
                ),
                registry_status=registry_status,
                detail=(
                    "Durable history contains "
                    "unsupported Event versions: "
                    f"{sorted(versions)}."
                ),
            )

        # --------------------------------------------------------------
        # Type validation accepts rejected Events as durable history.
        # --------------------------------------------------------------

        event_types = (
            types_by_key[
                matching_key
            ]
        )

        unsupported_types = (
            event_types
            - SUPPORTED_DURABLE_EVENT_TYPES
        )

        if unsupported_types:
            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision.BLOCK
                ),
                reason=(
                    RecoveryReason
                    .EVENT_TYPE_UNSUPPORTED
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=len(
                    matching_events
                ),
                recovered_phase=(
                    current_phase_by_key.get(
                        matching_key
                    )
                ),
                registry_status=registry_status,
                detail=(
                    "Durable history contains "
                    "unsupported Event types: "
                    f"{sorted(unsupported_types)}."
                ),
            )

        # --------------------------------------------------------------
        # Process identity validation applies to all durable history.
        # --------------------------------------------------------------

        historical_process_ids = (
            process_ids_by_key[
                matching_key
            ]
        )

        if historical_process_ids != {
            process_id
        }:
            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision.BLOCK
                ),
                reason=(
                    RecoveryReason
                    .PROCESS_ID_MISMATCH
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=len(
                    matching_events
                ),
                recovered_phase=(
                    current_phase_by_key.get(
                        matching_key
                    )
                ),
                registry_status=registry_status,
                detail=(
                    "Registry process_id does not "
                    "match durable Event history. "
                    f"registry={process_id}, "
                    "events="
                    f"{sorted(historical_process_ids)}."
                ),
            )

        # --------------------------------------------------------------
        # Rejected Event history alone cannot construct confirmed state.
        # --------------------------------------------------------------

        state_rebuild_count = (
            state_rebuild_count_by_key.get(
                matching_key,
                0,
            )
        )

        if state_rebuild_count == 0:
            return RecoveryValidationResult(
                decision=(
                    RecoveryDecision.BLOCK
                ),
                reason=(
                    RecoveryReason
                    .NO_STATE_REBUILD_HISTORY
                ),
                plant_id=registry_plant_id,
                equipment_id=equipment_id,
                process_id=process_id,
                event_count=len(
                    matching_events
                ),
                recovered_phase=None,
                registry_status=registry_status,
                detail=(
                    "Durable Equipment history "
                    "contains no Event eligible "
                    "to rebuild confirmed Phase "
                    "state."
                ),
            )

        return RecoveryValidationResult(
            decision=(
                RecoveryDecision.RESTORE
            ),
            reason=(
                RecoveryReason.VALID_RECOVERY
            ),
            plant_id=registry_plant_id,
            equipment_id=equipment_id,
            process_id=process_id,
            event_count=len(
                matching_events
            ),
            recovered_phase=(
                current_phase_by_key.get(
                    matching_key
                )
            ),
            registry_status=registry_status,
            detail=(
                "Durable Event identity matches "
                "the current ACTIVE Equipment. "
                "Policy-rejected Events remain "
                "durable facts but are excluded "
                "from confirmed-state replay."
            ),
        )


# ============================================================================
# Diagnostics
# ============================================================================


def format_recovery_policy_summary(
    report: RecoveryValidationReport,
) -> str:
    """
    Return deterministic one-line startup diagnostics.
    """

    counts = Counter(
        item.decision.value
        for item in report.results
    )

    return (
        f"RESTORE={counts['RESTORE']} "
        f"| NEW_RUNTIME={counts['NEW_RUNTIME']} "
        f"| SKIP_INACTIVE={counts['SKIP_INACTIVE']} "
        f"| QUARANTINE={counts['QUARANTINE']} "
        f"| BLOCK={counts['BLOCK']}"
    )