"""Read-only activities. Adapters are injected by the runtime; no writes to AAS or EventStore."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Callable, Mapping

class ActivityFailure(Exception):
    def __init__(self, code: str, retryable: bool = False):
        super().__init__(code)
        self.code, self.retryable = code, retryable

@dataclass(frozen=True)
class ObservationPorts:
    resolve_equipment: Callable[[str], Mapping[str, Any] | None]
    read_aas_state: Callable[[str], Mapping[str, Any]]
    # Optional proof of later projection. Must be independently verified against
    # EventStore order; absence of proof means INDETERMINATE, never ADVANCED.
    later_event_proof: Callable[[str, str, str], bool] | None = None


def run_activity(activity_type: str, event: Mapping[str, Any], context: Mapping[str, Any], ports: ObservationPorts) -> dict[str, Any]:
    eid = event.get('equipment_id')
    if activity_type == 'ValidateTrigger':
        if not isinstance(eid, str) or not eid or event.get('event_type') != 'equipment.phase.changed' or not event.get('event_id'):
            raise ActivityFailure('INVALID_TRIGGER')
        return {'valid': True, 'equipment_id': eid}
    if activity_type == 'ResolveEquipment':
        try:
            asset = ports.resolve_equipment(eid)
        except (OSError, TimeoutError, ConnectionError) as exc:
            raise ActivityFailure('REGISTRY_UNAVAILABLE', True) from exc
        if not asset:
            raise ActivityFailure('EQUIPMENT_NOT_REGISTERED')
        return {'resolved': True, 'equipment_id': eid}
    if activity_type == 'ReadAASState':
        try:
            state = dict(ports.read_aas_state(eid))
        except (OSError, TimeoutError, ConnectionError) as exc:
            raise ActivityFailure('AAS_UNAVAILABLE', True) from exc
        if state.get('status') != 'OK':
            if state.get('status') == 'UNAVAILABLE':
                raise ActivityFailure('AAS_UNAVAILABLE', True)
            raise ActivityFailure('AAS_INVALID_STATE')
        if not isinstance(state.get('current_phase'), str) or not state['current_phase']:
            raise ActivityFailure('AAS_INVALID_STATE')
        return {'current_phase': state['current_phase'], 'phase_event_id': state.get('phase_event_id')}
    if activity_type == 'EvaluateObservation':
        read = context.get('ReadAASState')
        if not isinstance(read, dict):
            raise ActivityFailure('MISSING_AAS_CONTEXT')
        current_id = read.get('phase_event_id')
        trigger_id = event['event_id']
        if current_id == trigger_id and read.get('current_phase') == event.get('current_phase'):
            outcome = 'MATCHED'
        elif current_id and current_id != trigger_id and ports.later_event_proof is not None:
            try:
                proved = ports.later_event_proof(eid, trigger_id, current_id)
            except (OSError, TimeoutError, ConnectionError) as exc:
                raise ActivityFailure('ORDER_PROOF_UNAVAILABLE', True) from exc
            outcome = 'ADVANCED' if proved else 'INDETERMINATE'
        else:
            outcome = 'INDETERMINATE'
        return {'observation': outcome, 'aas_phase': read['current_phase'], 'aas_event_id': current_id}
    if activity_type == 'PersistResult':
        evaluation = context.get('EvaluateObservation')
        if not isinstance(evaluation, dict) or evaluation.get('observation') not in ('MATCHED', 'ADVANCED', 'INDETERMINATE'):
            raise ActivityFailure('MISSING_OBSERVATION')
        # The repository finish_step() transaction is the only persistence step.
        return {'observation': evaluation['observation'], 'persisted_by': 'workflow_repository'}
    raise ActivityFailure('UNKNOWN_ACTIVITY')
