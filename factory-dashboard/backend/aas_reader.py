"""BaSyx read-only EquipmentPhase reader."""
from __future__ import annotations
import base64
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

FIELDS={'CurrentPhase':('current_phase','xs:string'),'PreviousPhase':('previous_phase','xs:string'),
        'PhaseOccurredAt':('phase_occurred_at','xs:dateTime'),'PhaseObservedAt':('phase_observed_at','xs:dateTime'),
        'PhaseEventId':('phase_event_id','xs:string'),'BatchId':('batch_id','xs:string'),
        'PhaseSourceType':('phase_source_type','xs:string'),'PhaseSourceId':('phase_source_id','xs:string')}

def submodel_id(eid):
    if not re.fullmatch(r'EQ-[0-9]{3,6}',eid): raise ValueError('Invalid equipment ID')
    return f'urn:factory-ax-lab:submodel:{eid}:operationalstate'

def parse_phase(doc,eid):
    if not isinstance(doc,dict) or doc.get('id')!=submodel_id(eid) or doc.get('idShort')!='OperationalState': raise ValueError('Identity mismatch')
    matches=[e for e in doc.get('submodelElements',[]) if isinstance(e,dict) and e.get('idShort')=='EquipmentPhase']
    if len(matches)!=1 or matches[0].get('modelType')!='SubmodelElementCollection': raise ValueError('Collection mismatch')
    children=matches[0].get('value')
    if not isinstance(children,list): raise ValueError('Invalid collection')
    found={}
    for e in children:
        if not isinstance(e,dict): raise ValueError('Invalid element')
        key=e.get('idShort')
        if key in FIELDS:
            if key in found or e.get('modelType')!='Property' or e.get('valueType')!=FIELDS[key][1]: raise ValueError('Invalid property')
            v=e.get('value')
            if v is not None and not isinstance(v,str): raise ValueError('Invalid value')
            if key in ('PhaseOccurredAt','PhaseObservedAt') and v:
                dt=datetime.fromisoformat(v.replace('Z','+00:00'))
                if dt.utcoffset() is None: raise ValueError('Naive timestamp')
            found[key]=v
    if 'CurrentPhase' not in found: raise ValueError('CurrentPhase missing')
    result={field:found.get(key) for key,(field,_) in FIELDS.items()}
    result['status']='OK' if result['current_phase'] and result['current_phase'].strip() else 'UNINITIALIZED'
    return result

def read_phase(eid):
    sid=submodel_id(eid)
    result={'equipment_id':eid,'submodel_id':sid,'source':'basyx_aas','retrieved_at':datetime.now(timezone.utc).isoformat(),
            **{field:None for field,_ in FIELDS.values()},'status':'UNAVAILABLE'}
    encoded=base64.urlsafe_b64encode(sid.encode()).decode().rstrip('=')
    url=(os.getenv('FACTORY_AX_BASYX_URL') or 'http://127.0.0.1:8082').rstrip('/')+'/submodels/'+encoded
    try:
        with urlopen(Request(url,headers={'Accept':'application/json'},method='GET'),timeout=3) as r:
            raw=r.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('Too large')
        result.update(parse_phase(json.loads(raw),eid))
    except HTTPError as e:
        result['status']='NOT_FOUND' if e.code==404 else 'UNAVAILABLE'
    except (URLError,TimeoutError,OSError): result['status']='UNAVAILABLE'
    except (ValueError,TypeError,UnicodeDecodeError): result['status']='INVALID_STRUCTURE'
    return result

def read_all(ids):
    ids=list(dict.fromkeys(ids))
    with ThreadPoolExecutor(max_workers=5) as pool: items=list(pool.map(read_phase,ids))
    successful=sum(x['status']=='OK' for x in items)
    return {'total':len(items),'successful':successful,'unavailable':len(items)-successful,'items':items,
            'retrieved_at':datetime.now(timezone.utc).isoformat(),'source':'basyx_aas'}
