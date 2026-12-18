# Factory AX Lab V2 Event Dispatcher

`run_event_dispatcher.py`는 Equipment Phase Event Store에 커밋된 이벤트를 Consumer에게 전달하고, 성공적으로 처리된 위치를 Consumer Checkpoint Store에 기록하는 독립 운영 Runner다.

> V1 핵심 원칙: **At-least-once delivery + Idempotent Consumer + Durable Per-Consumer Checkpoint**

## Quick Start

### 1. 프로젝트 루트로 이동

```powershell
cd "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
```

### 2. One-shot 실행

현재 처리 가능한 backlog를 한 번 처리하고 종료한다.

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

정상 완료 시 핵심 상태는 다음과 같다.

```text
STATUS     : END_OF_STREAM
```

정상 종료 코드는 `0`이다.

### 3. 바로 다시 실행

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

새 이벤트가 없다면 기존 checkpoint 때문에 처리 완료된 이벤트는 다시 전달되지 않는다.

```text
AVAILABLE  : 0
ATTEMPTED  : 0
SUCCEEDED  : 0
STATUS     : END_OF_STREAM
```

### 4. Continuous mode

```powershell
python .\event-runtime\run_event_dispatcher.py
```

Batch와 polling 주기를 지정하려면:

```powershell
python .\event-runtime\run_event_dispatcher.py --batch-size 100 --poll-interval 2
```

종료는 `Ctrl+C`를 사용한다.

### 5. Collector와 함께 실행

PowerShell 창을 두 개 사용한다.

**PowerShell 1**

```powershell
python .\opcua-collector\collector.py
```

**PowerShell 2**

```powershell
python .\event-runtime\run_event_dispatcher.py
```

운영 데이터 흐름:

```text
OPC UA
→ Collector
→ Equipment Phase Event Store
→ Dispatcher
→ AAS Phase Projector
→ BaSyx
```

Collector와 Dispatcher는 독립 프로세스로 동작한다.


## Windows PowerShell Examples

아래 예시는 프로젝트 루트 `C:\Users\Martin SH Kim\Dev\factory-ax-lab`에서 실행한다.

### 프로젝트 루트로 이동

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
```

현재 위치 확인:

```powershell
Get-Location
```

### One-shot 실행

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

종료 코드 확인:

```powershell
$LASTEXITCODE
```

성공 여부까지 한 번에 확인:

```powershell
python .\event-runtime\run_event_dispatcher.py --once
if ($LASTEXITCODE -ne 0) {
    throw "Event Dispatcher failed with exit code $LASTEXITCODE"
}
```

### Batch size를 지정한 One-shot

```powershell
python .\event-runtime\run_event_dispatcher.py `
  --once `
  --batch-size 100
```

### Continuous mode

```powershell
python .\event-runtime\run_event_dispatcher.py `
  --batch-size 100 `
  --poll-interval 2
```

중지는 `Ctrl+C`를 사용한다.

### Collector와 Dispatcher를 별도 PowerShell에서 실행

PowerShell 창 1:

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
python .\opcua-collector\collector.py
```

PowerShell 창 2:

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
python .\event-runtime\run_event_dispatcher.py
```

### 실행 전 Python 문법 검사

```powershell
python -m py_compile `
  .\event-runtime\run_event_dispatcher.py `
  .\event-runtime\event_dispatcher.py `
  .\event-runtime\consumer_contracts.py `
  .\event-runtime\aas_phase_projector.py
```

오류 메시지 없이 PowerShell prompt로 돌아오면 문법 검사가 통과한 것이다.

### Dispatcher 관련 회귀 테스트

```powershell
python -m pytest `
  .\event-runtime\test_event_dispatcher.py `
  .\event-runtime\test_aas_phase_projector_rejected.py `
  .\event-runtime\test_rejected_event_dispatcher_checkpoint.py `
  -v
```

### One-shot을 두 번 실행해 checkpoint 확인

첫 번째 실행:

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

직후 두 번째 실행:

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

새 Event가 없다면 두 번째 실행은 기존 checkpoint 이후 처리할 backlog가 없어야 한다.

### 로그를 화면과 파일에 동시에 저장

```powershell
python .\event-runtime\run_event_dispatcher.py --once 2>&1 |
  Tee-Object -FilePath .\dispatcher-run.log
```

Continuous mode의 로그를 저장하려면:

```powershell
python .\event-runtime\run_event_dispatcher.py `
  --batch-size 100 `
  --poll-interval 2 2>&1 |
  Tee-Object -FilePath .\dispatcher-live.log
```

### 최근 로그 확인

```powershell
Get-Content .\dispatcher-live.log -Tail 50
```

실시간으로 따라가려면:

```powershell
Get-Content .\dispatcher-live.log -Tail 50 -Wait
```

---

## 아키텍처 역할

Dispatcher Runner는 기존 컴포넌트의 **composition root**다.

Runner가 직접 수행하는 책임:

1. Event Store bootstrap
2. Checkpoint Store bootstrap
3. AAS Consumer bootstrap
4. Dispatcher bootstrap
5. Dispatch cycle 실행
6. 운영 결과 출력
7. 종료 코드 반환

Runner가 하지 않는 일:

- Event 생성 또는 수정
- Transition Policy 평가
- Runtime State 복구
- AAS projection business logic 구현
- checkpoint 의미 재해석
- 실패 이벤트 자동 skip

## System of Record 경계

- **Equipment Phase Event Store**: committed Event History
- **Consumer Checkpoint Store**: Consumer별 delivery progress
- **AAS**: 현재 자산/운영 semantic projection
- **Dispatcher**: 전달 orchestration, 별도 business state를 소유하지 않음

---

## CLI

### One-shot

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

현재 backlog를 처리하고 종료한다.

개발 검증, restart/replay 점검, 수동 E2E에 적합하다.

### Batch size

```powershell
python .\event-runtime\run_event_dispatcher.py --once --batch-size 100
```

`--batch-size`는 한 dispatch cycle에서 처리할 최대 eligible Event 수를 의미한다.

Checkpoint는 batch 단위가 아니라 **Event 성공 단위로 advance**한다.

### Poll interval

```powershell
python .\event-runtime\run_event_dispatcher.py --poll-interval 2
```

Continuous mode에서 dispatch cycle 사이 대기 시간을 지정한다.

`--once`에서는 반복 polling을 수행하지 않는다.

---

## Startup 순서

```text
CLI/config validation
→ Event Store open
→ Event Store integrity verification
→ Checkpoint Store open
→ BaSyx client/adapter bootstrap
→ AASPhaseProjector bootstrap
→ EquipmentPhaseEventDispatcher bootstrap
→ Dispatch loop
```

AAS의 현재 값으로 checkpoint를 임의 생성하지 않는다. Delivery progress의 SoR은 Checkpoint Store다.

---

## Consumer 계약

V1 기본 Consumer:

```text
consumer_id = aas-phase-projector
stream_id   = equipment-phase-events
```

성공 계열:

```text
SUCCESS
ALREADY_APPLIED
SKIPPED
```

세 상태는 모두 checkpoint advance가 가능하다.

### Rejected Event

```text
equipment.phase.transition.rejected
```

Rejected Event도 Dispatcher가 정상 전달한다.

AAS Phase Projector는 이를 `SKIPPED`로 처리하고 AAS current-state를 변경하지 않는다.

```text
Rejected Event
→ Dispatcher delivery
→ AAS Projector SKIPPED
→ AAS read/write 없음
→ Checkpoint advance
```

Runner에서 rejected Event를 사전 필터링하지 않는다.

---

## 실패 처리

### RETRYABLE_FAILURE

Checkpoint를 advance하지 않는다.

```text
Event delivery
→ RETRYABLE_FAILURE
→ checkpoint 유지
→ stream stop
→ 이후 동일 Event 재전달 가능
```

### PERMANENT_FAILURE

Checkpoint를 유지하고 Consumer stream을 중단한다. Runner가 실패 이벤트를 자동 skip하지 않는다.

### Consumer exception / contract failure

다음 상태 역시 성공으로 처리하지 않는다.

```text
CONSUMER_EXCEPTION
CONSUMER_CONTRACT_FAILURE
```

### Checkpoint failure

Consumer side effect가 성공한 뒤 checkpoint 저장이 실패할 수 있다.

```text
Consumer SUCCESS
→ Checkpoint FAIL
→ checkpoint 유지
→ restart/redelivery
→ idempotent Consumer가 중복 side effect 방지
```

Exactly-once를 흉내 내지 않고 at-least-once + idempotency 원칙을 유지한다.

---

## Cycle 출력

정상적인 예:

```text
CONSUMER   : aas-phase-projector
STREAM     : equipment-phase-events
AVAILABLE  : 20
ATTEMPTED  : 20
SUCCEEDED  : 20
CHECKPOINT : <eventId>
STATUS     : END_OF_STREAM
```

실패 예:

```text
AVAILABLE    : 15
ATTEMPTED    : 4
SUCCEEDED    : 3
FAILED_EVENT : <eventId>
STATUS       : RETRYABLE_FAILURE
DETAIL       : ...
```

Backlog가 없으면:

```text
AVAILABLE  : 0
ATTEMPTED  : 0
SUCCEEDED  : 0
STATUS     : END_OF_STREAM
```

---

## 종료 코드

| 코드 | 의미 |
|---:|---|
| `0` | 정상 완료, backlog 없음 또는 모든 eligible Event 처리 완료 |
| `1` | Dispatch/Consumer/Checkpoint 처리 실패 |
| `2` | Bootstrap 또는 configuration 실패 |
| `130` | `Ctrl+C` 사용자 중단 |

`SUCCESS`, `ALREADY_APPLIED`, `SKIPPED`는 정상 delivery 의미다.

---

## 데이터 접근 경계

### Read

- Equipment Phase Event Store

### Write

- Consumer Checkpoint Store
- AAS current-state projection

### 수정 금지

- committed Event history
- Plant Registry
- Transition Policy
- Equipment Phase Runtime confirmed state

Dispatcher 관점에서 Event Store는 사실상 read-only source다.

---

## 장애 시나리오

### Collector 중단

새 Event는 발생하지 않지만 Dispatcher는 이미 저장된 backlog를 처리할 수 있다.

### Dispatcher 중단

Collector는 Event Store에 계속 기록할 수 있다. Dispatcher 재시작 후 checkpoint 이후 backlog를 replay한다.

### AAS 일시 장애

AAS Consumer가 `RETRYABLE_FAILURE`를 반환하고 해당 Consumer checkpoint는 유지된다.

### Checkpoint Store 장애

Consumer side effect가 성공했더라도 delivery progress를 확정하지 않는다. 재시작 후 Event가 redelivery될 수 있다.

---

## 권장 검증 순서

### Gate A: Empty backlog

```powershell
python .\event-runtime\run_event_dispatcher.py --once
```

기대:

```text
ATTEMPTED  : 0
STATUS     : END_OF_STREAM
```

### Gate B: Normal backlog

`equipment.phase.changed`가 AAS에 정상 projection되고 checkpoint가 advance되는지 확인한다.

### Gate C: Rejected Event

```text
transition.rejected
→ AAS SKIPPED
→ checkpoint advance
```

### Gate D: Restart/replay

Runner 재시작 후 checkpoint된 Event가 다시 처리되지 않고 다음 Event부터 진행되는지 확인한다.

### Gate E: AAS retryable failure

Checkpoint가 유지되고 같은 Event가 retry 가능한지 확인한다.

### Gate F: Checkpoint failure

AAS 적용 후 checkpoint 실패 시 재시작으로 Event가 redelivery되고 Consumer idempotency로 안전하게 다시 처리되는지 확인한다.

---

## V1 운영 원칙

> **At-least-once delivery + Idempotent Consumer + Durable Per-Consumer Checkpoint**

Event Store는 Event History의 System of Record이고, Checkpoint Store는 Consumer delivery progress의 System of Record다.

`run_event_dispatcher.py`는 두 저장소와 Consumer를 연결하는 얇은 운영 계층으로 유지한다.
