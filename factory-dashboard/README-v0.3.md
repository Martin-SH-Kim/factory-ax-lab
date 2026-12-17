# Factory AX Lab V2 Control Center v0.3

Read-only Dashboard. 기존 Registry, RTDB, EventStore, AAS와 InfluxDB 3 데이터를 조회합니다.

## 적용 (Windows PowerShell 7)

1. Backend(8765)와 Frontend(5173) 서버를 각 터미널에서 Ctrl+C로 중지합니다.
2. 프로젝트 루트의 `factory-dashboard/backend`와 `factory-dashboard/frontend`를 별도 폴더에 백업합니다.
3. ZIP을 프로젝트 루트에 압축 해제해 해당 폴더를 교체합니다. 데이터베이스와 Collector는 수정하지 않습니다.
4. **Backend 실행 터미널에서** 기존 토큰 환경변수를 사용할 수 있는지 확인합니다. 토큰은 출력하지 마세요.

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab"
$env:INFLUX_HOST = "http://127.0.0.1:8181"
# 아래 DB명은 기존 환경에서 확인한 실제 이름을 사용합니다.
# $env:INFLUX_DATABASE_V2 = "실제_DB명"
Write-Host "DB set:" (-not [string]::IsNullOrWhiteSpace($env:INFLUX_DATABASE_V2))
Write-Host "Token set:" (-not [string]::IsNullOrWhiteSpace($env:INFLUXDB3_AUTH_TOKEN))
.\.venv\Scripts\python.exe -m pytest .\factory-dashboard\backend\test_api.py -v
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir .\factory-dashboard\backend --host 127.0.0.1 --port 8765
```

5. 별도 Frontend 터미널에서:

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab\factory-dashboard\frontend"
$env:NODE_USE_SYSTEM_CA = "1"
npm install
npm run build
npm run dev
```

6. 브라우저: http://127.0.0.1:5173

## 검증

- FastAPI 문서: http://127.0.0.1:8765/docs
- Trend API: `/api/historian/trend?equipment_id=EQ-101&tag_id=TAG-00001&range=1h&limit=300`
- 공정 8개, 설비 15개, 태그 70개, AAS 15/15는 기존 환경의 기대값입니다.
- 그래프에서 EQ-101 Temperature 선택 후 실제 측정점이 표시되는지 확인합니다.

## 구현 범위 및 제한

- 기존 Backend API 7개 + 새 Trend API 1개
- InfluxDB SQL POST /api/v3/query_sql, Bearer 인증, SELECT 전용
- 조회 가능한 기간: 1h / 6h / 24h / 7d, 최대 500행(API), Frontend는 최대 300행
- 시간 범위 내 최신 N개만 보여주며 장기간에는 다운샘플링이 아닙니다.
- InfluxDB 3 Core 버전에 따라 7일 범위가 제한될 수 있습니다. 서버 오류를 화면에 표시합니다.
- 현재 그래프는 숫자형 태그만 지원하며 Quality 상태를 점별로 구분하지 않습니다. 상세 고도화는 후속 단계입니다.
- 서버는 로컬(127.0.0.1)에서만 실행하세요. 인증 토큰을 Frontend에 노출하지 않습니다.
