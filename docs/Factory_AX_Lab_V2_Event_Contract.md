# Factory AX Lab V2 Event Contract

## 1. 목적

Factory AX Lab V2 Event Contract는 시스템에서 발생하는 **의미 있는 사건과 상태 변화**를 표현하기 위한 Canonical Event Model을 정의한다.

이 Contract는 특정 Event Store 파일이나 Database의 물리 Schema가 아니다.

다음 Producer가 생성하는 Event가 동일한 의미 체계를 공유하기 위한 논리적 계약이다.

- PLC Simulator
- OPC UA Collector
- AX Analyzer
- 향후 Orchestrator
- 향후 Control / APC Component

Event Contract의 핵심 질문은 다음과 같다.

> **무슨 일이, 언제, 어디에서, 무엇을 대상으로 발생했으며, 어떤 운영 흐름에 속하고, 무엇에 의해 발생했는가?**

---

# 2. 핵심 원칙

## 2.1 Event는 Snapshot이 아니라 변화 또는 사건이다

Event Store에 매 Cycle의 상태를 반복 기록하지 않는다.

예를 들어 Equipment의 현재 Phase가 `STABLE`이라고 해서 매 Cycle 다음 Event를 생성하지 않는다.

`STABLE`

다음처럼 실제 변화가 발생했을 때 Event를 생성한다.

`RAMPING → STABLE`

Event:

`EQUIPMENT_PHASE_CHANGED`

---

## 2.2 Event는 발생한 사실을 보존한다

Event는 현재 상태를 표현하는 저장소가 아니다.

현재 상태는 Runtime Context 또는 적절한 Operational Store가 담당한다.

Event Store는:

> **무슨 일이 발생했는가?**

를 시간순으로 보존한다.

---

## 2.3 Event와 Incident는 다르다

Event:

> 특정 시점에 발생한 하나의 사실

Incident:

> 여러 Event와 Analytics 결과를 묶어 관리하는 하나의 운영 사건

따라서 Event Contract에 Incident Summary의 책임을 넣지 않는다.

---

# 3. Contract Version

필드:

`event_schema_version`

초기 버전:

`2.0`

이 값은 Canonical Event Contract 자체의 버전을 의미한다.

Event Store 파일 버전이나 Application Version과 동일한 개념으로 사용하지 않는다.

---

# 4. Event Identity

## 4.1 event_id

`event_id`는 하나의 Event 발생 사실을 식별하는 불변 ID다.

특성:

- 필수
- UUID
- UUIDv5
- Deterministic
- Immutable

동일 Event를 Retry 또는 Replay할 때 새로운 `event_id`를 생성하지 않는다.

---

## 4.2 Event Namespace

Telemetry의 UUID Namespace와 Event의 UUID Namespace를 분리한다.

Event에는 별도의 고정 Namespace를 사용한다.

개념적 상수:

`FACTORY_AX_EVENT_NAMESPACE`

이 Namespace는 최초 확정 후 변경하지 않는다.

---

## 4.3 Event Identity Material

Canonical Event Identity는 다음 정보를 기반으로 생성한다.

- plant_id
- source
- event_type
- subject_type
- subject_id
- canonical_event_timestamp
- transition_identity

논리적 Canonical Key:

`plant_id | source | event_type | subject_type | subject_id | canonical_event_timestamp | transition_identity`

이 Canonical Key를 Factory AX Event Namespace의 UUIDv5 입력으로 사용한다.

---

# 5. Event Timestamp

필드:

`timestamp`

Event가 실제로 발생한 시각을 의미한다.

Canonical Event Timestamp는 UTC로 정규화한다.

표준 표현:

`YYYY-MM-DDTHH:MM:SS.ffffffZ`

Timezone 표현이 달라도 실제 동일 시각이면 동일한 Canonical Timestamp가 되어야 한다.

Event Publisher가 Retry 시각을 Event Timestamp로 다시 생성해서는 안 된다.

---

# 6. Subject

Event가 무엇에 관한 사건인지를 명확하게 표현한다.

필드:

- subject_type
- subject_id

## 6.1 subject_type

초기 허용 Domain:

- PLANT
- PROCESS
- EQUIPMENT
- TAG
- BATCH
- SYSTEM

향후 필요하면 확장할 수 있다.

## 6.2 subject_id

Subject의 표준 Registry 또는 Runtime Identifier다.

예:

Batch Event:

`subject_type = BATCH`  
`subject_id = BATCH-20261211-061205`

Equipment Event:

`subject_type = EQUIPMENT`  
`subject_id = EQ-401`

Data Quality Event:

`subject_type = TAG`  
`subject_id = TAG-00001`

---

# 7. Context Identity

Subject와 별도로 Event가 발생한 Factory Context를 보존한다.

Canonical Event Envelope은 다음 Identifier를 지원한다.

- plant_id
- plc_id
- process_id
- equipment_id
- tag_id
- batch_id

Event에 해당하지 않는 Identifier는 null일 수 있다.

Context Identifier를 억지로 `"UNKNOWN"` 문자열로 채우지 않는다.

---

# 8. Event Type

필드:

`event_type`

Event가 **무슨 일이 발생했는가**를 표현한다.

Event Type은 상태값이 아니라 사건을 의미하도록 명명한다.

권장 명명 규칙:

`NOUN + PAST/PERFECT EVENT`

또는 의미가 명확한 Transition 표현을 사용한다.

예:

- BATCH_STARTED
- HEATING_STARTED
- BATCH_COMPLETED
- EQUIPMENT_PHASE_CHANGED
- DATA_QUALITY_STALE_DETECTED
- DATA_QUALITY_STALE_CLEARED
- PROCESS_ANOMALY_DETECTED
- PROCESS_ANOMALY_CLEARED

---

# 9. Event Category

필드:

`event_category`

초기 Category를 다음과 같이 정의한다.

## PROCESS_LIFECYCLE

Batch와 Process 진행 상태의 의미 있는 전환.

예:

- BATCH_STARTED
- HEATING_STARTED
- REACTION_STARTED
- COOLING_STARTED
- TRANSFER_STARTED
- BATCH_COMPLETED

## EQUIPMENT_LIFECYCLE

설비 자체의 업무 Lifecycle 변화.

예:

- PRODUCT_TANK_RECEIVING_STARTED
- PRODUCT_TANK_HOLD_STARTED
- PRODUCT_RELEASED
- PRODUCT_TANK_DISCHARGE_STARTED
- PRODUCT_TANK_EMPTIED
- PRODUCT_TANK_AVAILABLE

## EQUIPMENT_CONTEXT

Equipment Runtime Context의 의미 있는 변화.

예:

- EQUIPMENT_STATE_CHANGED
- EQUIPMENT_PHASE_CHANGED
- AVAILABILITY_STATE_CHANGED
- COMMAND_STATE_CHANGED

## PROCESS_ANOMALY

공정 또는 설비 이상 발생 및 해제.

예:

- PROCESS_ANOMALY_DETECTED
- PROCESS_ANOMALY_CLEARED
- UTILITY_COOLING_ANOMALY_DETECTED
- UTILITY_COOLING_ANOMALY_CLEARED

## DATA_QUALITY

수집 데이터 품질 변화.

예:

- DATA_QUALITY_STALE_DETECTED
- DATA_QUALITY_STALE_CLEARED
- DATA_QUALITY_BAD_DETECTED
- DATA_QUALITY_RECOVERED

## ANALYTICS

Analyzer의 의미 있는 판단 변화.

예:

- ANALYTICS_WARNING_RAISED
- ANALYTICS_CRITICAL_RAISED
- ANALYTICS_CONDITION_CLEARED
- REVIEW_REQUIRED
- IMMEDIATE_REVIEW_REQUIRED

세부 Event Type은 실제 Analyzer 책임과 Incident Contract를 확정하면서 조정한다.

## SYSTEM

Runtime Component 또는 시스템 수준 사건.

예:

- COMPONENT_STARTED
- COMPONENT_STOPPED
- STORAGE_WRITE_FAILED
- STORAGE_RECOVERED

일반 Debug Log를 SYSTEM Event로 남발하지 않는다.

---

# 10. Severity

필드:

`severity`

초기 허용값:

- INFO
- WARNING
- CRITICAL

향후 요구가 명확해질 경우 확장할 수 있다.

Severity는 Event Type과 완전히 동일한 개념이 아니다.

같은 Event Category에서도 상황에 따라 Severity가 달라질 수 있다.

---

# 11. Source

필드:

`source`

Event를 Canonical Event로 발행한 Producer를 나타낸다.

초기 표준 Source:

- PLC_SIMULATOR
- OPC_UA_COLLECTOR
- AX_ANALYZER
- ORCHESTRATOR
- SYSTEM

`source`는 Equipment Identifier가 아니다.

예:

`source = OPC_UA_COLLECTOR`  
`equipment_id = EQ-101`

처럼 Producer와 Event Subject/Context를 분리한다.

---

# 12. correlation_id

`correlation_id`는 여러 Event를 하나의 논리적 업무 또는 운영 흐름으로 묶는 Identifier다.

`event_id`와 다른 책임을 갖는다.

`event_id`

= 이 Event 자체는 무엇인가?

`correlation_id`

= 이 Event는 어떤 이야기 또는 Episode에 속하는가?

---

# 13. Batch Correlation

Batch Lifecycle Event는 기본적으로:

`correlation_id = batch_id`

를 사용한다.

예:

- BATCH_STARTED
- HEATING_STARTED
- REACTION_STARTED
- COOLING_STARTED
- TRANSFER_STARTED
- BATCH_COMPLETED

이 Event들은 서로 다른 `event_id`를 가지지만 동일 Batch에서는 같은 `correlation_id`를 공유한다.

---

# 14. Equipment Lifecycle Correlation

특정 Batch 결과물과 연결된 Equipment Lifecycle은 해당 Batch의 `batch_id`를 Correlation으로 사용할 수 있다.

예:

Product Tank:

`RECEIVING → HOLDING → RELEASING → DISCHARGING → EMPTY → AVAILABLE`

해당 Lifecycle이 특정 Batch와 연결된 경우:

`correlation_id = batch_id`

를 유지한다.

Equipment Identity는 별도의 `equipment_id` 및 `subject_id`로 표현한다.

---

# 15. Data Quality Episode

Data Quality Event는 하나의 Tag에서 동일 이상이 여러 번 발생할 수 있다.

따라서 `tag_id` 자체를 `correlation_id`로 사용하지 않는다.

하나의 Quality 이상 Episode가 시작될 때 Episode Correlation ID를 생성한다.

예:

`DATA_QUALITY_STALE_DETECTED`

- event_id = Event A
- correlation_id = Quality Episode Q1

복구:

`DATA_QUALITY_STALE_CLEARED`

- event_id = Event B
- correlation_id = Quality Episode Q1

새로운 Stale 발생은 새로운 Episode ID를 가진다.

---

# 16. Process Anomaly Episode

Process Anomaly도 동일한 Episode 모델을 사용한다.

발생:

`PROCESS_ANOMALY_DETECTED`

해제:

`PROCESS_ANOMALY_CLEARED`

두 Event는 서로 다른 `event_id`를 가지며 동일한 `correlation_id`를 공유한다.

새로운 독립 Anomaly 발생은 새로운 Correlation ID를 사용한다.

---

# 17. causation_id

필드:

`causation_id`

이 Event를 직접 유발한 이전 Event의 `event_id`를 저장한다.

직접적인 선행 Event가 없는 경우 null을 허용한다.

예:

Anomaly Event:

`event_id = A`

Analytics 판단:

`event_id = B`  
`causation_id = A`

Incident 생성:

`event_id = C`  
`causation_id = B`

전체 흐름이 같은 Episode라면 A, B, C는 동일한 `correlation_id`를 공유할 수 있다.

---

# 18. Identity 관계

세 Identifier의 책임은 다음처럼 구분한다.

## event_id

**이 사실 자체는 무엇인가?**

## correlation_id

**이 Event는 어떤 업무/사건 흐름에 속하는가?**

## causation_id

**이 Event를 직접 유발한 Event는 무엇인가?**

이 세 의미를 혼합하지 않는다.

---

# 19. transition_identity

`transition_identity`는 Event Identity 생성에 사용되는 정규화된 Transition 표현이다.

상태 변화 Event 예:

`RAMPING → STABLE`

Transition Identity:

`RAMPING|STABLE`

Data Quality:

`GOOD → STALE`

Transition Identity:

`GOOD|STALE`

Transition 개념이 없는 Event는 Event-specific Stable Identity Token을 사용한다.

동적으로 변하는 Payload 전체를 Identity Material에 포함하지 않는다.

---

# 20. Payload

필드:

`payload`

Event Type별 상세 정보를 표현하는 Object다.

Payload는 Event Envelope에서 공통 의미를 갖지 않는 Event-specific 데이터를 저장한다.

예: Equipment Phase

- previous_phase
- current_phase
- phase_seconds

예: Data Quality

- previous_status
- current_status
- measurement_type
- quality_profile
- age_seconds
- stale_threshold_sec
- opcua_quality

예: Process Anomaly

- reason_codes
- observed_values
- thresholds

---

# 21. Payload Identity 원칙

Payload 전체를 `event_id` 생성에 사용하지 않는다.

예를 들어:

`age_seconds = 6.2`

가 Retry 시:

`age_seconds = 6.3`

으로 재계산됐다는 이유만으로 새로운 Event Identity를 만들어서는 안 된다.

Identity에 필요한 Stable Transition Fact와 동적 Diagnostic Context를 분리한다.

---

# 22. message

필드:

`message`

사람이 Event를 이해하기 위한 짧은 설명이다.

예:

`EQ-401 operating phase changed from RAMPING to STABLE`

`message`는 Event Identity에 사용하지 않는다.

문구 변경이 Event Identity 변경으로 이어져서는 안 된다.

---

# 23. sequence_number

필드:

`sequence_number`

Producer 또는 Correlation 흐름 내 ordering을 보조한다.

다음 용도로 사용할 수 있다.

- Event Timeline 정렬
- 동일 Timestamp Event의 순서 보조
- Producer Event 흐름 진단

`sequence_number`는 `event_id` 생성에 사용하지 않는다.

Retry로 인해 Sequence 값이 바뀌더라도 Event Identity가 달라져서는 안 된다.

---

# 24. Canonical Event Envelope V2

Canonical Event V2는 다음 필드를 가진다.

## Contract

- event_schema_version

## Identity

- event_id
- event_type
- event_category

## Subject

- subject_type
- subject_id

## Time

- timestamp

## Severity

- severity

## Producer

- source

## Factory Context

- plant_id
- plc_id
- process_id
- equipment_id
- tag_id
- batch_id

## Event Relationship

- correlation_id
- causation_id
- sequence_number

## Description

- message

## Event-specific Context

- payload

---

# 25. Required Fields

모든 Canonical Event에서 필수:

- event_schema_version
- event_id
- event_type
- event_category
- subject_type
- subject_id
- timestamp
- severity
- source
- plant_id
- correlation_id
- causation_id
- sequence_number
- message
- payload

여기서 일부 필드는 필드 자체는 존재하지만 null을 허용할 수 있다.

예:

- correlation_id
- causation_id

---

# 26. Nullable Factory Context

Event 성격에 따라 다음 필드는 null 가능하다.

- plc_id
- process_id
- equipment_id
- tag_id
- batch_id

표준 Context가 존재하지 않는 Event에 `"UNKNOWN"`을 억지로 저장하지 않는다.

---

# 27. Idempotency

동일 Event Retry:

- event_id 동일
- timestamp 동일
- correlation_id 동일
- causation_id 동일

새로운 Event:

- 새로운 event_id

동일 Episode의 후속 Event:

- 새로운 event_id
- 동일 correlation_id

---

# 28. Event Store

Canonical Event V2의 초기 Storage는:

`data/events_v2.jsonl`

로 정의한다.

하지만 JSONL 파일 자체가 Event의 SoR 의미를 결정하지 않는다.

Canonical Event Contract가 논리적 기준이다.

향후 Event Store가 다른 저장 방식으로 교체되어도 Event Contract는 유지한다.

---

# 29. 기존 Event Store 처리

현재 Legacy Event 파일은 V2 Contract와 분리한다.

Legacy:

- anomaly_events.jsonl
- events.jsonl
- incidents.jsonl

기존 `plc_events.jsonl`의 Event 데이터는 V2 Event Contract에 의미적으로 유효한 데이터가 많지만 현재 Envelope이 완전한 Canonical V2는 아니다.

따라서 기존 파일을 무조건 변환하거나 삭제하지 않는다.

신규 Event부터 Canonical V2 Contract를 적용한다.

---

# 30. Producer 통합 방향

향후 Producer:

## PLC Simulator

발행 대상:

- Batch Lifecycle
- Process Lifecycle
- Product Tank Lifecycle
- Simulator-originated Anomaly Transition

## OPC UA Collector

발행 대상:

- Data Quality Transition
- Collection / Source 관련 운영 Event

## AX Analyzer

발행 대상:

- Analytics Warning
- Analytics Critical
- Analytics Condition Cleared
- Review Decision

## Orchestrator

향후:

- Workflow
- Recovery
- Cross-component coordination

모든 Producer는 같은 Canonical Event Envelope을 사용한다.

---

# 31. Snapshot 금지 원칙

다음 패턴을 Event Store에 사용하지 않는다.

`매 2초마다 operating_phase=STABLE`

대신:

`RAMPING → STABLE`

전환 한 건을 저장한다.

동일 원칙:

- Data Quality
- Process Anomaly
- Equipment Availability
- Command State
- Batch Lifecycle

에 적용한다.

---

# 32. Event와 Telemetry 관계

Telemetry:

> 값이 무엇이었는가?

Event:

> 무슨 변화가 발생했는가?

같은 정보를 두 저장소에 그대로 중복시키지 않는다.

필요한 경우 Event Payload에서 관련:

- tag_id
- observation_id

등을 참조할 수 있다.

Telemetry 전체 Value History를 Event Payload에 복제하지 않는다.

---

# 33. Event와 AAS 관계

AAS:

> 현재 자산 상태와 Semantic은 무엇인가?

Event Store:

> 상태가 언제 어떻게 바뀌었는가?

AAS에 전체 Event History를 복제하지 않는다.

Event 발생 결과로 AAS Latest Summary가 갱신될 수 있지만 두 저장소의 책임은 분리한다.

---

# 34. Event와 Incident 관계

Event Store는 사실의 시간순 이력을 보존한다.

Incident Store는 관련 Event를 연결한다.

Incident는 다음 등을 참조할 수 있다.

- source_event_ids
- correlation_id
- batch_id
- equipment_id
- reason_codes

Incident가 Event History를 복제해서는 안 된다.

---

# 35. Event Replay

Event Publisher는 Retry 시 동일 `event_id`를 사용해야 한다.

향후 Event Store Adapter는 동일 Event ID에 대한 중복 저장 방지 전략을 가져야 한다.

JSONL 단계에서의 Idempotency 구현 방식은 Event Store 구현 단계에서 별도로 정의한다.

Event Contract 자체는 저장 방식과 관계없이 동일 Event ID의 불변성을 요구한다.

---

# 36. Validation

Canonical Event는 저장 전에 최소한 다음을 검증해야 한다.

- Contract Version
- Event ID UUID 형식
- Event Type
- Event Category
- Subject Type
- Subject ID
- Canonical Timestamp
- Severity
- Source
- Plant ID
- Context Identifier 형식
- Correlation/Causation 관계
- Payload Object

Event Type별 Payload 규칙은 공통 Envelope과 분리하여 확장할 수 있도록 설계한다.

---

# 37. Event Contract V2 핵심 결정

1. Event는 Snapshot이 아니라 변화와 사건을 표현한다.
2. `event_id`는 deterministic UUIDv5다.
3. Event Namespace는 Telemetry Namespace와 분리한다.
4. Retry/Replay는 동일 `event_id`를 유지한다.
5. Subject와 Factory Context를 분리한다.
6. `correlation_id`는 Batch/Episode/Incident 흐름을 연결한다.
7. `causation_id`는 직접 선행 Event를 연결한다.
8. Batch ID와 Correlation ID를 동일 개념으로 취급하지 않는다.
9. Quality/Anomaly는 Episode 모델을 사용한다.
10. Payload 전체를 Identity 생성에 사용하지 않는다.
11. Dynamic Diagnostic 값과 Stable Event Identity를 분리한다.
12. Producer별 파일이 아니라 하나의 Canonical Event Contract를 사용한다.
13. Legacy Event History는 Backfill하지 않는다.
14. 신규 Event부터 V2 Contract를 적용한다.
15. Event와 Incident의 책임을 분리한다.

---

# 38. Architecture Principle

Factory AX Lab V2의 Event Architecture는 다음 원칙을 따른다.

> **Telemetry는 값을 기록하고, Event는 변화를 기록하며, Incident는 사건을 묶는다.**

그리고 Event 내부에서는:

> **event_id는 사실을 식별하고, correlation_id는 이야기를 묶으며, causation_id는 인과관계를 연결한다.**

이 원칙을 Event Contract V2의 기준으로 유지한다.