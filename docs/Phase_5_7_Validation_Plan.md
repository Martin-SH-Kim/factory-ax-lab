# Factory AX Lab V2 | Phase 5.7 EQ-101 통합 검증 계획

**문서 상태:** 검증 계획안 (실행 승인 전)
**대상:** EQ-101, Equipment Phase Event V2, Factory Orchestrator
**전제:** Phase 5.3~5.6의 개별/격리 회귀 테스트 총 38건 통과(각 단계 보고 결과의 합계). 운영 연동 및 실제 AAS 읽기 검증은 별도.

## 1. 목적 및 범위

목표는 기존의 확정된 EventStore와 AAS를 기준으로, EQ-101 Phase Event가 Orchestrator에 **정확히 접수되고, 재실행 가능하며, 결과가 증거에 근거하여 판정되는지** 검증하는 것이다.

**포함**
- 기존 EventStore의 EQ-101 Event V2 및 content_hash 읽기 전용 확인
- 기존 AAS EQ-101 OperationalState 읽기 전용 확인
- Dispatcher/Consumer/Workflow Repository 계약의 정합성 확인
- 격리 DB에서 Event → Workflow Intake → Checkpoint → Workflow Engine 실행
- 실패/재전달/재시작 시 일관성 및 감사 추적

**제외**
- 실제 PLC/OPC UA 쓰기, AAS 업데이트, Historian 변경
- 기존 EventStore와 기존 Consumer Checkpoint의 초기화·수정·마이그레이션
- 기존 `aas-phase-projector`의 진행 위치 변경
- 실제 공장 제어 및 APC 명령

## 2. SoR 및 책임 경계

| 사실/상태 | System of Record | 검증 접근 |
|---|---|---|
| Equipment Phase Event 및 원본 JSON/해시 | 기존 SQLite EventStore | 읽기 전용 |
| AAS 자산 정보 및 현재 OperationalState | 기존 BaSyx AAS | GET만 허용 |
| Consumer 전달 진행 위치 | SQLite Consumer Checkpoint Store | 사전/사후 읽기 전용, 격리 실험에서만 쓰기 |
| Workflow Definition, Instance, Step, Attempt, Transition | 독립 Workflow SQLite Repository | 격리 DB에만 쓰기 |
| Workflow 실행 판단 | Workflow Engine | 읽기 전용 Activity 및 격리 결과 저장 |

Dispatcher는 Event 전달과 Checkpoint, Consumer는 영속 접수, Engine은 Step 실행과 결과 확정을 담당한다. Consumer의 SUCCESS는 **Workflow 접수 Commit**을 의미하며 Workflow 완료를 뜻하지 않는다.

## 3. 선행 게이트 (G0: 환경/계약 감사)

1. 현재 Git 변경 사항, 사용 중인 DB 경로, 백업 및 실행 프로세스를 기록한다.
2. `event-runtime/sqlite_event_store.py`, `consumer_contracts.py`, `event_dispatcher.py`, `sqlite_checkpoint_store.py`의 현재 버전이 앞선 분석과 동일한지 확인한다.
3. Orchestrator Definition의 `workflow_id=equipment-phase-observation`, `workflow_version=1.0.0`, `trigger_event_type=equipment.phase.changed`를 확인한다.
4. **필수 정합성 점검:** 기존 Event V2는 `eventId`, `eventType`, `payload.equipmentId`, `payload.currentPhase` 등 camelCase이며, Phase 5.4 Engine은 snake_case 내부 이벤트를 받는다. 실제 실행 전에 명시적 매핑과 `trigger_content_hash` 검증 경계를 확정한다.
5. **필수 정합성 점검:** 실제 BaSyx OperationalState 응답을 `ObservationPorts.read_aas_state` 계약(`status`, `current_phase`, `phase_event_id`)으로 바꾸는 읽기 전용 Adapter가 존재하고 검증됐는지 확인한다. 없으면 구현·격리 테스트 전에는 실환경 실행 금지.
6. `ADVANCED` 판정에는 EventStore replay cursor `(occurredAt, observedAt, eventId)` 기반의 후속 이벤트 증명이 필요하다. 단순히 현재 Phase가 다르다는 이유로 ADVANCED 처리하지 않는다.
7. 장시간 Activity 호출이 Lease를 초과하지 않도록 Timeout/Heartbeat 전략을 확정한다. 미확정이면 실제 실행 금지.

**G0 통과 기준:** 모든 경계가 문서화되고, 미검증 매핑/어댑터가 남아 있지 않다.

## 4. G1: EQ-101 운영 원본 Read-only 감사

- EventStore에 대해 SQLite URI `mode=ro`, `PRAGMA query_only=ON` 사용. 초기화 API 호출 금지.
- EQ-101 Event를 `plant_id`, `equipment_id`로 필터링해 식별자, 종류, 시간 순서, content_hash 무결성 확인.
- `equipment.phase.changed` 중 유효한 표본을 선택한다. 실제 값은 조회 결과에서 결정하며 임의로 만들지 않는다.
- 기존 `aas-phase-projector`와 신규 `factory-orchestrator`의 Checkpoint 현황을 조회한다. 신규 Consumer Checkpoint가 없을 수 있으며, 이는 정상적인 최초 접수 상태일 수 있다.
- BaSyx EQ-101 OperationalState를 GET으로 읽고 현재 Phase 및 이를 입증하는 Event ID/커서가 실제로 제공되는지 확인한다.
- 각 조회의 시각과 데이터 원본을 기록한다. EventStore와 AAS가 서로 다른 시점의 상태일 수 있음을 명시한다.

**G1 통과 기준:** 원본 이벤트 해시/ID 일치, AAS 읽기 성공, 원본 DB 및 Checkpoint 불변. AAS가 필요한 증거를 제공하지 못하면 관찰 판정은 INDETERMINATE로 제한한다.

## 5. G2: 격리된 실제 이벤트 접수 검증

1. 운영 EventStore에서 검증된 EQ-101 이벤트를 **읽기 전용으로** 획득한다.
2. 별도 임시 Workflow DB와 별도 임시 Checkpoint DB를 생성한다. 운영 경로와 물리적으로 분리한다.
3. 버전 고정된 Workflow Definition을 격리 DB에 등록한다.
4. 기존 `EquipmentPhaseEventDispatcher`에 신규 `OrchestratorConsumer`를 연결한다.
5. `EventStoreHashReader`는 운영 EventStore를 읽기 전용으로 조회하되, Consumer의 `accept()`는 격리 Workflow DB에만 기록한다.
6. ConsumerResult가 `SUCCESS`이고 Workflow Instance/5 Step/최초 Transition이 Commit된 뒤에만 격리 Checkpoint가 진행됐는지 확인한다.
7. 동일 이벤트를 다시 전달하여 `ALREADY_APPLIED`와 단일 Workflow Instance를 확인한다.
8. 비대상 Event는 `SKIPPED`로 처리되며 Workflow Instance를 생성하지 않는지 확인한다.

**G2 통과 기준:** 단일 Event → 단일 Workflow Instance, 정확한 해시, 독립 Checkpoint, Commit 선행 순서 준수.

## 6. G3: EQ-101 읽기 전용 Workflow 실행

- G0에서 검증된 내부 이벤트 매핑을 통해 Engine을 호출한다.
- `ValidateTrigger` → `ResolveEquipment` → `ReadAASState` → `EvaluateObservation` → `PersistResult` 순서를 확인한다.
- `ResolveEquipment`는 EQ-101 자산 식별만 수행하고 기준정보를 변경하지 않는다.
- `ReadAASState`는 실제 AAS GET만 호출한다. 읽기 실패는 분류 가능한 오류로 기록한다.
- `EvaluateObservation` 결과:
  - **MATCHED:** AAS가 해당 Event ID와 Phase를 모두 일치시킨다는 증거가 있을 때.
  - **ADVANCED:** AAS의 현재 Event가 해당 Trigger 이후라는 신뢰할 수 있는 EventStore 순서 증명이 있을 때.
  - **INDETERMINATE:** 일치 또는 후속성 증거가 부족할 때. 성공적으로 관찰을 마쳤다는 것과 상태가 일치한다는 것은 구분한다.
- `PersistResult`는 독립 Workflow DB의 결과만 확정한다. AAS를 갱신하지 않는다.
- 완료된 Step을 재실행하지 않고 Attempt, Transition, 최종 결과가 영속화되는지 확인한다.

**G3 통과 기준:** 최종 Workflow 상태와 관찰 결과가 저장되고, 각 판정에 증거가 연결된다. INDETERMINATE 자체는 무조건 실패가 아니라 증거 부족을 드러내는 유효한 결과일 수 있다.

## 7. G4: 장애/재전달/복구 검증 (격리 DB만)

| 시나리오 | 기대 결과 |
|---|---|
| Workflow Commit 후 Checkpoint 실패 | Checkpoint 불변, 재전달 시 Instance 중복 없음 |
| Workflow Commit 전 저장 실패 | 성공 ACK 금지, Checkpoint 진행 금지 |
| Hash 불일치/이벤트 변조 | Workflow 접수 금지, 오류 및 정지 |
| Engine 중단/Lease 만료 | 이전 Generation 거부, 미완료 Attempt 복구 |
| 이미 성공한 Step 존재 | 성공한 Step 재실행 금지 |
| 3회 시도 한도 초과 | FAILED 종결, 무한 재시도 방지 |
| AAS 일시적 조회 장애 | 분류된 Retry, 운영 AAS 변경 없음 |
| Checkpoint 독립성 | `aas-phase-projector` 진행 위치 불변 |

실제 운영 DB에 실패 주입을 하지 않는다. 테스트용 자식 프로세스만 강제 종료한다.

**G4 통과 기준:** 데이터 유실/중복 Instance/Checkpoint 선행 진행이 없고 복구 후 결과가 결정적이다.

## 8. G5: 사후 감사 및 최종 승인

- 운영 EventStore의 표본 행 수/해시 및 운영 Checkpoint를 사전 스냅샷과 비교한다.
- AAS EQ-101 상태를 다시 GET하고, 이 테스트가 어떤 AAS 쓰기도 수행하지 않았음을 확인한다.
- 격리 Workflow DB에서 Instance 1개, 예상 Step 5개, Attempt/Transition 이력과 최종 observation_result를 감사한다.
- 테스트 산출물(경로, 실행 시각, 표본 Event ID, 해시, 결과, 오류, 재현 명령)을 기록한다.
- 임시 DB는 필요한 감사 자료를 확보한 뒤 폐기한다. 운영 DB에 대한 신규 Checkpoint는 생성하지 않는다.

**최종 PASS:** G0~G5 모두 통과하고 원본 불변성, 정확한 이벤트 증거, 영속 접수, Checkpoint 독립성, Workflow 완료/복구가 입증된다.

**HOLD:** AAS 매핑·Event V2 정합성·Lease 정책 등 선행 조건이 미검증.

**FAIL:** 해시/ID 불일치, 운영 DB 변경, 잘못된 ACK, 중복 Instance, 정합성 오류 또는 복구 실패.

## 9. 권장 실행 순서와 중단 기준

1. **먼저 G0/G1만 실행:** 모든 작업은 읽기 전용.
2. 결과 검토 후 G2: 격리 DB에서 실제 Event 접수.
3. G2 통과 후 G3: 실제 AAS GET 기반 Workflow 실행.
4. G3 통과 후 G4: 격리 장애 주입.
5. G5 감사 후 최종 판정.

각 게이트가 실패하거나 판단 불가하면 다음 단계로 진행하지 않는다. 운영 시스템의 설정/데이터를 변경하는 명령은 이 계획에 포함하지 않는다.

## 10. 현재 검증 상태

- Phase 5.3 Repository: 8건 PASS (사용자 보고)
- Phase 5.4 Engine: 5건 PASS (사용자 보고)
- Phase 5.5 Hash Reader: 8건 PASS (사용자 보고)
- Phase 5.5 Consumer: 8건 PASS (사용자 보고)
- Phase 5.5 격리 Dispatcher 통합: 5건 PASS (사용자 보고)
- Phase 5.6 Recovery E2E: 4건 PASS (사용자 보고)
- **Phase 5.7: 미실행. G0 사전 계약 감사부터 시작.**
