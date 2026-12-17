# Factory Control Center Backend v0.2

기존 v0.1의 API 5개를 유지하고 BaSyx AAS 조회 API 2개를 추가한 전체 교체본입니다.

## 설치 (PowerShell 7)

1. 현재 Backend를 Ctrl+C로 중지합니다.
2. 기존 `factory-dashboard/backend` 폴더를 별도 위치에 백업합니다.
3. 이 ZIP을 프로젝트 루트에 풀어 Backend 파일을 교체합니다. Frontend는 변경하지 않습니다.
4. 프로젝트 루트에서 다음을 실행합니다.

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
.\.venv\Scripts\python.exe -m pytest .\factory-dashboard\backend\test_api.py -v
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir .\factory-dashboard\backend --host 127.0.0.1 --port 8765
```

## API

- GET `/api/health`
- GET `/api/factory/overview`
- GET `/api/equipment`
- GET `/api/telemetry/latest`
- GET `/api/events/recent`
- GET `/api/aas/equipment/phases`
- GET `/api/aas/equipment/EQ-101/phase`

Swagger UI: http://127.0.0.1:8765/docs

BaSyx 기본 주소는 http://127.0.0.1:8082 이며 필요한 경우 실행 전에 `FACTORY_AX_BASYX_URL` 환경변수로 변경할 수 있습니다.

## 주의

- BaSyx에는 GET만 수행합니다. 기존 Collector, Event Runtime, EventStore, AAS 데이터는 변경하지 않습니다.
- 전체 조회는 설비당 3초 Timeout, 최대 5개 동시 조회, 캐시 없음입니다.
- `successful`은 `status=OK` 수, `unavailable`은 나머지 모든 상태의 합계입니다. 개별 항목의 `status`를 확인하세요.
- 단일 설비는 등록되지 않은 ID에 HTTP 404, 잘못된 ID에 HTTP 422를 반환합니다. 등록된 설비의 AAS 오류는 상태 객체로 반환합니다.
- v0.1 `/api/equipment`의 Phase 필드는 여전히 미연결로 표시됩니다. Frontend는 새 AAS API를 호출하도록 다음 단계에서 수정합니다.
- AAS Timestamp는 원본 타임존 오프셋을 유지하며 `retrieved_at`만 UTC입니다.
- 테스트는 모의 데이터 기반이며 실제 BaSyx 15개 설비 조회 검증은 사용자 환경에서 수행해야 합니다.
