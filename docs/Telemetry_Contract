# Factory AX Lab V2 Telemetry Contract

## 1. 목적

Telemetry Contract는 Factory AX Lab V2에서 수집되는 하나의 Tag 측정값을 표현하는 공통 논리 모델이다.

이 Contract는 특정 Database의 물리 Schema가 아니다.

다음 데이터 흐름에서 동일한 Telemetry 의미를 유지하기 위한 Canonical Contract이다.

**PLC / Simulator → OPC UA → Collector → RTDB / Historian → Data Lake**

SQLite RTDB와 InfluxDB Historian은 이 Contract를 각 저장소 특성에 맞게 Projection한다.

---

# 2. 핵심 원칙

## 2.1 하나의 Record는 하나의 Tag Observation이다

Telemetry Record 하나는 다음 사실을 의미한다.

> 특정 Plant의 특정 Equipment에 연결된 특정 Tag가 특정 Source Timestamp에 관측한 하나의 값과 그 값의 수집 및 품질 Context.

하나의 Record에 여러 Measurement를 Wide Column 형태로 묶지 않는다.

---

## 2.2 Tag Identity와 Measurement Meaning을 분리한다

`tag_id`는 측정 지점의 고유 식별자다.

`measurement_type`은 측정값의 의미를 나타낸다.

예:

- tag_id: `TAG-00001`
- equipment_id: `EQ-101`
- measurement_type: `Temperature`

Measurement의 상세 Semantic, Unit, OPC UA Node Mapping 등의 기준정보는 Telemetry Record에 반복 저장하지 않고 Registry/AAS에서 관리한다.

---

## 2.3 Batch는 Telemetry의 Operational Context다

Telemetry Record는 가능한 경우 해당 측정값이 발생한 Batch와 연결한다.

`batch_id`를 Telemetry Contract에 포함한다.

Batch가 존재하지 않는 IDLE 또는 비-Batch 상황에서는 `batch_id`가 없을 수 있다.

Telemetry Contract가 Batch의 SoR이 되는 것은 아니다.

Batch의 생성과 Lifecycle에 대한 SoR은 Simulator 또는 향후 Batch Orchestrator다.

Telemetry의 `batch_id`는 시계열 데이터를 Batch와 연결하기 위한 Context Projection이다.

---

# 3. Telemetry Contract v2.1

## 3.1 Contract Version

**telemetry_schema_version**

초기 값:

`2.1`

목적:

Telemetry Contract 자체의 변경을 추적한다.

Database Schema Version과 동일한 개념으로 사용하지 않는다.

---

# 4. Identity

## plant_id

예:

`PLANT-001`

의미:

측정값이 속한 Plant.

필수.

---

## tag_id

예:

`TAG-00001`

의미:

Tag Registry에서 정의된 측정 지점의 고유 식별자.

필수.

---

## plc_id

예:

`PLC-001`

의미:

데이터의 제어/수집 Source Mapping에 해당하는 PLC 식별자.

필수.

---

## process_id

예:

`PROC-101`

의미:

Tag가 속한 Process 식별자.

필수.

---

## equipment_id

예:

`EQ-101`

의미:

Tag가 연결된 Equipment 식별자.

필수.

---

## measurement_type

예:

`Temperature`

의미:

측정값의 논리적 의미.

필수.

Unit과 Semantic Definition은 Registry/AAS의 책임으로 유지한다.

---

# 5. Batch Context

## batch_id

예:

`BATCH-20261211-045957`

의미:

측정 시점에 활성 상태였던 Batch 식별자.

Batch가 존재하지 않는 경우 null 가능.

Batch 분석, Batch Replay 및 Batch 간 비교를 위한 연결키다.

---

## batch_state

Telemetry Contract v2.1에서는 **기본 필드로 포함하지 않는 것을 원칙으로 한다.**

이유:

- 동일 Cycle의 70개 Telemetry마다 같은 Batch State가 반복됨
- Batch State 자체는 Lifecycle Context
- Event Store에서 State Transition을 보존할 수 있음
- 장기적으로 Timestamp 기준 Join이 가능함

다만 실제 Batch Replay와 Dashboard Query 성능을 검증한 후 Denormalized Projection으로 추가할 수 있다.

따라서 초기 v2.1에서는:

**batch_id 포함 / batch_state 제외**

를 기본 설계로 한다.

---

# 6. Value

Telemetry 값은 Numeric 또는 Text 중 하나로 표현한다.

## value_numeric

수치형 Measurement.

예:

- Temperature
- Pressure
- Flow
- RPM
- Concentration
- Purity

Numeric 값인 경우 사용한다.

---

## value_text

문자열 또는 상태형 Measurement.

예:

- EquipmentStatus
- QualityStatus
- UtilityStatus
- CleaningStatus

Text 값인 경우 사용한다.

---

## Value Invariant

정상 Record에서는 `value_numeric`과 `value_text` 중 측정값 의미에 해당하는 한쪽을 사용한다.

둘을 동일 의미의 중복 표현으로 저장하지 않는다.

---

# 7. Time Model

Telemetry에는 최소 두 시간 개념을 구분한다.

## source_timestamp

측정 Source 또는 OPC UA SourceTimestamp.

의미:

> 원천에서 이 값이 관측된 시각

Historian의 기본 Event Time으로 사용한다.

---

## collected_at

Collector가 해당 Observation을 수집한 시각.

의미:

> Collector가 이 값을 수신 또는 처리한 시각

RTDB 운영 조회, Latency 계산 및 수집 진단에 사용할 수 있다.

---

## Time Principle

Historian의 시계열 의미는 `source_timestamp`를 우선한다.

`collected_at`은 데이터 수집 Pipeline의 Processing Time이다.

두 시간을 동일한 의미로 취급하지 않는다.

---

# 8. Source Quality

Source Quality는 원천 통신/측정 품질을 나타낸다.

Collector가 파생 계산하는 Data Quality와 구분한다.

## opcua_good

Boolean.

OPC UA Status가 Good인지 나타낸다.

---

## status_code_value

OPC UA Status Code의 정규화된 값.

원본 문자열 표현만을 장기 표준으로 사용하지 않는다.

필요한 경우 Debugging 또는 Raw Projection에서 원본 Status를 별도로 보존할 수 있다.

---

# 9. Derived Data Quality

Collector가 Source Quality와 Timestamp를 이용하여 계산하는 품질 Context다.

후보 필드:

## quality_status

예:

- GOOD
- STALE
- BAD

Collector의 최종 Data Quality 판정.

---

## freshness

데이터 신선도 상태.

Telemetry에 `quality_status`와 의미가 중복될 경우 별도 저장하지 않을 수 있다.

---

## age_seconds

Collector 평가 시점과 Source Timestamp의 시간 차이에 기반한 Age.

매 Cycle 변하는 계산값이므로 장기 Telemetry에 무조건 저장하지 않는다.

---

## quality_profile

예:

`FAST`

Tag에 적용된 Data Quality Profile.

Registry에서 재구성 가능하므로 모든 Telemetry Row에 반복 저장할 필요는 없다.

---

## stale_threshold_sec

Stale 판정 Threshold.

Policy/Registry에서 재구성 가능한 기준정보이므로 Telemetry Row에 반복 저장하지 않는다.

---

# 10. Data Quality v2.1 저장 결정

Telemetry Contract v2.1의 기본 장기 저장 필드는 다음으로 제한한다.

- opcua_good
- status_code_value
- quality_status

다음 항목은 기본 Telemetry Row에서 제외한다.

- quality_profile
- stale_threshold_sec
- age_seconds

이 값들은 Data Quality Transition Event의 Payload 또는 Registry/Policy에서 관리한다.

목적은 모든 계산 Context를 Telemetry Row에 중복 저장하지 않으면서도 당시 최종 품질 판정은 재현 가능하도록 하는 것이다.

---

# 11. Equipment Context

다음 값은 Telemetry Contract v2.1에 포함하지 않는다.

- operating_state
- operating_phase
- phase_seconds
- operating_mode
- commanded_state
- availability_state
- service_demand
- control_targets

이유:

하나의 Equipment에 복수 Tag가 있을 경우 같은 Context가 동일 Cycle에 여러 번 반복 저장된다.

Equipment Context의 책임은 다음과 같이 분리한다.

**Runtime Latest Context**

Simulator / PLC → OPC UA → Collector → Analyzer

**Context History**

Event Store의 Transition Event

필요성이 검증될 경우 향후 별도 Equipment Context Timeline을 정의한다.

---

# 12. Canonical Telemetry Record

논리적 Telemetry Record v2.1은 다음 정보를 가진다.

### Contract

- telemetry_schema_version

### Identity

- plant_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type

### Batch Context

- batch_id

### Value

- value_numeric
- value_text

### Time

- source_timestamp
- collected_at

### Source Quality

- opcua_good
- status_code_value

### Derived Quality

- quality_status

---

# 13. Required / Nullable 정책

## Required

항상 존재해야 한다.

- telemetry_schema_version
- plant_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type
- collected_at
- opcua_good
- status_code_value
- quality_status

## Nullable

운전 상황 또는 Value Type에 따라 null 가능.

- batch_id
- value_numeric
- value_text
- source_timestamp

---

# 14. Value Validation

Telemetry Record는 다음 규칙을 만족해야 한다.

1. `tag_id`는 Tag Registry에 존재해야 한다.
2. `plc_id`, `process_id`, `equipment_id` Mapping은 Registry와 일치해야 한다.
3. Numeric Tag는 정상 상황에서 `value_numeric`을 사용한다.
4. State/String Tag는 `value_text`를 사용한다.
5. `opcua_good = false`인 값도 삭제하지 않는다.
6. BAD Quality Telemetry 역시 관측 사실이므로 저장 가능하다.
7. 품질이 나쁘다는 이유로 역사에서 값을 제거하지 않는다.
8. 원천 Timestamp가 없으면 null을 허용하되 Collector에서 그 사실을 Quality 판단에 반영한다.

---

# 15. SQLite RTDB Projection

SQLite의 목적:

**최근 Operational Telemetry**

초기 Projection:

- id
- telemetry_schema_version
- collected_at
- source_timestamp
- plant_id
- batch_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type
- value_numeric
- value_text
- opcua_good
- status_code_value
- quality_status

권장 Index:

- `(tag_id, collected_at)`
- `(process_id, collected_at)`
- `(equipment_id, collected_at)`
- `(batch_id, collected_at)`

SQLite는 Retention 적용 대상이다.

---

# 16. InfluxDB Historian Projection

InfluxDB의 목적:

**장기 Historical Telemetry**

## Tag Dimension

- plant_id
- batch_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type

## Fields

- value_numeric
- value_text
- opcua_good
- status_code_value
- quality_status
- telemetry_schema_version

## Time

- source_timestamp 우선
- source_timestamp가 없을 경우 별도 fallback 정책을 명시적으로 적용

Batch ID는 장기 Batch Query의 핵심 Dimension으로 사용한다.

---

# 17. RTDB / Historian 관계

SQLite와 InfluxDB는 동일 Telemetry Observation의 서로 다른 Projection이다.

SQLite:

> 최근에 무슨 값이 들어왔는가?

InfluxDB:

> 이 값이 시간에 따라 어떻게 변했는가?

어느 한쪽이 원천 PLC/Simulator보다 높은 SoR이 되는 것은 아니다.

---

# 18. Dual-Write Identity

향후 SQLite와 InfluxDB Reconciliation을 위해 동일 Observation을 식별할 수 있어야 한다.

논리적 Observation Identity 후보:

- plant_id
- tag_id
- source_timestamp

Source Timestamp가 없는 경우 별도 Fallback Identity 전략이 필요하다.

v2.1에서는 별도의 `observation_id` 도입 여부를 구현 전 최종 결정한다.

---

# 19. Partial Failure

Collector는 다음 저장 결과를 구분할 수 있어야 한다.

- BOTH_OK
- RTDB_ONLY
- HISTORIAN_ONLY
- BOTH_FAILED

한 저장소의 성공을 전체 Telemetry Persistence 성공으로 간주하지 않는다.

Retry 및 Reconciliation 전략은 Storage Reliability 단계에서 추가한다.

---

# 20. Data Lake Projection

Data Lake로 전달할 때는 Canonical Telemetry Contract를 기준으로 한다.

SQLite 내부 PK나 InfluxDB 내부 표현을 Data Lake Contract로 사용하지 않는다.

즉:

**Storage-specific Schema → Canonical Telemetry → Data Lake**

경계를 유지한다.

---

# 21. Telemetry Contract v2.1 핵심 결정

1. Tag-centric Long Model 유지
2. `batch_id` 추가
3. `batch_state`는 초기 Telemetry에서 제외
4. Source Time과 Collection Time 분리
5. Numeric/Text Value 분리 유지
6. Source Quality와 Derived Quality 분리
7. 장기 Derived Quality는 `quality_status`만 기본 저장
8. Equipment Context를 Telemetry에 복제하지 않음
9. SQLite는 단기 RTDB
10. InfluxDB는 장기 Historian
11. Data Lake는 Canonical Contract 기반
12. Dual-write Reconciliation을 고려한 Identity 확보

---

# 22. Open Decision

구현 전에 마지막으로 결정할 항목은 하나다.

## observation_id

선택 A:

`plant_id + tag_id + source_timestamp`를 자연키로 사용

선택 B:

Collector에서 별도 `observation_id`를 생성

Factory AX Lab V2에서는 Multi-Source, Replay, Retry 및 Dual-write Reconciliation 확장을 고려하여 **별도의 `observation_id` 도입을 우선 검토한다.**

이 항목을 확정한 후 Telemetry Contract v2.1 JSON Schema와 실제 SQLite / InfluxDB Migration 설계로 내려간다.