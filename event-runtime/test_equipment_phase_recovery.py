from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


EVENT_RUNTIME_DIR = Path(__file__).resolve().parent

if str(EVENT_RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(EVENT_RUNTIME_DIR))


from equipment_phase_recovery import (
    rebuild_equipment_phase_states,
)
from models import (
    Observation,
    ObservationQuality,
    SourceType,
)
from sqlite_event_store import (
    SQLiteEquipmentPhaseEventStore,
)
from state_machine import (
    EquipmentPhaseStateMachine,
    ProcessStatus,
)


PLANT_ID = "PLANT-001"
PROCESS_ID = "PROC-101"
EQUIPMENT_ID = "EQ-101"
SOURCE_ID = "ns=2;s=EquipmentContext.EQ-101.OperatingPhase"
BATCH_ID = "BATCH-RECOVERY-001"


def assert_equal(
    actual,
    expected,
    message: str,
) -> None:
    if actual != expected:
        raise AssertionError(
            f"{message}\n"
            f"EXPECTED = {expected!r}\n"
            f"ACTUAL   = {actual!r}"
        )

    print(f"[PASS] {message}")


def assert_true(
    condition: bool,
    message: str,
) -> None:
    if not condition:
        raise AssertionError(message)

    print(f"[PASS] {message}")


def observation(
    *,
    phase: str,
    occurred_at: datetime,
) -> Observation:
    return Observation(
        plant_id=PLANT_ID,
        process_id=PROCESS_ID,
        equipment_id=EQUIPMENT_ID,
        phase=phase,
        occurred_at=occurred_at,
        observed_at=occurred_at
        + timedelta(milliseconds=100),
        quality=ObservationQuality.GOOD,
        source_type=SourceType.OPCUA,
        source_id=SOURCE_ID,
        batch_id=BATCH_ID,
    )


def main() -> int:
    print(
        "=== Factory AX Lab V2 "
        "Equipment Phase Recovery Self-Test ==="
    )

    with tempfile.TemporaryDirectory(
        prefix="factory-ax-recovery-"
    ) as temp_dir:
        database_path = (
            Path(temp_dir)
            / "recovery_test.db"
        )

        store = SQLiteEquipmentPhaseEventStore(
            database_path
        )

        base_time = datetime(
            2026,
            12,
            14,
            0,
            0,
            0,
            tzinfo=timezone.utc,
        )

        writer_machine = EquipmentPhaseStateMachine(
            event_store=store
        )

        initial_result = writer_machine.process(
            observation(
                phase="HEATING",
                occurred_at=base_time,
            )
        )

        assert_equal(
            initial_result.status,
            ProcessStatus.EVENT_COMMITTED,
            "Initial HEATING Event was committed.",
        )

        changed_result = writer_machine.process(
            observation(
                phase="FERMENTING",
                occurred_at=base_time
                + timedelta(seconds=10),
            )
        )

        assert_equal(
            changed_result.status,
            ProcessStatus.EVENT_COMMITTED,
            "HEATING to FERMENTING Event was committed.",
        )

        assert_equal(
            store.count(),
            2,
            "SQLite contains two durable Events before restart.",
        )

        # Simulate process restart by creating a completely new machine.
        restarted_store = SQLiteEquipmentPhaseEventStore(
            database_path
        )

        verified_count = restarted_store.verify_integrity()

        assert_equal(
            verified_count,
            2,
            "Restarted Store verified both durable Events.",
        )

        recovered_states = rebuild_equipment_phase_states(
            restarted_store.all_events()
        )

        assert_equal(
            len(recovered_states),
            1,
            "Exactly one Runtime State was rebuilt.",
        )

        restarted_machine = EquipmentPhaseStateMachine(
            event_store=restarted_store
        )

        restored_count = restarted_machine.restore_states(
            recovered_states
        )

        assert_equal(
            restored_count,
            1,
            "One recovered Runtime State was installed.",
        )

        recovered_state = restarted_machine.get_state(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        assert_true(
            recovered_state is not None,
            "Recovered Runtime State is available.",
        )

        assert_equal(
            recovered_state.confirmed_phase,
            "FERMENTING",
            "Recovered confirmed Phase is FERMENTING.",
        )

        before_count = restarted_store.count()

        same_phase_result = restarted_machine.process(
            observation(
                phase="FERMENTING",
                occurred_at=base_time
                + timedelta(seconds=20),
            )
        )

        assert_equal(
            same_phase_result.status,
            ProcessStatus.NO_EVENT,
            "Same Phase after restart produced NO_EVENT.",
        )

        assert_equal(
            restarted_store.count(),
            before_count,
            "Same Phase after restart did not append a duplicate Event.",
        )

        cooling_result = restarted_machine.process(
            observation(
                phase="COOLING",
                occurred_at=base_time
                + timedelta(seconds=30),
            )
        )

        assert_equal(
            cooling_result.status,
            ProcessStatus.EVENT_COMMITTED,
            "New COOLING transition was committed after recovery.",
        )

        assert_equal(
            restarted_store.count(),
            3,
            "SQLite contains exactly three Events after new transition.",
        )

        final_state = restarted_machine.get_state(
            plant_id=PLANT_ID,
            equipment_id=EQUIPMENT_ID,
        )

        assert_true(
            final_state is not None,
            "Final Runtime State is available.",
        )

        assert_equal(
            final_state.confirmed_phase,
            "COOLING",
            "Final confirmed Phase is COOLING.",
        )

        print()
        print("=== Recovery Self-Test Summary ===")
        print("DURABLE EVENTS BEFORE RESTART = 2")
        print("RECOVERED STATES              = 1")
        print("SAME PHASE AFTER RESTART      = NO_EVENT")
        print("DURABLE EVENTS AFTER CHANGE   = 3")
        print("FINAL PHASE                   = COOLING")
        print()
        print("RESULT = PASS")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
