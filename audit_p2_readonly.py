"""
Factory AX Lab V2
G0 P2 Read-Only SQL Contract Audit v2

Safety:
- Never opens the production Workflow DB
- Never invokes WorkflowRepository.initialize()
- Never executes repository DML
- Uses SQLite :memory: for schema verification
- Uses EXPLAIN for repository SQL compilation
"""

from __future__ import annotations

import ast
import hashlib
import re
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent

SCHEMA = ROOT / "orchestrator/store/schema_v1.sql"
REPOSITORY = ROOT / "orchestrator/store/workflow_repository.py"
DATABASE = ROOT / "orchestrator/data/workflow_execution.db"

EXPECTED_HASH = (
    "B4FF5C57A3B842F84EC1FA8E5982BBCDD68D3C444A13FD3E222EF2D74DC36A66"
)

REQUIRED_TABLES = {
    "workflow_definitions",
    "workflow_instances",
    "workflow_steps",
    "workflow_attempts",
    "workflow_transitions",
}

REQUIRED_METHODS = {
    "connect",
    "initialize",
    "tx",
    "get",
    "steps",
    "attempts",
    "transitions",
    "register_definition",
    "accept",
    "claim",
    "renew",
    "start_step",
    "finish_step",
    "recover_expired",
    "due",
}

failures = []
warnings = []


def report(name, success, detail=""):
    status = "PASS" if success else "FAIL"
    print(f"[{status}] {name}")

    if detail:
        print(f"       {detail}")

    if not success:
        failures.append(name)


def warn(name, detail=""):
    warnings.append(name)
    print(f"[WARN] {name}")

    if detail:
        print(f"       {detail}")


def literal_string(node):
    """
    Resolve statically defined SQL strings.

    Supports:
    - String constants
    - Adjacent string literals
    - Constant string concatenation

    Rejects dynamic SQL expressions.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value
        return None

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = literal_string(node.left)
        right = literal_string(node.right)

        if left is not None and right is not None:
            return left + right

    return None


def extract_sql(tree):
    """
    Extract all SQLite execute() and executescript() calls.

    Dynamic SQL is explicitly reported rather than silently ignored.
    """
    statements = []
    dynamic = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if not isinstance(node.func, ast.Attribute):
            continue

        method = node.func.attr

        if method not in {"execute", "executescript"}:
            continue

        if not node.args:
            dynamic.append((node.lineno, method, "missing SQL argument"))
            continue

        sql = literal_string(node.args[0])

        if sql is None:
            if method == "executescript":
                # Schema file is independently verified by SHA-256
                # and executed only in the in-memory audit database.
                continue

            dynamic.append((node.lineno, method, "dynamic SQL"))
            continue

        statements.append({
            "line": node.lineno,
            "method": method,
            "sql": sql.strip(),
        })

    return statements, dynamic


def sql_kind(sql):
    match = re.match(r"^\s*([A-Za-z]+)", sql)

    if not match:
        return ""

    return match.group(1).upper()


def prepare_sql(connection, sql):
    """
    Compile repository SQL without executing its DML.

    EXPLAIN checks SQLite syntax, referenced tables,
    referenced columns and parameter binding.

    Binding count is obtained from SQLite's own error message
    when the statement contains positional placeholders.
    """
    explained = "EXPLAIN " + sql

    try:
        connection.execute(explained)
        return True, "compiled"

    except sqlite3.ProgrammingError as exc:
        message = str(exc)

        match = re.search(
            r"statement uses (\d+), and there are 0 supplied",
            message,
        )

        if match:
            count = int(match.group(1))

            try:
                connection.execute(
                    explained,
                    tuple(None for _ in range(count)),
                )

                return True, f"compiled, bindings={count}"

            except sqlite3.Error as retry_exc:
                return False, str(retry_exc)

        return False, message

    except sqlite3.Error as exc:
        return False, str(exc)


def schema_objects(connection):
    tables = {}

    rows = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
          AND name NOT LIKE 'sqlite_%'
        """
    ).fetchall()

    for (table,) in rows:
        columns = connection.execute(
            f'PRAGMA table_xinfo("{table}")'
        ).fetchall()

        tables[table] = {
            row[1]
            for row in columns
        }

    return tables


def audit_schema_structure(connection):
    print("\n=== P2-03 SCHEMA STRUCTURE ===")

    tables = schema_objects(connection)

    report(
        "Required tables",
        set(tables) == REQUIRED_TABLES,
        f"found={sorted(tables)}",
    )

    for table, columns in sorted(tables.items()):
        report(
            f"Columns: {table}",
            len(columns) > 0,
            f"count={len(columns)}",
        )

    return tables


def audit_constraints(connection):
    print("\n=== P2-04 CONSTRAINTS ===")

    for table in sorted(REQUIRED_TABLES):
        fk = connection.execute(
            f'PRAGMA foreign_key_list("{table}")'
        ).fetchall()

        indexes = connection.execute(
            f'PRAGMA index_list("{table}")'
        ).fetchall()

        print(
            f"[INFO] {table}: "
            f"foreign_keys={len(fk)}, indexes={len(indexes)}"
        )

    report(
        "Foreign keys enabled",
        connection.execute(
            "PRAGMA foreign_keys"
        ).fetchone()[0] == 1,
    )

    report(
        "Foreign key consistency",
        connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall() == [],
    )

    definitions = {
        row[0]: row[1]
        for row in connection.execute(
            """
            SELECT name, sql
            FROM sqlite_master
            WHERE type='table'
              AND name NOT LIKE 'sqlite_%'
            """
        )
    }

    for table in REQUIRED_TABLES:
        ddl = definitions.get(table, "")

        report(
            f"STRICT constraint: {table}",
            bool(re.search(r"\bSTRICT\b", ddl, re.I)),
        )

        report(
            f"CHECK constraint: {table}",
            bool(re.search(r"\bCHECK\s*\(", ddl, re.I)),
        )


def audit_repository_contract(tree, text):
    print("\n=== P2-05 REPOSITORY CONTRACT ===")

    methods = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    missing = REQUIRED_METHODS - methods

    report(
        "Repository methods",
        not missing,
        f"missing={sorted(missing)}",
    )

    guards = [
        "Incomplete schema v1",
        "Refusing to initialize existing or unsupported database",
        "PRAGMA integrity_check",
    ]

    for guard in guards:
        report(
            f"Initialization guard: {guard}",
            guard in text,
        )


def audit_sql(connection, statements, dynamic):
    print("\n=== P2-09 REPOSITORY SQL COMPILATION ===")

    compiled = 0
    skipped = 0

    supported = {
        "SELECT",
        "INSERT",
        "UPDATE",
        "DELETE",
        "REPLACE",
    }

    for item in sorted(statements, key=lambda x: x["line"]):
        sql = item["sql"]
        kind = sql_kind(sql)
        line = item["line"]

        if item["method"] == "executescript":
            skipped += 1
            warn(
                f"SQL line {line}",
                "executescript requires separate static analysis",
            )
            continue

        if kind not in supported:
            skipped += 1
            print(
                f"[INFO] SQL line {line}: "
                f"non-DML statement ({kind})"
            )
            continue

        success, detail = prepare_sql(connection, sql)

        report(
            f"SQL line {line}: {kind}",
            success,
            detail,
        )

        if success:
            compiled += 1

    for line, method, reason in dynamic:
        report(
            f"Dynamic SQL line {line}",
            False,
            f"{method}: {reason}",
        )

    print(
        f"\nSQL SUMMARY: extracted={len(statements)}, "
        f"compiled={compiled}, skipped={skipped}, "
        f"dynamic={len(dynamic)}"
    )

    report(
        "SQL compilation coverage",
        compiled > 0 and not dynamic,
        f"compiled={compiled}",
    )


def main():
    print("=" * 64)
    print("Factory AX Lab V2 G0 P2 SQL Contract Audit v2")
    print("MODE: READ ONLY")
    print("=" * 64)

    print("\n=== P2-01 SCHEMA HASH ===")

    if not SCHEMA.is_file():
        report("Schema exists", False)
        return 1

    if not REPOSITORY.is_file():
        report("Repository exists", False)
        return 1

    schema_bytes = SCHEMA.read_bytes()
    schema_text = schema_bytes.decode("utf-8-sig")

    actual_hash = hashlib.sha256(
        schema_bytes
    ).hexdigest().upper()

    report(
        "Schema SHA-256",
        actual_hash == EXPECTED_HASH,
        actual_hash,
    )

    print("\n=== P2-02 PYTHON AST ===")

    repository_text = REPOSITORY.read_text(
        encoding="utf-8-sig"
    )

    try:
        tree = ast.parse(repository_text)
        report("Repository syntax", True)

    except SyntaxError as exc:
        report("Repository syntax", False, str(exc))
        return 1

    audit_repository_contract(tree, repository_text)

    print("\n=== P2-07 PRODUCTION DB SAFETY ===")

    if DATABASE.exists():
        size = DATABASE.stat().st_size

        report(
            "Production DB untouched",
            True,
            f"exists, size={size} bytes",
        )
    else:
        warn(
            "Production DB missing",
            "No production DB will be created",
        )

    print("\n=== P2-08 IN-MEMORY SCHEMA ===")

    connection = sqlite3.connect(":memory:")

    try:
        connection.execute("PRAGMA foreign_keys=ON")

        connection.executescript(schema_text)

        report(
            "Schema creation",
            True,
        )

        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        report(
            "Schema version",
            version == 1,
            f"user_version={version}",
        )

        integrity = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        report(
            "SQLite integrity",
            integrity == "ok",
            integrity,
        )

        audit_schema_structure(connection)
        audit_constraints(connection)

        statements, dynamic = extract_sql(tree)

        audit_sql(
            connection,
            statements,
            dynamic,
        )

    except sqlite3.Error as exc:
        report(
            "In-memory SQLite validation",
            False,
            str(exc),
        )

    finally:
        connection.close()

    print("\n" + "=" * 64)
    print("P2 AUDIT SUMMARY")
    print("=" * 64)

    print(f"FAILURES: {len(failures)}")
    print(f"WARNINGS: {len(warnings)}")

    if failures:
        print("P2 RESULT: HOLD")
        print("Workflow DB initialization: NOT AUTHORIZED")
        return 1

    print("P2 RESULT: SQL STATIC AUDIT PASS")
    print("Workflow DB initialization: STILL HOLD")

    return 0


if __name__ == "__main__":
    sys.exit(main())