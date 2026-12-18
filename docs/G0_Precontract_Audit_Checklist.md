# Factory AX Lab V2 | Phase 5.7 G0 사전 계약 감사 체크리스트

- **대상:** EQ-101 / Factory Orchestrator / Event V2 / BaSyx AAS
- **상태:** 실행 전 점검용, 미검증 항목은 PASS로 간주하지 않음
- **검증 원칙:** Read-only / 기존 SoR 불변 / 증거 기반 판정 / Fail Closed
- **판정:** PASS = 증거로 확인, HOLD = 미확인·보완 필요, FAIL = 계약 위반, N/A = 근거를 기록한 비적용

> 이 문서의 체크박스는 작업 완료를 의미하지 않는다. 실제 결과를 기록하면서 체크한다.

## G0-01. 환경 및 변경 경계

- [ ] G0-01-01 프로젝트 루트, Python/pytest/PowerShell 버전 확인
- [ ] G0-01-02 Git 현재 브랜치, HEAD, 작업 트리 변경 사항 기록
- [ ] G0-01-03 실제 EventStore / Checkpoint / Workflow DB 경로를 각각 확인
- [ ] G0-01-04 운영 DB와 테스트 임시 DB가 서로 다른 경로인지 확인
- [ ] G0-01-05 기존 EventStore·Checkpoint·AAS를 변경하는 작업이 계획에 없는지 확인
- [ ] G0-01-06 프로세스/서비스 실행 상태 및 검증 시점 기록
- [ ] G0-01-07 복구 기준(백업 존재 여부, 장애 시 중단 절차) 확인

**증거:** `git status`, 버전 출력, 경로 목록, 서비스 상태(민감정보 제거)

## G0-02. System of Record 및 소유권

- [ ] G0-02-01 Phase Event 사실의 SoR = 기존 EventStore
- [ ] G0-02-02 자산 기준정보 및 현재 OperationalState = BaSyx AAS
- [ ] G0-02-03 Consumer 진행 위치 = Consumer별 Checkpoint Store
- [ ] G0-02-04 Workflow 정의·인스턴스·Step·Attempt·Transition = Workflow Repository
- [ ] G0-02-05 Orchestrator는 Event 사실 및 AAS 현재 상태를 중복 SoR로 만들지 않음
- [ ] G0-02-06 Dispatcher는 Checkpoint를, Consumer는 영속 접수를, Engine은 Step 실행을 담당

**증거:** 구성요소 책임표, 실제 코드의 읽기/쓰기 경계

## G0-03. Event V2 / EventStore 계약

- [ ] G0-03-01 실제 이벤트 필드 `eventId`, `eventType`, `eventVersion`, `plantId` 확인
- [ ] G0-03-02 `payload.processId`, `payload.equipmentId`, `payload.previousPhase`, `payload.currentPhase` 확인
- [ ] G0-03-03 `occurredAt`, `observedAt`, `eventId` 순서 커서 확인
- [ ] G0-03-04 EventStore `event_id`, `event_json`, `content_hash` 조회 계약 확인
- [ ] G0-03-05 원본 `event_json` UTF-8 SHA-256과 저장된 `content_hash` 비교 규칙 확인
- [ ] G0-03-06 전달 이벤트와 저장 이벤트의 의미적 동일성 검증 확인
- [ ] G0-03-07 EventStore 접근에 `mode=ro`, `PRAGMA query_only=ON` 적용 확인
- [ ] G0-03-08 원본 해시를 임의 재직렬화 결과로 대체하지 않는지 확인
- [ ] G0-03-09 Event ID, Event Type, Plant/Equipment ID 불일치 시 접수 차단 확인

**증거:** EventStore 코드, Hash Reader 코드, EQ-101 읽기 전용 표본 검사

## G0-04. Dispatcher / Consumer / Checkpoint 계약

- [ ] G0-04-01 실제 `EventConsumer.consumer_id`와 `consume(event) -> ConsumerResult` 일치
- [ ] G0-04-02 `ConsumerResult`의 Consumer ID / Event ID 검증 확인
- [ ] G0-04-03 `SUCCESS`, `ALREADY_APPLIED`, `SKIPPED`에서만 Checkpoint 진행
- [ ] G0-04-04 `RETRYABLE_FAILURE`, `PERMANENT_FAILURE`, 예외에서 Checkpoint 미진행
- [ ] G0-04-05 Workflow Commit 완료 전 SUCCESS 반환 금지
- [ ] G0-04-06 Checkpoint 실패 후 재전달 시 단일 Workflow Instance 유지
- [ ] G0-04-07 `factory-orchestrator`와 `aas-phase-projector` Checkpoint 분리
- [ ] G0-04-08 Stream ID `equipment-phase-events` 사용 확인
- [ ] G0-04-09 기존 Dispatcher 및 운영 Runner를 변경하지 않는 통합 방식 확인

**증거:** Consumer 계약, Dispatcher 코드, Phase 5.5 격리 통합 테스트 결과

## G0-05. Workflow Definition / Repository 계약

- [ ] G0-05-01 Workflow ID `equipment-phase-observation` 확인
- [ ] G0-05-02 Workflow Version `1.0.0` 확인
- [ ] G0-05-03 Trigger `equipment.phase.changed`만 접수 대상인지 확인
- [ ] G0-05-04 Definition 5단계와 Repository Step ID / Activity Type 일치 확인
- [ ] G0-05-05 `accept()` 실제 인자 순서 및 반환값이 Consumer Adapter와 일치
- [ ] G0-05-06 Definition 충돌 및 Trigger 해시 충돌이 멱등 성공으로 오인되지 않음
- [ ] G0-05-07 인스턴스·Step·최초 Transition이 영속 Commit된 뒤 ACK
- [ ] G0-05-08 Consumer 접수와 Engine 실행이 분리됨
- [ ] G0-05-09 Trigger Payload 재조회 및 `trigger_content_hash` 검증 방식 확정

**증거:** Repository 실제 API, Definition JSON, Consumer 코드, DB 트랜잭션 테스트

## G0-06. Engine / Activity / AAS 계약

- [ ] G0-06-01 Event V2 camelCase → Engine snake_case 변환 Adapter 확인
- [ ] G0-06-02 변환 시 Event ID, Type, Equipment, Phase, Hash 보존 확인
- [ ] G0-06-03 BaSyx 실제 OperationalState GET 응답 스키마 확인
- [ ] G0-06-04 AAS 응답 → `status/current_phase/phase_event_id` 변환 확인
- [ ] G0-06-05 AAS 읽기 전용 포트만 사용하고 쓰기 호출 없음 확인
- [ ] G0-06-06 `MATCHED`는 Event ID와 Phase 모두 일치할 때만 판정
- [ ] G0-06-07 `ADVANCED`는 EventStore 후속 커서 증명이 있을 때만 판정
- [ ] G0-06-08 증거 부족 시 `INDETERMINATE`로 처리
- [ ] G0-06-09 Activity Timeout이 Lease보다 짧거나 안전한 갱신 정책 존재
- [ ] G0-06-10 외부 조회 실패 시 Retry/Permanent 오류 분류 확인

**증거:** Engine/Activity 코드, 실제 AAS GET 샘플(민감정보 제거), 매핑 테스트

## G0-07. 복구 및 운영 안전성

- [ ] G0-07-01 Lease 만료 전 다른 Worker가 실행권을 탈취하지 못함
- [ ] G0-07-02 만료 후 이전 Generation의 Commit 차단
- [ ] G0-07-03 미완료 Attempt 복구 및 완료 Step 재실행 방지
- [ ] G0-07-04 최대 3회 시도 한도와 FAILED 종결 확인
- [ ] G0-07-05 Recovery 시 EventStore 원본과 Workflow Trigger를 재검증
- [ ] G0-07-06 실환경 장애 주입·강제 종료·DB 갱신 금지
- [ ] G0-07-07 검증 로그에 비밀정보·토큰·불필요한 원본 Payload 노출 방지

**증거:** Phase 5.6 테스트, Lease/Generation 코드, 실행 계획

## G0-08. 선행 회귀 결과

- [ ] Repository: 8/8 PASS 기록 확인
- [ ] Workflow Engine: 5/5 PASS 기록 확인
- [ ] EventStore Hash Reader: 8/8 PASS 기록 확인
- [ ] Orchestrator Consumer: 8/8 PASS 기록 확인
- [ ] Dispatcher 격리 통합: 5/5 PASS 기록 확인
- [ ] Recovery E2E: 4/4 PASS 기록 확인
- [ ] 변경 이후 영향을 받는 테스트 재실행 여부 확인

**기존 보고 합계:** 38건 PASS. 이 숫자는 G0 승인 또는 실제 EQ-101 검증 통과를 뜻하지 않는다.

## G0 최종 판정 기록

| 항목 | 기록 |
|---|---|
| 감사 실행 일시 | 미기록 |
| Git HEAD / 작업 트리 | 미기록 |
| 대상 EQ-101 Event ID | G1에서 선정 |
| 실제 EventStore 경로 | 확인 전 |
| 실제 Checkpoint 경로 | 확인 전 |
| 격리 Workflow DB 경로 | 확인 전 |
| Event V2 → Engine 매핑 | HOLD: 실환경 검증 전 |
| AAS → ObservationPorts 매핑 | HOLD: 실환경 검증 전 |
| Activity Timeout / Lease | HOLD: 정책 확인 전 |
| G0 최종 상태 | **HOLD (감사 미실행)** |
| G1 진행 승인 | **보류** |

### 판정 규칙

- **PASS:** 모든 필수 항목이 증거와 함께 확인되었고 운영 SoR 쓰기 위험이 없음.
- **HOLD:** 미확인 매핑, 실제 응답 스키마, Timeout/Lease 정책 또는 증거 부족이 있음.
- **FAIL:** 계약 불일치, 잘못된 ACK/Checkpoint, 무결성 오류, 운영 쓰기 위험이 확인됨.
- **N/A:** 항목이 실제로 비적용인 이유와 승인 근거가 기록된 경우에만 사용.

**다음 작업:** G0-01 환경 스냅샷과 G0-03/G0-06 실제 인터페이스 정합성의 읽기 전용 확인부터 시작한다. 체크리스트를 완료하기 전에는 G2/G3 실행을 승인하지 않는다.
