# Factory AX Lab V2 Architecture Principles

## 1. 목적

Factory AX Lab V2는 단순히 여러 기술을 연결하는 실습 프로젝트가 아니다.

공장 자동화, Industrial Data, Historian, Event, AAS, Analytics/AI, 향후 SOP/APC 등의 기술이 서로 어떤 책임을 가져야 하는지를 직접 설계하고 구현하면서 검증하는 개인 Factory AX 학습 플랫폼이다.

프로젝트가 확장되더라도 기술이나 기능의 추가에 따라 전체 구조가 흔들리지 않도록 다음 원칙을 아키텍처의 기준으로 삼는다.

---

# 2. 핵심 원칙: 하나의 사실에는 하나의 System of Record

같은 사실을 여러 시스템이 독립적으로 소유하지 않는다.

각 정보에는 반드시 해당 정보에 대한 기준 시스템(System of Record, SoR)을 하나 정한다.

다른 시스템은 필요한 경우 해당 정보를 참조하거나 현재 상태를 표현할 수 있지만, 동일한 사실을 서로 독립적으로 관리하지 않는다.

새 기능을 구현하기 전에 항상 먼저 질문한다.

**“이 정보의 System of Record는 어디인가?”**

이 질문에 답할 수 없다면 구현보다 데이터 책임 경계를 먼저 설계한다.

---

# 3. 계층별 책임

## 3.1 Plant Registry

**질문: 무엇이 존재하는가?**

Plant Registry는 Factory AX Lab의 자산 및 공정 기준정보에 대한 System of Record다.

관리 대상:

- Plant
- Process
- Equipment
- PLC
- Tag
- Process Data Requirement
- Area / Source Mapping
- 자산과 공정 간 관계
- Tag와 Equipment/PLC/Process 간 관계
- Data Quality Profile 할당
- OPC UA Node Mapping

Plant Registry는 운영 시계열이나 분석 결과를 저장하지 않는다.

---

## 3.2 OPC UA

**질문: 지금 현장에서 무엇을 제공하고 있는가?**

OPC UA는 현재 운영 데이터를 표준화된 인터페이스로 제공하는 역할을 담당한다.

OPC UA는 Historian이 아니다.

OPC UA 데이터를 장기 이력으로 보관하기 위해 AAS나 OPC UA Server 자체에 데이터를 중복 저장하지 않는다.

---

## 3.3 RTDB

**질문: Collector가 최근 어떤 데이터를 수집했는가?**

RTDB는 Collector가 수집한 최근 운영 데이터를 로컬에서 빠르게 확인하고 처리하기 위한 저장소다.

Factory AX Lab에서는 SQLite 기반 RTDB를 사용한다.

RTDB는 장기 Historian의 역할을 대신하지 않는다.

---

## 3.4 Historian / InfluxDB

**질문: 시간에 따라 무엇이 일어났는가?**

InfluxDB는 운영 시계열 데이터의 System of Record다.

관리 대상:

- Tag telemetry history
- 시간에 따른 Measurement 변화
- Trend 분석에 필요한 historical data

AAS가 이 시계열을 복제해서 보관하지 않는다.

Analytics는 필요한 historical data를 Historian으로부터 읽어서 분석한다.

---

## 3.5 Event Store

**질문: 어떤 사건이 발생했는가?**

Event Store는 의미 있는 상태 변화와 사건을 기록한다.

예:

- Data Quality GOOD → STALE
- STALE → GOOD
- GOOD → BAD
- Equipment NORMAL → WARNING
- WARNING → NORMAL
- Incident Started
- Incident Closed

Telemetry 자체를 Event Store에 복제하지 않는다.

Event는 값의 연속적인 변화가 아니라 **의미 있는 상태 변화**를 표현한다.

---

# 4. AAS의 역할

**질문: 이 자산은 무엇이며, 무엇을 의미하고, 어디에서 접근할 수 있으며, 현재 어떤 상태인가?**

AAS를 또 하나의 Historian이나 운영 DB로 만들지 않는다.

AAS의 역할은 다음으로 제한한다.

## Asset Identity

- 자산 식별
- 자산 종류
- 기준정보

## Hierarchy / Context

- Plant
- Process
- Equipment 관계

## Semantics

- Measurement 의미
- 단위
- ConceptDescription
- Semantic ID

## Interface

- OPC UA endpoint
- Node 접근정보
- 자산이 제공하는 데이터 Interface

## Current State Summary

- DataQualitySummary
- ConditionMonitoring

AAS에는 원칙적으로 다음을 저장하지 않는다.

- 70 Tag 전체의 실시간 값 복제
- 전체 telemetry history
- Event history 전체
- Analytics history 전체

---

# 5. AAS Runtime 원칙

AAS JSON은 Runtime DB가 아니다.

역할을 다음과 같이 분리한다.

**generator_v2.py**

Plant Registry로부터 AAS 구조를 생성한다.

**AAS Environment JSON**

초기 배포 및 교환을 위한 canonical build artifact다.

**BaSyx**

실제 Runtime AAS Repository다.

**PostgreSQL**

BaSyx Runtime persistence를 담당한다.

**adapter_v2.py**

Runtime 상태를 BaSyx REST API를 통해 갱신한다.

따라서 Runtime 상태를 변경하기 위해 생성된 AAS JSON 파일을 직접 수정하지 않는다.

---

# 6. AAS Asset 모델

Factory AX Lab V2에서는 다음을 기본 모델로 한다.

- Plant AAS: 1개
- Equipment AAS: 15개
- Process: 독립 AAS가 아니라 hierarchy / process context
- PLC: 현재는 Registry 및 control/interface 관계로 관리
- Tag: 독립 AAS로 만들지 않음

PLC가 향후 독립적인 lifecycle, firmware, security, maintenance 및 health 관리 대상이 되면 독립 AAS로 승격할 수 있다.

---

# 7. Analytics의 역할

**질문: 현재 및 과거 데이터를 근거로 무엇을 판단할 수 있는가?**

Analytics는 데이터를 소유하는 계층이 아니라 데이터를 이용하여 판단을 만드는 계층이다.

입력:

- Registry
- Current Telemetry
- Historian
- Analytics Policy

출력:

- Condition
- Decision
- Severity
- Reason Code
- Recommendation
- Incident 판단

Analytics의 계산 결과 전체 이력을 AAS에 저장하지 않는다.

AAS에는 현재 Condition의 요약만 반영한다.

---

# 8. Analytics Policy 원칙

분석 기준을 Python 코드에 하드코딩하지 않는다.

예를 들어 다음과 같은 코드는 V2의 기준 모델로 사용하지 않는다.

`if temperature > 82`

Threshold, Rule, Trend 기준, Severity, Recommendation 등의 판단 기준은 별도의 **Analytics Policy Reference Model**이 소유한다.

구성:

**analytics_policy.json**

판단 기준의 System of Record

**analyzer_v2.py**

Policy를 읽고 실제 데이터에 적용하는 실행 엔진

따라서 판단 기준을 변경할 때 Python 프로그램을 수정하지 않아도 되는 구조를 지향한다.

---

# 9. Simulator와 Ground Truth

Simulator의 anomaly 상태를 Analyzer의 입력 정답으로 사용하지 않는다.

Simulator anomaly는 분석기가 참조하는 값이 아니라 **검증용 Ground Truth / Fault Injection 정보**다.

Analyzer는 가능한 한 실제 telemetry만을 이용해 독립적으로 이상 여부를 판단한다.

그 후 다음 두 결과를 비교할 수 있다.

**Simulator Ground Truth**

실제로 어떤 fault를 주입했는가?

**Analytics Decision**

Telemetry만 보고 무엇이라고 판단했는가?

이 구조를 통해 향후 Rule Engine, Statistical Analytics, AI/ML 모델의 탐지 성능을 비교할 수 있다.

---

# 10. Rule과 Trend의 분리

Condition 판단은 최소 두 가지 관점을 분리한다.

## Rule Analysis

현재값이 정의된 운영 기준을 위반하는지 판단한다.

예:

- High Limit
- Low Limit
- 상태 불일치
- 허용범위 이탈

## Trend Analysis

현재값 하나가 아니라 시간에 따른 변화 특성을 판단한다.

예:

- Rapid Rise
- Rapid Fall
- 지속적인 증가
- 지속적인 감소
- 비정상 변동

Rule과 Trend는 각각 Reason Code를 생성하고 Analyzer가 이를 통합한다.

---

# 11. Condition 모델

Equipment Condition은 기본적으로 다음 상태에서 시작한다.

- NORMAL
- WARNING
- CRITICAL

15개 Equipment 각각을 독립적으로 분석한다.

그 결과를 이용해 Plant Condition을 집계한다.

기본 우선순위:

**CRITICAL > WARNING > NORMAL**

예:

한 Equipment라도 CRITICAL이면 Plant = CRITICAL

CRITICAL은 없지만 WARNING이 존재하면 Plant = WARNING

모든 Equipment가 NORMAL이면 Plant = NORMAL

향후 필요하면 DEGRADED, UNKNOWN 등의 상태를 확장할 수 있다.

---

# 12. Event와 Current State의 분리

Event Store와 AAS는 서로 다른 질문에 답한다.

**Event Store**

무슨 일이 발생했는가?

**AAS**

현재 상태는 무엇인가?

예:

Equipment가 NORMAL에서 WARNING으로 변경되면 Event Store에는 상태 변화 Event를 기록한다.

AAS에는 Equipment의 현재 상태인 WARNING을 기록한다.

Equipment가 다시 정상화되면 Recovery Event를 기록하고 AAS의 현재 상태는 NORMAL로 변경한다.

---

# 13. Delta Update 원칙

AAS Current State는 상태가 실제로 변경됐을 때만 갱신한다.

동일한 값을 매 Collector cycle마다 다시 기록하지 않는다.

예:

GOOD → GOOD

BaSyx Update 없음

GOOD → STALE

변경된 Property와 LastEvaluationTimestamp만 BaSyx API로 갱신

STALE → GOOD

변경된 Property와 LastEvaluationTimestamp를 갱신

이를 통해 Historian과 AAS의 역할을 명확하게 구분한다.

Historian은 지속적인 시간 변화 자체를 기록하고, AAS는 현재 의미 있는 상태를 제공한다.

---

# 14. Generator와 Runtime의 분리

구조 변경과 상태 변경을 분리한다.

## Generator

다음 변경이 발생했을 때 사용한다.

- Equipment 추가/삭제
- Process 구조 변경
- Tag 추가/삭제
- Interface 구조 변경
- Semantic 구조 변경
- AAS Submodel 구조 변경

## Runtime Adapter

다음 Runtime 상태를 갱신한다.

- Data Quality Summary
- Condition Monitoring

Generator를 Runtime polling loop처럼 사용하지 않는다.

---

# 15. Fault Handling과 테스트 철학

Factory AX Lab은 학습 플랫폼이므로 테스트 자동화만으로 시스템 동작을 숨기지 않는다.

초기 단계에서는 가능한 한 직접:

- 서비스를 실행하고
- 데이터를 확인하고
- API를 호출하고
- DB를 확인하고
- 장애를 발생시키고
- 복구 과정을 확인한다.

자동화는 각각의 역할과 실행 순서를 충분히 이해한 이후 도입한다.

Simulator의 Fault Injection은 다음과 같은 테스트에 활용할 수 있다.

- Sensor abnormal value
- Tag freeze
- PLC communication failure
- OPC UA Quality degradation
- Process anomaly

---

# 16. Container 운영 철학

개발 및 학습 단계에서는 서비스를 직접 실행하고 종료한다.

기본 원칙:

- 실행 프로그램은 필요에 따라 Container화한다.
- 보존할 데이터는 Docker Volume에 둔다.
- 특별한 이유가 없으면 표준/default port를 사용한다.
- 자동 재기동을 기본으로 사용하지 않는다.
- 서비스 실행 순서를 직접 경험한다.

목적은 운영 자동화 자체가 아니라 전체 시스템의 dependency와 data flow를 이해하는 것이다.

자동화 필요성이 명확해진 이후 Docker Compose 등의 orchestration을 도입한다.

---

# 17. 현재 Factory AX Lab V2 Data Flow

현재 기본 흐름:

**PLC Simulator**

→ **OPC UA Server**

→ **OPC UA Collector**

→ **SQLite RTDB**

→ **InfluxDB Historian**

→ **Data Quality**

→ **Event Store**

→ **Analytics**

→ **AAS Adapter**

→ **BaSyx AAS Runtime**

→ **PostgreSQL**

각 계층은 자신의 역할만 담당하며 동일한 정보를 이유 없이 중복 소유하지 않는다.

---

# 18. 새로운 기능을 추가할 때의 설계 질문

새 기능을 구현하기 전에 다음을 확인한다.

1. 이 정보는 무엇인가?
2. 이 정보의 System of Record는 어디인가?
3. 누가 이 정보를 생성하는가?
4. 누가 이 정보를 소비하는가?
5. 다른 시스템에 복제할 필요가 있는가?
6. 복제한다면 원본인가, 현재 상태 요약인가, Reference인가?
7. History가 필요한가?
8. Event인가 Telemetry인가?
9. 기준정보인가 계산 결과인가?
10. 이 기능을 제거하거나 교체해도 다른 계층의 책임이 유지되는가?

이 질문에 답한 후 구현한다.

---

# 19. Factory AX Lab V2의 기본 철학

Factory AX Lab V2는 기능을 많이 넣는 것을 목표로 하지 않는다.

각 기술이 자신의 역할을 명확하게 갖고 서로 느슨하게 연결되는 구조를 목표로 한다.

**Data는 필요한 곳에 한 번 저장한다.**

**Meaning은 Semantic Layer에서 정의한다.**

**History는 Historian이 책임진다.**

**Event는 사건을 기록한다.**

**Analytics는 판단한다.**

**AAS는 Asset의 의미, Interface, 현재 상태를 제공한다.**

**AI는 데이터를 소유하는 것이 아니라 데이터를 이용해 새로운 판단을 만든다.**

**Control은 분석과 분리하고 명시적인 운영 절차와 정책을 통해 수행한다.**

기술을 먼저 선택하고 역할을 끼워 맞추지 않는다.

먼저 책임과 데이터의 주인을 결정하고 필요한 기술을 배치한다.

이 원칙을 Factory AX Lab V2의 설계 및 구현 기준으로 사용한다.