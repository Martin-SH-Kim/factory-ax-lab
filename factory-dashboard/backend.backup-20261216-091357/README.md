# Factory Control Center Backend v0.1

기존 프로젝트와 독립된 조회 전용 API입니다. DB 파일 및 Collector/State Machine을 변경하지 않습니다.

## 설치 (PowerShell 7, 프로젝트 루트)

압축을 프로젝트 루트에 풀어 `factory-dashboard/backend/main.py`가 존재하도록 합니다.

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
.\.venv\Scripts\python.exe -m pip install -r .\factory-dashboard\backend\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir .\factory-dashboard\backend --host 127.0.0.1 --port 8765
```

브라우저에서 `http://127.0.0.1:8765/docs`를 열어 테스트합니다.

## API
- GET /api/health
- GET /api/factory/overview
- GET /api/equipment?process_id=PROC-101
- GET /api/telemetry/latest?equipment_id=EQ-101&limit=70
- GET /api/events/recent?equipment_id=EQ-101&limit=30

## 유의사항
- AAS / InfluxDB 연동은 후속 단계입니다. 현재 Phase는 null, 상태는 not_connected_to_aas로 반환합니다.
- Registry에 설비 목록이 없으면 태그에서 설비 ID를 추출합니다. 이 목록은 일부 설비를 빠뜨릴 수 있으므로 inventory_source를 확인하세요.
- 대용량 RTDB에서는 `ROW_NUMBER()` 쿼리가 느릴 수 있습니다. 인덱스 현황을 확인한 후 읽기 성능을 개선하세요.
- 로컬 전용으로 바인딩하며 인증, CORS, 쓰기 API를 추가하지 않았습니다.
- SQLite `mode=ro`, `PRAGMA query_only`를 사용하며 `immutable=1`은 사용하지 않습니다.
- 실제 Registry와 DB 데이터는 사용자 환경에서 테스트해야 합니다.
