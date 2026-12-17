"""Engine contract tests with an in-memory repository double; no live factory access."""
import copy
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.workflow_engine import WorkflowEngine
from activities.observation import ObservationPorts

EVENT={'event_id':'evt-101','event_type':'equipment.phase.changed','equipment_id':'EQ-101','current_phase':'RAMPING'}
ACTIVITIES=['ValidateTrigger','ResolveEquipment','ReadAASState','EvaluateObservation','PersistResult']
class FakeRepository:
    def __init__(self):
        self.instance={'workflow_instance_id':'w1','execution_status':'PENDING','trigger_event_id':'evt-101','trigger_event_type':'equipment.phase.changed','equipment_id':'EQ-101'}
        self.entries=[{'step_id':str(i),'activity_type':name,'execution_status':'PENDING','result_json':None} for i,name in enumerate(ACTIVITIES)]
        self.attempts=[]
        self.gen=0
    def get(self,iid):return dict(self.instance)
    def steps(self,iid):return copy.deepcopy(self.entries)
    def claim(self,iid,owner,lease):
        assert self.instance['execution_status'] in ('PENDING','WAITING_RETRY')
        self.gen+=1;self.instance['execution_status']='RUNNING';return self.gen
    def renew(self,*args):pass
    def start_step(self,iid,sid,owner,generation,max_attempts):
        s=next(x for x in self.entries if x['step_id']==sid)
        assert s['execution_status'] in ('PENDING','WAITING_RETRY')
        s['execution_status']='RUNNING';aid=f'attempt-{len(self.attempts)+1}';self.attempts.append(aid);return aid
    def finish_step(self,iid,sid,aid,owner,generation,result=None,observation=None,error_code=None,retryable=False,retry_seconds=5):
        s=next(x for x in self.entries if x['step_id']==sid)
        if error_code:
            s['execution_status']='WAITING_RETRY' if retryable else 'FAILED'
            self.instance['execution_status']=s['execution_status'];return s['execution_status']
        s['execution_status']='SUCCEEDED';s['result_json']=json.dumps(result)
        if all(x['execution_status']=='SUCCEEDED' for x in self.entries):
            assert observation in ('MATCHED','ADVANCED','INDETERMINATE')
            self.instance['execution_status']='COMPLETED'
        return 'SUCCEEDED'
    def recover_expired(self,limit):return []
    def due(self,limit):return []

def ports(phase='RAMPING',event_id='evt-101', proof=None):
    return ObservationPorts(lambda eid:{'equipment_id':eid},lambda eid:{'status':'OK','current_phase':phase,'phase_event_id':event_id},proof)

def test_complete_and_no_reexecution():
    repo=FakeRepository();engine=WorkflowEngine(repo,ports())
    out=engine.run_one('w1',EVENT)
    assert (out.status,out.steps_executed)==('COMPLETED',5)
    assert json.loads(repo.entries[-1]['result_json'])['observation']=='MATCHED'
    assert engine.run_one('w1',EVENT).steps_executed==0

def test_advanced_requires_proof():
    repo=FakeRepository();out=WorkflowEngine(repo,ports('STABLE','evt-later')).run_one('w1',EVENT)
    assert out.status=='COMPLETED'
    assert json.loads(repo.entries[-1]['result_json'])['observation']=='INDETERMINATE'
    repo=FakeRepository();WorkflowEngine(repo,ports('STABLE','evt-later',lambda *args:True)).run_one('w1',EVENT)
    assert json.loads(repo.entries[-1]['result_json'])['observation']=='ADVANCED'

def test_retry_preserves_completed_steps():
    repo=FakeRepository();calls={'count':0}
    def read(eid):
        calls['count']+=1
        if calls['count']==1:raise ConnectionError('temporary')
        return {'status':'OK','current_phase':'RAMPING','phase_event_id':'evt-101'}
    engine=WorkflowEngine(repo,ObservationPorts(lambda eid:{'id':eid},read))
    first=engine.run_one('w1',EVENT)
    assert first.status=='WAITING_RETRY' and first.steps_executed==3
    second=engine.run_one('w1',EVENT)
    assert second.status=='COMPLETED' and second.steps_executed==3
    assert len(repo.attempts)==6

def test_event_identity_rejected_before_claim():
    repo=FakeRepository()
    try:WorkflowEngine(repo,ports()).run_one('w1',{**EVENT,'event_id':'wrong'})
    except ValueError:pass
    else:raise AssertionError('expected identity error')
    assert repo.gen==0

def test_unknown_activity_fails_closed():
    repo=FakeRepository();repo.entries[0]['activity_type']='Unexpected'
    out=WorkflowEngine(repo,ports()).run_one('w1',EVENT)
    assert out.status=='FAILED' and out.detail=='UNKNOWN_ACTIVITY'
