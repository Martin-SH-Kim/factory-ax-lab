# Phase 5.5 Orchestrator Consumer Adapter v1

This is an **intake-only** EventConsumer implementation, not an operational runner. It does not dispatch live events, initialize existing EventStore databases, or advance checkpoints itself.

## Files
- `adapters/orchestrator_consumer.py`: ConsumerResult adapter
- `tests/test_orchestrator_consumer.py`: isolated contract tests

## Contract
- Consumer ID: `factory-orchestrator`
- Stream ID for future runner: `equipment-phase-events`
- `consume(event: dict) -> consumer_contracts.ConsumerResult`
- Only `equipment.phase.changed` v2 events trigger Workflow creation.
- The reader verifies stored `event_json` SHA-256 and semantic equality with the delivered event.
- Repository `accept()` must commit the Workflow instance, Steps, and first transition before `SUCCESS` is returned.
- `ALREADY_ACCEPTED` -> `ALREADY_APPLIED`; unrelated types -> `SKIPPED`.
- Missing evidence / Store unavailable -> `RETRYABLE_FAILURE`; mismatch / invalid event -> `PERMANENT_FAILURE`.
- **Do not** run the Workflow Engine within `consume()`.

## Integration requirements

1. Ensure `event-runtime` and `orchestrator/adapters` are both on Python's import path; the adapter MUST import the actual `consumer_contracts` module from event-runtime.
2. Initialize an independent Workflow Store and register `equipment-phase-observation` version `1.0.0` **before** consuming.
3. Use a dedicated checkpoint identity `factory-orchestrator` (do not reuse `aas-phase-projector`).
4. Existing Dispatcher remains responsible for checkpoint advancement.
5. Do not run live dispatch yet: a separate read-only dry-run and checkpoint-failure integration test must pass first.

## Isolated tests (PowerShell 7)

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
.\.venv\Scripts\python.exe -m pytest .\orchestrator\tests\test_orchestrator_consumer.py -v
```

The test uses a minimal double for the EventConsumer result contract. Real Dispatcher / SQLite integration is not yet tested.
