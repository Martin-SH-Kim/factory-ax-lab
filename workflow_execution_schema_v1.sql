-- Factory AX Lab V2 / Phase 5.3 / Workflow Execution Store schema v1
-- Apply ONLY to a new, empty, dedicated workflow_execution.db.
-- Connection initialization must repeat PRAGMA foreign_keys=ON and busy_timeout.
PRAGMA busy_timeout = 5000;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
PRAGMA foreign_keys = ON;

BEGIN IMMEDIATE;

CREATE TABLE workflow_definitions (
  workflow_id TEXT NOT NULL CHECK(length(trim(workflow_id)) > 0),
  workflow_version TEXT NOT NULL CHECK(length(trim(workflow_version)) > 0),
  definition_json TEXT NOT NULL CHECK(json_valid(definition_json)),
  definition_hash TEXT NOT NULL CHECK(length(trim(definition_hash)) > 0),
  enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
  created_at TEXT NOT NULL,
  activated_at TEXT,
  PRIMARY KEY (workflow_id, workflow_version)
) STRICT, WITHOUT ROWID;

CREATE TABLE workflow_instances (
  workflow_instance_id TEXT PRIMARY KEY NOT NULL,
  workflow_id TEXT NOT NULL,
  workflow_version TEXT NOT NULL,
  trigger_event_id TEXT NOT NULL,
  trigger_event_type TEXT NOT NULL,
  trigger_content_hash TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  execution_status TEXT NOT NULL DEFAULT 'PENDING'
    CHECK(execution_status IN ('PENDING','RUNNING','WAITING_RETRY','COMPLETED','FAILED','BLOCKED')),
  current_step_id TEXT,
  observation_result TEXT CHECK(observation_result IS NULL OR observation_result IN ('MATCHED','ADVANCED','INDETERMINATE')),
  last_error_code TEXT,
  next_retry_at TEXT,
  owner_id TEXT,
  lease_expires_at TEXT,
  execution_generation INTEGER NOT NULL DEFAULT 0 CHECK(execution_generation >= 0),
  state_version INTEGER NOT NULL DEFAULT 0 CHECK(state_version >= 0),
  created_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  updated_at TEXT NOT NULL,
  UNIQUE(trigger_event_id, workflow_id, workflow_version),
  FOREIGN KEY(workflow_id,workflow_version)
    REFERENCES workflow_definitions(workflow_id,workflow_version)
    ON UPDATE RESTRICT ON DELETE RESTRICT,
  CHECK ((owner_id IS NULL AND lease_expires_at IS NULL) OR
         (owner_id IS NOT NULL AND lease_expires_at IS NOT NULL)),
  CHECK (execution_status <> 'WAITING_RETRY' OR next_retry_at IS NOT NULL),
  CHECK (execution_status NOT IN ('COMPLETED','FAILED') OR completed_at IS NOT NULL),
  CHECK (execution_status <> 'COMPLETED' OR observation_result IS NOT NULL),
  CHECK (execution_status <> 'RUNNING' OR (owner_id IS NOT NULL AND started_at IS NOT NULL))
) STRICT;

CREATE TABLE workflow_steps (
  workflow_instance_id TEXT NOT NULL,
  step_id TEXT NOT NULL,
  step_order INTEGER NOT NULL CHECK(step_order >= 1),
  activity_type TEXT NOT NULL,
  execution_status TEXT NOT NULL DEFAULT 'PENDING'
    CHECK(execution_status IN ('PENDING','RUNNING','SUCCEEDED','FAILED','WAITING_RETRY')),
  attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
  started_at TEXT,
  completed_at TEXT,
  next_retry_at TEXT,
  result_json TEXT CHECK(result_json IS NULL OR json_valid(result_json)),
  last_error_code TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(workflow_instance_id,step_id),
  UNIQUE(workflow_instance_id,step_order),
  FOREIGN KEY(workflow_instance_id) REFERENCES workflow_instances(workflow_instance_id)
    ON UPDATE RESTRICT ON DELETE RESTRICT,
  CHECK (execution_status <> 'SUCCEEDED' OR (completed_at IS NOT NULL AND result_json IS NOT NULL)),
  CHECK (execution_status <> 'WAITING_RETRY' OR next_retry_at IS NOT NULL)
) STRICT, WITHOUT ROWID;

CREATE TABLE workflow_attempts (
  attempt_id TEXT PRIMARY KEY NOT NULL,
  workflow_instance_id TEXT NOT NULL,
  step_id TEXT NOT NULL,
  attempt_number INTEGER NOT NULL CHECK(attempt_number >= 1),
  execution_generation INTEGER NOT NULL CHECK(execution_generation >= 0),
  execution_status TEXT NOT NULL CHECK(execution_status IN ('RUNNING','SUCCEEDED','FAILED','INTERRUPTED')),
  started_at TEXT NOT NULL,
  completed_at TEXT,
  error_code TEXT,
  retryable INTEGER CHECK(retryable IS NULL OR retryable IN (0,1)),
  result_json TEXT CHECK(result_json IS NULL OR json_valid(result_json)),
  UNIQUE(workflow_instance_id,step_id,attempt_number),
  FOREIGN KEY(workflow_instance_id,step_id)
    REFERENCES workflow_steps(workflow_instance_id,step_id)
    ON UPDATE RESTRICT ON DELETE RESTRICT,
  CHECK (execution_status = 'RUNNING' OR completed_at IS NOT NULL),
  CHECK (execution_status <> 'SUCCEEDED' OR result_json IS NOT NULL)
) STRICT;

CREATE TABLE workflow_transitions (
  transition_id TEXT PRIMARY KEY NOT NULL,
  workflow_instance_id TEXT NOT NULL,
  from_status TEXT CHECK(from_status IS NULL OR from_status IN ('PENDING','RUNNING','WAITING_RETRY','COMPLETED','FAILED','BLOCKED')),
  to_status TEXT NOT NULL CHECK(to_status IN ('PENDING','RUNNING','WAITING_RETRY','COMPLETED','FAILED','BLOCKED')),
  reason_code TEXT NOT NULL,
  execution_generation INTEGER NOT NULL CHECK(execution_generation >= 0),
  state_version INTEGER NOT NULL CHECK(state_version >= 0),
  occurred_at TEXT NOT NULL,
  UNIQUE(workflow_instance_id,state_version),
  FOREIGN KEY(workflow_instance_id) REFERENCES workflow_instances(workflow_instance_id)
    ON UPDATE RESTRICT ON DELETE RESTRICT
) STRICT;

CREATE INDEX ix_instances_retry ON workflow_instances(execution_status,next_retry_at)
  WHERE execution_status = 'WAITING_RETRY';
CREATE INDEX ix_instances_lease ON workflow_instances(execution_status,lease_expires_at)
  WHERE execution_status = 'RUNNING';
CREATE INDEX ix_instances_pending ON workflow_instances(created_at)
  WHERE execution_status = 'PENDING';
CREATE INDEX ix_steps_next ON workflow_steps(workflow_instance_id,execution_status,step_order);
CREATE INDEX ix_attempts_step ON workflow_attempts(workflow_instance_id,step_id,attempt_number DESC);
CREATE INDEX ix_transitions_history ON workflow_transitions(workflow_instance_id,occurred_at);

PRAGMA user_version = 1;
COMMIT;
-- After deployment, inspect PRAGMA integrity_check; PRAGMA foreign_key_check;
-- SQL constraints do not replace repository-level CAS/lease/generation and state transition validation.
