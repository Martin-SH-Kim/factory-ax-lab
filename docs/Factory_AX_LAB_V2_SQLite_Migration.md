# Factory AX Lab V2 SQLite RTDB v2.1 Migration Plan

## 1. 목적

SQLite RTDB v2.1 Migration의 목적은 기존 V2 Tag-centric Telemetry 구조를 유지하면서 새로 확정한 **Canonical Telemetry Contract v2.1**을 적용하는 것이다.

핵심 목표:

- Canonical Telemetry Contract v2.1 적용
- Deterministic `observation_id` 도입
- Batch Context 연결
- Source Quality와 Derived Quality 저장
- Retry / Replay Idempotency 기반 확보
- 기존 데이터 보존
- InfluxDB Historian과 Reconciliation 가능한 구조 확보
- 향후 Data Lake Projection과 동일한 논리 Identity 사용

---

# 2. 현재 SQLite 상태

현재 V2 Database:

`rtdb/factory_rtdb_v2.db`

현재 Table:

`tag_telemetry`

현재 구조:

- id
- timestamp
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type
- value_text
- value_numeric
- source_timestamp
- status_code

현재 모델은 Tag-centric Long Model이며 이 기본 방향은 유지한다.

그러나 Canonical Telemetry Contract v2.1과 비교하면 다음 정보가 부족하다.

- telemetry_schema_version
- observation_id
- observation_identity_mode
- plant_id
- batch_id
- collected_at의 명시적 의미
- opcua_good
- status_code_value
- quality_status

---

# 3. Migration 핵심 원칙

## 3.1 기존 Row를 v2.1 데이터로 위장하지 않는다

기존 Telemetry는 Canonical Telemetry Contract v2.1 도입 전에 생성되었다.

따라서 기존 Row에:

- 가짜 observation_id
- 추정 batch_id
- 추정 quality_status
- 임의 schema version

을 일괄 생성하여 v2.1 Observation인 것처럼 만들지 않는다.

기존 데이터는 **Pre-v2.1 Legacy Observation**으로 보존한다.

---

## 3.2 새 Observation부터 v2.1 적용

Migration 전후 경계 이후 Collector가 새롭게 수집하는 Observation부터 Canonical v2.1 Contract를 적용한다.

즉 논리적 Migration은:

`기존 Row 수정`

이 아니라:

`새 Contract로 기록 시작`

이다.

---

# 4. Physical Migration Strategy

권장 방식은 **새 Table 생성 전략**이다.

기존:

`tag_telemetry`

를 그대로 유지한다.

신규:

`tag_telemetry_v21`

를 생성한다.

이유:

1. 기존 약 130만 Row의 대규모 UPDATE가 필요 없다.
2. Legacy와 Canonical Contract의 경계를 물리적으로 명확하게 유지할 수 있다.
3. rollback이 쉽다.
4. 신규 UNIQUE Constraint를 깨끗하게 정의할 수 있다.
5. 신규 Collector를 기존 Collector와 독립적으로 검증하기 쉽다.
6. Migration 실패 시 기존 DB를 훼손하지 않는다.

---

# 5. 신규 Table 목표 구조

`tag_telemetry_v21`

## Internal Storage Identity

### id

SQLite 내부 Surrogate Key.

- INTEGER
- PRIMARY KEY AUTOINCREMENT

`id`는 Factory AX의 Observation Identity가 아니다.

---

## Contract

### telemetry_schema_version

- TEXT
- NOT NULL
- 초기값: `2.1`

---

## Observation Identity

### observation_id

- TEXT
- NOT NULL
- UNIQUE

Canonical Observation Identity.

Collector가 deterministic UUIDv5로 생성한다.

### observation_identity_mode

- TEXT
- NOT NULL

허용:

- SOURCE_TIMESTAMP
- COLLECTION_FALLBACK

---

## Plant / Registry Identity

### plant_id

- TEXT
- NOT NULL

### tag_id

- TEXT
- NOT NULL

### plc_id

- TEXT
- NOT NULL

### process_id

- TEXT
- NOT NULL

### equipment_id

- TEXT
- NOT NULL

### measurement_type

- TEXT
- NOT NULL

---

# 6. Batch Context

### batch_id

- TEXT
- NULL 허용

활성 Batch가 없으면 NULL.

Batch State는 초기 v2.1 Telemetry Table에 저장하지 않는다.

Batch Lifecycle과 State History는 Event Store 책임으로 유지한다.

---

# 7. Value

### value_numeric

- REAL
- NULL 허용

### value_text

- TEXT
- NULL 허용

정상 Observation에서는 둘을 동시에 값으로 사용하지 않는다.

둘 다 NULL인 경우는 값 자체를 사용할 수 없는 Observation을 표현할 수 있도록 허용한다.

---

# 8. Time Model

### source_timestamp

- TEXT
- NULL 허용

원천 Event Time.

가능한 경우 Canonical UTC Representation을 사용한다.

### collected_at

- TEXT
- NOT NULL

Collector Processing Time.

기존 `timestamp`라는 모호한 이름을 신규 Table에서는 사용하지 않는다.

이는 다음 두 시간 개념을 명확하게 분리하기 위함이다.

- source_timestamp = 원천 관측시각
- collected_at = Collector 수집/처리시각

---

# 9. Source Quality

### opcua_good

SQLite에서는 Boolean을 INTEGER로 Projection한다.

허용:

- 1 = Good
- 0 = Not Good

NOT NULL.

### status_code_value

- INTEGER
- NOT NULL

정규화된 Source Status Code.

기존 `status_code` 문자열을 Canonical Storage Contract의 핵심 필드로 사용하지 않는다.

---

# 10. Derived Quality

### quality_status

- TEXT
- NOT NULL

허용:

- GOOD
- STALE
- BAD
- UNKNOWN

Collector가 계산한 최종 Data Quality Classification.

다음 값들은 Telemetry Row에 반복 저장하지 않는다.

- quality_profile
- stale_threshold_sec
- age_seconds

해당 정보는 Registry/Policy 또는 Data Quality Event에서 관리한다.

---

# 11. Constraint 정책

## observation_id

UNIQUE Constraint 적용.

목적:

같은 Source Observation의 Retry 또는 Replay가 SQLite에서 중복 Row를 생성하지 않도록 한다.

---

## Value Constraint

가능하면 CHECK Constraint 사용을 검토한다.

금지:

`value_numeric IS NOT NULL AND value_text IS NOT NULL`

허용:

- Numeric only
- Text only
- Both NULL

---

## identity_mode Constraint

허용값:

- SOURCE_TIMESTAMP
- COLLECTION_FALLBACK

CHECK Constraint 적용 권장.

---

## quality_status Constraint

허용값:

- GOOD
- STALE
- BAD
- UNKNOWN

CHECK Constraint 적용 권장.

---

# 12. Index 정책

필수 Index:

### Observation

`UNIQUE(observation_id)`

### Tag Timeline

`(tag_id, collected_at)`

### Process Timeline

`(process_id, collected_at)`

### Equipment Timeline

`(equipment_id, collected_at)`

### Batch Timeline

`(batch_id, collected_at)`

추가 Index는 실제 Dashboard/API Query Pattern을 확인한 후 결정한다.

초기 단계에서 과도한 Index를 만들지 않는다.

---

# 13. observation_id 생성

Collector가 생성한다.

고정 Namespace:

`2f30b405-2d7b-5c3d-b7d3-89be8cdf6773`

SOURCE_TIMESTAMP Mode Canonical Key:

`plant_id | source_id | tag_id | canonical_source_timestamp`

현재 `source_id` Projection:

`plc_id`

COLLECTION_FALLBACK Mode:

`plant_id | source_id | tag_id | canonical_collected_at`

Value, Batch ID, Equipment ID, Process ID, Measurement Type은 Observation Identity Material에 포함하지 않는다.

---

# 14. Idempotent Insert

Collector가 동일 Observation을 Retry하면 기존 Row와 동일한 `observation_id`가 생성된다.

SQLite Persistence는 이 특성을 이용해 중복 삽입을 방지한다.

단, 중복 Observation 발생을 단순히 무시할지, 기존 Row와 값 비교를 수행할지는 Storage Reliability 단계에서 추가 설계한다.

초기 v2.1 목표:

**Duplicate Row 생성 방지**

---

# 15. 기존 데이터 처리

기존 `tag_telemetry`는 변경하지 않는다.

Migration 과정에서:

- DELETE 하지 않음
- UPDATE 하지 않음
- observation_id Backfill 하지 않음
- batch_id 추정 생성하지 않음

기존 Table은 Pre-v2.1 Historical RTDB Data로 보존한다.

---

# 16. Legacy 조회 정책

Migration 후 SQLite에는 두 Telemetry Table이 존재한다.

## Legacy

`tag_telemetry`

의미:

Pre-v2.1 Telemetry.

## Canonical

`tag_telemetry_v21`

의미:

Canonical Telemetry Contract v2.1.

Dashboard/API에서는 장기적으로 v2.1을 우선 사용한다.

Legacy 통합 조회가 필요한 경우 별도 Query/View 계층에서 처리한다.

Legacy Row를 Canonical Row로 위장하지 않는다.

---

# 17. Migration Cutover

Migration은 명확한 Cutover 시점을 가진다.

권장 절차:

1. Collector 정지
2. SQLite 백업
3. 신규 Table 생성
4. Constraint 생성
5. Index 생성
6. Schema 검증
7. Collector v2.1 적용
8. Collector 재기동
9. 신규 Observation을 `tag_telemetry_v21`에 기록
10. 기존 `tag_telemetry` Row 수 불변 확인
11. 신규 Table 적재 확인
12. Contract Validator 적용
13. Dual-write E2E 검증

---

# 18. Rollback

Migration 중 문제가 발생하면:

1. Collector v2.1 정지
2. 기존 Collector 코드 복원
3. 기존 `tag_telemetry` 쓰기로 복귀
4. 신규 `tag_telemetry_v21`은 조사용으로 보존

기존 Table을 변경하지 않기 때문에 Rollback 위험을 낮춘다.

---

# 19. Collector 변경 범위

Collector는 Telemetry를 읽은 직후 바로 Storage-specific Record로 만들지 않는다.

먼저 Canonical Telemetry v2.1 Record를 생성한다.

흐름:

`OPC UA Raw Observation`

→ `Canonical Telemetry Builder`

→ `Schema Validation`

→ `SQLite Projection`

→ `InfluxDB Projection`

이 구조를 원칙으로 한다.

SQLite와 InfluxDB에 각각 별도로 Observation Identity를 만드는 코드를 작성하지 않는다.

---

# 20. Canonical Builder 책임

Collector 내부의 Canonical Builder가 담당한다.

- timestamp canonicalization
- observation_id 생성
- observation_identity_mode 결정
- batch_id 연결
- value_numeric / value_text 분리
- Source Quality 정규화
- Derived Quality 연결
- telemetry_schema_version 설정

Storage Adapter는 Canonical Record를 받아 각 저장소 형식으로 Projection하는 역할만 한다.

---

# 21. Schema Validation 정책

개발/검증 단계에서는 신규 Canonical Record를 `telemetry.schema.json`으로 검증한다.

Production-like 고속 경로에서는 매 Observation마다 전체 JSON Schema Validation을 수행할지 여부를 성능 테스트 후 결정한다.

Schema Validation을 Runtime에서 줄이더라도 Canonical Builder 자체의 Contract는 유지한다.

---

# 22. SQLite와 InfluxDB 정합성

두 저장소는 동일 Canonical Record를 입력으로 받아야 한다.

따라서 다음 값이 같아야 한다.

- observation_id
- plant_id
- batch_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type
- value
- source_timestamp
- quality_status

저장소별 내부 표현은 달라도 논리적 의미는 같아야 한다.

---

# 23. Migration 검증

Migration 완료 후 최소 검증 항목:

- 신규 Table 존재
- 기존 Table Row Count 불변
- 신규 Observation 70개 적재
- observation_id 70개 존재
- observation_id 중복 0
- UUID Format 정상
- batch_id 정상
- `IDLE` 시 batch_id NULL 처리
- Numeric/Text 배타성 정상
- opcua_good 정상
- status_code_value 정상
- quality_status 정상
- Contract v2.1 Validation 통과

---

# 24. E2E 검증

한 Batch 전체를 실행한다.

확인:

- FILLING부터 COMPLETE까지 동일 batch_id 연결
- IDLE에서 batch_id 처리 정상
- Source Timestamp 기반 Observation ID 생성
- Collector Retry 시 Observation 중복 생성 방지
- SQLite 적재 성공
- InfluxDB 적재 성공
- 동일 Observation ID로 Reconciliation 가능

---

# 25. Migration에서 하지 않는 것

이번 SQLite v2.1 Migration에서는 다음을 하지 않는다.

- Legacy 130만+ Row Backfill
- V1 DB Migration
- Batch Summary v2 생성
- Equipment Context Timeline 생성
- Event Store 통합
- Incident Store Migration
- Data Lake 구현
- SQLite Retention 적용
- Dual-write 자동 Recovery

이 항목들은 이후 Storage Architecture 단계에서 순차적으로 처리한다.

---

# 26. 완료 조건

SQLite RTDB v2.1 Migration 완료 조건:

1. 기존 데이터 손실 0
2. Canonical Table 생성 성공
3. Telemetry Contract v2.1 반영
4. observation_id deterministic 생성
5. Batch Context 연결
6. Data Quality 저장
7. Idempotent Insert 기반 확보
8. Collector → SQLite 정상 적재
9. Collector → InfluxDB와 동일 Canonical Record 공유
10. E2E Batch 검증 통과

---

# 27. 최종 결정

Factory AX Lab V2 SQLite Migration은:

**ALTER + Backfill 방식이 아니라 Side-by-Side Cutover 방식으로 수행한다.**

기존:

`tag_telemetry`

는 Legacy Read-only History로 유지한다.

신규:

`tag_telemetry_v21`

은 Canonical Telemetry Contract v2.1 전용 Operational RTDB Table로 사용한다.

이 구조는 데이터 보존, Rollback, Contract 경계, 향후 Reconciliation 측면에서 가장 명확한 Migration 경계를 제공한다.