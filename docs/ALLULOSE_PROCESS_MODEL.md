# Factory AX Lab V2 - Allulose Process Model

## 1. 문서 목적

본 문서는 Factory AX Lab V2에서 사용할 알룰로스 공정 모델의 기준을 정의한다.

Factory AX Lab V1은 단일 Reactor001을 중심으로 OPC UA, Historian,
Tag Registry, AAS, Event/Incident, Data Quality 등의 기술을 검증하기 위한
Generic Process Model이었다.

Factory AX Lab V2에서는 실제 프로젝트 자료에서 확인된 알룰로스 공정 구조를
기준으로 Plant, Process Area, Process, Equipment, PLC, Sensor 및 Tag 구조를
재설계한다.

본 모델은 실제 생산 시스템의 상세 설계 또는 제어 로직을 복제하는 것이 아니다.

프로젝트 자료에서 확인 가능한 범위까지만 FACT로 정의하며,
확인되지 않은 상세 설비 구성, PLC I/O, Tag, Recipe, Setpoint 및 Control Logic은
TBD 상태로 유지한다.

---

# 2. V1과 V2의 구분

## Factory AX Lab V1

목적:

기술 구성요소 및 데이터 흐름 검증.

구조:

PLC_SIM_001
→ Reactor001
→ OPC UA
→ Collector
→ SQLite / InfluxDB
→ AX Analyzer
→ Event / Incident
→ AAS
→ Data Quality

대표 Tag:

- Temperature
- Pressure
- AgitatorRPM
- FeedFlow
- ValvePosition
- BatchID
- BatchState
- AnomalyMode

V1의 Reactor001과 8개 Tag는 실제 알룰로스 공정을 모델링한 것이 아니라
Factory AX 기술 검증을 위한 Generic Process Model이다.

V1은 Baseline으로 유지한다.

---

## Factory AX Lab V2

목적:

실제 프로젝트 자료에 기반한 알룰로스 공정 구조를 Factory AX Lab에 반영한다.

V2에서는 다음 계층을 구분한다.

Plant
→ Process Area
→ Process
→ Equipment
→ Control Source
→ Tag

---

# 3. 전체 Plant

Plant ID:

AllulosePlant001

현재 확인된 공정의 큰 구분은 다음과 같다.

AllulosePlant001
├─ Fermentation Area
└─ Sugar Processing Area

추가적으로 효소고정화 공정이 별도 PLC 제어 영역으로 존재한다.

---

# 4. Control Source Architecture

현재 프로젝트 자료에서 5개의 PLC 제어 영역이 확인되었다.

| Source ID | 프로젝트 표기 | 역할 |
|---|---|---|
| PLC01 | 효소고정화 | 효소고정화 공정 제어 |
| PLC02 | AL 발효 | 알룰로스 발효 공정 제어 |
| PLC03 | AL 제당 | 알룰로스 제당 공정 제어 |
| PLC04 | AL ION | ION 공정 제어 |
| PLC05 | AL 농축 | 농축 공정 제어 |

PLC별 실제 Equipment 및 I/O 범위는 추후 상세 자료를 통해 확정한다.

---

# 5. Online Analyzer / Quality Sensor

PLC와 별도로 다음 Online Analyzer가 확인되었다.

| Source ID | 프로젝트 표기 | 영역 |
|---|---|---|
| FTNIR01 | 발효 FT-NIR | 발효 |
| FTIR01 | 제당 FT-IR-분리 | 제당 / 분리 |
| FTIR02 | 제당 FT-IR-저장 | 제당 / 저장 |

Online Analyzer에서 생산되는 상세 측정 항목과 Tag 구조는 TBD이다.

---

# 6. 알룰로스 공정 구조

프로젝트 자료에서 다음 공정 단계가 확인되었다.

## 6.1 발효 관련 공정

- 종배양
- 본배양
- 원심분리
- 비드 제조

현재 자료에는 1차 종배양과 본배양 공정이 표현되어 있다.

상세 Equipment 구성은 TBD이다.

---

## 6.2 제당 관련 공정

- 당침조
- 이성화
- 탈색
- 이온
- 분리탑
- 농축
- 제품 공정

PLC03, PLC04, PLC05 사이에서 각 세부 공정의 실제 제어 범위는
추후 PLC Tag List 또는 I/O List를 통해 확정한다.

---

# 7. 공정별 수집 데이터

## 7.1 종배양 / 본배양 / 원심분리

현재 프로젝트 자료에서 확인된 수집 항목:

- 온도
- 압력
- pH
- DO
- 잔당량
- 교반 속도
- Feed 투입량
- 배양액 Level
- 설비 가동 상태

논리적 데이터 모델 후보:

- Temperature
- Pressure
- pH
- DissolvedOxygen
- ResidualSugar
- AgitatorSpeed
- FeedAmount
- CultureLevel
- EquipmentStatus

---

## 7.2 비드 제조 / 당침조

현재 프로젝트 자료에서 확인된 수집 항목:

- 온도
- 압력
- Brix 농도
- 당침액 투입량
- Valve 개폐 상태
- 설비 가동 상태

논리적 데이터 모델 후보:

- Temperature
- Pressure
- Brix
- SoakingFeedAmount
- ValveStatus
- EquipmentStatus

---

## 7.3 이성화 / 탈색 / 이온 / 분리탑

현재 프로젝트 자료에서 확인된 수집 항목:

- 온도
- 압력
- Brix 농도
- CIP 상태
- pH
- 전도도
- 통액 유량
- 재생액 투입량

논리적 데이터 모델 후보:

- Temperature
- Pressure
- Brix
- CIPStatus
- pH
- Conductivity
- ProcessFlow
- RegenerationFeedAmount

---

## 7.4 농축 / 제품 공정

현재 프로젝트 자료에서 확인된 수집 항목:

- 온도
- 압력
- Brix 농도
- Steam 공급량
- 진공도
- 통액 유량
- Valve 개폐 상태

논리적 데이터 모델 후보:

- Temperature
- Pressure
- Brix
- SteamFlow
- Vacuum
- ProcessFlow
- ValveStatus

---

# 8. 데이터 분류

프로젝트 자료에서는 데이터를 다음 영역으로 구분한다.

## Process Data / PV

예:

- Temperature
- Pressure
- Flow
- Level

주요 목적:

- 실시간 공정 Monitoring
- 제어
- 최적화

System of Record:

Historian / RTDB

---

## Quality Data / QC

예:

- Brix
- Purity
- pH
- NIR / FT-IR 관련 분석값

주요 목적:

- Batch Quality 관리
- 공정 조건과 품질의 상관관계 분석
- AI 학습 데이터 구성

System of Record:

향후 Quality Data Store 또는 Quality System 영역에서 결정한다.

---

## Control Data / CV / MV

예:

- APC Setpoint
- Control Variable
- Manipulated Variable
- Control Index

주요 목적:

- 공정 자동화
- 운전 최적화

System of Record:

PLC / APC 영역을 기준으로 추후 정의한다.

---

## SOP / Work Data

예:

- 작업 시간
- 원료 투입량
- 공정 운전 단계
- 작업 조건

주요 목적:

- 표준 작업 절차
- 운전 자동화
- 작업 이력

System of Record:

향후 SOP Repository 또는 Manufacturing Operations 영역에서 정의한다.

---

# 9. Factory AX 데이터 흐름

목표 데이터 흐름:

Field / Equipment
→ PLC / Online Analyzer
→ OPC UA / Data Acquisition
→ Collector / Gateway
→ Historian / RTDB
→ Event / Incident
→ Data Lake
→ Analytics / AI
→ AX Orchestrator
→ SOP / APC
→ PLC

AAS는 위 데이터를 모두 저장하는 Runtime Database로 사용하지 않는다.

AAS의 주요 역할은 다음과 같다.

- Asset Identity
- Equipment Metadata
- Semantic Definition
- Capability Definition
- Interface Definition
- Data Reference

---

# 10. System of Record 원칙

같은 정보가 여러 시스템에서 Query 또는 Projection 형태로 존재할 수 있다.

그러나 동일한 사실에 대한 System of Record는 하나만 둔다.

예:

| 정보 | System of Record |
|---|---|
| PLC 실시간 Control State | PLC |
| Process Time-series | Historian |
| Tag 기준정보 | Tag Registry |
| Asset 기준정보 / Semantic | AAS |
| Event History | Event Store |
| Incident History | Incident Store |
| Quality Result | Quality 영역 - TBD |
| SOP | SOP Repository |
| APC Policy / Control | APC |
| AI Model | MLOps |
| Raw / Curated Dataset | Data Lake |

---

# 11. 향후 Data Lake 구성

현재 V1에서는 주로 Process Raw Data를 생성했다.

V2 Allulose Process에서는 다음 데이터 영역을 확보한다.

Raw Data
├─ Process PV
├─ PLC State
├─ Analyzer Data
├─ Events
└─ Quality Measurements

Context Data
├─ Plant
├─ Area
├─ Process
├─ Equipment
├─ Batch
├─ Lot
├─ Recipe
└─ SOP

Curated Data
├─ Process + Quality Dataset
├─ Batch Dataset
├─ Event / Incident Context
├─ Control Action Dataset
└─ AI Feature Dataset

Data Lake 구현은 충분한 Process Context가 생성된 이후 수행한다.

---

# 12. AI Service 후보

프로젝트 자료에서 다음 AI Service 영역이 확인되었다.

- 배양 최적화
- 이성화 관련 최적 제어
- 공정 예측
- 설비/탑 수명 예측
- 분리 공정 최적 제어
- Trend 기반 이상 감지
- 세척 시점 판단
- NIR 예측
- NIR 보정

AI Service 구현은 Process Model, Historian, Quality Data,
SOP/APC 및 Data Lake 구조가 확보된 이후 진행한다.

---

# 13. SOP / APC 후보

프로젝트 자료에서 다음 자동화/제어 기능이 확인되었다.

- 배양조 자동화
- 비드 제조 자동화
- 당침조 자동화
- CIP 진행
- 재생 Unit Switch
- 공정 간 Load 조절
- 농도 예측 제어
- Level 관리

상세 SOP와 APC Logic은 실제 공정 조건과 제어 요구사항이 확보된 이후 정의한다.

---

# 14. V2 Tag Registry 방향

V1:

source
→ PLC_SIM_001

V2:

multiple sources
→ PLC01
→ PLC02
→ PLC03
→ PLC04
→ PLC05
→ FTNIR01
→ FTIR01
→ FTIR02

각 Tag는 최소 다음 Context를 가진다.

- plant_id
- area_id
- process_id
- equipment_id
- source_id
- tag_id
- source_field
- source_address
- data_type
- unit
- semantic_id
- historian_policy
- data_quality_policy

---

# 15. 현재 확정된 정보

- 알룰로스 공정은 발효 및 제당 영역을 포함한다.
- 효소고정화 제어 영역이 존재한다.
- PLC 제어 영역은 5개이다.
- 발효 FT-NIR가 존재한다.
- 제당 영역에 FT-IR 분석 계통이 존재한다.
- 공정별 주요 데이터 수집 항목이 정의되어 있다.
- Process PV, Quality, Control, SOP 데이터가 구분되어 있다.
- SOP/APC 자동화 대상 공정이 존재한다.
- 공정별 AI Service 대상이 정의되어 있다.

---

# 16. 아직 확정하지 않는 정보

다음 항목은 자료 확보 전 임의로 만들지 않는다.

- PLC별 실제 IP Address
- PLC별 OPC UA Endpoint
- PLC별 실제 Tag Address
- 실제 Equipment ID
- 실제 I/O List
- 실제 Tag Name
- 실제 Engineering Unit
- 실제 Sampling Period
- Recipe
- Setpoint
- Alarm Limit
- Interlock
- 실제 SOP
- 실제 APC Logic
- 실제 Batch Sequence
- 실제 Material Flow
- 상세 Quality Specification

---

# 17. V2 구현 순서

## Phase 1 - Process Model

- Plant 정의
- Area 정의
- Process 정의
- PLC / Analyzer Source 정의

## Phase 2 - Equipment Model

- 공정별 Equipment 정의
- Equipment와 PLC Source 연결

## Phase 3 - Tag Model

- 공정 맞춤 Tag 정의
- Multi-source Tag Registry 구현

## Phase 4 - Simulator V2

- PLC 5개 논리 Source Simulation
- Online Analyzer Simulation
- Process Context 생성

## Phase 5 - Data Acquisition

- Multi-source OPC UA 수집
- Historian 저장
- Event / Data Quality 연결

## Phase 6 - Process Operation

- Batch / Lot / Recipe
- Quality
- SOP
- APC

## Phase 7 - Data / AI

- Data Lake
- Curated Dataset
- AI Service
- MLOps
- AX Orchestrator

---

# 18. 개발 원칙

Factory AX Lab V2에서는 기술을 먼저 만들고 데이터를 끼워 맞추지 않는다.

순서는 다음을 따른다.

Process
→ Equipment
→ Data
→ Control
→ Storage
→ Analytics
→ AI
→ Orchestration

새 데이터 항목을 추가할 때는 다음을 먼저 결정한다.

1. 이 데이터는 왜 필요한가?
2. 어느 공정에서 발생하는가?
3. 어느 Equipment에 속하는가?
4. 어느 Source가 생산하는가?
5. System of Record는 어디인가?
6. 누가 소비하는가?

이 원칙을 V2 설계 및 구현의 기준으로 사용한다.