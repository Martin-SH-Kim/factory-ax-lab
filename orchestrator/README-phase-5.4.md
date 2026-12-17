# Factory AX Lab V2 / Phase 5.4 Workflow Engine

## 적용 범위

이 배포본은 **기존 Phase 5.3.2 Repository에 추가하는 파일만** 포함합니다.
기존 `orchestrator/store/workflow_repository.py`, `schema_v1.sql`, EventStore, Dispatcher, AAS, Dashboard는 변경하지 않습니다.

## 신규 파일

- `orchestrator/engine/workflow_engine.py`: 순차 실행 및 Repository 계약 연결
- `orchestrator/engine/equipment_phase_definition_v1.json`: 정의 v1.0.0
- `orchestrator/activities/observation.py`: 읽기 전용 Activity 함수와 주입형 포트
- `orchestrator/tests/test_workflow_engine.py`: FakeRepository 기반 계약 테스트

## 실행 검증 (PowerShell 7)

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
.\.venv\Scripts\python.exe -m pytest .\orchestrator\tests\test_workflow_engine.py -v
.\.venv\Scripts\python.exe -m pytest .\orchestrator\tests\test_workflow_repository.py -v
```

## 엔진 계약

- `WorkflowEngine(repository, ports, owner_id, lease_seconds=30)`
- `run_one(instance_id, event)`은 PENDING 또는 재시도 시각이 지난 WAITING_RETRY Instance만 실행
- Step 성공은 `finish_step`을 통해 영속화하고, 이미 성공한 Step은 건너뜀
- 일시적 Activity 오류는 `WAITING_RETRY`, 영구 오류는 `FAILED`
- 마지막 `PersistResult` 성공과 `COMPLETED`는 Repository의 단일 트랜잭션
- `recover()`는 Repository의 만료 Lease 복구를 호출, `due()`는 실행 가능 목록 조회
- 외부 시스템 조회는 `ObservationPorts`에 호출자가 주입. 실제 BaSyx/Registry/EventStore 어댑터는 아직 연결하지 않음

## 중요한 제한

- Phase 5.4는 Engine과 Activity 계약 구현이며, **실제 Event V2 Dispatcher Consumer 연결은 Phase 5.5**.
- `run_one`의 event는 신뢰할 수 있는 호출자가 전달해야 함. 현재 Repository는 Trigger 전체 Payload를 저장하지 않으므로, 재시작 후 실행하려면 기존 EventStore에서 `trigger_event_id`로 다시 읽어와야 함.
- Event V2 실제 필드명/해시 검증은 기존 소스 대조 후 Adapter에서 수행해야 함. 임의로 필드를 추측해 연결하지 않음.
- `ADVANCED`는 외부의 검증 가능한 후속 이벤트 순서 증명이 있을 때만 허용. 그 외에는 `INDETERMINATE`.
- v1은 동기 실행. 장시간 외부 조회 시 Lease 만료 가능성이 있으므로 Activity Timeout을 Lease보다 짧게 보장해야 함. 현재 엔진은 작업 도중 Heartbeat를 자동 실행하지 않음.
- `recover()` 이후 자동 재실행 루프는 포함하지 않음. Phase 5.6에서 Runner 및 Recovery E2E로 검증.
- 테스트는 FakeRepository 기반으로 통과. 실제 SQLite Repository와의 결합 테스트는 사용자 환경에서 별도로 수행해야 함.
