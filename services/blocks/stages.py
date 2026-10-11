"""Stages of a build or wrap job, in the shape the app's Stepper shows (as Find online and the Canvas assistant record
theirs): ``{key, label, state, detail, started, finished}`` with times in seconds since the epoch.

A stage starts when the job reaches it; the one before it is then done. At the end the running stage is done or failed,
and stages never reached are skipped.
"""

from __future__ import annotations

import time
from typing import Any


def new(*stages: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"key": k, "label": label, "state": "pending", "detail": None, "started": None, "finished": None} for k, label in stages]


def advance(stages: list[dict[str, Any]], key: str, detail: str | None = None) -> None:
    """Start ``key`` (if it is not running already), finishing every earlier stage; a detail replaces the last one."""
    now = time.time()
    keys = [s["key"] for s in stages]
    if key not in keys:
        return
    at = keys.index(key)
    for s in stages[:at]:
        if s["state"] in ("pending", "running"):
            s["state"] = "done" if s["state"] == "running" else "skipped"
            s["finished"] = s["finished"] or now
    s = stages[at]
    if s["state"] != "running":
        s.update(state="running", started=now, finished=None)
    if detail is not None:
        s["detail"] = detail


def note(stages: list[dict[str, Any]], detail: str) -> None:
    """A detail for the running stage."""
    for s in stages:
        if s["state"] == "running":
            s["detail"] = detail


def finish(stages: list[dict[str, Any]], ok: bool, detail: str | None = None) -> None:
    """The job ended: the running stage is done (or failed, with ``detail``); with success, every stage is done."""
    now = time.time()
    for s in stages:
        if s["state"] == "running":
            s["state"] = "done" if ok else "failed"
            s["finished"] = now
            if detail and not ok:
                s["detail"] = detail
        elif s["state"] == "pending":
            s["state"] = "done" if ok else "skipped"         # done unobserved: no times are invented
