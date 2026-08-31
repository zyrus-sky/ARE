"""ARE Subsystem Telemetry & OpenTelemetry Instrumentation.

Implements Task 8.1 per ARE_build_tasklist.md and ARE_architecture_v2.md §5.5:
Provides standardized distributed tracing spans across all ARE subsystems:
- canvas.render
- embeddings.vectorize
- sandbox.execute (tagged with plugin_id, language, exit_code)
- agent.orchestrate
- report.generate
"""

from __future__ import annotations
import contextlib
import time
from typing import Any, Dict, Generator, Optional

try:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor, ConsoleSpanExporter

    provider = TracerProvider()
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer("are.engine", "0.2.0")
    HAS_OTEL = True
except Exception:
    _tracer = None
    HAS_OTEL = False


@contextlib.contextmanager
def trace_span(
    name: str,
    attributes: Optional[dict[str, Any]] = None,
) -> Generator[dict[str, Any], None, None]:
    """Context manager for tracing an ARE subsystem operation."""
    start_time = time.perf_counter()
    ctx: dict[str, Any] = {"name": name, "attributes": attributes or {}}

    if HAS_OTEL and _tracer is not None:
        with _tracer.start_as_current_span(name) as span:
            for k, v in (attributes or {}).items():
                span.set_attribute(str(k), str(v))
            try:
                yield ctx
            finally:
                duration_ms = (time.perf_counter() - start_time) * 1000.0
                span.set_attribute("duration_ms", duration_ms)
    else:
        # High-performance lightweight fallback tracer
        try:
            yield ctx
        finally:
            ctx["duration_ms"] = (time.perf_counter() - start_time) * 1000.0
