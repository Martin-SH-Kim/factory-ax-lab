# Factory Control Center Frontend v0.2

기존 Backend v0.2의 `/api/aas/equipment/phases`를 읽어 설비 15대의 실제 CurrentPhase를 표시합니다. 기존 RTDB, EventStore, Registry 조회 기능을 유지합니다. 쓰기 API는 없습니다.

## 설치

1. 현재 Frontend Vite 서버를 Ctrl+C로 종료합니다. Backend(8765)는 계속 실행합니다.
2. 기존 `factory-dashboard/frontend` 폴더를 백업합니다.
3. ZIP을 프로젝트 루트에 압축 해제해 `factory-dashboard/frontend`를 교체합니다.
4. PowerShell 7에서 실행:

```powershell
Set-Location "C:\Users\Martin SH Kim\Dev\factory-ax-lab\factory-dashboard\frontend"
$env:NODE_USE_SYSTEM_CA = "1"
npm install
npm run build
npm run dev
```

브라우저: http://127.0.0.1:5173

## 검증

- AAS 카드에서 `15/15`를 확인합니다. (실제 BaSyx 응답에 따라 다를 수 있습니다.)
- EQ-101을 선택하여 CurrentPhase가 Backend API 값과 일치하는지 확인합니다.
- 설비 카드 클릭 시 Telemetry 및 EventStore 필터가 작동하는지 확인합니다.
- AAS 실패 시 상태를 추측하지 않고 `연결 오류`로 표시합니다.
- InfluxDB 그래프는 아직 미연결입니다.

## 참고

- 15초마다 기존 5개 API와 새 AAS API를 읽습니다.
- 네비게이션은 v0.1과 동일하게 선택 UI이며 별도 화면 라우팅은 구현하지 않았습니다.
- 개발 프록시는 Vite 실행 중에만 적용됩니다.
