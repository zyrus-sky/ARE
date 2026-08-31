# ARE Telemetry — OpenTelemetry Configuration

Unified instrumentation layer per ARE_architecture_v2.md §5.5.

## Subsystems instrumented

| Subsystem | Metrics | Status |
|---|---|---|
| Canvas renderer | Frame time, draw calls, node count | Phase 8 |
| Agent orchestrator | Step latency, tool-call duration | Phase 8 |
| Sandbox execution | Script runtime, memory, timeout rate | Phase 8 |
| Embedding/vector | Embed time, UMAP recompute, query latency | Phase 8 |
| Plugin scripts | Per-plugin exec time, error rate | Phase 8 |
| Report generator | Template render time, section failures | Phase 8 |

## Stack

- Rust: `opentelemetry` + `tracing` crates
- Python: `opentelemetry-sdk`
- Frontend: `@opentelemetry/sdk-trace-web`
