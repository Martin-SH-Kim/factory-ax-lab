import sqlite3
from pathlib import Path

ROOT = Path.cwd()
SKIP_DIRS = {'.git', '.venv', 'venv', '__pycache__', 'node_modules'}
DB_SUFFIXES = {'.db', '.sqlite', '.sqlite3'}


def find_databases():
    result = []
    for path in ROOT.rglob('*'):
        if not path.is_file() or path.suffix.lower() not in DB_SUFFIXES:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        result.append(path)
    return sorted(result)


def qident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def get_tables(conn):
    return conn.execute(
        "SELECT name, sql FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    ).fetchall()


def get_indexes(conn, table):
    rows = conn.execute(f'PRAGMA index_list({qident(table)})').fetchall()
    output = []
    for row in rows:
        index_name = row[1]
        columns = conn.execute(
            f'PRAGMA index_info({qident(index_name)})'
        ).fetchall()
        output.append((index_name, bool(row[2]), [c[2] for c in columns]))
    return output


def latest_column(columns):
    candidates = [
        'timestamp', 'collected_at', 'created_at', 'updated_at',
        'source_timestamp', 'evaluated_at', 'event_time', 'time'
    ]
    names = {c[1].lower(): c[1] for c in columns}
    for candidate in candidates:
        if candidate in names:
            return names[candidate]
    return None


def sample_rows(conn, table, columns, limit=3):
    if not columns:
        return []
    order_col = latest_column(columns)
    sql = f'SELECT * FROM {qident(table)}'
    if order_col:
        sql += f' ORDER BY {qident(order_col)} DESC'
    sql += f' LIMIT {int(limit)}'
    return conn.execute(sql).fetchall()


def classify_table(table, columns):
    names = {c[1].lower() for c in columns}
    findings = []
    if table.lower() == 'process_data':
        findings.append('V1_LEGACY_PROCESS_DATA')
    if 'tag_id' in names:
        findings.append('TAG_CENTRIC')
    if 'equipment_id' in names:
        findings.append('HAS_EQUIPMENT_ID')
    if 'batch_id' in names:
        findings.append('HAS_BATCH_ID')
    quality_fields = {
        'quality_status', 'opcua_quality', 'freshness',
        'quality_profile', 'status_code', 'age_seconds'
    }
    present = sorted(quality_fields & names)
    if present:
        findings.append('QUALITY_FIELDS=' + ','.join(present))
    return findings


def audit_database(path: Path):
    print('\n' + '=' * 78)
    print('DATABASE =', path)
    print('SIZE_BYTES =', path.stat().st_size)
    uri = path.resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        tables = get_tables(conn)
        print('TABLE_COUNT =', len(tables))
        if not tables:
            print('NO_USER_TABLES')
            return

        for table_name, ddl in tables:
            print('\n' + '-' * 78)
            print('TABLE =', table_name)
            count = conn.execute(
                f'SELECT COUNT(*) FROM {qident(table_name)}'
            ).fetchone()[0]
            print('ROW_COUNT =', count)

            columns = conn.execute(
                f'PRAGMA table_info({qident(table_name)})'
            ).fetchall()
            print('COLUMNS =', len(columns))
            for col in columns:
                print(
                    f"  {col[1]} | TYPE={col[2] or 'UNDECLARED'} | "
                    f"NOT_NULL={bool(col[3])} | DEFAULT={col[4]} | PK={col[5]}"
                )

            findings = classify_table(table_name, columns)
            print('CLASSIFICATION =', findings or ['UNCLASSIFIED'])

            print('INDEXES:')
            indexes = get_indexes(conn, table_name)
            if not indexes:
                print('  NONE')
            for name, unique, cols in indexes:
                print(f'  {name} | UNIQUE={unique} | COLUMNS={cols}')

            last_col = latest_column(columns)
            if last_col and count:
                latest = conn.execute(
                    f'SELECT MAX({qident(last_col)}) FROM {qident(table_name)}'
                ).fetchone()[0]
                print(f'LATEST[{last_col}] =', latest)

            print('DDL:')
            print(ddl or '  NONE')

            print('SAMPLE_ROWS:')
            rows = sample_rows(conn, table_name, columns)
            if not rows:
                print('  NONE')
            for row in rows:
                values = dict(row)
                print(' ', values)
    finally:
        conn.close()


def main():
    print('=== Factory AX Lab V2 SQLite RTDB Storage Audit ===')
    print('ROOT =', ROOT)
    print('MODE = READ_ONLY')

    databases = find_databases()
    print('DATABASE_COUNT =', len(databases))

    if not databases:
        print('NO_SQLITE_DATABASE_FILES_FOUND')
        return

    for database in databases:
        try:
            audit_database(database)
        except sqlite3.DatabaseError as error:
            print('\nDATABASE_ERROR =', database, '|', error)

    print('\n' + '=' * 78)
    print('AUDIT_COMPLETE = True')
    print('NO_DATABASE_CHANGES = True')


if __name__ == '__main__':
    main()
