"""
Factory AX Lab V2
G0 P3 Workflow Recovery / Lease Audit

Safety:
- Uses temporary SQLite database only
- Never opens production workflow_execution.db
- Does not start Dispatcher or external services
- Does not modify production source files
"""

from __future__ import annotations

import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent

STORE_DIR = ROOT / "orchestrator" / "store"

sys.path.insert(0, str(STORE_DIR))

from workflow_repository import (
    WorkflowRepository,
    StaleOwnerError,
)

PASSED = []
FAILED = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"

    print(f"[{status}] {name}")

    if detail:
        print(f"       {detail}")

    if condition:
        PASSED.append(name)
    else:
        FAILED.append(name)


def create_repository(directory):
    db = Path(directory) / "p3_test.db"

    repo = WorkflowRepository(db)
    repo.initialize()

    return repo


def register_workflow(repo):
    definition = {
        "trigger_event_type": "equipment.phase.changed",
        "steps": [
            {
                "step_id": "observe",
                "activity_type": "ObservePhase",
            }
        ],
    }

    result = repo.register_definition(
        "p3-recovery-test",
        "1.0.0",
        definition,
    )

    check(
        "P3-01 Definition registration",
        result == "REGISTERED",
        result,
    )


def create_instance(repo):
    event_id = str(uuid.uuid4())

    outcome, iid = repo.accept(
        "p3-recovery-test",
        "1.0.0",
        event_id,
        "equipment.phase.changed",
        "p3-test-content-hash",
        "EQ-101",
    )

    check(
        "P3-01 Workflow intake",
        outcome == "ACCEPTED",
        outcome,
    )

    return iid


def expire_lease(repo, iid):
    """
    Controlled fault injection.

    Only the temporary P3 database is modified.
    """

    with repo.tx() as connection:
        connection.execute(
            """
            UPDATE workflow_instances
            SET lease_expires_at = ?
            WHERE workflow_instance_id = ?
            """,
            (
                "2000-01-01T00:00:00.000000Z",
                iid,
            ),
        )


def test_recovery(repo):
    print("\n=== P3 RECOVERY TEST ===")

    iid = create_instance(repo)

    owner1 = "p3-owner-1"

    generation1 = repo.claim(
        iid,
        owner1,
        lease_seconds=30,
    )

    row = repo.get(iid)

    check(
        "P3-02 Workflow claimed",
        row["execution_status"] == "RUNNING",
    )

    attempt1 = repo.start_step(
        iid,
        "observe",
        owner1,
        generation1,
    )

    expire_lease(repo, iid)

    recovered = repo.recover_expired()

    check(
        "P3-03 Expired lease detected",
        iid in recovered,
    )

    row = repo.get(iid)

    check(
        "P3-04 Recovery status",
        row["execution_status"] == "WAITING_RETRY",
        row["execution_status"],
    )

    check(
        "P3-06 Generation incremented",
        row["execution_generation"] > generation1,
    )

    attempts = repo.attempts(iid, "observe")

    check(
        "P3-07 Attempt interrupted",
        attempts[0]["execution_status"] == "INTERRUPTED",
    )

    stale_rejected = False

    try:
        repo.finish_step(
            iid,
            "observe",
            attempt1,
            owner1,
            generation1,
            result={"observation": "MATCHED"},
            observation="MATCHED",
        )

    except StaleOwnerError:
        stale_rejected = True

    check(
        "P3-05 Stale owner rejected",
        stale_rejected,
    )

    owner2 = "p3-owner-2"

    generation2 = repo.claim(
        iid,
        owner2,
        lease_seconds=30,
    )

    check(
        "P3-08 New owner generation",
        generation2 > generation1,
    )

    attempt2 = repo.start_step(
        iid,
        "observe",
        owner2,
        generation2,
    )

    result = repo.finish_step(
        iid,
        "observe",
        attempt2,
        owner2,
        generation2,
        result={"observation": "MATCHED"},
        observation="MATCHED",
    )

    check(
        "P3-09 Step completed",
        result == "SUCCEEDED",
    )

    row = repo.get(iid)

    check(
        "P3-09 Workflow completed",
        row["execution_status"] == "COMPLETED",
    )

    recovered_again = repo.recover_expired()

    check(
        "P3-10 No duplicate recovery",
        iid not in recovered_again,
    )

    transitions = repo.transitions(iid)

    versions = [
        item["state_version"]
        for item in transitions
    ]

    check(
        "P3-12 Transition versions",
        versions == list(range(len(versions))),
        str(versions),
    )

    return iid


def test_attempt_limit(repo):
    print("\n=== P3 ATTEMPT LIMIT TEST ===")

    iid = create_instance(repo)

    for attempt_number in range(1, 4):

        owner = f"p3-retry-owner-{attempt_number}"

        generation = repo.claim(
            iid,
            owner,
            lease_seconds=30,
        )

        repo.start_step(
            iid,
            "observe",
            owner,
            generation,
        )

        expire_lease(repo, iid)

        recovered = repo.recover_expired()

        check(
            f"P3-11 Recovery cycle {attempt_number}",
            iid in recovered,
        )

    row = repo.get(iid)

    check(
        "P3-11 Attempt limit reached",
        row["execution_status"] == "FAILED",
        row["execution_status"],
    )

    attempts = repo.attempts(iid, "observe")

    check(
        "P3-11 Attempt count",
        len(attempts) == 3,
        f"attempts={len(attempts)}",
    )


def main():
    print("=" * 64)
    print("Factory AX Lab V2 G0 P3 Recovery Audit")
    print("MODE: ISOLATED TEMPORARY SQLITE")
    print("=" * 64)

    with tempfile.TemporaryDirectory(
        prefix="factory_ax_p3_"
    ) as temp_dir:

        repo = create_repository(temp_dir)

        register_workflow(repo)

        test_recovery(repo)

        test_attempt_limit(repo)

    print("\n" + "=" * 64)
    print("P3 AUDIT SUMMARY")
    print("=" * 64)

    print(f"PASSED: {len(PASSED)}")
    print(f"FAILED: {len(FAILED)}")

    if FAILED:
        print("P3 RESULT: HOLD")
        print("Workflow DB initialization: NOT AUTHORIZED")
        return 1

    print("P3 RESULT: RECOVERY AUDIT PASS")
    print("Workflow DB initialization: STILL HOLD")

    return 0


if __name__ == "__main__":
    sys.exit(main())