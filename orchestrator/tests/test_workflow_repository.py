import sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'store'))
from workflow_repository import WorkflowRepository,ConflictError,StaleOwnerError,ContractError

DEF={'trigger_event_type':'equipment.phase.changed','steps':[{'step_id':'validate','activity_type':'ValidateTrigger'},{'step_id':'persist','activity_type':'PersistResult'}]}
@pytest.fixture
def repo(tmp_path):
 r=WorkflowRepository(tmp_path/'workflow.db');r.initialize();r.register_definition('phase','1',DEF);return r

def accept(r,event='e1'):
 return r.accept('phase','1',event,'equipment.phase.changed','hash','EQ-101')[1]

def test_schema_and_idempotence(repo):
 iid=accept(repo);assert repo.accept('phase','1','e1','equipment.phase.changed','hash','EQ-101')==('ALREADY_ACCEPTED',iid)
 assert len(repo.steps(iid))==2 and len(repo.transitions(iid))==1
 with pytest.raises(ConflictError):repo.accept('phase','1','e1','equipment.phase.changed','other','EQ-101')
 assert len(repo.steps(iid))==2

def test_definition_collision(repo):
 assert repo.register_definition('phase','1',DEF)=='ALREADY_REGISTERED'
 with pytest.raises(ConflictError):repo.register_definition('phase','1',{'trigger_event_type':'x','steps':[{'step_id':'x','activity_type':'x'}]})

def test_success_atomic(repo):
 iid=accept(repo);g=repo.claim(iid,'worker');a=repo.start_step(iid,'validate','worker',g)
 assert repo.finish_step(iid,'validate',a,'worker',g,result={'ok':True})=='SUCCEEDED'
 b=repo.start_step(iid,'persist','worker',g)
 with pytest.raises(ContractError):repo.finish_step(iid,'persist',b,'worker',g,result={'ok':True})
 assert repo.attempts(iid,'persist')[0]['execution_status']=='RUNNING'
 assert repo.finish_step(iid,'persist',b,'worker',g,result={'ok':True},observation='MATCHED')=='SUCCEEDED'
 assert repo.get(iid)['execution_status']=='COMPLETED'
 assert len(repo.transitions(iid))==3
 with pytest.raises(ConflictError):repo.claim(iid,'other')

def test_retry_and_failure(repo):
 iid=accept(repo);g=repo.claim(iid,'w');a=repo.start_step(iid,'validate','w',g)
 assert repo.finish_step(iid,'validate',a,'w',g,error_code='TEMP',retryable=True,retry_seconds=0)=='WAITING_RETRY'
 g=repo.claim(iid,'w');a=repo.start_step(iid,'validate','w',g)
 assert repo.finish_step(iid,'validate',a,'w',g,error_code='TEMP',retryable=True,retry_seconds=0)=='WAITING_RETRY'
 g=repo.claim(iid,'w');a=repo.start_step(iid,'validate','w',g)
 assert repo.finish_step(iid,'validate',a,'w',g,error_code='TEMP',retryable=True,retry_seconds=0)=='FAILED'
 assert len(repo.attempts(iid,'validate'))==3

def test_recovery_fencing(repo):
 iid=accept(repo);g=repo.claim(iid,'w',lease_seconds=30);a=repo.start_step(iid,'validate','w',g)
 with repo.tx() as c:c.execute('UPDATE workflow_instances SET lease_expires_at=? WHERE workflow_instance_id=?',('2000-01-01T00:00:00.000000Z',iid))
 assert repo.recover_expired()==[iid]
 assert repo.attempts(iid,'validate')[0]['execution_status']=='INTERRUPTED'
 with pytest.raises(StaleOwnerError):repo.finish_step(iid,'validate',a,'w',g,result={'ok':True})
 g2=repo.claim(iid,'new');assert g2>g
 a2=repo.start_step(iid,'validate','new',g2)
 assert a2!=a

def test_reopen(repo):
 iid=accept(repo);other=WorkflowRepository(repo.path);other.initialize()
 assert other.get(iid)['execution_status']=='PENDING'
 assert other.accept('phase','1','e1','equipment.phase.changed','hash','EQ-101')[0]=='ALREADY_ACCEPTED'

def test_concurrent_duplicate(repo):
    from concurrent.futures import ThreadPoolExecutor
    def work(_):return repo.accept('phase','1','concurrent','equipment.phase.changed','hash','EQ-101')
    with ThreadPoolExecutor(max_workers=6) as pool: results=list(pool.map(work,range(12)))
    assert sum(x[0]=='ACCEPTED' for x in results)==1
    assert len({x[1] for x in results})==1

def test_recovery_attempt_limit(repo):
    iid=accept(repo);g=repo.claim(iid,'w');a=repo.start_step(iid,'validate','w',g)
    repo.finish_step(iid,'validate',a,'w',g,error_code='TEMP',retryable=True,retry_seconds=0)
    g=repo.claim(iid,'w');a=repo.start_step(iid,'validate','w',g)
    repo.finish_step(iid,'validate',a,'w',g,error_code='TEMP',retryable=True,retry_seconds=0)
    g=repo.claim(iid,'w');repo.start_step(iid,'validate','w',g)
    with repo.tx() as c:c.execute('UPDATE workflow_instances SET lease_expires_at=? WHERE workflow_instance_id=?',('2000-01-01T00:00:00.000000Z',iid))
    assert repo.recover_expired()==[iid]
    assert repo.get(iid)['execution_status']=='FAILED'
    assert repo.steps(iid)[0]['execution_status']=='FAILED'
    assert repo.due()==[]
