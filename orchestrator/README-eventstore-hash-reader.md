# Phase 5.5 - EventStore Hash Reader (Read-only)

## Files
- `adapters/eventstore_hash_reader.py`: verified EventStore evidence read
- `tests/test_eventstore_hash_reader.py`: isolated SQLite regression tests

## Contract
- Input: `event_id` (UUID/UUID string), optional `delivered_event` (Event V2 mapping).
- Output: `VerifiedEventEvidence(event_id, content_hash, event)`.
- The authoritative hash is the stored `content_hash`, verified against the original `event_json` UTF-8 bytes.
- Semantic comparison of the delivered event uses canonical JSON only to compare values, **not** to replace the authoritative hash.
- SQLite URI `mode=ro` and `PRAGMA query_only=ON`; no EventStore initialization, DDL or writes.
- Fail closed on missing event, invalid JSON, hash mismatch, delivered-event mismatch, or database errors.
- This adapter does not call `WorkflowRepository.accept()` or acknowledge Dispatcher events. That is the next Consumer Adapter boundary.

## Install / Test (PowerShell 7)
Extract the ZIP at the Factory AX Lab project root, retaining existing `orchestrator/store` and `orchestrator/engine` files.

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
.\.venv\Scripts\python.exe -m pytest .\orchestrator\tests\test_eventstore_hash_reader.py -v
```

Do not paste secrets or raw event payloads into chat.
