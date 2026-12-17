"""InfluxDB 3 read-only historian queries. No credentials in API responses."""
from __future__ import annotations
import json
import os
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

RANGES = {'1h': 3600, '6h': 21600, '24h': 86400, '7d': 604800}

class HistorianError(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


def config():
    host = os.getenv('INFLUX_HOST') or 'http://127.0.0.1:8181'
    db = os.getenv('INFLUX_DATABASE_V2')
    token = os.getenv('INFLUXDB3_AUTH_TOKEN')
    if not db or not token:
        raise HistorianError('NOT_CONFIGURED', 'Set INFLUX_DATABASE_V2 and INFLUXDB3_AUTH_TOKEN in the Backend process environment')
    return host.rstrip('/'), db, token


def trend(equipment_id: str, tag_id: str, range_name: str = '1h', limit: int = 300) -> dict:
    if range_name not in RANGES or not 1 <= limit <= 500:
        raise HistorianError('INVALID_ARGUMENT', 'Invalid range or limit')
    host, db, token = config()
    # IDs are validated against Plant Registry by the FastAPI route, not accepted as arbitrary SQL.
    # This query uses literal values only after strict registry membership checks.
    if not all(c.isalnum() or c == '-' for c in equipment_id + tag_id):
        raise HistorianError('INVALID_ARGUMENT', 'Invalid identifiers')
    seconds = RANGES[range_name]
    query = (
        'SELECT time, equipment_id, tag_id, measurement_type, value_numeric, quality_status '
        'FROM tag_telemetry_v21 '
        f"WHERE equipment_id = '{equipment_id}' AND tag_id = '{tag_id}' "
        f"AND time >= now() - INTERVAL '{seconds} seconds' "
        'AND value_numeric IS NOT NULL '
        f'ORDER BY time DESC LIMIT {limit}'
    )
    payload = json.dumps({'db': db, 'q': query, 'format': 'json'}).encode('utf-8')
    req = Request(host + '/api/v3/query_sql', data=payload,
                  headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'Accept': 'application/json'}, method='POST')
    try:
        with urlopen(req, timeout=12) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise HistorianError('BAD_RESPONSE', 'Response too large')
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise HistorianError('BAD_RESPONSE', 'Expected JSON array')
        points = []
        for row in reversed(rows):
            if not isinstance(row, dict) or not isinstance(row.get('time'), str):
                raise HistorianError('BAD_RESPONSE', 'Invalid row')
            number = row.get('value_numeric')
            if not isinstance(number, (int, float)) or isinstance(number, bool):
                raise HistorianError('BAD_RESPONSE', 'Invalid numeric value')
            points.append({'time': row['time'], 'value_numeric': number, 'quality_status': row.get('quality_status')})
        return {'status': 'OK', 'source': 'influxdb3', 'equipment_id': equipment_id, 'tag_id': tag_id,
                'measurement_type': rows[0].get('measurement_type') if rows else None,
                'range': range_name, 'count': len(points), 'points': points,
                'retrieved_at': datetime.now(timezone.utc).isoformat()}
    except HTTPError as exc:
        raise HistorianError('AUTH_ERROR' if exc.code in (401, 403) else 'QUERY_ERROR', f'InfluxDB HTTP {exc.code}') from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise HistorianError('UNAVAILABLE', type(exc).__name__) from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise HistorianError('BAD_RESPONSE', 'Invalid InfluxDB JSON response') from exc
