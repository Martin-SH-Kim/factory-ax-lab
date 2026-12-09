# Factory AX Lab - System of Record

| 정보 영역 | System of Record | 주요 책임 |
|---|---|---|
| Asset 기준정보 | AAS / Asset Registry | Asset ID, 설비사양, 의미 및 자산 구조 |
| Tag 기준정보 | Tag Registry | Tag ID, OPC UA Mapping, 단위, Semantic ID, 정책 |
| 공정 시계열 | Historian / RTDB | Temperature, Pressure, RPM, Flow 등의 시계열 |
| Raw / Curated Data | Data Lake | 장기 통합 데이터 및 AI/Analytics 기반 |
| Event 이력 | Event Store | Event 발생 및 해제 이력 |
| Incident 이력 | Incident Store | Incident 시작, 갱신, 종료 및 Severity |
| 분석 결과 | Analytics 영역 | Rule, Trend, Anomaly, Recommendation |
| AI Model | MLOps Model Registry | 모델 버전, 평가, 배포 및 재학습 |
| AI Dataset | Data Lake / Feature 영역 | 학습 및 추론용 Dataset |
| SOP | SOP Repository | 운영 절차, 조건, 작업 순서 및 버전 |
| APC | APC Engine | Constraint, Setpoint, Optimization, Control |
| 실제 제어 상태 | PLC / DCS | 실제 I/O와 현재 제어 상태 |
| Orchestration | AX Orchestrator | 시스템 간 판단 및 실행 연결 |
| Knowledge Relationship | Knowledge Graph | Asset, Tag, Process, SOP, Incident 관계 |

## 원칙

같은 정보가 여러 시스템에 Projection 또는 Cache 형태로
존재할 수는 있다.

그러나 동일한 사실에 대해 둘 이상의 시스템이
동시에 System of Record가 되어서는 안 된다.

예:

- Temperature History → Historian
- Incident History → Incident Store
- Asset Specification → AAS
- SOP Revision → SOP Repository
- AI Model Version → MLOps
- Raw / Curated Dataset → Data Lake