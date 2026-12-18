# Factory Orchestrator v1.0
## Workflow Execution Contract

### 1. 기본 원칙

Factory Orchestrator는 기존 EventStore와 Dispatcher를 재사용한다.

- EventStore는 확정된 공장 이벤트의 System of Record다.
- Dispatcher는 이벤트 전달과 Consumer Checkpoint를 관리한다.
- Orchestrator는 Workflow 실행을 관리한다.
- Workflow Execution Store는 Workflow 실행 상태의 System of Record다.
- AAS는 자산 상태를 표현하며, Orchestrator는 이를 읽기 전용으로 조회한다.

**Workflow 접수와 Workflow 실행은 서로 독립적인 생명주기를 가진다.**

---

## 2. Workflow Definition Contract

Workflow Definition은 실행 가능한 작업의 순서와 정책을 정의한다.

### 필수 속성

| 속성 | 의미 |
|---|---|
| workflow_id | Workflow 정의 식별자 |
| workflow_version | 정의 버전 |
| trigger_event_type | 시작 이벤트 유형 |
| enabled | 활성화 여부 |
| execution_mode | 실행 방식 |
| steps | 실행 단계 |
| retry_policy | 재시도 정책 |
| timeout_policy | 시간 제한 정책 |

### 첫 번째 Workflow 정의

| 항목 | 확정값 |
|---|---|
| workflow_id | equipment-phase-observation |
| workflow_version | 1.0.0 |
| trigger_event_type | equipment.phase.changed |
| execution_mode | SEQUENTIAL |
| enabled | true |
| activity_mode | READ_ONLY |

### 실행 단계

1. ValidateTrigger
2. ResolveEquipment
3. ReadAASState
4. EvaluateObservation
5. PersistResult

각 단계는 고유한 Step ID를 가진다.

Workflow Definition은 실행 도중 변경되지 않는다.

새 버전이 배포되더라도 기존 Workflow Instance는 생성 당시 확정된 Definition Version을 사용한다.

기존 버전의 실행 정의는 미완료 Workflow가 남아 있는 동안 보존해야 한다.

---

## 3. Workflow Instance Identity Contract

각 Workflow 실행은 고유한 Instance를 가진다.

### 필수 식별자

| 속성 | 의미 |
|---|---|
| workflow_instance_id | 개별 Workflow 실행 식별자 |
| workflow_id | Workflow 정의 |
| workflow_version | 실행 정의 버전 |
| trigger_event_id | 원본 Event ID |
| trigger_event_type | 원본 Event Type |
| equipment_id | 대상 설비 |
| created_at | Instance 생성 시각 |

### 멱등성 계약

Workflow Instance의 논리적 고유성은 다음 조합으로 결정한다.

**trigger_event_id + workflow_id + workflow_version**

동일한 조합이 다시 전달되면 새로운 Instance를 생성하지 않는다.

기존 Instance를 반환한다.

단, 동일한 논리 키에 서로 다른 Trigger 내용이 전달되면 정상적인 중복으로 처리하지 않고 충돌로 거부한다.

### 추가 원칙

- Event ID는 기존 Event V2 값을 그대로 사용한다.
- Workflow Instance ID는 별도로 생성한다.
- Event ID를 Workflow Instance ID로 대체하지 않는다.
- 중복 방지는 메모리가 아니라 영속 저장소의 고유성 제약으로 보장한다.

---

## 4. Workflow State Contract

Workflow Instance는 다음 상태를 가진다.

| 상태 | 의미 |
|---|---|
| PENDING | 영속적으로 접수됨 |
| RUNNING | 실행 중 |
| WAITING_RETRY | 재시도 대기 |
| COMPLETED | 모든 필수 단계 완료 |
| FAILED | 자동 복구가 종료된 실패 |
| BLOCKED | 운영 개입 또는 외부 조건 해결 대기 |

### 허용 상태 전이

| 현재 상태 | 다음 상태 | 조건 |
|---|---|---|
| PENDING | RUNNING | 실행 소유권 획득 |
| RUNNING | COMPLETED | 모든 단계 완료 |
| RUNNING | WAITING_RETRY | 재시도 가능한 실패 |
| RUNNING | FAILED | 영구 실패 또는 재시도 소진 |
| RUNNING | BLOCKED | 외부 조건 또는 운영 개입 필요 |
| WAITING_RETRY | RUNNING | 재시도 시각 도달 |
| WAITING_RETRY | FAILED | 재시도 한도 초과 |
| BLOCKED | PENDING | 명시적 재개 승인 |

COMPLETED와 FAILED는 v1.0의 종료 상태다.

FAILED 상태를 다시 실행하려면 향후 별도의 명시적 재처리 계약을 사용한다.

**종료 상태의 Workflow를 자동으로 PENDING으로 되돌리지 않는다.**

프로세스가 종료되어 RUNNING 상태가 남아 있으면, Recovery Coordinator가 실행 소유권과 마지막 영속 상태를 확인한 뒤 복구 전이를 수행한다.

---

## 5. Activity Execution Contract

모든 Activity는 동일한 실행 계약을 따른다.

### 입력

| 속성 | 의미 |
|---|---|
| workflow_instance_id | 실행 Instance |
| step_id | 실행 단계 |
| attempt_number | 실행 시도 번호 |
| trigger_event_id | 원본 이벤트 |
| equipment_id | 대상 설비 |
| workflow_context | 이전 단계의 확정 결과 |

### 출력

| 속성 | 의미 |
|---|---|
| step_id | 실행 단계 |
| execution_status | 단계 실행 결과 |
| result | 실행 결과 |
| error_code | 오류 코드 |
| retryable | 재시도 가능 여부 |
| started_at | 실행 시작 시각 |
| completed_at | 실행 완료 시각 |

### Activity 상태

- PENDING
- RUNNING
- SUCCEEDED
- FAILED
- WAITING_RETRY

### 실행 원칙

1. Activity는 하나의 명확한 책임만 가진다.
2. 성공 결과는 다음 단계로 이동하기 전에 영속화한다.
3. 이미 성공한 단계는 복구 시 재실행하지 않는다.
4. 재시도는 동일한 Workflow Instance와 Step ID를 유지한다.
5. 재시도할 때 Attempt Number만 증가한다.
6. 외부 시스템 호출 중에는 Workflow Store의 쓰기 트랜잭션을 유지하지 않는다.
7. v1.0 Activity는 외부 시스템을 변경하지 않는다.

---

## 6. Dispatcher ACK Contract

Dispatcher와 Orchestrator 사이의 성공 기준을 명확하게 정의한다.

### 접수 순서

1. Dispatcher가 Event V2 전달
2. Orchestrator Consumer가 이벤트 계약 검증
3. Workflow Trigger 조건 평가
4. Workflow Instance 생성 또는 기존 Instance 확인
5. Workflow Store Commit 완료
6. Orchestrator Consumer가 성공 반환
7. Dispatcher가 기존 Checkpoint 저장

### ACK 의미

**ACK는 Workflow의 실행 완료가 아니라, 이벤트의 안전한 접수 또는 명시적으로 허용된 무작업 처리가 완료되었음을 의미한다.**

### 처리 결과

| 결과 | Dispatcher 처리 |
|---|---|
| ACCEPTED | 성공 반환 |
| ALREADY_ACCEPTED | 성공 반환 |
| IGNORED_BY_POLICY | 정책에 따라 성공 반환 |
| INVALID_EVENT | 기존 Dispatcher의 거부·격리 계약 적용 |
| STORE_FAILURE | 성공 반환 금지 |
| TRANSIENT_FAILURE | 재전달 가능 상태 유지 |
| IDEMPOTENCY_CONFLICT | 성공 반환 금지, 충돌 기록 및 차단 |

IGNORED_BY_POLICY는 해당 이벤트가 현재 Workflow의 Trigger 대상이 아님을 의미한다.

정책에 따라 무시한 이벤트를 다시 Workflow로 처리하려면 별도 재처리 절차가 필요하다.

INVALID_EVENT와 IDEMPOTENCY_CONFLICT는 단순히 무한 재시도하지 않는다. 기존 Dispatcher의 거부 이벤트 영속화 및 차단 정책과 일치시킨다.

### 장애 원칙

Workflow Store Commit이 확인되지 않았다면 Dispatcher에 성공을 반환하지 않는다.

Workflow Store Commit 이후 Checkpoint 저장에 실패하면 이벤트가 재전달될 수 있다.

재전달된 이벤트는 기존 Workflow Instance를 찾아 중복 생성 없이 처리한다.

---

## 7. Workflow Store Transaction Contract

Workflow Store는 다음 원칙을 따른다.

### 원자적으로 처리할 작업

- Workflow Instance 최초 생성
- Trigger 멱등성 확인
- Workflow 상태 전이
- Activity 실행 결과 확정
- 다음 단계 진행 위치 갱신

관련 상태가 함께 변경되어야 하는 경우 하나의 트랜잭션으로 처리한다.

### 금지 사항

- Workflow 상태 저장과 외부 HTTP 호출을 하나의 장시간 트랜잭션으로 묶지 않는다.
- EventStore 데이터를 Workflow Store에 통째로 복제하지 않는다.
- Dispatcher Checkpoint를 Workflow Store에서 독립적으로 수정하지 않는다.
- 메모리 상태만으로 Workflow 완료를 확정하지 않는다.

### 실행 소유권

Workflow Instance에는 실행 소유권을 표현하는 논리적 필드를 둔다.

- owner_id
- lease_expires_at
- execution_generation

실행 소유권 획득과 갱신은 원자적 조건부 변경으로 수행한다.

오래된 실행 소유자가 새 소유자의 상태를 덮어쓰지 못하도록 execution_generation을 검증한다.

v1.0은 단일 Worker로 실행하지만, 이 계약은 향후 다중 Worker 확장을 고려한다.

---

## 8. Retry Contract

재시도는 오류의 성격에 따라 결정한다.

### 오류 분류

| 오류 | 처리 |
|---|---|
| 일시적 네트워크 장애 | RETRY |
| AAS 일시적 연결 실패 | RETRY |
| Timeout | RETRY |
| Workflow Store 일시적 잠금 | 제한적 RETRY |
| 잘못된 Event Schema | NON_RETRYABLE |
| 잘못된 Workflow Definition | NON_RETRYABLE |
| 등록되지 않은 Equipment | 정책에 따른 BLOCKED 또는 FAILED |
| 멱등성 충돌 | BLOCKED |
| 필수 데이터의 영구적 구조 오류 | FAILED |

### 초기 재시도 정책

- 최대 실행 시도: 3회
- 최초 재시도 지연: 5초
- 두 번째 재시도 지연: 15초
- 세 번째 실행 실패 시 자동 재시도 종료
- 개별 외부 조회 Timeout: 3초

재시도 횟수는 첫 실행을 포함한 총 Attempt 기준으로 계산한다.

즉, 최초 실행 1회와 재시도 2회를 허용한다.

이 수치는 v1.0의 초기 운영 정책이며 향후 Workflow Definition별로 변경할 수 있다.

---

## 9. Recovery Contract

Recovery Coordinator는 재시작 시 미완료 Workflow를 확인한다.

### 복구 대상

- PENDING
- RUNNING
- WAITING_RETRY

BLOCKED는 자동 복구 대상에서 제외한다.

### 복구 절차

1. Workflow Store 접근 가능 여부 확인
2. 저장된 Workflow Definition Version 확인
3. 미완료 Workflow 조회
4. 실행 소유권 확인
5. 만료된 실행 소유권 회수
6. 마지막 성공 Activity 확인
7. 다음 실행 가능한 Activity 결정
8. Workflow 재개

### 복구 불변조건

- 완료된 Activity 결과는 보존한다.
- 완료된 Workflow는 재실행하지 않는다.
- 같은 Workflow Instance를 중복 생성하지 않는다.
- 이전 실행 소유자의 지연된 결과를 거부한다.
- 복구 불가능한 상태는 조용히 건너뛰지 않고 BLOCKED로 기록한다.

---

## 10. Equipment Phase Observation Contract

첫 Workflow는 다음 다섯 단계를 실행한다.

| 단계 | Activity | 성공 조건 |
|---|---|---|
| 1 | ValidateTrigger | Event V2 유효 |
| 2 | ResolveEquipment | Registry에서 설비 확인 |
| 3 | ReadAASState | OperationalState 정상 조회 |
| 4 | EvaluateObservation | 관찰 결과 판정 완료 |
| 5 | PersistResult | Workflow 결과 영속화 |

### 관찰 결과

| 결과 | 의미 |
|---|---|
| MATCHED | AAS가 Trigger Event의 상태를 표현 |
| ADVANCED | 이후 이벤트 반영이 확인됨 |
| INDETERMINATE | 관계를 확정할 근거 부족 |

ADVANCED 판정에는 Event ID와 이벤트 순서의 검증 가능한 근거가 필요하다.

단순히 CurrentPhase가 다르다는 이유만으로 ADVANCED 또는 오류로 판정하지 않는다.

### 결과 저장

관찰 결과는 Workflow Execution Store에 기록한다.

AAS의 상태를 변경하지 않는다.

EventStore에 새로운 Equipment Phase Event를 생성하지 않는다.

---

## 11. 버전 및 시간 계약

### 버전

- Workflow Definition Version은 실행 중 고정한다.
- Event V2는 기존 계약을 유지한다.
- Activity 결과 계약 변경 시 호환성을 검토한다.
- 실행 중인 Workflow의 정의를 묵시적으로 변경하지 않는다.

### 시간

- Workflow 내부 영속 시각은 UTC 기준으로 저장한다.
- Event의 occurred_at, observed_at은 원본 의미를 유지한다.
- AAS의 PhaseOccurredAt과 PhaseObservedAt을 혼동하지 않는다.
- Retry와 Lease 판단에는 현재 시각 및 영속 상태를 사용한다.
- Timestamp만으로 이벤트의 확정 순서를 추정하지 않는다.

---

## 12. 완료 조건

Phase 5.2 계약은 다음을 충족해야 한다.

1. 동일 Event 재전달 시 중복 Workflow 생성 방지
2. Workflow Store Commit 전 ACK 금지
3. Checkpoint 실패 후 안전한 재전달
4. Workflow 단계별 상태 영속화
5. 재시도 가능 오류와 영구 오류 구분
6. 재시작 후 미완료 Workflow 복구
7. 완료된 Activity의 불필요한 재실행 방지
8. 실행 소유권 충돌 방지
9. 기존 EventStore와 AAS 데이터 변경 없음
10. 기존 Dispatcher 계약과 호환

**이 계약을 Phase 5.3 이후 구현의 기준으로 사용한다.**