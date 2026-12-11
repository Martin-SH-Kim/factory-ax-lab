# Factory AX Lab V2 Storage Architecture

## 1. 목적

Factory AX Lab V2의 Storage Architecture는 단순히 수집한 데이터를 여러 저장소에 복제하는 구조를 지향하지 않는다.

각 데이터의 **System of Record(SoR)** 를 명확히 하고, 저장소마다 책임과 보존 목적을 분리한다.

핵심 원칙은 다음과 같다.

1. 같은 사실의 논리적 SoR은 하나로 정의한다.
2. 동일 Telemetry의 복제본은 서로 다른 조회 목적을 가진 Projection으로 취급한다.
3. Runtime Context Snapshot을 불필요하게 모든 Telemetry Row에 반복 저장하지 않는다.
4. 상태 변화는 Snapshot의 반복 저장보다 Transition Event를 우선한다.
5. Historian은 장기 시계열의 SoR 역할을 한다.
6. RTDB는 최근 운영 데이터 조회에 최적화한다.
7. Event Store는 사건과 상태 전환의 시간적 이력을 보존한다.
8. Incident Store는 여러 Event와 Analytics 결과를 하나의 운영 사건으로 집약한다.
9. AAS는 자산 기준정보, Semantic, Interface 및 최신 요약 상태를 담당하며 Historian 역할을 하지 않는다.
10. Data Lake는 장기 통합, 재분석, AI 학습 및 감사 데이터 계층으로 확장한다.

---

# 2. Storage Domain Model

Factory AX Lab V2는 데이터를 다음 영역으로 구분한다.

## 2.1 Master / Semantic Data

대표 데이터:

- Plant
- Process
- Equipment
- PLC
- Tag
- Measurement Definition
- Semantic ID
- OPC UA Mapping
- Quality Profile
- Interface Definition

SoR:

**Plant Registry / Tag Registry / AAS**

---

## 2.2 Telemetry

대표 데이터:

- Temperature
- Pressure
- Flow
- RPM
- Concentration
- Purity
- Tank Level
- Utility Values
- Equipment Status Tag

SoR:

**원천: PLC / Simulator**

수집 후 저장 Projection:

- SQLite RTDB
- InfluxDB Historian

---

## 2.3 Batch Context

대표 데이터:

- batch_id
- batch_state
- Batch 시작/완료 시각
- Batch Lifecycle

SoR:

**Simulator / 향후 Batch Orchestrator**

저장:

- Telemetry와 Batch ID 연계
- Batch Lifecycle Event
- Batch Summary

---

## 2.4 Equipment Context

대표 데이터:

- operating_state
- operating_phase
- phase_seconds
- operating_mode
- commanded_state
- availability_state
- service_demand
- control_targets

SoR:

**Simulator / 향후 PLC-Control System**

최신값 전달:

Simulator → OPC UA → Collector → Analyzer

장기 저장 원칙:

**전체 Snapshot 반복 저장보다 Context Transition Event를 우선한다.**

---

## 2.5 Data Quality

대표 데이터:

- opcua_quality
- freshness
- quality_status
- age_seconds
- quality_profile
- stale_threshold_sec

SoR:

**Collector**

저장 원칙:

- 기본 품질: Telemetry와 함께 보존
- 계산된 Quality: 필요 항목만 시계열 보존
- 품질 상태 변화: Event Store에 Transition Event 기록

---

## 2.6 Analytics

대표 데이터:

- Rule applicability
- Rule result
- Severity
- Decision
- Reason Code
- Trend Result
- Analysis Summary

SoR:

**Analyzer**

모든 Cycle의 전체 분석 Snapshot을 영구 저장하는 것을 기본으로 하지 않는다.

의미 있는 상태 변화와 Incident 생성에 필요한 결과를 Event / Incident 계층으로 전달한다.

---

# 3. SQLite RTDB

## 3.1 역할

SQLite RTDB는 **최근 운영 Telemetry를 빠르게 조회하기 위한 단기 저장 계층**이다.

Historian 또는 영구 Archive 용도로 사용하지 않는다.

현재 V2 DB:

`rtdb/factory_rtdb_v2.db`

현재 핵심 테이블:

`tag_telemetry`

---

## 3.2 V2 Tag-Centric Model

현재 구조는 Tag 중심 Long Table이다.

주요 식별자:

- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type

값:

- value_numeric
- value_text

시간/품질:

- timestamp
- source_timestamp
- status_code

V1의 `process_data`와 같은 설비 전용 Wide Table 구조로 회귀하지 않는다.

---

## 3.3 향후 Telemetry Contract

SQLite Telemetry에는 최소한 다음 정보가 연결되어야 한다.

### Identity

- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type

### Batch

- batch_id

### Value

- value_numeric
- value_text

### Time

- collected timestamp
- source_timestamp

### Quality

- OPC UA status
- quality_status
- freshness 또는 이에 준하는 장기적으로 의미 있는 품질 정보

Data Quality 내부 계산값 전체를 무조건 저장하지 않는다.

저장 여부는 재현성과 운영 조회 가치에 따라 결정한다.

---

## 3.4 Index 정책

최소 조회 경로:

- Tag + Timestamp
- Process + Timestamp
- Equipment + Timestamp
- Batch + Timestamp

Quality 기반 조회가 운영 요구사항으로 확정되면 Quality + Timestamp Index를 추가한다.

---

## 3.5 Retention

SQLite RTDB에는 Retention 정책을 적용한다.

목적은 SQLite가 InfluxDB Historian과 동일한 장기 저장소로 성장하는 것을 방지하는 것이다.

보존기간은 구현 단계에서 운영 주기 및 Dashboard 요구사항을 기준으로 결정한다.

---

# 4. InfluxDB Historian

## 4.1 역할

InfluxDB는 **장기 시계열 Historian**이다.

Database:

`factory_ax_v2`

Table / Measurement:

`tag_telemetry`

---

## 4.2 현재 V2 Model

Tag Dimension:

- plant_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type

Field:

- value_numeric
- value_text
- opcua_good
- status_code_value

Time:

- source timestamp 우선

---

## 4.3 Historian 책임

InfluxDB는 다음 질의를 지원하는 장기 저장소가 된다.

- Tag Trend
- Equipment Trend
- Process Trend
- Batch 비교
- 기간별 집계
- 이상 전후 시계열 분석
- Dashboard Historical Chart
- 향후 AI Feature 생성

---

## 4.4 Batch 연결

Historian Telemetry에는 `batch_id` 연결이 필요하다.

이를 통해 다음을 가능하게 한다.

- Batch 단위 시계열 추출
- Batch A/B 비교
- Batch 품질 분석
- Incident 발생 전후 Batch Replay

`batch_state`를 모든 Telemetry Point에 반복 저장할지는 별도 설계로 결정한다.

Batch State Transition Event와 시간 Join 방식도 함께 고려한다.

---

## 4.5 Equipment Context 저장 원칙

다음 값을 모든 Telemetry Point에 복제하지 않는다.

- operating_state
- operating_phase
- phase_seconds
- availability_state
- commanded_state

특히 하나의 Equipment에 복수 Tag가 있을 경우 동일 Context가 같은 Cycle에 반복 저장되므로 불필요한 중복이 발생한다.

장기 Context 분석이 필요하면 별도의 Context Timeline 또는 Transition Event로 표현한다.

---

# 5. Event Store

## 5.1 역할

Event Store는 연속값이 아니라 **사건과 상태 변화**를 저장한다.

Event는 특정 시점에 발생한 의미 있는 사실이다.

예:

- Batch 시작
- Reaction 시작
- Anomaly 발생
- Anomaly 해제
- Equipment Phase 변경
- Product Tank 방출 시작
- Data Quality가 GOOD에서 STALE로 변경

---

## 5.2 Event Contract V2

V2 Event의 공통 Envelope은 다음 정보를 갖는다.

- event_id
- event_type
- event_category
- timestamp
- severity
- message
- source
- plant_id
- plc_id
- process_id
- equipment_id
- tag_id
- batch_id
- correlation_id
- sequence_number
- payload

모든 Event가 모든 ID를 가져야 하는 것은 아니다.

Event 의미에 해당하지 않는 식별자는 null 또는 생략 가능한 계약으로 정의한다.

---

## 5.3 Event Category

초기 Category:

- PROCESS_LIFECYCLE
- EQUIPMENT_LIFECYCLE
- EQUIPMENT_CONTEXT
- PROCESS_ANOMALY
- DATA_QUALITY
- ANALYTICS
- SYSTEM

향후 필요 시 확장한다.

---

## 5.4 Equipment Context Transition

다음 전환을 Event 대상으로 정의한다.

- EQUIPMENT_STATE_CHANGED
- EQUIPMENT_PHASE_CHANGED
- AVAILABILITY_STATE_CHANGED
- COMMAND_STATE_CHANGED

예:

`EQ-401 / operating_phase / RAMPING → STABLE`

매 Cycle `STABLE` Snapshot을 기록하지 않는다.

**변화가 발생했을 때 한 번만 Event를 기록한다.**

---

## 5.5 Data Quality Event

Data Quality도 동일하다.

예:

GOOD → STALE

Event:

`DATA_QUALITY_STALE_DETECTED`

복구:

STALE → GOOD

Event:

`DATA_QUALITY_STALE_CLEARED`

Quality가 GOOD인 모든 Cycle을 Event로 기록하지 않는다.

---

# 6. Incident Store

## 6.1 Event와 Incident의 차이

Event:

**특정 시점의 사실**

Incident:

**여러 Event와 분석 결과가 연결된 운영 사건**

---

## 6.2 Incident Contract V2

최소 필드:

- incident_id
- plant_id
- batch_id
- equipment_id
- start_time
- end_time
- status
- severity
- reason_codes
- source_event_ids
- recommendations

향후 추가 가능:

- acknowledged_by
- acknowledged_at
- resolution
- root_cause
- related_tag_ids
- confidence

---

## 6.3 Incident Lifecycle

초기 모델:

`OPEN → ACKNOWLEDGED → RESOLVED`

필요하면 향후:

`CLOSED`, `SUPPRESSED`

등을 추가한다.

---

# 7. Batch Summary V2

V1 `batch_summary`의 Reactor 전용 집계 구조를 V2에서 그대로 사용하지 않는다.

## 7.1 batch_run

Batch 메타정보:

- batch_id
- plant_id
- start_time
- end_time
- duration_sec
- final_state
- result
- sample_count
- anomaly_count
- created_at

---

## 7.2 batch_metric

동적 Batch 집계:

- batch_id
- process_id
- equipment_id
- measurement_type
- metric_name
- metric_value
- unit

예:

`BATCH-001 / EQ-101 / Temperature / AVG / 35.8 / C`

새로운 Measurement가 추가되어도 Database Schema를 변경할 필요가 없는 Long Model을 사용한다.

---

# 8. AAS 책임

AAS는 다음 역할을 담당한다.

- Asset Master Data
- Semantic Definition
- Registry Mapping
- Interface Definition
- 최신 Data Quality Summary
- 최신 운영 상태 요약

AAS에 전체 Telemetry History를 저장하지 않는다.

AAS에 Event History 전체를 복제하지 않는다.

AAS가 Historian 또는 Event Store의 역할을 대신하지 않는다.

---

# 9. Data Lake

Data Lake는 다음 단계의 장기 통합 계층이다.

입력 후보:

- Historian Telemetry
- Event
- Incident
- Batch Run
- Batch Metric
- Analytics Result
- 필요 시 Registry Snapshot

목적:

- 장기 보존
- 대규모 재분석
- AI/ML Dataset
- Batch 비교
- Incident Forensics
- Audit
- Historian Retention 이후 데이터 보존

Data Lake를 Runtime Operational Store로 사용하지 않는다.

---

# 10. Dual-Write 정책

현재 Collector는 Telemetry를:

`SQLite RTDB + InfluxDB Historian`

에 기록한다.

두 저장은 동일 원천 Telemetry의 서로 다른 Projection이다.

하지만 두 저장소가 동시에 존재한다고 해서 둘 다 SoR이라는 의미는 아니다.

- 원천 사실의 SoR: PLC / Simulator
- 최근 Operational Projection: SQLite
- 장기 Historical Projection: InfluxDB

---

## 10.1 Partial Failure

다음 상황을 반드시 고려한다.

`SQLite Success + InfluxDB Failure`

또는:

`SQLite Failure + InfluxDB Success`

Collector가 전체 Cycle을 성공한 것처럼 처리하면 안 된다.

향후 다음 상태를 구분한다.

- BOTH_OK
- RTDB_ONLY
- HISTORIAN_ONLY
- BOTH_FAILED

Retry 또는 Recovery 전략은 구현 단계에서 정의한다.

---

## 10.2 Reconciliation

SQLite와 InfluxDB의 Row Count가 반드시 동일하다고 가정하지 않는다.

다음 식별자를 이용한 비교가 우선이다.

- tag_id
- source timestamp
- equipment_id
- measurement value

향후 Dual-write Consistency Audit 도구를 제공한다.

---

# 11. Legacy Archive 정책

다음은 V1 Legacy로 분류한다.

- `rtdb/factory_rtdb.db`
- `process_data`
- 기존 `batch_summary`
- `data/anomaly_events.jsonl`
- `data/events.jsonl`
- `data/incidents.jsonl`

삭제하지 않는다.

Archive 대상으로 보존하고 V2 Runtime에서 사용하지 않는다.

V1 데이터를 무리하게 V2 Semantic으로 변환하지 않는다.

---

# 12. V2 Event 통합 정책

현재 V2 Event 관련 데이터는 여러 파일에 분산되어 있다.

향후 하나의 V2 Event Contract를 사용하도록 통합한다.

Producer는 Event Envelope의 `source`로 구분한다.

예:

- PLC_SIMULATOR
- OPC_UA_COLLECTOR
- AX_ANALYZER
- ORCHESTRATOR

저장 파일이 Producer의 책임 경계를 대신하지 않는다.

---

# 13. Storage Ownership Summary

## Registry / AAS

**무엇인가?**

## SQLite RTDB

**지금 어떤 값인가?**

## InfluxDB Historian

**시간에 따라 어떻게 변했는가?**

## Event Store

**무슨 일이 발생했는가?**

## Incident Store

**발생한 사건을 운영 관점에서 어떻게 묶고 처리했는가?**

## Analyzer

**무엇을 계산하고 판단했는가?**

## Data Lake

**장기적으로 무엇을 보존하고 다시 분석할 것인가?**

각 컴포넌트는 이 질문의 경계를 넘어서 다른 저장소의 책임을 불필요하게 복제하지 않는다.

---

# 14. 구현 우선순위

Storage Architecture 구현은 다음 순서로 진행한다.

### Phase 1. Storage Contract

1. Telemetry Contract에 Batch Context 연계
2. Event Contract V2 확정
3. Incident Contract V2 정의
4. Batch Run / Batch Metric Schema 정의

### Phase 2. Runtime Integration

5. SQLite RTDB Schema 변경
6. InfluxDB Historian Schema 변경
7. Collector Dual-write 변경
8. V2 Data Quality Event 연결
9. Equipment Context Transition Event 연결

### Phase 3. Reliability

10. SQLite Retention
11. Dual-write 상태 관리
12. Reconciliation Validator
13. Event Idempotency 검증

### Phase 4. Summary / Incident

14. Batch Run 생성
15. Batch Metric 생성
16. Analytics Event
17. Incident 생성 및 Lifecycle

### Phase 5. Long-Term Data

18. Data Lake Contract
19. Export / Ingestion
20. 장기 재분석 구조

---

# 15. Architecture Principle

Factory AX Lab V2 Storage Architecture의 최종 원칙은 다음과 같다.

> **Raw data는 원천을 보존하고, Context는 의미를 부여하며, Historian은 시간을 보존하고, Event는 변화를 보존하며, Incident는 사건을 보존하고, AAS는 의미와 기준을 보존하고, Data Lake는 장기 통합 기억을 보존한다.**

각 저장소의 역할을 분리하되 식별자와 Semantic을 공유하여 하나의 Factory Data Architecture로 연결한다.