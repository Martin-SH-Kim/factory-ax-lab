# Factory AX Lab Development Status

## 완료

### PLC Simulator
- Reactor001 공정 Simulator
- Batch State Lifecycle
- Batch ID 생성
- Process Anomaly Injection
- Lifecycle Event 생성

### OPC UA
- OPC UA Server
- Reactor001 Namespace
- 8개 Tag 제공
- OPC UA Collector
- 자동 재연결

### Tag Registry
- 8개 Tag Registry
- OPC UA Node Mapping
- AAS Mapping
- Unit
- Data Type
- Semantic ID
- Preferred Name
- Definition
- Stale Detection Policy

### RTDB / Historian
- SQLite RTDB
- InfluxDB 3
- Dual Write
- 공통 UTC Timestamp
- Batch ID 적용

### Batch
- Batch Lifecycle
- Batch Summary
- Duration
- Sample Count
- Anomaly Count
- Result

### Event
- Event ID
- Event Type
- Event Category
- Source
- Asset ID
- UTC Timestamp
- Severity
- Batch ID
- Correlation ID
- Sequence Number
- Payload

### Incident
- Incident Start
- Incident Update
- Incident Close
- Severity
- Reason Codes
- Maximum Temperature
- Maximum Pressure
- PLC Mismatch Detection
- incidents.jsonl 저장

### Analytics
- Process Rule Analysis
- Trend Analysis
- Severity
- Reason Code
- Recommendation
- Condition Monitoring

### AAS
- Reactor001 AAS
- Identification
- TechnicalData
- OperationalData
- DataConnection
- ConditionMonitoring
- ConceptDescriptions
- Tag Registry 기반 Semantic Mapping

### Data Quality
- SourceTimestamp 기반 Stale Detection
- 정상 Plateau와 실제 Stale 구분
- 8개 Tag 공통 Detector
- Tag별 stale_detection 정책
- STALE_DATA_DETECTED
- STALE_DATA_CLEARED
- DataQuality Submodel 실험 구현
- TagQuality 8개 자동 생성

### 장애 복구 경험
- InfluxDB 3 WAL 오류 진단
- 0-byte WAL 16개 확인
- 전체 저장소 백업
- 손상 WAL 격리
- InfluxDB 정상 복구

---

## 다음 개발 후보

- Data Lake / MinIO
- MLOps
- Digital Twin
- Neo4j Knowledge Graph
- SOP
- APC
- AI Service
- AX Orchestrator
- Dashboard

---

## 후반 통합 단계에서 다시 볼 항목

- Collector 주기 최적화
- AAS Runtime Projection 범위 재정리
- SQLite / InfluxDB 역할 최종 정리
- Event / Incident persistence 개선
- 파일 기반 JSONL 저장소 DB 전환 여부
- Error Handling
- Retry / Backoff
- Observability
- Configuration 외부화
- 테스트 자동화
- Containerization
- CI/CD