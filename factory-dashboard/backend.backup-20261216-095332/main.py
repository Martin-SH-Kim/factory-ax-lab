"""Factory AX Lab V2 Dashboard Backend v0.3: read-only APIs."""
from __future__ import annotations
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from fastapi import FastAPI, HTTPException, Query
from aas_reader import read_all, read_phase, submodel_id
from historian_reader import trend, HistorianError

ROOT=Path(os.getenv('FACTORY_AX_ROOT') or Path(__file__).resolve().parents[2]).resolve()
REGISTRY=ROOT/'config'/'plant_registry.json'
RTDB=ROOT/'rtdb'/'factory_rtdb_v2.db'
EVENTS=ROOT/'data'/'equipment_phase_events.db'
app=FastAPI(title='Factory AX Lab V2 - Dashboard Read-only API',version='0.3.0')

def registry():
    try: d=json.loads(REGISTRY.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError) as exc: raise HTTPException(503,'Plant Registry unavailable') from exc
    if not isinstance(d,dict) or not isinstance(d.get('tags'),list): raise HTTPException(503,'Invalid Plant Registry')
    return d

def entries(d,*names):
    for n in names:
        v=d.get(n)
        if isinstance(v,list): return [x for x in v if isinstance(x,dict)]
        if isinstance(v,dict): return [dict(x,**({'id':k} if 'id' not in x else {})) for k,x in v.items() if isinstance(x,dict)]
    return []

def inventory(d):
    equipment=entries(d,'equipment','equipments','assets')
    source='registry_equipment'
    if not equipment:
        seen={}
        for t in d['tags']:
            if isinstance(t,dict) and t.get('equipment_id'):
                seen.setdefault(t['equipment_id'],{'equipment_id':t['equipment_id'],'process_id':t.get('process_id'),'plc_id':t.get('plc_id')})
        equipment=list(seen.values());source='tag_derived_partial'
    else:
        equipment=[{**e,'equipment_id':e.get('equipment_id',e.get('id'))} for e in equipment]
    processes=entries(d,'processes')
    if not processes: processes=[{'process_id':x} for x in sorted({t['process_id'] for t in d['tags'] if isinstance(t,dict) and t.get('process_id')})]
    return processes,equipment,source

@contextmanager
def ro_db(path:Path)->Iterator[sqlite3.Connection]:
    if not path.is_file(): raise HTTPException(503,f'Database unavailable: {path.name}')
    try:
        c=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
        c.row_factory=sqlite3.Row;c.execute('PRAGMA query_only = ON');c.execute('PRAGMA busy_timeout = 2000')
    except sqlite3.Error as exc: raise HTTPException(503,'Database unavailable') from exc
    try: yield c
    except sqlite3.Error as exc: raise HTTPException(503,'Database read failed') from exc
    finally: c.close()

@app.get('/api/health')
def health():
    return {'service':'dashboard-api','mode':'read_only','registry_exists':REGISTRY.is_file(),
            'rtdb_exists':RTDB.is_file(),'eventstore_exists':EVENTS.is_file(),
            'checked_at':datetime.now(timezone.utc).isoformat()}

@app.get('/api/factory/overview')
def overview():
    d=registry();processes,equipment,source=inventory(d);tags=[t for t in d['tags'] if isinstance(t,dict)]
    return {'plant_id':d.get('plant_id'),'counts':{'processes':len(processes),'equipment':len(equipment),
            'tags':len(tags),'plcs':len({t.get('plc_id') for t in tags if t.get('plc_id')})},
            'equipment_inventory_source':source,'processes':processes,'operating_summary':None,
            'operating_summary_status':'not_connected_to_aas','read_only':True}

@app.get('/api/equipment')
def equipment_list(process_id:str|None=None):
    _,items,source=inventory(registry())
    if process_id: items=[x for x in items if x.get('process_id')==process_id]
    return {'count':len(items),'inventory_source':source,
            'items':[{**x,'current_phase':None,'phase_status':'not_connected_to_aas'} for x in items]}

@app.get('/api/telemetry/latest')
def telemetry_latest(equipment_id:str|None=None,tag_id:str|None=None,limit:int=Query(70,ge=1,le=500)):
    filters=[];params=[]
    if equipment_id:filters.append('equipment_id = ?');params.append(equipment_id)
    if tag_id:filters.append('tag_id = ?');params.append(tag_id)
    where='WHERE '+' AND '.join(filters) if filters else ''
    sql=f'''SELECT observation_id,plant_id,batch_id,tag_id,plc_id,process_id,equipment_id,measurement_type,
                   value_numeric,value_text,source_timestamp,collected_at,opcua_good,status_code_value,
                   quality_status,telemetry_schema_version FROM (
                 SELECT *,ROW_NUMBER() OVER(PARTITION BY plant_id,tag_id ORDER BY collected_at DESC,id DESC) rn
                 FROM tag_telemetry_v21 {where}) WHERE rn=1 ORDER BY tag_id LIMIT ?'''
    with ro_db(RTDB) as c: items=[dict(r) for r in c.execute(sql,[*params,limit]).fetchall()]
    return {'count':len(items),'items':items,'latest_by':'collected_at_then_id','source':'sqlite_rtdb_v21'}

@app.get('/api/events/recent')
def recent_events(equipment_id:str|None=None,limit:int=Query(30,ge=1,le=200)):
    where='WHERE equipment_id = ?' if equipment_id else ''
    sql=f'''SELECT event_id,event_type,event_version,plant_id,process_id,equipment_id,occurred_at,
                   observed_at,committed_at,batch_id,event_json FROM equipment_phase_events {where}
                   ORDER BY committed_at DESC,rowid DESC LIMIT ?'''
    with ro_db(EVENTS) as c: items=[dict(r) for r in c.execute(sql,([equipment_id] if equipment_id else [])+[limit]).fetchall()]
    for x in items:
        raw=x.pop('event_json')
        try:x['event']=json.loads(raw) if raw else None
        except (TypeError,ValueError):x['event']=None;x['event_parse_error']=True
    return {'count':len(items),'items':items,'source':'sqlite_eventstore'}

def registered_ids():
    return [x['equipment_id'] for x in inventory(registry())[1] if isinstance(x.get('equipment_id'),str)]

@app.get('/api/aas/equipment/phases')
def aas_all_phases():return read_all(registered_ids())

@app.get('/api/aas/equipment/{equipment_id}/phase')
def aas_equipment_phase(equipment_id:str):
    try:submodel_id(equipment_id)
    except ValueError as exc:raise HTTPException(422,'Invalid equipment ID') from exc
    if equipment_id not in registered_ids():raise HTTPException(404,'Equipment not registered')
    return read_phase(equipment_id)

@app.get('/api/historian/trend')
def historian_trend(equipment_id:str,tag_id:str,range:str=Query('1h',pattern='^(1h|6h|24h|7d)$'),limit:int=Query(300,ge=1,le=500)):
    tags=[t for t in registry()['tags'] if isinstance(t,dict) and t.get('equipment_id')==equipment_id and t.get('tag_id')==tag_id]
    if len(tags)!=1:raise HTTPException(404,'Equipment/tag pair not registered')
    try:return trend(equipment_id,tag_id,range,limit)
    except HistorianError as exc:
        status=503 if exc.status in ('UNAVAILABLE','NOT_CONFIGURED','AUTH_ERROR') else 502
        raise HTTPException(status,{'status':exc.status,'message':str(exc)}) from exc
