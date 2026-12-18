# 1. 설계 개요

| 항목 | 내용 |
|---|---|
| 컴포넌트 | Phase Input Adapter |
| 설계 버전 | 1.0 |
| 프로젝트 | Factory AX Lab V2 |
| 상위 계층 | OPC UA Collector / Canonical Telemetry |
| 하위 계층 | Equipment Phase State Machine |
| 입력 | Telemetry Contract v2.1 |
| 출력 | 기존 `models.Observation` |
| 데이터 영속화 | 없음 |
| System of Record | 없음 |
| 처리 방식 | 결정적 변환 및 입력 검증 |

### 핵심 설계 원칙

**Phase Input Adapter는 관측 데이터를 해석 가능한 형태로 변환하지만, 설비의 확정 상태를 결정하지 않는다.**

Adapter는 다음 사항을 판단하지 않는다.

- 현재 설비의 확정 Phase
- 상태 전이 허용 여부
- Event 생성 여부
- EventStore 저장 성공 여부
- AAS 갱신 여부

이 책임은 기존 State Machine과 후속 계층에 남겨둔다.

---

# 2. 아키텍처 책임 경계

## 2.1 기존 구조와의 연결

전체 데이터 흐름은 다음과 같다.

1. **PLC / Simulator**
   - 원천 설비값 생성

2. **OPC UA Server**
   - 원천값 및 통신 품질 제공

3. **Collector**
   - 태그 수집
   - Canonical Telemetry 생성
   - Data Quality 판정
   - 기존 RTDB/Historian 저장 경로 유지

4. **Phase Input Adapter**
   - Phase 관련 태그 식별
   - Registry 매핑 검증
   - Phase 값 정규화
   - Timestamp 검증
   - Quality 변환
   - 기존 Observation 생성

5. **Equipment Phase State Machine**
   - Observation 수신
   - 상태 및 시간 순서 확인
   - Transition Policy 평가
   - Event V2 생성 및 검증
   - EventStore 영속화
   - Runtime State 확정

6. **Dispatcher / AAS Projector**
   - 확정된 Event 소비
   - AAS OperationalState 반영

### 설계 결정

Adapter는 Collector 내부 함수에 직접 종속되지 않는 독립 모듈로 설계한다.

Collector와 Adapter는 Canonical Telemetry 계약을 통해 연결한다.

이렇게 하면 향후 다른 Collector나 Replay 입력 경로를 연결할 때도 State Machine을 수정할 필요가 없다.

---

# 3. 입력 계약

## 3.1 입력 모델

기존 Telemetry Contract v2.1을 그대로 사용한다.

새로운 Telemetry Schema를 만들지 않는다.

| 입력 필드 | Adapter 사용 목적 |
|---|---|
| telemetry_schema_version | 입력 버전 검증 |
| plant_id | 공장 식별 |
| tag_id | Phase 입력 태그 조회 |
| plc_id | 원천 PLC 매핑 검증 |
| process_id | 공정 식별 |
| equipment_id | 설비 식별 |
| measurement_type | 측정 의미 검증 |
| batch_id | Batch Context 전달 |
| value_numeric | 숫자형 Phase 코드가 허용된 경우 사용 |
| value_text | 문자열 Phase 값 |
| source_timestamp | 원천 발생 시각 |
| collected_at | 수집 시각 |
| opcua_good | OPC UA 원천 품질 |
| status_code_value | 원천 품질 진단 |
| quality_status | 최종 Data Quality |

### 입력 처리 전제

Telemetry는 Collector의 Canonical Normalization과 Data Quality 평가를 거친 결과여야 한다.

Adapter가 OPC UA StatusCode를 처음부터 다시 평가하지 않는다.

다만 원천 품질과 최종 품질이 명백하게 충돌하면 입력을 차단한다.

---

# 4. Phase Tag Registry

## 4.1 목적

70개 Telemetry Tag가 모두 Equipment Phase를 나타내는 것은 아니다.

따라서 어떤 태그를 Phase 입력으로 사용할지 명시적으로 정의해야 한다.

### Registry의 논리적 필드

| 필드 | 필수 | 설명 |
|---|---|---|
| plant_id | Y | 공장 식별자 |
| equipment_id | Y | 설비 식별자 |
| process_id | Y | 공정 식별자 |
| tag_id | Y | Phase 입력 태그 |
| plc_id | Y | 원천 PLC |
| phase_source_role | Y | Phase 입력 역할 |
| value_encoding | Y | STRING / INTEGER |
| phase_mapping | Y | 원천값과 Phase 매핑 |
| enabled | Y | 사용 여부 |
| source_priority | 조건부 | Multi-Source 우선순위 |

### Phase Source Role

초기 설계에서는 다음 역할을 구분한다.

- `AUTHORITATIVE`: 설비 Phase의 기준 입력
- `SECONDARY`: 보조 관측 입력
- `DISABLED`: Phase 판단에 사용하지 않음

**v1.0에서는 설비당 하나의 AUTHORITATIVE 입력만 활성화한다.**

이것은 영구적인 단일 Source 제한이 아니다.

향후 Multi-Source 확장을 고려하되, 현재 State Machine에 Source Arbitration 책임을 추가하지 않기 위한 결정이다.

## 4.2 Registry 검증

시작 시 다음 조건을 확인한다.

1. 등록된 태그가 실제 Tag Registry에 존재한다.
2. Plant, Process, Equipment, PLC 매핑이 일치한다.
3. 활성 Phase Source가 중복되지 않는다.
4. Phase 매핑값이 유효하다.
5. 지원하지 않는 Encoding이 없다.
6. 비활성 태그가 상태 전이 입력으로 전달되지 않는다.

Registry가 잘못된 경우 조용히 기본값으로 처리하지 않는다.

해당 설정은 활성화하지 않고 구성 오류를 보고한다.

### Registry의 SoR

Phase Input Adapter가 별도 자산 기준정보 저장소를 소유하지 않는다.

Phase 입력 태그와 설비 관계는 기존 Registry를 기준으로 관리한다.

Adapter는 필요한 매핑 정보를 읽어 사용하는 역할만 한다.

---

# 5. Telemetry → Observation 매핑

기존 `models.py`의 Observation 구조를 변경하지 않는다.

| Observation 필드 | 입력 원천 | 변환 정책 |
|---|---|---|
| plant_id | telemetry.plant_id | 직접 전달 |
| process_id | telemetry.process_id | 직접 전달 |
| equipment_id | telemetry.equipment_id | 직접 전달 |
| phase | value_text 또는 value_numeric | Registry 매핑 |
| occurred_at | source_timestamp | UTC 정규화 |
| observed_at | collected_at | UTC 정규화 |
| quality | quality_status | ObservationQuality Enum |
| source_type | Collector 입력 경로 설정 | SourceType Enum |
| source_id | Source Registry | 논리적 출처 식별자 |
| batch_id | telemetry.batch_id | 직접 전달 |

### 5.1 Phase 값 매핑

Phase 값은 원천 문자열을 무조건 그대로 사용하지 않는다.

예를 들어 다음과 같은 매핑이 가능하다.

| 원천값 | Canonical Phase |
|---|---|
| 0 | INACTIVE |
| 1 | STARTING |
| 2 | RUNNING |
| 3 | STOPPING |
| 4 | STOPPED |

위 값은 **설계 예시**이며 실제 설비의 Phase 정의가 아니다.

실제 매핑은 설비별 Registry와 Transition Policy에서 사용하는 Phase 이름을 기준으로 확정한다.

Adapter는 값의 의미를 정규화한다.

Transition Policy는 정규화된 Phase 사이의 전이 가능성을 판단한다.

### 5.2 Source Identity

`source_type`은 기존 `SourceType` Enum을 사용한다.

OPC UA Collector를 통한 입력은 초기 설정에서 `COLLECTOR`로 정의하는 것을 권장한다.

`source_id`는 단순히 `plc_id`를 복사하지 않는다.

Collector 인스턴스와 원천 PLC를 구분해야 하기 때문이다.

v1.0에서는 설정된 논리적 Collector Source ID를 사용한다.

Source ID는 프로세스 재시작만으로 변경되지 않아야 한다.

---

# 6. Timestamp 정책

이 부분은 입력 계약에서 특히 중요하다.

기존 Observation은 다음 조건을 요구한다.

- occurred_at: UTC datetime 필수
- observed_at: UTC datetime 필수
- occurred_at ≤ observed_at

반면 Telemetry v2.1에서는 source_timestamp가 NULL일 수 있다.

## 6.1 정상 처리

source_timestamp가 존재하고 유효하면 다음과 같이 변환한다.

- source_timestamp → occurred_at
- collected_at → observed_at

두 값 모두 UTC로 정규화한다.

## 6.2 Source Timestamp 누락

**v1.0에서는 source_timestamp가 없는 관측으로 확정 Phase를 변경하지 않는다.**

처리 결과는 `REJECTED_TIMESTAMP`로 분류한다.

collected_at을 occurred_at으로 조용히 대체하지 않는다.

그렇게 하면 원천 발생 시각과 수집 시각이 같은 의미로 취급되어 Ordering 판단이 왜곡될 수 있다.

## 6.3 Timestamp 역전

source_timestamp가 collected_at보다 미래인 경우:

- Observation 생성 차단
- `REJECTED_TIMESTAMP` 반환
- 진단 정보 기록

허용 Clock Skew를 별도로 도입하기 전에는 미래 시각을 자동 보정하지 않는다.

## 6.4 Out-of-order

Adapter는 Timestamp의 형식과 기본 불변조건을 검증한다.

그러나 확정 Runtime State를 기준으로 하는 Out-of-order 판단은 기존 State Machine이 담당한다.

이중 Ordering Gate를 만들지 않는다.

---

# 7. Quality 정책

기존 ObservationQuality Enum을 사용한다.

| Telemetry Quality | Observation Quality | 상태 전이 가능 여부 |
|---|---|---|
| GOOD | GOOD | State Machine 평가 |
| STALE | STALE | 불가 |
| BAD | BAD | 불가 |
| UNKNOWN | UNKNOWN | 불가 |

UNKNOWN은 기존 Runtime 모델에서 지원하는 값이다.

Telemetry 계약의 실제 허용 값과 일치하는지는 구현 전 검증한다.

### 원천 품질 불일치

다음과 같은 입력은 허용하지 않는다.

- opcua_good = false
- quality_status = GOOD

이 경우 Collector의 Quality 판정과 원천 품질 사이에 모순이 있다.

Adapter는 해당 입력을 정상 Observation으로 전달하지 않고 `REJECTED_QUALITY_CONFLICT`를 반환한다.

### BAD / STALE 처리

BAD와 STALE은 관측 사실로서 Telemetry 저장 경로에 남을 수 있다.

Adapter는 이를 기존 ObservationQuality로 표현하여 State Machine에 전달할 수 있다.

State Machine은 해당 관측을 `IGNORED_QUALITY`로 처리한다.

따라서 품질이 낮은 관측 때문에 확정 Phase가 변경되지 않는다.

---

# 8. Adapter 처리 결과 계약

Adapter의 결과는 Observation 생성 여부와 처리 사유를 명확히 구분한다.

## 8.1 결과 상태

| 상태 | 의미 | Observation |
|---|---|---|
| READY | 정상 변환 완료 | 있음 |
| SKIPPED_NOT_PHASE_TAG | Phase 대상이 아님 | 없음 |
| SKIPPED_DISABLED | 비활성 Phase 입력 | 없음 |
| REJECTED_MAPPING | Registry 매핑 오류 | 없음 |
| REJECTED_VALUE | Phase 값 변환 실패 | 없음 |
| REJECTED_TIMESTAMP | 시각 검증 실패 | 없음 |
| REJECTED_QUALITY_CONFLICT | 품질 정보 모순 | 없음 |
| REJECTED_CONTRACT | 입력 계약 위반 | 없음 |

이 결과는 Adapter의 내부 처리 결과이며 Event V2의 Event Type이 아니다.

### 결과 모델

논리적으로 다음 정보를 반환한다.

- status
- observation
- plant_id
- equipment_id
- tag_id
- reason_code
- diagnostic_message

정상 결과에서는 observation이 존재해야 한다.

실패 또는 건너뛰기 결과에서는 observation이 없어야 한다.

---

# 9. 중복 처리와 Idempotency

중복 처리 책임을 계층별로 구분한다.

### Adapter

- 동일한 입력에 동일한 Observation 내용을 생성한다.
- 임의의 Event ID를 생성하지 않는다.
- 자체 Event 이력을 저장하지 않는다.
- 재시도할 때 원천 Timestamp를 변경하지 않는다.

### State Machine

- 기존 확정 상태와 Timestamp를 비교한다.
- 동일 Phase는 Event를 생성하지 않는다.
- Pending Event가 존재하면 기존 Event ID를 유지한다.
- EventStore 영속화 결과에 따라 상태를 확정한다.

### EventStore

- eventId 기준 중복 영속화를 방지한다.

### 추가 검토 사항

**Event ID 기반 Idempotency와 원천 Observation 기반 Idempotency는 동일하지 않다.**

동일한 원천 관측이 이미 처리된 후 재전송되는 상황까지 완전하게 식별하려면 안정적인 Observation Identity가 필요하다.

v1.0에서는 기존 State Machine의 중복·순서 처리 기능을 재사용한다.

원천 Observation ID와 Durable Deduplication의 확장은 별도 설계 항목으로 관리한다.

---

# 10. 장애 처리

## 10.1 장애 유형별 정책

| 장애 | Adapter 처리 | 확정 상태 |
|---|---|---|
| Phase 매핑 없음 | 입력 거부 | 변경 없음 |
| 잘못된 Phase 값 | 입력 거부 | 변경 없음 |
| Source Timestamp 없음 | 입력 거부 | 변경 없음 |
| BAD Quality | State Machine 전달 가능 | 변경 없음 |
| STALE Quality | State Machine 전달 가능 | 변경 없음 |
| Registry 불일치 | 입력 거부 | 변경 없음 |
| EventStore 장애 | State Machine 책임 | 변경 없음 |
| AAS 장애 | Dispatcher/Projector 책임 | EventStore 확정 이력 유지 |

## 10.2 Fail-Closed 원칙

Adapter는 다음 행동을 하지 않는다.

- 오류 발생 시 마지막 정상 Phase를 새 관측값처럼 생성
- 누락된 Timestamp를 현재 시각으로 대체
- 알 수 없는 Phase를 임의로 RUNNING으로 변환
- Registry 불일치를 무시하고 상태 전이 진행
- EventStore 저장 성공을 추정

오류가 발생하면 명확한 진단 결과를 반환한다.

---

# 11. Runtime 연결 방식

## 11.1 Adapter 인터페이스

논리적 인터페이스는 다음과 같다.

**입력**

- Canonical Telemetry Record
- 읽기 전용 Phase Registry Snapshot
- Source Identity Context

**출력**

- Adapter Result
- 정상인 경우 기존 Observation

## 11.2 호출 순서

1. Collector가 Canonical Telemetry를 생성한다.
2. Collector가 Data Quality를 확정한다.
3. 기존 Telemetry 저장 경로를 수행한다.
4. Phase Input Adapter가 Telemetry를 검사한다.
5. READY이면 Observation을 생성한다.
6. Runtime 호출 계층이 State Machine에 Observation을 전달한다.
7. State Machine이 ProcessResult를 반환한다.
8. Runtime 호출 계층이 처리 결과를 기록한다.

여기서 중요한 점은 Telemetry 저장과 EventStore 저장이 서로 다른 책임이라는 것이다.

두 저장소를 하나의 트랜잭션으로 묶지 않는다.

또한 Telemetry 저장 실패를 무조건 Phase 처리 성공 또는 실패로 해석하지 않는다.

Collector의 Partial Failure 정책과 Phase Runtime 전달 정책은 별도로 정의해야 한다.

---

# 12. 복구 및 Replay

Adapter는 복구 시에도 같은 변환 규칙을 사용한다.

다만 Replay에는 두 가지 목적이 존재한다.

### A. Runtime State Recovery

목적은 EventStore에 확정된 Event를 기준으로 Runtime State를 복원하는 것이다.

이 경우 Adapter를 사용하지 않는다.

기존 Recovery 경로를 유지한다.

### B. Telemetry Reprocessing

목적은 과거 Telemetry를 다시 Phase Observation으로 변환하는 것이다.

이 경우 Adapter를 사용할 수 있다.

그러나 과거 Telemetry를 운영 중인 State Machine에 무조건 재입력하면 안 된다.

다음 조건이 필요하다.

- 명시적인 Replay 실행 모드
- 원천 시간 순서 보장
- 당시 적용된 매핑 정책 확인
- 기존 Event와 중복 여부 확인
- 운영 EventStore에 대한 쓰기 차단 또는 별도 승인

**v1.0에서는 운영 EventStore에 대한 자동 Telemetry Replay를 구현하지 않는다.**

---

# 13. Multi-Source 확장 전략

현재는 설비별 하나의 Authoritative Phase Source를 사용한다.

향후 확장 구조는 다음과 같다.

- PLC A / Collector A
- PLC B / Collector B
- Simulator
- APC / Orchestrator

각 Source는 동일한 Canonical Observation 구조로 정규화할 수 있다.

그러나 서로 다른 Source의 관측을 곧바로 State Machine에 병렬 전달하지 않는다.

향후 Source Arbitration 계층에서 다음 사항을 결정한다.

1. 활성 Authoritative Source
2. Source 우선순위
3. Source Health
4. Failover 조건
5. 전환 시점의 Ordering 기준

이 기능은 Adapter에 포함하지 않는다.

Adapter는 Source Identity를 보존하고, Source 선택 정책의 결과를 따르는 역할만 수행한다.

---

# 14. 테스트 설계

## 14.1 단위 테스트

| ID | 테스트 | 기대 결과 |
|---|---|---|
| PA-001 | 정상 문자열 Phase | READY |
| PA-002 | 정상 숫자 Phase | READY |
| PA-003 | 일반 Telemetry Tag | SKIPPED |
| PA-004 | 비활성 Phase Tag | SKIPPED |
| PA-005 | Registry 매핑 불일치 | REJECTED |
| PA-006 | 알 수 없는 Phase 값 | REJECTED |
| PA-007 | source_timestamp NULL | REJECTED |
| PA-008 | Timestamp 역전 | REJECTED |
| PA-009 | GOOD Quality | READY |
| PA-010 | BAD Quality | Observation 생성, 상태 전이 차단 |
| PA-011 | STALE Quality | Observation 생성, 상태 전이 차단 |
| PA-012 | Source Quality 충돌 | REJECTED |
| PA-013 | batch_id NULL | READY |
| PA-014 | UTC 변환 | 정상 |
| PA-015 | 동일 입력 재처리 | 동일 Observation 내용 |
| PA-016 | 잘못된 Source Identity | REJECTED |

## 14.2 통합 테스트

| ID | 시나리오 | 검증 대상 |
|---|---|---|
| PI-001 | Collector → Adapter | 입력 계약 |
| PI-002 | Adapter → State Machine | Observation 호환성 |
| PI-003 | 초기 GOOD Observation | 초기 Event 영속화 |
| PI-004 | 동일 Phase 반복 | No Event |
| PI-005 | 허용된 Phase 전이 | ALLOW |
| PI-006 | 경고 Phase 전이 | WARN |
| PI-007 | 거부된 Phase 전이 | DENY |
| PI-008 | EventStore 저장 실패 | 상태 전진 방지 |
| PI-009 | EventStore 재시도 | 동일 Event ID 유지 |
| PI-010 | Out-of-order 입력 | 이전 상태 유지 |
| PI-011 | Recovery 이후 입력 | 상태 정합성 |
| PI-012 | AAS Projection | 확정 상태 반영 |

---

# 15. 구현 범위

## 신규 구현 대상

**Phase Input Adapter 모듈**

책임:
- 입력 계약 검사
- Registry 조회
- Phase 값 정규화
- Timestamp 변환
- Quality 매핑
- Observation 생성
- Adapter Result 반환

**Phase Mapping Configuration**

책임:
- Phase 태그 지정
- 원천값 매핑
- Source 역할 정의
- 활성화 설정

**Adapter 단위 테스트**

책임:
- 정상 입력 검증
- 오류 및 경계조건 검증
- 기존 Observation 호환성 확인

## 기존 구현 유지

- `models.py`
- `state_machine.py`
- `transition_policy.py`
- `validate_event.py`
- Event V2 Schema
- EventStore
- Dispatcher
- AAS Projector

기존 모델을 확장해야 하는 요구가 실제 테스트에서 확인되기 전에는 수정하지 않는다.

---

# 16. 구현 전 검증 게이트

설계가 완료되었다고 바로 Collector에 연결하지 않는다.

다음 조건을 먼저 확인한다.

**Gate 1. Registry**

- 15개 설비의 Phase 입력 후보 확인
- Tag Registry와 매핑 검증
- 설비별 Authoritative Source 확정

**Gate 2. Contract**

- Telemetry v2.1 실제 데이터 구조 확인
- Observation 필수 필드 충족
- Timestamp와 Quality 변환 검증

**Gate 3. Runtime**

- 기존 State Machine 테스트 통과
- Adapter 단위 테스트 통과
- Adapter → State Machine 통합 테스트 통과

**Gate 4. Controlled Integration**

- 단일 설비부터 연결
- 기존 Collector 저장 경로 영향 확인
- EventStore 정합성 확인
- AAS 최종 상태 확인

각 Gate를 통과한 뒤 다음 단계로 진행한다.

---

# 17. 최종 설계 결정

| 항목 | 결정 |
|---|---|
| 입력 계약 | Telemetry Contract v2.1 |
| 출력 계약 | 기존 Observation |
| 별도 Observation 모델 | 만들지 않음 |
| Adapter 영속 저장소 | 만들지 않음 |
| Phase 매핑 | 기존 Registry 기반 |
| Timestamp 누락 | 확정 상태 전이 차단 |
| Quality | 기존 Enum 재사용 |
| Ordering | 기존 State Machine 책임 |
| Transition Policy | 기존 Evaluator 책임 |
| Event 생성 | 기존 State Machine 책임 |
| EventStore | 기존 SoR 유지 |
| Recovery | EventStore 기반 |
| Multi-Source | 향후 Arbitration 계층 |
| 초기 적용 범위 | 단일 설비 Controlled Integration |

**결론**

Phase Input Adapter v1.0은 새로운 상태 관리 시스템이 아니다.

기존 Collector와 State Machine 사이의 의미적 경계를 명확하게 만드는 변환 컴포넌트다.

이를 통해 기존 검증 결과를 보존하면서 실제 Telemetry 기반 Equipment Phase 처리로 확장한다.