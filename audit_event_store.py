import json
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path.cwd()
SKIP_DIRS = {'.git', '.venv', 'venv', '__pycache__', 'node_modules'}
EVENT_HINTS = ('event', 'events', 'incident', 'incidents')


def skipped(path: Path) -> bool:
    return any(part in SKIP_DIRS for part in path.parts)


def discover_files():
    jsonl = []
    sqlite = []
    for path in ROOT.rglob('*'):
        if not path.is_file() or skipped(path):
            continue
        lower = str(path).lower()
        if path.suffix.lower() in {'.jsonl', '.ndjson'} and any(h in lower for h in EVENT_HINTS):
            jsonl.append(path)
        elif path.suffix.lower() in {'.db', '.sqlite', '.sqlite3'} and any(h in lower for h in EVENT_HINTS):
            sqlite.append(path)
    return sorted(jsonl), sorted(sqlite)


def event_type(event):
    for key in ('event_type', 'type', 'name'):
        value = event.get(key)
        if value is not None:
            return str(value)
    return 'UNKNOWN'


def timestamp(event):
    for key in ('timestamp', 'occurred_at', 'created_at', 'event_time', 'observed_at'):
        value = event.get(key)
        if value is not None:
            return str(value)
    return None


def audit_jsonl(path: Path):
    print('\n' + '=' * 78)
    print('EVENT_FILE =', path)
    print('FORMAT = JSONL')
    print('SIZE_BYTES =', path.stat().st_size)

    counts = Counter()
    severities = Counter()
    categories = Counter()
    keys = Counter()
    batch_events = 0
    equipment_events = 0
    correlation_events = 0
    parse_errors = []
    recent = []
    earliest = None
    latest = None
    duplicate_fingerprints = Counter()
    phase_transition_candidates = []
    data_quality_candidates = []

    with path.open('r', encoding='utf-8', errors='replace') as file:
        for line_number, line in enumerate(file, 1):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as error:
                parse_errors.append((line_number, str(error)))
                continue
            if not isinstance(event, dict):
                continue

            etype = event_type(event)
            counts[etype] += 1
            for key in event:
                keys[key] += 1

            if event.get('severity') is not None:
                severities[str(event['severity'])] += 1
            if event.get('event_category') is not None:
                categories[str(event['event_category'])] += 1
            elif event.get('category') is not None:
                categories[str(event['category'])] += 1

            if event.get('batch_id') is not None:
                batch_events += 1
            if event.get('equipment_id') is not None:
                equipment_events += 1
            if event.get('correlation_id') is not None:
                correlation_events += 1

            ts = timestamp(event)
            if ts is not None:
                earliest = ts if earliest is None or ts < earliest else earliest
                latest = ts if latest is None or ts > latest else latest

            payload = event.get('payload') if isinstance(event.get('payload'), dict) else {}
            combined = ' '.join([
                etype,
                str(event.get('message', '')),
                str(payload.get('previous_state', '')),
                str(payload.get('current_state', '')),
                str(payload.get('operating_phase', '')),
            ]).upper()
            if 'RAMP' in combined or 'STABLE' in combined or 'OPERATING_PHASE' in combined:
                phase_transition_candidates.append(event)
            if 'QUALITY' in combined or 'STALE' in combined:
                data_quality_candidates.append(event)

            fingerprint = (
                ts,
                etype,
                event.get('batch_id'),
                event.get('equipment_id'),
                event.get('message'),
                json.dumps(payload, sort_keys=True, ensure_ascii=False),
            )
            duplicate_fingerprints[fingerprint] += 1
            recent.append(event)
            if len(recent) > 5:
                recent.pop(0)

    duplicates = sum(count - 1 for count in duplicate_fingerprints.values() if count > 1)
    total = sum(counts.values())

    print('EVENT_COUNT =', total)
    print('PARSE_ERRORS =', len(parse_errors))
    print('EARLIEST_EVENT =', earliest)
    print('LATEST_EVENT =', latest)
    print('BATCH_ID_EVENTS =', batch_events)
    print('EQUIPMENT_ID_EVENTS =', equipment_events)
    print('CORRELATION_ID_EVENTS =', correlation_events)
    print('EXACT_DUPLICATE_EVENTS =', duplicates)

    print('TOP_LEVEL_KEYS:')
    for key, count in keys.most_common():
        print(f'  {key} = {count}')

    print('EVENT_TYPES:')
    for name, count in counts.most_common():
        print(f'  {name} = {count}')

    print('CATEGORIES:')
    if not categories:
        print('  NONE')
    for name, count in categories.most_common():
        print(f'  {name} = {count}')

    print('SEVERITIES:')
    if not severities:
        print('  NONE')
    for name, count in severities.most_common():
        print(f'  {name} = {count}')

    print('PHASE_TRANSITION_CANDIDATES =', len(phase_transition_candidates))
    for event in phase_transition_candidates[-5:]:
        print(' ', event)

    print('DATA_QUALITY_CANDIDATES =', len(data_quality_candidates))
    for event in data_quality_candidates[-5:]:
        print(' ', event)

    print('RECENT_EVENTS:')
    for event in recent:
        print(' ', event)


def qident(name):
    return '"' + name.replace('"', '""') + '"'


def audit_event_sqlite(path: Path):
    print('\n' + '=' * 78)
    print('EVENT_DB =', path)
    print('FORMAT = SQLITE')
    uri = path.resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        print('TABLE_COUNT =', len(tables))
        for name, ddl in tables:
            count = conn.execute(f'SELECT COUNT(*) FROM {qident(name)}').fetchone()[0]
            columns = conn.execute(f'PRAGMA table_info({qident(name)})').fetchall()
            print('\nTABLE =', name)
            print('ROW_COUNT =', count)
            print('COLUMNS:')
            for col in columns:
                print(f'  {col[1]} | TYPE={col[2]} | PK={col[5]}')
            print('DDL:')
            print(ddl)
    finally:
        conn.close()


def main():
    print('=== Factory AX Lab V2 Event Store Audit ===')
    print('ROOT =', ROOT)
    print('MODE = READ_ONLY')

    jsonl_files, sqlite_files = discover_files()
    print('JSONL_EVENT_FILES =', len(jsonl_files))
    for path in jsonl_files:
        print(' ', path)
    print('SQLITE_EVENT_FILES =', len(sqlite_files))
    for path in sqlite_files:
        print(' ', path)

    if not jsonl_files and not sqlite_files:
        print('NO_EVENT_STORE_FILES_DISCOVERED = True')
        print('Search hints =', EVENT_HINTS)
        return

    for path in jsonl_files:
        audit_jsonl(path)
    for path in sqlite_files:
        audit_event_sqlite(path)

    print('\n' + '=' * 78)
    print('AUDIT_COMPLETE = True')
    print('NO_EVENT_STORE_CHANGES = True')


if __name__ == '__main__':
    main()
