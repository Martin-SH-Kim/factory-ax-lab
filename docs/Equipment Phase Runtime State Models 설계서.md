# Factory AX Lab V2 - Equipment Phase Runtime State Models

**Status:** Design Baseline  
**Scope:** Event V2 / Equipment Phase Runtime  
**Principle:** Persist Fact, Rebuild State  
**Commit Rule:** Persist Event Before Advancing Confirmed State

## 1. Purpose

This document fixes the three runtime data models used to evaluate Equipment Phase events:

1. `Observation`
2. `PendingTransition`
3. `EquipmentPhaseRuntimeState`

These models are runtime working contracts. They do not create a new System of Record for equipment/process master data or event history.

- Equipment/process identity and semantics remain in the reference/AAS domain.
- The source system exposes the current observed value.
- Event history is authoritative in the Event Store.
- Runtime state is reconstructable working state used to decide whether an event should be emitted.

---

## 2. Common rules

### 2.1 Identity

The logical runtime state key is:

`plantId + equipmentId`

`processId` is retained as event context but is not the master source for process/equipment relationships.

### 2.2 Time

All timestamps follow the Event V2 time policy:

- RFC 3339 representation
- normalized to UTC
- `Z` suffix

### 2.3 Data quality

A Phase observation may carry quality information. An observation that is not trusted must not advance the confirmed Phase state.

Initial runtime policy recognizes:

- `GOOD`
- `STALE`
- `BAD`
- `UNKNOWN`

Only `GOOD` observations are eligible to confirm a Phase transition in the initial implementation.

### 2.4 State ownership

Runtime state is not an independent business-data SoR.

The Event Store remains the SoR for committed Equipment Phase event history. A future snapshot/cache may accelerate recovery but remains reconstructable and non-authoritative.

---

# 3. Model 1 - Observation

## 3.1 Responsibility

`Observation` represents one Phase value observed from the runtime source.

It answers:

> What did the runtime observe from this equipment, when, and with what quality?

It does **not** mean that an Event has occurred.

## 3.2 Fields

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `plantId` | string | Y | Plant identifier |
| `processId` | string | Y | Process context identifier |
| `equipmentId` | string | Y | Equipment identifier |
| `phase` | string | Y | Observed Equipment Phase |
| `occurredAt` | RFC3339 UTC string | Y | Timestamp associated with the source/domain change when available |
| `observedAt` | RFC3339 UTC string | Y | Timestamp when the runtime observed the value |
| `quality` | enum | Y | `GOOD`, `STALE`, `BAD`, or `UNKNOWN` |
| `batchId` | string/null | N | Batch context when applicable |
| `sourceType` | string | Y | Runtime source type |
| `sourceId` | string | Y | Runtime source instance identifier |

## 3.3 Invariants

1. `plantId`, `processId`, and `equipmentId` must identify the observation context.
2. `phase` must not be empty.
3. `occurredAt` and `observedAt` use normalized UTC timestamps.
4. `occurredAt` must not be later than `observedAt` under the normal online processing path.
5. `quality != GOOD` does not confirm a Phase transition.
6. An Observation is input evidence, not Event history.

---

# 4. Model 2 - PendingTransition

## 4.1 Responsibility

`PendingTransition` represents a Phase transition that has been detected and assigned an Event identity but has **not yet been successfully committed to the Event Store**.

It exists to preserve retry identity and prevent the runtime from advancing confirmed state before durable Event persistence.

It answers:

> Which transition are we currently trying to commit?

## 4.2 Fields

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `eventId` | UUIDv7 string | Y | Event identity retained across retries |
| `eventType` | string | Y | Initially `equipment.phase.changed` |
| `eventVersion` | string | Y | Event contract version, currently `v2` |
| `plantId` | string | Y | Plant identifier |
| `processId` | string | Y | Process context identifier |
| `equipmentId` | string | Y | Equipment identifier |
| `previousPhase` | string | Y | Last confirmed Phase |
| `currentPhase` | string | Y | Newly observed candidate Phase |
| `occurredAt` | RFC3339 UTC string | Y | Domain-event occurrence timestamp |
| `observedAt` | RFC3339 UTC string | Y | Observation timestamp |
| `batchId` | string/null | N | Batch context when applicable |
| `correlationId` | string/null | N | Correlation key for the larger runtime/business flow |
| `causationId` | UUIDv7/null | N | Direct causal Event when known |
| `reasonType` | string/null | N | Structured transition reason |
| `reasonDetail` | string/null | N | Optional detail |
| `sourceType` | string | Y | Event source type |
| `sourceId` | string | Y | Event source instance |

## 4.3 Invariants

1. `eventId` is created once for the pending business transition and reused for retries.
2. `previousPhase != currentPhase`.
3. `previousPhase` must match the runtime's confirmed Phase at transition detection time.
4. A `PendingTransition` does not advance `confirmedPhase` by itself.
5. Failed Event Store writes retain the pending transition for retry.
6. Successful Event Store commit allows the runtime to advance confirmed state and clear the pending transition.
7. A new polling cycle must not create a second Event ID for the same still-pending transition.

---

# 5. Model 3 - EquipmentPhaseRuntimeState

## 5.1 Responsibility

`EquipmentPhaseRuntimeState` is the runtime working state used to compare new observations with the last successfully committed Phase state.

It answers:

> What Phase has this runtime already confirmed for this equipment, and is there an uncommitted transition in flight?

It is reconstructable state and is not an independent business SoR.

## 5.2 Fields

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `plantId` | string | Y | Plant identifier |
| `processId` | string | Y | Current process context |
| `equipmentId` | string | Y | Equipment identifier |
| `initialized` | boolean | Y | Whether a trusted comparison baseline has been established |
| `confirmedPhase` | string/null | Y | Last Phase whose observation/event has been accepted as the runtime baseline |
| `lastOccurredAt` | RFC3339 UTC string/null | N | Occurrence time associated with the confirmed state |
| `lastObservedAt` | RFC3339 UTC string/null | N | Latest accepted observation time |
| `lastEventId` | UUIDv7/null | N | Last committed Equipment Phase Event ID |
| `batchId` | string/null | N | Current known batch context, if applicable |
| `pendingTransition` | PendingTransition/null | Y | Uncommitted transition currently awaiting Event Store success |

## 5.3 Invariants

1. Runtime state is keyed logically by `plantId + equipmentId`.
2. `initialized == false` implies there is not yet a trusted Phase comparison baseline.
3. `confirmedPhase` represents the accepted baseline, not merely the latest raw observation.
4. `confirmedPhase` must not advance before the corresponding Event Store commit succeeds.
5. `pendingTransition.previousPhase`, when present, must equal `confirmedPhase` at creation time.
6. A failed Event Store write leaves `confirmedPhase` unchanged.
7. A successful commit advances `confirmedPhase` to `pendingTransition.currentPhase`, records `lastEventId`, and clears `pendingTransition`.
8. Older observations must not regress current runtime state during the normal online processing path.
9. The state must be recoverable from authoritative Event history and current trusted source observation; a future snapshot is an optimization only.

---

# 6. State-machine decisions

## 6.1 Initial trusted observation

Condition:

- no initialized runtime baseline
- Observation quality is `GOOD`

Decision:

- create `equipment.phase.observed`
- validate it
- persist it to Event Store
- only after persistence succeeds, initialize `confirmedPhase`

This gives the initial observation the same durability rule as subsequent transitions.

## 6.2 Same Phase observed again

Condition:

`Observation.phase == confirmedPhase`

Decision:

- do not create `equipment.phase.changed`
- update permitted runtime observation metadata such as `lastObservedAt`
- leave `confirmedPhase` unchanged

## 6.3 Phase changed

Condition:

- Observation quality is `GOOD`
- `Observation.phase != confirmedPhase`
- Observation is not older than the accepted runtime timeline

Decision:

1. create `PendingTransition`
2. construct Event V2 from it
3. perform Schema validation
4. perform Business validation
5. commit the Event to Event Store
6. on success, advance confirmed runtime state
7. clear pending transition

## 6.4 Event Store failure

Decision:

- retain `PendingTransition`
- retain the same UUIDv7 `eventId`
- do not advance `confirmedPhase`
- retry according to the future delivery/retry policy

## 6.5 BAD / STALE / UNKNOWN observation

Decision:

- do not confirm a Phase transition
- do not overwrite `confirmedPhase`
- expose/record data-quality handling through the existing quality/event mechanisms as designed separately

## 6.6 Out-of-order observation

If an incoming observation belongs to an earlier point than the accepted runtime timeline, the normal online state machine must not move `confirmedPhase` backward.

Late-data reconciliation, if added later, is a separate path and must not silently mutate current online state.

---

# 7. Recovery policy

## 7.1 Initial implementation

The first implementation may keep `EquipmentPhaseRuntimeState` in memory.

A process restart loses that working state. Until Event Store bootstrap is implemented, the runtime starts from a new trusted observation according to the initial-observation policy.

This is an explicit implementation limitation, not a change in SoR ownership.

## 7.2 Target recovery model

The target model is:

1. read the last committed Equipment Phase Event for each equipment from Event Store
2. reconstruct its confirmed Phase baseline
3. read the current trusted source observation
4. compare source observation with the reconstructed baseline
5. resume normal state-machine processing

## 7.3 Future snapshot

A snapshot may later cache reconstructed runtime state for performance.

The snapshot:

- is not authoritative
- may be discarded
- must be rebuildable from authoritative history/reference data
- must not become a competing Event History SoR

---

# 8. Model relationships

`Observation` is the input.

`EquipmentPhaseRuntimeState` supplies the last confirmed comparison baseline.

When a valid difference exists, the runtime creates `PendingTransition`.

The pending transition becomes an Event V2 document and is validated. Only a successful Event Store commit advances `EquipmentPhaseRuntimeState`.

The essential lifecycle is:

`Observation -> Compare with Confirmed State -> PendingTransition -> Validate -> Event Store Commit -> Advance Confirmed State`

---

# 9. Final architectural decisions

| Decision | Baseline |
|---|---|
| Event-history SoR | Event Store |
| Runtime state | Reconstructable working state |
| Runtime state key | `plantId + equipmentId` |
| Input model | `Observation` |
| Uncommitted delivery model | `PendingTransition` |
| Confirmed working model | `EquipmentPhaseRuntimeState` |
| Event identity | UUIDv7 |
| Event retry | Reuse the same `eventId` for the same pending transition |
| Time representation | RFC 3339, UTC `Z` |
| Transition quality gate | `GOOD` in initial implementation |
| State advance | Only after successful Event Store commit |
| Restart evolution | In-memory first, Event Store reconstruction next |
| Snapshot | Optional optimization, never the SoR |

---

# 10. Implementation boundary

The next implementation step should translate these models directly into runtime types/classes without changing their responsibilities.

Recommended implementation units:

- `Observation`
- `PendingTransition`
- `EquipmentPhaseRuntimeState`
- Equipment Phase state-machine/service
- Event V2 builder
- existing Event V2 validator integration
- Event Store writer interface

The Event Store implementation itself should remain behind an interface so later persistence or messaging changes do not alter the Equipment Phase state machine.
