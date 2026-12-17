# Factory AX Lab V2 - Phase 5.3.2 Workflow Repository

독립적인 SQLite Workflow Execution Store 구현입니다. EventStore, Dispatcher, AAS, Collector, Dashboard를 변경하지 않습니다.

## 구성

- `store/schema_v1.sql`: Workflow v1 SQLite DDL (신규 빈 DB 전용)
- `store/workflow_repository.py`: 트랜잭션 기반 Repository
- `tests/test_workflow_repository.py`: 격리 임시 DB 회귀 테스트

## 검증 (PowerShell 7, 프로젝트 루트)

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
.\.venv\Scripts\python.exe -m pytest .\orchestrator\tests\test_workflow_repository.py -v
```

## Repository 제공 계약

- `initialize()` 새 DB 생성 및 schema version 검증
- `register_definition(...)` 버전별 정의 불변 및 해시 검증
- `accept(...)` 접수와 Step 생성 및 최초 감사 기록의 단일 Commit, 멱등성 확인
- `claim(...)`, `renew(...)` Lease / Generation 기반 소유권 관리
- `start_step(...)` Step 시작과 Attempt 생성 원자화
- `finish_step(...)` Attempt + Step + 최종 Workflow 상태의 원자적 확정
- `recover_expired(...)` 만료된 실행 중단 기록, Generation 무효화 및 재시도 또는 실패
- `due(...)`, `get(...)`, `steps(...)`, `attempts(...)`, `transitions(...)` 조회

## 중요 제약

1. 최초 구현 단계는 **저장소 계층만** 다룹니다. Dispatcher 연결 및 실제 Activity 실행은 포함하지 않습니다.
2. `accept`의 event_hash는 Event V2에서 검증된 원본 content hash를 호출자가 전달해야 합니다. 이 Repository가 임의 재계산하지 않습니다.
3. `finish_step`은 Workflow의 마지막 Step 완료 시 `observation`을 요구합니다.
4. `recover_expired`는 만료된 RUNNING Attempt를 `INTERRUPTED`로 기록합니다. 3번째 시도 만료 시 `FAILED`로 종결합니다.
5. DB 생성은 `initialize()`를 명시적으로 호출할 때만 수행합니다. 기존 EventStore에는 접근하지 않습니다.
6. 시스템 시간 기준 Lease 판단은 로컬 단일 호스트용입니다. 분산 실행에는 공통 시계 및 DB 소유권 정책 검증이 추가로 필요합니다.
7. v1은 정의 `enabled`의 사후 변경 API와 수동 BLOCKED 해제 API를 제공하지 않습니다. 향후 Workflow Engine 계약에서 확장합니다.
8. 스키마는 Phase 5.3.1에서 확정한 5개 테이블 및 6개 보조 인덱스 구조입니다.

SQLite는 `BEGIN IMMEDIATE`를 통해 쓰기 트랜잭션을 선점합니다. 외부 HTTP 호출은 이 저장소의 트랜잭션 안에서 실행하지 마세요.
