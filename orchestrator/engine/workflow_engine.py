"""Sequential, read-only Workflow Engine v1.0, using the Phase 5.3.2 Repository API.

This module does not start a dispatcher or mutate external systems.
"""
from __future__ import annotations
import json
import uuid
from dataclasses import dataclass
from typing import Any, Mapping
from activities.observation import ActivityFailure, ObservationPorts, run_activity

TERMINAL = {'COMPLETED', 'FAILED', 'BLOCKED'}

@dataclass(frozen=True)
class RunResult:
    workflow_instance_id: str
    status: str
    steps_executed: int
    detail: str = ''

class WorkflowEngine:
    def __init__(self, repository: Any, ports: ObservationPorts, owner_id: str | None = None,
                 lease_seconds: int = 30, max_attempts: int = 3):
        if lease_seconds < 1 or max_attempts != 3:
            raise ValueError('v1 requires positive lease and 3 total attempts')
        self.repo, self.ports = repository, ports
        self.owner_id = owner_id or f'workflow-engine-{uuid.uuid4()}'
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts

    def _context(self, steps: list[dict]) -> dict[str, dict]:
        context: dict[str, dict] = {}
        for step in steps:
            if step['execution_status'] == 'SUCCEEDED':
                raw = step.get('result_json')
                if not isinstance(raw, str):
                    raise ValueError('Successful step without persisted result')
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError('Persisted step result is not an object')
                context[step['activity_type']] = result
        return context

    def run_one(self, workflow_instance_id: str, event: Mapping[str, Any]) -> RunResult:
        """Process eligible steps until completed, retry pending, or failed.

        The event is supplied by a trusted caller in Phase 5.4. In Phase 5.5
        the Dispatcher adapter must validate Event V2 and bind event identity
        to the persisted instance before invoking this method.
        """
        row = self.repo.get(workflow_instance_id)
        if row is None:
            raise ValueError('Unknown workflow instance')
        if row['execution_status'] in TERMINAL:
            return RunResult(workflow_instance_id, row['execution_status'], 0, 'ALREADY_TERMINAL')
        if row['execution_status'] not in ('PENDING', 'WAITING_RETRY'):
            return RunResult(workflow_instance_id, row['execution_status'], 0, 'NOT_CLAIMABLE')
        if event.get('event_id') != row['trigger_event_id'] or event.get('equipment_id') != row['equipment_id'] or event.get('event_type') != row['trigger_event_type']:
            raise ValueError('Trigger identity mismatch')
        # Event content hash validation is the responsibility of the Event V2 adapter.
        generation = self.repo.claim(workflow_instance_id, self.owner_id, self.lease_seconds)
        executed = 0
        while True:
            steps = self.repo.steps(workflow_instance_id)
            pending = next((s for s in steps if s['execution_status'] != 'SUCCEEDED'), None)
            if pending is None:
                # The repository atomically marks COMPLETED with the final step.
                return RunResult(workflow_instance_id, self.repo.get(workflow_instance_id)['execution_status'], executed)
            if pending['execution_status'] not in ('PENDING', 'WAITING_RETRY'):
                return RunResult(workflow_instance_id, self.repo.get(workflow_instance_id)['execution_status'], executed, 'STEP_NOT_READY')
            context = self._context(steps)
            # Short DB transaction before external activity; renew lease prior to start.
            self.repo.renew(workflow_instance_id, self.owner_id, generation, self.lease_seconds)
            attempt_id = self.repo.start_step(workflow_instance_id, pending['step_id'], self.owner_id, generation, self.max_attempts)
            executed += 1
            try:
                result = run_activity(pending['activity_type'], event, context, self.ports)
                observation = result.get('observation') if pending['activity_type'] == 'PersistResult' else None
                self.repo.finish_step(workflow_instance_id, pending['step_id'], attempt_id,
                                      self.owner_id, generation, result=result, observation=observation)
            except ActivityFailure as exc:
                status = self.repo.finish_step(workflow_instance_id, pending['step_id'], attempt_id,
                                               self.owner_id, generation, error_code=exc.code,
                                               retryable=exc.retryable, retry_seconds=5)
                return RunResult(workflow_instance_id, status, executed, exc.code)
            # Never swallow arbitrary errors or repository failures. RUNNING attempt
            # remains durable and will be recovered after the lease expires.
            current = self.repo.get(workflow_instance_id)
            if current['execution_status'] in TERMINAL:
                return RunResult(workflow_instance_id, current['execution_status'], executed)

    def recover(self, limit: int = 100) -> list[str]:
        """Only expired RUNNING leases are recovered. No external action is performed."""
        return self.repo.recover_expired(limit)

    def due(self, limit: int = 100) -> list[dict]:
        return self.repo.due(limit)
