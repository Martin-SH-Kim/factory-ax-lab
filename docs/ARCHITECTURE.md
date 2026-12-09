# Factory AX Lab Architecture

## 1. 목적

Factory AX Lab은 제조/공정 환경의 데이터 수집부터 의미 표준화,
저장, 분석, AI, 운영 판단 및 제어까지의 전체 흐름을
단계적으로 구현하고 검증하기 위한 실습 프로젝트다.

핵심 목표는 개별 기술을 단독으로 시험하는 것이 아니라
각 구성 요소의 역할과 책임을 명확하게 분리한 상태에서
전체 Factory AX 흐름을 연결하는 것이다.

---

## 2. 핵심 아키텍처 원칙

### System of Record

동일한 사실이 여러 시스템에 존재할 수는 있지만
해당 사실의 System of Record는 하나만 둔다.

각 시스템은 자신이 담당하는 정보만 소유하고,
다른 시스템의 데이터를 필요 이상으로 복제하지 않는다.

새 기능을 구현하기 전에 먼저 다음을 결정한다.

> 이 정보의 System of Record는 어디인가?

---

## 3. 주요 시스템 역할

### PLC / Control

실제 공정 상태와 제어의 원천.

현재 Lab에서는 PLC Simulator가 Reactor001 공정을 생성한다.

### OPC UA

PLC/설비 데이터를 상위 시스템에 표준 인터페이스로 제공한다.

현재 Reactor001의 8개 태그를 제공한다.

- Temperature
- Pressure
- AgitatorRPM
- FeedFlow
- ValvePosition
- BatchID
- BatchState
- AnomalyMode

### Tag Registry

태그의 기준정보를 관리한다.

주요 정보:

- Tag ID
- Source Field
- OPC UA Node
- Unit
- Data Type
- Semantic ID
- AAS Mapping
- Stale Detection Policy

### Historian / RTDB

공정 시계열 데이터의 System of Record.

현재 Lab:

- SQLite RTDB
- InfluxDB 3

두 저장소에는 공통 UTC timestamp와 batch_id를 사용한다.

### Event Store

발생한 Event의 이력을 관리한다.

현재:

`data/events.jsonl`

Event 예:

- BATCH_STARTED
- HEATING_STARTED
- PROCESS_ANOMALY_DETECTED
- PROCESS_ANOMALY_CLEARED
- STALE_DATA_DETECTED
- STALE_DATA_CLEARED

### Incident Store

공정 이상으로 승격된 Incident의 이력을 관리한다.

현재:

`data/incidents.jsonl`

Incident lifecycle은 AX Analyzer가 담당한다.

### AX Analyzer

공정 데이터를 분석한다.

현재 구현 범위:

- Process Rule Analysis
- Trend Analysis
- Anomaly 판단
- Severity
- Reason Code
- Recommendation
- Incident lifecycle
- Batch Summary

### AAS

Reactor001의 Asset Master / Semantic Layer 역할을 한다.

주요 책임:

- Asset Identification
- Technical Data
- Semantic Definition
- Interface / Connection Metadata
- Asset Capability 및 Submodel 구조

Runtime 데이터가 AAS에 표현될 수 있지만
AAS를 시계열 데이터나 Event/Incident의 원장으로 사용하지 않는다.

### Data Lake

향후 구성.

여러 데이터 소스의 장기 통합 저장 및 AI/Analytics 활용 기반을 담당한다.

예상 기술:

- MinIO
- Structured / Unstructured Data
- Raw / Curated Data

### AI / Analytics

계산, 분석, 이상 탐지, 예측 및 추천을 담당한다.

AI 모델과 모델 lifecycle의 원장은 MLOps 영역에 둔다.

### SOP

운영 절차의 System of Record.

상황별 작업 절차, 조건, 승인 및 대응 절차를 관리한다.

### APC

자동 공정 최적화 및 제어를 담당한다.

AI 또는 Orchestrator가 직접 PLC를 제어하지 않고,
허용된 제어 경로와 제약조건을 통해 APC/SOP 계층을 거친다.

### AX Orchestrator

향후 Factory AX의 판단 및 실행 연결 계층.

Historian, AAS, Events, AI, SOP, APC의 정보를 조합하고
적절한 기능을 호출한다.

---

## 4. 현재 데이터 흐름

PLC Simulator
→ Reactor Data
→ OPC UA Server
→ OPC UA Collector
→ Tag Registry Mapping
→ SQLite RTDB + InfluxDB
→ AX Analyzer
→ Event / Incident
→ AAS Semantic / Asset View

향후:

Data Lake
→ AI / MLOps
→ AX Orchestrator
→ SOP / APC
→ PLC

---

## 5. 설계 원칙

1. System of Record는 정보 영역별로 하나만 둔다.
2. AAS를 통합 Runtime Database로 사용하지 않는다.
3. Historian은 시계열 공정 데이터의 원장이다.
4. Event와 Incident 이력은 전용 Store에서 관리한다.
5. Data Lake는 장기 통합 분석 데이터 계층으로 분리한다.
6. AI는 계산/판단/예측을 담당하고 원천 데이터의 원장이 아니다.
7. SOP는 운영 절차를 관리한다.
8. APC는 자동 최적화 및 제어를 담당한다.
9. Orchestrator는 각 시스템을 연결하지만 다른 시스템의 책임을 소유하지 않는다.
10. 기능 추가 전 데이터 소유권과 System of Record를 먼저 결정한다.