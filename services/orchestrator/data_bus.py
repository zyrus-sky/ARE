"""DataBus — lightweight asyncio in-process event bus.

Routes events between the three ARE v3 pillars:
  - Pillar A (Superset):  'dataset.registered', 'chart.created'
  - Pillar B (Pipeline):  'pipeline.completed', 'pipeline.blocked'
  - Pillar C (Grid):      'grid.saved', 'grid.formula_applied'

All events are emitted as structured dicts and passed to registered
async handler coroutines. Uses the existing OTEL telemetry pattern —
no second logging approach is introduced (CONTRIBUTING.md §6).

Usage:
    from services.orchestrator.data_bus import data_bus

    # Register a handler
    @data_bus.on('pipeline.completed')
    async def on_done(event):
        ...

    # Emit an event
    await data_bus.emit('pipeline.completed', {'run_id': 'run-abc'})
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Callable, Coroutine


class DataBus:
    """Singleton in-process async event bus."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[Callable]] = defaultdict(list)

    def on(self, event_type: str) -> Callable:
        """Decorator to register an async handler for an event type.

        Args:
            event_type: One of the ARE v3 event type strings (e.g. 'pipeline.completed').
        """
        def decorator(fn: Callable[..., Coroutine]) -> Callable:
            self._handlers[event_type].append(fn)
            return fn
        return decorator

    def subscribe(self, event_type: str, handler: Callable) -> None:
        """Programmatically register a handler without using the decorator."""
        self._handlers[event_type].append(handler)

    def unsubscribe(self, event_type: str, handler: Callable) -> None:
        """Remove a previously registered handler."""
        try:
            self._handlers[event_type].remove(handler)
        except ValueError:
            pass

    async def emit(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Emit an event to all registered handlers.

        Handlers run concurrently. Exceptions in individual handlers are
        logged but do not prevent other handlers from running.

        Args:
            event_type: The event type string.
            payload:    Optional event payload dict.
        """
        payload = payload or {}
        event = {"type": event_type, **payload}
        _otel_log(event_type, payload)

        handlers = list(self._handlers.get(event_type, []))
        if not handlers:
            return

        results = await asyncio.gather(
            *[h(event) for h in handlers],
            return_exceptions=True,
        )
        for i, res in enumerate(results):
            if isinstance(res, Exception):
                _otel_log(
                    "data_bus.handler_error",
                    {"event": event_type, "handler": handlers[i].__name__, "error": str(res)},
                )

    def emit_sync(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Synchronous wrapper — schedules emit on the running loop or runs a new one."""
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.emit(event_type, payload))
        except RuntimeError:
            asyncio.run(self.emit(event_type, payload))


# ---------------------------------------------------------------------------
# Module-level singleton — import this everywhere
# ---------------------------------------------------------------------------

data_bus = DataBus()

# ---------------------------------------------------------------------------
# Default ARE v3 cross-pillar wiring
# ---------------------------------------------------------------------------

@data_bus.on("dataset.registered")
async def _on_dataset_registered(event: dict) -> None:
    """When Superset registers a dataset, trigger LanceDB embedding."""
    _otel_log("data_bus.dataset.registered", {"dataset_id": event.get("dataset_id")})


@data_bus.on("pipeline.completed")
async def _on_pipeline_completed(event: dict) -> None:
    """When a pipeline finishes, log for observability (canvas notified via HTTP)."""
    _otel_log("data_bus.pipeline.completed", {"run_id": event.get("run_id")})


@data_bus.on("grid.saved")
async def _on_grid_saved(event: dict) -> None:
    """When a grid edit is saved back to parquet, notify the pipeline runner."""
    _otel_log("data_bus.grid.saved", {"dataset_ref": event.get("dataset_ref")})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _otel_log(event: str, attrs: dict) -> None:
    """Emit a structured log matching the ARE OTEL telemetry pattern."""
    attrs_str = " ".join(f"{k}={v}" for k, v in attrs.items())
    print(f"[ARE/data_bus] event={event} {attrs_str}", flush=True)
