"""Factory AX Lab V2 dashboard read-only API, v0.1."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, HTTPException, Query

PROJECT_ROOT = Path(os.environ.get("FACTORY_AX_ROOT", str(Path(__file__).resolve().parents[2]))).resolve()
REGISTRY_PATH = PROJECT_ROOT / "config" / "plant_registry.json"
RTDB_PATH = PROJECT_ROOT / "rtdb" / "factory_rtdb_v2.db"
EVENTS_PATH = PROJECT_ROOT / "data" / "equipment_phase_events.db"

app = FastAPI(title="Factory AX Lab V2 - Dashboard Read-only API", version="0.1.0")


def registry() -> dict[str, Any]:
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(503, f"Plant Registry unavailable: {type(exc).__name__}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("tags"), list):
        raise HTTPException(503, "Plant Registry must contain a tags array")
    return data


def entries(data: dict[str, Any], *keys: str) -> list[dict[str, Any]]:
    for key in keys:
        value = data.get(key)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
        if isinstance(value, dict):
            return [dict(v, **({"id": k} if "id" not in v else {})) for k, v in value.items() if isinstance(v, dict)]
    return []


def tag_equipment(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Fallback identity inventory, not proof of full equipment registry coverage."""
    seen: dict[str, dict[str, Any]] = {}
    for t in data["tags"]:
        if not isinstance(t, dict):
            continue
        eid = t.get("equipment_id")
        if isinstance(eid, str) and eid:
            seen.setdefault(eid, {"equipment_id": eid, "process_id": t.get("process_id"), "plc_id": t.get("plc_id")})
    return sorted(seen.values(), key=lambda x: x["equipment_id"])


def inventory(data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    equipment = entries(data, "equipment", "equipments", "assets")
    processes = entries(data, "processes")
    if equipment:
        normalized = []
        for e in equipment:
            x = dict(e)
            x.setdefault("equipment_id", e.get("id"))
            normalized.append(x)
        equipment = normalized
        source = "registry_equipment"
    else:
        equipment = tag_equipment(data)
        source = "tag_derived_partial"
    if not processes:
        pids = sorted({t.get("process_id") for t in data["tags"] if isinstance(t, dict) and t.get("process_id")})
        processes = [{"process_id": p} for p in pids]
    return processes, equipment, source


@contextmanager
def ro_db(path: Path) -> Iterator[sqlite3.Connection]:
    if not path.is_file():
        raise HTTPException(503, f"Database unavailable: {path.name}")
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 2000")
    except sqlite3.Error as exc:
        raise HTTPException(503, f"Database unavailable: {path.name}: {type(exc).__name__}") from exc
    try:
        yield conn
    except sqlite3.Error as exc:
        raise HTTPException(503, f"Database read failed: {path.name}: {type(exc).__name__}") from exc
    finally:
        conn.close()


def records(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"service": "dashboard-api", "mode": "read_only", "registry_exists": REGISTRY_PATH.is_file(), "rtdb_exists": RTDB_PATH.is_file(), "eventstore_exists": EVENTS_PATH.is_file(), "checked_at": datetime.now(timezone.utc).isoformat()}


@app.get("/api/factory/overview")
def overview() -> dict[str, Any]:
    data = registry()
    processes, equipment, source = inventory(data)
    tags = [t for t in data["tags"] if isinstance(t, dict)]
    return {"plant_id": data.get("plant_id"), "counts": {"processes": len(processes), "equipment": len(equipment), "tags": len(tags), "plcs": len({t.get("plc_id") for t in tags if t.get("plc_id")})}, "equipment_inventory_source": source, "processes": processes, "operating_summary": None, "operating_summary_status": "not_connected_to_aas", "read_only": True}


@app.get("/api/equipment")
def equipment_list(process_id: str | None = None) -> dict[str, Any]:
    _, equipment, source = inventory(registry())
    if process_id:
        equipment = [e for e in equipment if e.get("process_id") == process_id]
    return {"count": len(equipment), "inventory_source": source, "items": [{**e, "current_phase": None, "phase_status": "not_connected_to_aas"} for e in equipment]}


@app.get("/api/telemetry/latest")
def telemetry_latest(equipment_id: str | None = None, tag_id: str | None = None, limit: int = Query(70, ge=1, le=500)) -> dict[str, Any]:
    conditions = []
    params: list[Any] = []
    if equipment_id:
        conditions.append("equipment_id = ?")
        params.append(equipment_id)
    if tag_id:
        conditions.append("tag_id = ?")
        params.append(tag_id)
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    # Rank each tag by collection time and id; avoid a full-table transfer to Python.
    sql = f"""
        SELECT observation_id, plant_id, batch_id, tag_id, plc_id, process_id,
               equipment_id, measurement_type, value_numeric, value_text,
               source_timestamp, collected_at, opcua_good, status_code_value,
               quality_status, telemetry_schema_version
        FROM (
          SELECT *, ROW_NUMBER() OVER (
            PARTITION BY plant_id, tag_id ORDER BY collected_at DESC, id DESC
          ) AS rn
          FROM tag_telemetry_v21 {where}
        ) WHERE rn = 1
        ORDER BY tag_id LIMIT ?
    """
    params.append(limit)
    with ro_db(RTDB_PATH) as conn:
        items = records(conn.execute(sql, params).fetchall())
    return {"count": len(items), "items": items, "latest_by": "collected_at_then_id", "source": "sqlite_rtdb_v21"}


@app.get("/api/events/recent")
def recent_events(equipment_id: str | None = None, limit: int = Query(30, ge=1, le=200)) -> dict[str, Any]:
    where = "WHERE equipment_id = ?" if equipment_id else ""
    params: list[Any] = [equipment_id] if equipment_id else []
    params.append(limit)
    sql = f"""SELECT event_id, event_type, event_version, plant_id, process_id,
                     equipment_id, occurred_at, observed_at, committed_at, batch_id, event_json
              FROM equipment_phase_events {where}
              ORDER BY committed_at DESC, rowid DESC LIMIT ?"""
    with ro_db(EVENTS_PATH) as conn:
        items = records(conn.execute(sql, params).fetchall())
    for item in items:
        raw = item.pop("event_json")
        try:
            item["event"] = json.loads(raw) if raw else None
        except (TypeError, json.JSONDecodeError):
            item["event"] = None
            item["event_parse_error"] = True
    return {"count": len(items), "items": items, "source": "sqlite_eventstore"}
