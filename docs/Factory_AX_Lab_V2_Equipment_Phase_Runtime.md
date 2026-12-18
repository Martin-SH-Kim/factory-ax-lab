## Factory AX Lab V2 - Equipment Phase Runtime / AAS Integration

Equipment Phase Event의 durable delivery부터 실제 BaSyx AAS projection까지의 downstream 경로를 E2E 검증했습니다.

### Highlights
- OperationalState provisioning 및 idempotency 검증
- Event Store → Dispatcher → Projector → Real BaSyx → Checkpoint E2E PASS
- Adapter regression **33/33 PASS**
- 동일 Event redelivery 및 `ALREADY_APPLIED` 검증
- Checkpoint commit failure → redelivery → checkpoint catch-up recovery PASS
- Recovery 과정에서 BaSyx duplicate side effect 없음

**Status: Equipment Phase downstream delivery & recovery path validated.**