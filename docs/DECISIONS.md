# Factory AX Lab Architecture Decisions

## ADR-001 - System of Record 우선

상태: Accepted

새 기능을 구현하기 전에 해당 정보의 System of Record를 먼저 정의한다.

같은 데이터가 여러 시스템에 존재할 수 있으나
원장은 하나만 둔다.

---

## ADR-002 - AAS 역할

상태: Accepted

AAS는 Reactor001의 Asset Master / Semantic Layer 역할을 한다.

AAS를 Historian, Event Store, Incident Store 또는 Data Lake의
대체 저장소로 사용하지 않는다.

Runtime 상태는 필요 시 Projection으로 제공할 수 있으나
해당 데이터의 System of Record는 아니다.

---

## ADR-003 - Historian 역할

상태: Accepted

공정 시계열 데이터의 System of Record는 Historian / RTDB이다.

현재 Lab에서는 SQLite와 InfluxDB를 실습 목적으로 함께 사용한다.

---

## ADR-004 - Event와 Incident 분리

상태: Accepted

Event는 발생한 사실을 기록한다.

Incident는 운영상 관리해야 하는 문제를 표현한다.

모든 Event가 Incident로 승격되지는 않는다.

Incident Lifecycle과 이력은 Incident Store가 관리한다.

---

## ADR-005 - Data Lake 분리

상태: Accepted

Data Lake는 AAS 또는 Historian과 별도로 구성한다.

Raw 및 Curated 데이터를 장기적으로 저장하고
AI, Analytics, MLOps가 활용하는 통합 데이터 기반으로 사용한다.

---

## ADR-006 - AI, SOP, APC 책임 분리

상태: Accepted

AI:
- 계산
- 분석
- 예측
- 추천

SOP:
- 운영 절차
- 작업 조건
- 승인 및 대응 절차

APC:
- 공정 최적화
- Constraint 관리
- Setpoint 및 제어

각 영역은 자신의 책임에 필요한 정보만 관리한다.

---

## ADR-007 - AX Orchestrator

상태: Proposed

향후 AX Orchestrator를 별도 계층으로 둔다.

Orchestrator는 Historian, AAS, Event/Incident, AI, SOP, APC를
연결하고 판단 및 실행 흐름을 조정한다.

다른 시스템의 System of Record 역할을 대신하지 않는다.

---

## ADR-008 - DataQuality 구현에서 얻은 교훈

상태: Accepted

SourceTimestamp 기반 Stale Detector와 Data Quality 판단 로직은 유지한다.

단, AAS에 모든 Runtime Quality 상태와 이력을 지속적으로 저장해야
한다는 의미는 아니다.

Data Quality의 정책, 의미 및 Asset Context와 Runtime 상태/이력의
System of Record를 구분한다.

AAS Runtime Projection의 최종 범위는 통합 단계에서 재검토한다.