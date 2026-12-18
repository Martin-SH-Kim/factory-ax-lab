"""
Factory AX Lab V2
G0 P4 Workflow DB Initialization Rehearsal

Safety:
- Production Workflow DB is never opened by SQLite.
- All initialization tests use isolated temporary databases.
- No Dispatcher, EventStore, BaSyx or OPC UA interaction.
- Production DB initialization remains HOLD.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent

STORE_DIR = ROOT / "orchestrator" / "store"

SCHEMA = STORE_DIR / "schema_v1.sql"

PRODUCTION_DB = (
    ROOT
    / "orchestrator"
    / "data"
    / "workflow_execution.db"
)

EXPECTED_SCHEMA_HASH = (
    "B4FF5C57A3B842F84EC1FA8E5982BBCDD68D3C444A13FD3E222EF2D74DC36A66"
)

REQUIRED_TABLES = {
    "workflow_definitions",
    "workflow_instances",
    "workflow_steps",
    "workflow_attempts",
    "workflow_transitions",
}

sys.path.insert(0, str(STORE_DIR))

from workflow_repository import (
    WorkflowRepository,
    ContractError,
)


passed = []
failed = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"

    print(f"[{status}] {name}")

    if detail:
        print(f"       {detail}")

    if condition:
        passed.append(name)
    else:
        failed.append(name)


def sha256(path):
    if not path.is_file():
        return None

    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest().upper()


def snapshot(path):
    """
    Observe production DB without opening SQLite.

    Also capture SQLite sidecar files.
    """
    paths = [
        path,
        Path(str(path) + "-wal"),
        Path(str(path) + "-shm"),
        Path(str(path) + "-journal"),
    ]

    result = {}

    for item in paths:
        if item.exists():
            if not item.is_file():
                raise RuntimeError(
                    f"Unexpected non-file DB artifact: {item}"
                )

            stat = item.stat()

            result[str(item)] = {
                "size": stat.st_size,
                "hash": sha256(item),
                "mtime_ns": stat.st_mtime_ns,
            }

        else:
            result[str(item)] = None

    return result


def connect_readonly(path):
    """
    Open only temporary test databases.
    """
    connection = sqlite3.connect(
        path.as_uri() + "?mode=ro",
        uri=True,
    )

    connection.row_factory = sqlite3.Row

    connection.execute("PRAGMA query_only=ON")

    return connection


def schema_tables(connection):
    return {
        row[0]
        for row in connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type='table'
              AND name NOT LIKE 'sqlite_%'
            """
        )
    }


def test_schema_hash():
    print("\n=== P4-01 SCHEMA HASH ===")

    actual = sha256(SCHEMA)

    check(
        "P4-01 Schema SHA256",
        actual == EXPECTED_SCHEMA_HASH,
        str(actual),
    )

    return actual == EXPECTED_SCHEMA_HASH


def test_initialization(temp_dir):
    print("\n=== P4-02 INITIALIZATION ===")

    db = temp_dir / "initialization.db"

    repo = WorkflowRepository(db)

    repo.initialize()

    check(
        "P4-02 DB created",
        db.is_file(),
    )

    # Explicitly close the read-only inspection connection.
    connection = connect_readonly(db)

    try:
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        check(
            "P4-03 Schema version",
            version == 1,
            f"user_version={version}",
        )

        tables = schema_tables(connection)

        check(
            "P4-03 Required tables",
            tables == REQUIRED_TABLES,
            str(sorted(tables)),
        )

        integrity = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        check(
            "P4-04 Integrity",
            integrity == "ok",
            integrity,
        )

        foreign_keys = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        check(
            "P4-04 Foreign Key consistency",
            len(foreign_keys) == 0,
        )

    finally:
        connection.close()

    return repo, db


def test_idempotency(repo, db):
    print("\n=== P4-05 IDEMPOTENCY ===")

    # Register durable test data before reinitialization.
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
        "p4-initialization-test",
        "1.0.0",
        definition,
    )

    check(
        "P4-06 Definition registered",
        result == "REGISTERED",
    )

    connection = connect_readonly(db)

    try:
        before = connection.execute(
            """
            SELECT workflow_id, workflow_version,
                   definition_hash, definition_json
            FROM workflow_definitions
            """
        ).fetchall()

        before = [tuple(row) for row in before]

    finally:
        connection.close()

    repo.initialize()

    connection = connect_readonly(db)

    try:
        after = connection.execute(
            """
            SELECT workflow_id, workflow_version,
                   definition_hash, definition_json
            FROM workflow_definitions
            """
        ).fetchall()

        after = [tuple(row) for row in after]

    finally:
        connection.close()

    check(
        "P4-05 Reinitialization accepted",
        True,
    )

    check(
        "P4-06 Existing data preserved",
        before == after and len(after) == 1,
    )


def create_raw_db(path, statements):
    """
    Create intentionally invalid test DBs.

    Only paths inside the temporary rehearsal directory
    are passed to this function.
    """
    connection = sqlite3.connect(path)

    try:
        connection.executescript(statements)

        connection.commit()

    finally:
        connection.close()


def test_incomplete_schema(temp_dir):
    print("\n=== P4-07 INCOMPLETE SCHEMA ===")

    db = temp_dir / "incomplete.db"

    create_raw_db(
        db,
        """
        CREATE TABLE workflow_definitions (
            workflow_id TEXT PRIMARY KEY
        );

        PRAGMA user_version=1;
        """,
    )

    repo = WorkflowRepository(db)

    rejected = False

    try:
        repo.initialize()

    except ContractError:
        rejected = True

    check(
        "P4-07 Incomplete schema rejected",
        rejected,
    )

    connection = connect_readonly(db)

    try:
        tables = schema_tables(connection)

        check(
            "P4-07 Existing schema preserved",
            tables == {"workflow_definitions"},
        )

    finally:
        connection.close()


def test_unsupported_version(temp_dir):
    print("\n=== P4-08 UNSUPPORTED VERSION ===")

    db = temp_dir / "unsupported.db"

    create_raw_db(
        db,
        """
        PRAGMA user_version=99;
        """,
    )

    repo = WorkflowRepository(db)

    rejected = False

    try:
        repo.initialize()

    except ContractError:
        rejected = True

    check(
        "P4-08 Unsupported version rejected",
        rejected,
    )

    connection = connect_readonly(db)

    try:
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        check(
            "P4-08 Version preserved",
            version == 99,
        )

    finally:
        connection.close()


def test_existing_unknown_schema(temp_dir):
    print("\n=== P4-09 UNKNOWN SCHEMA ===")

    db = temp_dir / "unknown.db"

    create_raw_db(
        db,
        """
        CREATE TABLE unknown_table (
            id INTEGER PRIMARY KEY
        );
        """,
    )

    repo = WorkflowRepository(db)

    rejected = False

    try:
        repo.initialize()

    except ContractError:
        rejected = True

    check(
        "P4-09 Unknown schema rejected",
        rejected,
    )

    connection = connect_readonly(db)

    try:
        tables = schema_tables(connection)

        check(
            "P4-09 Existing table preserved",
            tables == {"unknown_table"},
        )

    finally:
        connection.close()


def test_failed_initialization(temp_dir):
    print("\n=== P4-10 FAILURE RECOVERY ===")

    db = temp_dir / "failed_initialization.db"

    bad_schema = temp_dir / "invalid_schema.sql"

    bad_schema.write_text(
        """
        PRAGMA foreign_keys=ON;

        BEGIN IMMEDIATE;

        CREATE TABLE rehearsal_marker (
            id INTEGER PRIMARY KEY
        );

        THIS IS INVALID SQL;

        COMMIT;
        """,
        encoding="utf-8",
    )

    repo = WorkflowRepository(
        db,
        schema_path=bad_schema,
    )

    failed_as_expected = False

    try:
        repo.initialize()

    except sqlite3.Error:
        failed_as_expected = True

    check(
        "P4-10 Invalid schema rejected",
        failed_as_expected,
    )

    # Close behavior is handled by the patched Repository.
    # Inspect the isolated database after the failure.
    connection = connect_readonly(db)

    try:
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        tables = schema_tables(connection)

        check(
            "P4-10 No committed partial schema",
            version == 0 and not tables,
            f"version={version}, tables={sorted(tables)}",
        )

    finally:
        connection.close()

    # Retry with the trusted schema.
    recovered_repo = WorkflowRepository(
        db,
        schema_path=SCHEMA,
    )

    recovered_repo.initialize()

    connection = connect_readonly(db)

    try:
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        tables = schema_tables(connection)

        check(
            "P4-10 Recovery initialization",
            version == 1 and tables == REQUIRED_TABLES,
        )

    finally:
        connection.close()


def main():
    print("=" * 64)
    print("Factory AX Lab V2 G0 P4 Initialization Rehearsal")
    print("MODE: ISOLATED TEMPORARY SQLITE")
    print("=" * 64)

    # Production DB is inspected only as filesystem metadata.
    before = snapshot(PRODUCTION_DB)

    if not test_schema_hash():
        print("P4 RESULT: HOLD")
        return 1

    cleanup_ok = False

    try:
        with tempfile.TemporaryDirectory(
            prefix="factory_ax_p4_"
        ) as directory:

            temp_dir = Path(directory).resolve()

            # Defense against accidental production path overlap.
            if (
                temp_dir == PRODUCTION_DB.parent.resolve()
                or PRODUCTION_DB.resolve().is_relative_to(temp_dir)
            ):
                raise RuntimeError(
                    "Temporary directory overlaps production DB"
                )

            repo, db = test_initialization(temp_dir)

            test_idempotency(repo, db)

            test_incomplete_schema(temp_dir)

            test_unsupported_version(temp_dir)

            test_existing_unknown_schema(temp_dir)

            test_failed_initialization(temp_dir)

        cleanup_ok = True

    except Exception as exc:
        check(
            "P4 Runtime / Cleanup",
            False,
            f"{type(exc).__name__}: {exc}",
        )

    check(
        "P4-12 Temporary DB cleanup",
        cleanup_ok,
    )

    after = snapshot(PRODUCTION_DB)

    check(
        "P4-11 Production DB unchanged",
        before == after,
    )

    print("\n" + "=" * 64)
    print("P4 AUDIT SUMMARY")
    print("=" * 64)

    print(f"PASSED: {len(passed)}")
    print(f"FAILED: {len(failed)}")

    if failed:
        print("P4 RESULT: HOLD")
        print("Production initialization: NOT AUTHORIZED")
        return 1

    print("P4 RESULT: REHEARSAL PASS")
    print("Production initialization: STILL HOLD")

    return 0


if __name__ == "__main__":
    sys.exit(main())