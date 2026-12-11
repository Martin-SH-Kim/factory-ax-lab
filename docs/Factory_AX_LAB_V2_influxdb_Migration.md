# Factory AX Lab V2 InfluxDB Historian v2.1 구현 계획

## 1. 목적

InfluxDB Historian v2.1의 목적은 SQLite RTDB에서 검증 완료된 **Canonical Telemetry Contract v2.1**을 장기 시계열 저장 계층에도 동일하게 적용하는 것이다.

핵심 목표는 다음과 같다.

1. Collector의 `canonical_records`를 그대로 입력으로 사용한다.
2. SQLite와 InfluxDB가 동일 Observation Identity를 공유한다.
3. Batch 단위 장기 시계열 조회를 가능하게 한다.
4. Source Quality와 Derived Quality를 장기 보존한다.
5. 기존 `tag_telemetry` 데이터를 변경하지 않는다.
6. 기존 Historian Writer도 검증 완료 전까지 유지한다.
7. 신규 v2.1 Projection을 Side-by-Side로 실행한다.
8. 향후 SQLite ↔ InfluxDB ↔ Data Lake Reconciliation의 기반을 만든다.

---

# 2. 현재 상태

현재 Database:

`factory_ax_v2`

현재 Table / Measurement:

`tag_telemetry`

현재 Tag Dimension:

- plant_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type

현재 Field:

- value_numeric
- value_text
- opcua_good
- status_code_value

현재 Time:

- source_timestamp 우선

현재 Writer:

`influxdb/database_v2.py`

현재 Collector 호출:

`write_tag_telemetry_batch(...)`

이 기존 경로는 v2.1 검증이 끝나기 전까지 유지한다.

---

# 3. 구현 전략

SQLite와 동일하게 **Side-by-Side Projection**을 사용한다.

기존:

`tag_telemetry`

신규:

`tag_telemetry_v21`

따라서 초기 Collector 저장 흐름은 다음과 같다.

OPC UA Raw Observation  
→ Canonical Telemetry Builder  
→ Canonical Record v2.1

이후:

- Legacy SQLite `tag_telemetry`
- SQLite v2.1 `tag_telemetry_v21`
- Legacy InfluxDB `tag_telemetry`
- InfluxDB v2.1 `tag_telemetry_v21`

네 경로를 병행한다.

기존 Writer와 신규 Writer의 입력을 분리한다.

Legacy Writer:

기존 `values`

v2.1 Writer:

`canonical_records`

---

# 4. 신규 Measurement

신규 Measurement:

`tag_telemetry_v21`

기존 `tag_telemetry`에는 신규 Contract를 혼합하지 않는다.

이렇게 하면 다음 경계가 명확해진다.

`tag_telemetry`  
= Pre-v2.1 Historian

`tag_telemetry_v21`  
= Canonical Telemetry Contract v2.1 Historian

---

# 5. Tag 설계

InfluxDB v2.1 Tag는 조회 Dimension으로 사용할 값만 선택한다.

초기 Tag:

1. plant_id
2. tag_id
3. plc_id
4. process_id
5. equipment_id
6. measurement_type
7. batch_id

Batch ID는 장기 Historian에서 다음 질의를 지원하기 위해 Tag로 둔다.

- 특정 Batch의 전체 시계열
- Batch별 Trend
- Batch A/B 비교
- Batch Incident Replay

Batch가 없는 Observation은 InfluxDB Tag의 빈 문자열로 억지 저장하지 않는다.

해당 Tag 자체를 생략하는 Projection 정책을 사용한다.

---

# 6. observation_id 저장 방식

`observation_id`는 **Tag로 사용하지 않는다.**

Observation마다 다른 UUID이므로 조회 Dimension보다는 Observation Identity 역할에 해당한다.

따라서 Field로 저장한다.

Field:

`observation_id`

이를 통해 SQLite와 InfluxDB Record를 직접 비교할 수 있다.

---

# 7. Contract Metadata

다음도 Field로 저장한다.

- telemetry_schema_version
- observation_identity_mode

이 값들은 시계열 검색 Dimension이라기보다 Observation Contract Metadata다.

---

# 8. Value Fields

Canonical Contract를 그대로 Projection한다.

Numeric Observation:

- value_numeric

Text Observation:

- value_text

동일 Observation에서 둘을 동시에 기록하지 않는다.

Canonical Builder가 이미 Numeric/Text 배타성을 보장하므로 Influx Adapter에서 별도의 값 재해석 로직을 만들지 않는다.

---

# 9. Quality Fields

다음 Quality 정보를 저장한다.

- opcua_good
- status_code_value
- quality_status

역할:

`opcua_good`

원천 OPC UA 통신 품질의 간단한 Boolean 표현.

`status_code_value`

정규화된 원천 Status.

`quality_status`

Collector가 판정한 최종 Derived Quality.

다음 값들은 Telemetry Point에 반복 저장하지 않는다.

- age_seconds
- quality_profile
- stale_threshold_sec

이 값은 Registry 또는 Data Quality Event의 책임으로 유지한다.

---

# 10. Timestamp 정책

InfluxDB의 Point Time은 다음 우선순위를 따른다.

1. source_timestamp
2. collected_at fallback

즉 Canonical Contract의 Observation Identity 정책과 시간 의미를 동일하게 유지한다.

`SOURCE_TIMESTAMP`:

Point Time = source_timestamp

`COLLECTION_FALLBACK`:

Point Time = collected_at

Influx Adapter에서 새로운 현재 시간을 생성하지 않는다.

---

# 11. Canonical Record 재해석 금지

InfluxDB v2.1 Adapter는 다음을 새로 계산하지 않는다.

- observation_id
- batch_id
- quality_status
- Timestamp canonicalization
- Numeric/Text 구분
- OPC UA Quality

이 값들은 모두 Canonical Builder의 책임이다.

InfluxDB Adapter의 책임은 오직:

**Canonical Telemetry → InfluxDB Point Projection**

이다.

---

# 12. Writer 파일 분리

기존:

`influxdb/database_v2.py`

신규:

`influxdb/database_v21.py`

신규 Writer 함수 예시 책임:

`write_canonical_telemetry_batch(records)`

입력:

Canonical Telemetry v2.1 Record Collection

출력:

성공적으로 전달한 Point 개수

Legacy Writer 코드를 수정해서 v2.1 분기를 추가하지 않는다.

초기에는 Adapter를 물리적으로 분리해 Rollback을 단순화한다.

---

# 13. 초기 Collector 저장 흐름

초기 검증 단계의 Collector:

Raw values  
→ Legacy SQLite Writer

Canonical records  
→ SQLite v2.1 Writer

Raw values  
→ Legacy Influx Writer

Canonical records  
→ InfluxDB v2.1 Writer

로그 목표:

- DB_SAVED=70
- V21_DB_SAVED=70
- INFLUX_SAVED=70
- V21_INFLUX_SAVED=70
- CANONICAL=70/70

이 단계에서는 Legacy 저장을 중단하지 않는다.

---

# 14. Schema-on-write 주의

InfluxDB 3는 write 시점에 논리 Database/Table/Schema를 자동 생성할 수 있고, 생성된 Schema에 대해 이후 write를 검증한다.

따라서 `tag_telemetry_v21`에 첫 데이터를 쓰기 전에 Field Type을 확정해야 한다.

목표 Field Type:

- observation_id: String
- telemetry_schema_version: String
- observation_identity_mode: String
- value_numeric: Float
- value_text: String
- opcua_good: Boolean
- status_code_value: Integer
- quality_status: String

한 Field에 서로 다른 Type을 쓰지 않는다.

---

# 15. Tag / Field 분류 확정

## Tag

- plant_id
- tag_id
- plc_id
- process_id
- equipment_id
- measurement_type
- batch_id

## Field

- observation_id
- telemetry_schema_version
- observation_identity_mode
- value_numeric
- value_text
- opcua_good
- status_code_value
- quality_status

## Time

- source_timestamp
- collected_at fallback

InfluxDB Point는 최소 하나의 Field를 가져야 하므로, Canonical Observation을 Projection할 때 Contract Metadata/Quality Field까지 함께 기록한다.

---

# 16. Batch ID NULL 처리

Canonical Record:

`batch_id = null`

인 경우 Influx Point에서:

`batch_id` Tag를 생략한다.

다음을 사용하지 않는다.

- `"UNKNOWN"`
- `"NONE"`
- `""`

이 값들은 실제 Batch ID와 Null Context를 혼동시킬 수 있다.

SQLite에서는 NULL, InfluxDB에서는 Tag 생략이라는 Storage-specific Projection 차이를 허용한다.

논리적 의미는 동일하다.

---

# 17. observation_id와 중복 방지

SQLite는:

`UNIQUE(observation_id)`

로 Idempotency를 직접 강제한다.

InfluxDB는 SQLite와 동일한 UNIQUE Constraint를 사용하지 않는다.

따라서 InfluxDB Reconciliation은 `observation_id` Field를 이용해 검증한다.

추가로 같은 Tag set과 timestamp로 Point를 다시 쓰는 경우의 동작은 InfluxDB의 Point identity 규칙을 고려해 별도로 Retry 테스트한다.

이를 추측으로 설계하지 않고 실제 v2.1 Writer 적용 후 Test Point로 검증한다.

---

# 18. Legacy 데이터 처리

기존 `tag_telemetry`는 변경하지 않는다.

이번 구현에서는:

- Backfill 하지 않음
- Re-tag 하지 않음
- batch_id 추정 추가하지 않음
- observation_id 생성하지 않음
- 기존 Point 재작성하지 않음

Pre-v2.1 Historian으로 유지한다.

---

# 19. 1차 구현 단계

### Step 1

`influxdb/database_v21.py` 생성

### Step 2

Canonical Record → Point 변환 구현

### Step 3

신규 Measurement:

`tag_telemetry_v21`

에 저장

### Step 4

Collector에서 신규 Writer 호출

### Step 5

기존 Writer 유지

### Step 6

Collector 로그에:

`V21_INFLUX_SAVED`

추가

---

# 20. 1차 Runtime 검증

한 Cycle에서 목표:

- READ=70/70
- CANONICAL=70/70
- DB_SAVED=70
- V21_DB_SAVED=70
- INFLUX_SAVED=70
- V21_INFLUX_SAVED=70

그리고 오류:

- TAG_ERRORS=0
- Context Error=0

이어야 한다.

---

# 21. InfluxDB v2.1 Read-Only Audit

Writer 적용 후 별도 Audit Script로 검증한다.

확인 항목:

- `tag_telemetry_v21` 존재
- 전체 Column Schema
- 70 Tag
- 5 PLC
- 8 Process
- 15 Equipment
- 45 Measurement Type
- Batch ID 존재
- Contract Version = 2.1
- Identity Mode 분포
- observation_id 존재
- Quality Status 존재
- Numeric/Text 저장 정상
- 최초/최종 Timestamp
- 최근 Observation

---

# 22. SQLite ↔ InfluxDB Reconciliation

양쪽 v2.1이 정상화되면 다음 단계로 별도 Validator를 만든다.

비교 Key:

`observation_id`

비교 내용:

- tag_id
- batch_id
- plc_id
- process_id
- equipment_id
- measurement_type
- value
- quality_status
- source_timestamp

목표:

같은 Observation이 두 Projection에서 같은 의미를 갖는지 검증한다.

---

# 23. Retry / Replay 검증

같은 Canonical Observation 70건을 다시 Writer에 전달한다.

확인:

SQLite:

신규 Row 증가 = 0

InfluxDB:

동일 Observation 재전송 후 조회 결과를 확인하여 실제 저장 의미가 Idempotent하게 유지되는지 검증한다.

이는 구현 후 실제 InfluxDB 3 동작을 기준으로 판단한다.

---

# 24. Cutover 조건

다음이 모두 통과하기 전에는 기존 Influx Writer를 제거하지 않는다.

1. v2.1 Writer 정상
2. Registry Coverage 정상
3. Batch 연계 정상
4. Contract Metadata 정상
5. Quality 정상
6. Timestamp 정상
7. SQLite ↔ InfluxDB Reconciliation 정상
8. Retry 검증 정상
9. 한 Batch E2E 정상

---

# 25. Cutover 이후

검증이 완료되면 Collector의 Legacy Historian Write를 중단한다.

최종 구조:

OPC UA  
→ Canonical Builder  
→ Canonical Telemetry v2.1

이후:

- SQLite RTDB v2.1
- InfluxDB Historian v2.1
- 향후 Data Lake

로 Projection한다.

Legacy `tag_telemetry`는 Read-only Historical Data로 남긴다.

---

# 26. 이번 단계에서 하지 않는 것

이번 InfluxDB v2.1 구현에서는 다음을 하지 않는다.

- Legacy Point Backfill
- Batch Summary 생성
- Equipment Context 시계열 저장
- Event Store 통합
- Incident Store 구현
- Data Lake Export
- Retention 변경
- Downsampling
- Dashboard Query 최적화

이 항목은 Storage Contract 안정화 이후 별도 단계에서 처리한다.

---

# 27. 완료 조건

InfluxDB Historian v2.1 완료 조건:

- Canonical Record 입력
- v2.1 Measurement 생성
- 70/70 저장
- Batch ID 연계
- observation_id 보존
- Quality 정보 보존
- Registry Coverage 정상
- SQLite v2.1과 Reconciliation 가능
- Retry 검증 완료
- Batch E2E 통과
- 기존 Historian 데이터 손실 0

---

# 28. 최종 구현 원칙

InfluxDB v2.1은 독립적으로 Telemetry 의미를 만들어내는 저장소가 아니다.

**Collector가 Canonical Telemetry를 확정하고, InfluxDB는 그 사실을 장기 시계열 형태로 Projection한다.**

따라서 SQLite와 InfluxDB는 서로 다른 데이터 모델이 아니라:

**동일 Canonical Observation의 서로 다른 Storage Projection**

으로 유지한다.