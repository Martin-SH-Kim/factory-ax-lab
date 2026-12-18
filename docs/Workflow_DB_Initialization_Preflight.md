# Factory AX Lab V2 | Workflow DB Initialization Preflight

**상태: HOLD / 초기화 실행 전**
**대상:** `C:\Users\Martin SH Kim\Dev\factory-ax-lab\orchestrator\data\workflow_execution.db`
**기준 스키마:** `orchestrator/store/schema_v1.sql` (SHA-256 `B4FF5C57A3B842F84EC1FA8E5982BBCDD68D3C444A13FD3E222EF2D74DC36A66`)
**범위:** Workflow DB 단독 초기화 승인. EventStore, Checkpoint, AAS, PostgreSQL, InfluxDB는 변경 금지.

## 0. 승인 규칙
- [ ] 초기화 대상 DB가 정확히 하나인지 확인했다.
- [ ] 아래 P0~P5 필수 항목을 증거와 함께 확인했다.
- [ ] HOLD/FAIL 항목이 없고, 실행 승인 기록이 있다.
- [ ] 초기화 수행 명령은 이 체크리스트에 포함하지 않는다. 승인 후 별도 단계에서 제공한다.

## P0. 대상 경로 및 파일 상태
- [ ] 프로젝트 루트와 DB 절대 경로를 기록했다.
- [ ] DB 파일 존재, 크기, 생성/수정 시각을 확인했다. **현재 보고: 0 B (2026-12-16 10:17:22).**
- [ ] 같은 경로의 `-wal`, `-shm`, `-journal` 존재 여부를 확인했다.
- [ ] 0 B만으로 DB가 사용되지 않는다고 단정하지 않고, 실행 중인 프로세스의 파일 사용 여부를 확인했다.
- [ ] DB 경로가 EventStore(`data/equipment_phase_events.db`) 및 Checkpoint(`data/event_consumer_checkpoints.db`)와 다름을 확인했다.
- [ ] 경로가 심볼릭 링크/재분석 지점으로 다른 DB를 가리키지 않는지 확인했다.

## P1. 스키마 기준선
- [ ] `orchestrator/store/schema_v1.sql`이 존재한다.
- [ ] SHA-256이 위 기록과 일치한다. 다르면 HOLD.
- [ ] `workflow_execution_schema_v1.sql`은 **참고용**이며 이번 초기화에 사용하지 않는다.
- [ ] Repository 기본 `schema_path`가 `Path(__file__).with_name('schema_v1.sql')`임을 확인했다.
- [ ] 스키마에 5개 테이블(`workflow_definitions`, `workflow_instances`, `workflow_steps`, `workflow_attempts`, `workflow_transitions`)이 정의되어 있다.
- [ ] `PRAGMA user_version=1`, 인덱스 6개, PK/FK/UNIQUE/CHECK/STRICT를 확인했다.
- [ ] `initialize()`가 빈 DB만 초기화하고 기존/미지원 스키마를 거부하는지 검토했다.

## P2. 데이터 보존과 백업
- [ ] 0 B 파일의 생성 경위 및 다른 실행기/서비스의 참조 여부를 확인했다.
- [ ] 기존 Workflow 데이터가 다른 경로에 없는지 검색했다.
- [ ] 초기화 전 원본 파일 및 메타데이터를 보존할 위치를 결정했다.
- [ ] 원본에 의미 있는 데이터가 있다면 초기화 금지, 백업 및 복구 검증 선행.
- [ ] 백업 존재만이 아니라 **복원 가능한지** 확인할 계획이 있다.
- [ ] SQLite WAL 모드 파일을 임의 삭제/복사하여 일관성 없는 스냅샷을 만들지 않는다.

## P3. 실행 격리와 접근 제어
- [ ] 운영 Dispatcher 및 `aas-phase-projector` Checkpoint가 이번 작업의 대상이 아니다.
- [ ] 실제 Workflow Runner가 아직 대상 DB를 사용하지 않는지 확인했다.
- [ ] SQLite 연결을 열고 있는 프로세스가 없는지 확인했다.
- [ ] 초기화 과정의 파일 생성·스키마 쓰기는 **이 Workflow DB에만** 허용한다.
- [ ] 실패 시 서비스 재시작/자동 재시도/기존 DB 삭제를 수행하지 않는다.

## P4. 격리 리허설
- [ ] pytest 임시 디렉터리의 신규 DB로 `WorkflowRepository.initialize()`를 실행한다.
- [ ] 같은 DB에서 두 번째 `initialize()` 호출이 멱등인지 확인한다.
- [ ] `PRAGMA user_version` = 1.
- [ ] 비시스템 테이블 5개 및 인덱스 6개를 확인한다.
- [ ] `PRAGMA integrity_check` = `ok`.
- [ ] `PRAGMA foreign_key_check` 결과 0행.
- [ ] Definition 등록 → Event 접수 → 5 Step 생성 → 재접수 멱등성이 통과한다.
- [ ] 스키마가 손상되거나 부분 생성된 DB에서 초기화가 안전하게 거부되는지 확인한다.

## P5. 승인·실행 후 검증 계획
- [ ] 실행자/승인자, 일시, Git HEAD, 스키마 해시를 기록했다.
- [ ] 초기화 후 스키마 버전·테이블·인덱스·무결성·FK를 재검사할 절차가 있다.
- [ ] EventStore/Checkpoint의 사전·사후 경로, 크기, 진행 위치 불변을 확인할 절차가 있다.
- [ ] 실패 시 즉시 중단하고 원인 조사한다. 임의 재실행 금지.
- [ ] 초기화 완료와 운영 Runner 연결 승인은 **별개**로 관리한다.

## 중단 조건 (즉시 HOLD/FAIL)
- 대상 경로 불명확, 해시 불일치, 다른 프로세스가 DB 사용 중, 기존 데이터 존재
- 예상하지 못한 WAL/SHM, 스키마 v1 이외의 버전, 일부 테이블 존재
- 격리 리허설 실패, 백업/복구 계획 부재, 운영 DB 변경 위험

## 현재 증거 기반 상태

| 항목 | 결과 |
|---|---|
| Workflow DB 파일 | 존재, 0 B (사용자 보고) |
| Repository 스키마 | 5,049 B, SHA-256 확인 (사용자 보고) |
| 별도 배포용 스키마 | 6,011 B, 다른 해시. 이번에는 사용하지 않음 |
| Repository 기본 초기화 API | `initialize()` 확인 (사용자 제공 코드) |
| 실제 Workflow Runner 연결 | 미확인 |
| DB 점유/백업/리허설 | 미확인 |
| **Preflight 판정** | **HOLD** |

**최종 승인 조건:** P0~P5 PASS 후에만 `WorkflowRepository.initialize()`를 대상 DB에 한 번 적용한다. SQL 파일을 별도로 중복 실행하지 않는다.

## 근거
- SQLite PRAGMA 및 무결성 검사: https://www.sqlite.org/pragma.html
- SQLite WAL 파일의 동작: https://sqlite.org/wal.html
- SQLite Online Backup API: https://sqlite.org/backup.html
- Factory AX Lab V2의 사용자 제공 Repository 코드 및 G0 감사 출력
