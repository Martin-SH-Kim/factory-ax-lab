"""Factory AX Lab V2 durable workflow repository, schema v1. No external effects."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

class ContractError(Exception): pass
class ConflictError(ContractError): pass
class StaleOwnerError(ConflictError): pass

STATES={'PENDING','RUNNING','WAITING_RETRY','COMPLETED','FAILED','BLOCKED'}
TRANSITIONS={'PENDING':{'RUNNING'},'RUNNING':{'COMPLETED','WAITING_RETRY','FAILED','BLOCKED'},'WAITING_RETRY':{'RUNNING','FAILED'},'BLOCKED':{'PENDING'},'COMPLETED':set(),'FAILED':set()}

def now(): return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')
def later(seconds): return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat(timespec='microseconds').replace('+00:00','Z')
def obj(row): return dict(row) if row is not None else None
def canonical(value): return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))

class WorkflowRepository:
    def __init__(self,path: str|Path, schema_path: str|Path|None=None):
        self.path=Path(path)
        self.schema_path=Path(schema_path) if schema_path else Path(__file__).with_name('schema_v1.sql')
    def connect(self):
        c=sqlite3.connect(self.path,timeout=5,isolation_level=None)
        c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA busy_timeout=5000')
        c.execute('PRAGMA synchronous=FULL')
        return c
    def initialize(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as c:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            existing=c.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
            if version==1:
                if existing!=5: raise ContractError('Incomplete schema v1')
                return
            if version!=0 or existing: raise ContractError('Refusing to initialize existing or unsupported database')
            c.executescript(self.schema_path.read_text(encoding='utf-8'))
            if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ContractError('Integrity check failed')
    @contextmanager
    def tx(self):
        c=self.connect()
        try:
            if c.execute('PRAGMA user_version').fetchone()[0]!=1: raise ContractError('Schema v1 required')
            c.execute('BEGIN IMMEDIATE')
            yield c
            c.execute('COMMIT')
        except BaseException:
            if c.in_transaction: c.execute('ROLLBACK')
            raise
        finally:c.close()
    def get(self,iid):
        with closing(self.connect()) as c:return obj(c.execute('SELECT * FROM workflow_instances WHERE workflow_instance_id=?',(iid,)).fetchone())
    def steps(self,iid):
        with closing(self.connect()) as c:return [dict(x) for x in c.execute('SELECT * FROM workflow_steps WHERE workflow_instance_id=? ORDER BY step_order',(iid,))]
    def attempts(self,iid,step):
        with closing(self.connect()) as c:return [dict(x) for x in c.execute('SELECT * FROM workflow_attempts WHERE workflow_instance_id=? AND step_id=? ORDER BY attempt_number',(iid,step))]
    def transitions(self,iid):
        with closing(self.connect()) as c:return [dict(x) for x in c.execute('SELECT * FROM workflow_transitions WHERE workflow_instance_id=? ORDER BY state_version',(iid,))]
    def register_definition(self,workflow_id,version,definition,enabled=True):
        if not isinstance(definition,dict) or not isinstance(definition.get('steps'),list) or not definition['steps']: raise ContractError('Nonempty steps required')
        steps=definition['steps']
        if any(not isinstance(x,dict) or not x.get('step_id') or not x.get('activity_type') for x in steps):raise ContractError('Invalid step')
        if len({x['step_id'] for x in steps})!=len(steps):raise ContractError('Duplicate step')
        payload=canonical(definition);digest=hashlib.sha256(payload.encode()).hexdigest()
        with self.tx() as c:
            old=c.execute('SELECT definition_hash FROM workflow_definitions WHERE workflow_id=? AND workflow_version=?',(workflow_id,version)).fetchone()
            if old:
                if old['definition_hash']!=digest:raise ConflictError('Definition version collision')
                return 'ALREADY_REGISTERED'
            c.execute('INSERT INTO workflow_definitions(workflow_id,workflow_version,definition_json,definition_hash,enabled,created_at) VALUES(?,?,?,?,?,?)',(workflow_id,version,payload,digest,int(enabled),now()))
            return 'REGISTERED'
    def accept(self,workflow_id,version,event_id,event_type,event_hash,equipment_id):
        if not all(isinstance(x,str) and x for x in (workflow_id,version,event_id,event_type,event_hash,equipment_id)):raise ContractError('Missing identity')
        with self.tx() as c:
            d=c.execute('SELECT * FROM workflow_definitions WHERE workflow_id=? AND workflow_version=?',(workflow_id,version)).fetchone()
            if not d:raise ContractError('Definition not found')
            old=c.execute('SELECT * FROM workflow_instances WHERE trigger_event_id=? AND workflow_id=? AND workflow_version=?',(event_id,workflow_id,version)).fetchone()
            if old:
                if (old['trigger_content_hash'],old['trigger_event_type'],old['equipment_id'])!=(event_hash,event_type,equipment_id):raise ConflictError('Trigger content conflict')
                return 'ALREADY_ACCEPTED',old['workflow_instance_id']
            if not d['enabled']:raise ContractError('Definition disabled')
            definition=json.loads(d['definition_json'])
            if definition.get('trigger_event_type')!=event_type:raise ContractError('Trigger type mismatch')
            iid=str(uuid.uuid4());t=now()
            c.execute('INSERT INTO workflow_instances(workflow_instance_id,workflow_id,workflow_version,trigger_event_id,trigger_event_type,trigger_content_hash,equipment_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(iid,workflow_id,version,event_id,event_type,event_hash,equipment_id,t,t))
            for index,step in enumerate(definition['steps'],1):
                c.execute('INSERT INTO workflow_steps(workflow_instance_id,step_id,step_order,activity_type,updated_at) VALUES(?,?,?,?,?)',(iid,step['step_id'],index,step['activity_type'],t))
            self._audit(c,iid,None,'PENDING','ACCEPTED',0,0,t)
            return 'ACCEPTED',iid
    def _audit(self,c,iid,old,new,reason,generation,version,t):
        c.execute('INSERT INTO workflow_transitions VALUES(?,?,?,?,?,?,?,?)',(str(uuid.uuid4()),iid,old,new,reason,generation,version,t))
    def _owner(self,row,owner,generation):
        if row['execution_status']!='RUNNING' or row['owner_id']!=owner or row['execution_generation']!=generation or not row['lease_expires_at'] or row['lease_expires_at']<=now():raise StaleOwnerError('Owner/lease/generation mismatch')
    def claim(self,iid,owner,lease_seconds=30):
        if not owner or lease_seconds<=0:raise ContractError('Invalid lease')
        with self.tx() as c:
            r=c.execute('SELECT * FROM workflow_instances WHERE workflow_instance_id=?',(iid,)).fetchone()
            if not r:raise ContractError('Unknown instance')
            if r['execution_status'] not in ('PENDING','WAITING_RETRY'):raise ConflictError('Not claimable')
            if r['execution_status']=='WAITING_RETRY' and r['next_retry_at']>now():raise ConflictError('Retry not due')
            gen=r['execution_generation']+1;v=r['state_version']+1;t=now()
            c.execute("UPDATE workflow_instances SET execution_status='RUNNING',owner_id=?,lease_expires_at=?,execution_generation=?,state_version=?,started_at=COALESCE(started_at,?),updated_at=?,next_retry_at=NULL WHERE workflow_instance_id=?",(owner,later(lease_seconds),gen,v,t,t,iid))
            self._audit(c,iid,r['execution_status'],'RUNNING','CLAIMED',gen,v,t)
            return gen
    def renew(self,iid,owner,generation,lease_seconds=30):
        if lease_seconds<=0:raise ContractError('Invalid lease')
        with self.tx() as c:
            r=c.execute('SELECT * FROM workflow_instances WHERE workflow_instance_id=?',(iid,)).fetchone()
            if not r:raise ContractError('Unknown instance')
            self._owner(r,owner,generation)
            c.execute('UPDATE workflow_instances SET lease_expires_at=?,updated_at=? WHERE workflow_instance_id=?',(later(lease_seconds),now(),iid))
    def start_step(self,iid,step_id,owner,generation,max_attempts=3):
        with self.tx() as c:
            r=c.execute('SELECT * FROM workflow_instances WHERE workflow_instance_id=?',(iid,)).fetchone()
            if not r:raise ContractError('Unknown instance')
            self._owner(r,owner,generation)
            s=c.execute('SELECT * FROM workflow_steps WHERE workflow_instance_id=? AND step_id=?',(iid,step_id)).fetchone()
            if not s or s['execution_status'] not in ('PENDING','WAITING_RETRY'):raise ConflictError('Step not startable')
            if s['execution_status']=='WAITING_RETRY' and s['next_retry_at']>now():raise ConflictError('Step retry not due')
            if s['attempt_count']>=max_attempts:raise ConflictError('Attempt limit reached')
            previous=c.execute("SELECT count(*) FROM workflow_steps WHERE workflow_instance_id=? AND step_order<? AND execution_status<>'SUCCEEDED'",(iid,s['step_order'])).fetchone()[0]
            if previous:raise ConflictError('Preceding step not completed')
            attempt=s['attempt_count']+1;t=now();aid=str(uuid.uuid4())
            c.execute("UPDATE workflow_steps SET execution_status='RUNNING',attempt_count=?,started_at=COALESCE(started_at,?),next_retry_at=NULL,updated_at=? WHERE workflow_instance_id=? AND step_id=?",(attempt,t,t,iid,step_id))
            c.execute('INSERT INTO workflow_attempts(attempt_id,workflow_instance_id,step_id,attempt_number,execution_generation,execution_status,started_at) VALUES(?,?,?,?,?,?,?)',(aid,iid,step_id,attempt,generation,'RUNNING',t))
            c.execute('UPDATE workflow_instances SET current_step_id=?,updated_at=? WHERE workflow_instance_id=?',(step_id,t,iid))
            return aid
    def finish_step(self,iid,step_id,attempt_id,owner,generation,result=None,error_code=None,retryable=False,retry_seconds=5,observation=None):
        with self.tx() as c:
            r=c.execute('SELECT * FROM workflow_instances WHERE workflow_instance_id=?',(iid,)).fetchone()
            if not r:raise ContractError('Unknown instance')
            self._owner(r,owner,generation)
            s=c.execute('SELECT * FROM workflow_steps WHERE workflow_instance_id=? AND step_id=?',(iid,step_id)).fetchone()
            a=c.execute('SELECT * FROM workflow_attempts WHERE attempt_id=? AND workflow_instance_id=? AND step_id=?',(attempt_id,iid,step_id)).fetchone()
            if not s or not a or s['execution_status']!='RUNNING' or a['execution_status']!='RUNNING' or a['execution_generation']!=generation:raise ConflictError('Attempt mismatch')
            t=now();success=error_code is None
            if success and result is None:raise ContractError('Successful step requires result')
            if success:
                payload=canonical(result)
                c.execute("UPDATE workflow_attempts SET execution_status='SUCCEEDED',completed_at=?,result_json=? WHERE attempt_id=?",(t,payload,attempt_id))
                c.execute("UPDATE workflow_steps SET execution_status='SUCCEEDED',completed_at=?,result_json=?,updated_at=? WHERE workflow_instance_id=? AND step_id=?",(t,payload,t,iid,step_id))
                pending=c.execute("SELECT count(*) FROM workflow_steps WHERE workflow_instance_id=? AND execution_status<>'SUCCEEDED'",(iid,)).fetchone()[0]
                if pending==0:
                    if observation not in ('MATCHED','ADVANCED','INDETERMINATE'):raise ContractError('Final step requires observation')
                    self._move(c,r,'COMPLETED','ALL_STEPS_SUCCEEDED',t,observation=observation)
                else:c.execute('UPDATE workflow_instances SET updated_at=? WHERE workflow_instance_id=?',(t,iid))
                return 'SUCCEEDED'
            c.execute("UPDATE workflow_attempts SET execution_status='FAILED',completed_at=?,error_code=?,retryable=? WHERE attempt_id=?",(t,error_code,int(retryable),attempt_id))
            if retryable and s['attempt_count']<3:
                due=later(retry_seconds)
                c.execute("UPDATE workflow_steps SET execution_status='WAITING_RETRY',next_retry_at=?,last_error_code=?,updated_at=? WHERE workflow_instance_id=? AND step_id=?",(due,error_code,t,iid,step_id))
                self._move(c,r,'WAITING_RETRY',error_code,t,due=due,error=error_code)
                return 'WAITING_RETRY'
            c.execute("UPDATE workflow_steps SET execution_status='FAILED',completed_at=?,last_error_code=?,updated_at=? WHERE workflow_instance_id=? AND step_id=?",(t,error_code,t,iid,step_id))
            self._move(c,r,'FAILED',error_code,t,error=error_code)
            return 'FAILED'
    def _move(self,c,r,target,reason,t,due=None,error=None,observation=None):
        old=r['execution_status']
        if target not in TRANSITIONS[old]:raise ContractError('Illegal transition')
        v=r['state_version']+1
        c.execute('UPDATE workflow_instances SET execution_status=?,state_version=?,owner_id=NULL,lease_expires_at=NULL,next_retry_at=?,last_error_code=?,observation_result=COALESCE(?,observation_result),completed_at=CASE WHEN ? IN (\'COMPLETED\',\'FAILED\') THEN ? ELSE completed_at END,updated_at=? WHERE workflow_instance_id=?',(target,v,due,error,observation,target,t,t,r['workflow_instance_id']))
        self._audit(c,r['workflow_instance_id'],old,target,reason,r['execution_generation'],v,t)
    def recover_expired(self,limit=100):
        if limit<1:raise ContractError('Invalid limit')
        with self.tx() as c:
            expired=c.execute("SELECT * FROM workflow_instances WHERE execution_status='RUNNING' AND lease_expires_at<=? ORDER BY lease_expires_at LIMIT ?",(now(),limit)).fetchall()
            recovered=[]
            for r in expired:
                t=now();iid=r['workflow_instance_id'];gen=r['execution_generation']+1;v=r['state_version']+1
                c.execute("UPDATE workflow_attempts SET execution_status='INTERRUPTED',completed_at=?,error_code='OWNER_EXPIRED',retryable=1 WHERE workflow_instance_id=? AND execution_status='RUNNING'",(t,iid))
                exhausted=c.execute("SELECT count(*) FROM workflow_steps WHERE workflow_instance_id=? AND execution_status='RUNNING' AND attempt_count>=3",(iid,)).fetchone()[0]>0
                target='FAILED' if exhausted else 'WAITING_RETRY'
                c.execute("UPDATE workflow_steps SET execution_status=?,next_retry_at=?,completed_at=CASE WHEN ?='FAILED' THEN ? ELSE completed_at END,last_error_code='OWNER_EXPIRED',updated_at=? WHERE workflow_instance_id=? AND execution_status='RUNNING'",('FAILED' if exhausted else 'WAITING_RETRY',None if exhausted else t,target,t,t,iid))
                c.execute("UPDATE workflow_instances SET execution_status=?,owner_id=NULL,lease_expires_at=NULL,execution_generation=?,state_version=?,next_retry_at=?,completed_at=CASE WHEN ?='FAILED' THEN ? ELSE completed_at END,last_error_code='OWNER_EXPIRED',updated_at=? WHERE workflow_instance_id=?",(target,gen,v,None if exhausted else t,target,t,t,iid))
                self._audit(c,iid,'RUNNING',target,'OWNER_EXPIRED',gen,v,t)
                recovered.append(iid)
            return recovered
    def due(self,limit=100):
        with closing(self.connect()) as c:return [dict(r) for r in c.execute("SELECT * FROM workflow_instances WHERE execution_status='PENDING' OR (execution_status='WAITING_RETRY' AND next_retry_at<=?) ORDER BY created_at LIMIT ?",(now(),limit))]
