"""Headless Antigravity CLI (agy) calls under a read-only workspace agent (DECISION-011).

agy runs directly on the host with the user's own login — not through the sandbox proxy — and never with
--dangerously-skip-permissions: anything that needs approval is refused in headless mode. URL reads are allowed
only for the research domains listed in the user's ~/.gemini/antigravity-cli/settings.json.

Each call gets a fresh temporary workspace outside any repository holding only the agent definition, the JSON
schema and the files passed in. The request goes on stdin as one stream-json message (no command-line size
limit); the answer is the `structured_output` of --json-schema, which needs `finish` in the agent's tools.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

AGY_MODEL = os.environ.get("ARE_INTAKE_AGY_MODEL", "gemini-3.8-flash-medium")
AGY_TIMEOUT_S = int(os.environ.get("ARE_INTAKE_AGY_TIMEOUT", "300"))
WORKSPACE_PREFIX = "are-agy-"
NUDGE = "Your previous turn ended without an answer. Submit your answer now, in the required structured format."
_EXTRA_KEYS = ("toolAction", "toolSummary")  # agy echoes these into a text response


class AgyError(Exception):
    pass


def agent_md(name: str, description: str, tools: list[str], prompt: str) -> str:
    """A workspace agent (.agents/agents/<name>/agent.md). `tools` is an enforced allowlist; shell is off,
    subagents are off, and excludeDefaultComponents drops the user's ambient skills/rules and agy's long
    default prompt."""
    tool_lines = "\n".join(f"  - {t}" for t in tools)
    return (f"---\nname: {name}\ndescription: {description}\ntools:\n{tool_lines}\nexcludeDefaultComponents: true\n"
            f"commandExecutionPolicy: off\nsubagent: false\nmainAgent: true\n---\n\n# System Prompt\n{prompt}\n")


def find_agy() -> str | None:
    if exe := shutil.which("agy"):
        return exe
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    return str(local) if local.is_file() else None


def remove_workspace(path: Path, attempts: int = 10, delay_s: float = 0.5) -> bool:
    """agy's helper processes can hold the workspace open for a moment after agy exits. Retry briefly, then give
    up quietly (leftovers are swept on a later run). Avoids TemporaryDirectory, whose ignore_cleanup_errors
    recurses forever on Windows in Python 3.11.0."""
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(delay_s)
    log.info("could not remove agy workspace %s yet; it will be swept later", path)
    return False


def sweep_old_workspaces(max_age_s: float = 3600) -> None:
    for p in Path(tempfile.gettempdir()).glob(f"{WORKSPACE_PREFIX}*"):
        try:
            if p.is_dir() and time.time() - p.stat().st_mtime > max_age_s:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def structured(result: dict[str, Any]) -> dict[str, Any] | None:
    """The --json-schema answer; falls back to a JSON object inside the text response."""
    out = result.get("structured_output")
    if not isinstance(out, dict):
        m = re.search(r"\{.*\}", (result.get("response") or "").strip(), re.S)
        try:
            out = json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            out = None
    if not isinstance(out, dict):
        return None
    return {k: v for k, v in out.items() if k not in _EXTRA_KEYS}


class AgyRunner:
    def __init__(self, exe: str, agent_name: str, agent_definition: str, model: str = AGY_MODEL,
                 timeout_s: int = AGY_TIMEOUT_S, runner: Any = subprocess.run):
        self.exe, self.agent_name, self.agent_definition = exe, agent_name, agent_definition
        self.model, self.timeout_s, self._runner = model, timeout_s, runner
        self.model_used = model  # what agy reports running (its init event)

    def _call(self, workspace: Path, args: list[str], stdin: str | None = None) -> dict[str, Any]:
        cmd = [self.exe, "--agent", self.agent_name, "--model", self.model, "--output-format", "stream-json",
               "--print-timeout", f"{self.timeout_s}s", "--json-schema", str(workspace / "schema.json"),
               "--disable-slash-commands", *args]
        try:
            proc = self._runner(cmd, cwd=str(workspace), input=stdin, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=self.timeout_s + 60)
        except subprocess.TimeoutExpired as e:
            raise AgyError(f"agy did not finish within {self.timeout_s}s") from e
        except OSError as e:
            raise AgyError(f"agy could not be started: {e}") from e
        result: dict[str, Any] | None = None
        for line in (proc.stdout or "").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("event") == "init":
                self.model_used = (event.get("init") or {}).get("model") or self.model_used
            elif event.get("event") == "result":
                result = event.get("result") or {}
        if result is None:
            err = next((l for l in (proc.stderr or "").splitlines() if l.strip() and not l.startswith("AGY_ERROR")), "")
            raise AgyError(f"agy failed (exit {proc.returncode}): {err[:300] or 'no output (logged out? run: agy auth login)'}")
        return result

    def run(self, schema: dict[str, Any], build_message: Callable[[list[str]], str],
            files: dict[str, bytes] | None = None, nudge: str = NUDGE) -> dict[str, Any]:
        """Run one request; ``build_message`` gets the absolute paths of ``files`` in the workspace (agy's
        read_file needs absolute paths). Returns the structured answer or raises AgyError."""
        sweep_old_workspaces()
        ws = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX)).resolve()
        try:
            agent_dir = ws / ".agents" / "agents" / self.agent_name
            agent_dir.mkdir(parents=True)
            (agent_dir / "agent.md").write_text(self.agent_definition, encoding="utf-8")
            (ws / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            paths = []
            for name, data in (files or {}).items():
                dest = ws / Path(name).name  # flat names only
                dest.write_bytes(data)
                paths.append(str(dest))
            stdin = json.dumps({"event": "user", "message": {"content": build_message(paths)}}) + "\n"
            result = self._call(ws, ["--input-format", "stream-json"], stdin)
            out = structured(result)
            if out is None and result.get("status") == "SUCCESS" and result.get("conversation_id"):
                # agy can end a turn SUCCESS with no answer; continue the same conversation once
                result = self._call(ws, ["--conversation", result["conversation_id"], "-p", nudge])
                out = structured(result)
        finally:
            remove_workspace(ws)
        usage = result.get("usage") or {}
        log.info("agy %s (%s): %s in / %s out tokens, %ss, denied: %s", self.agent_name, self.model_used,
                 usage.get("input_tokens"), usage.get("output_tokens"), result.get("duration_seconds"),
                 [d.get("action") for d in result.get("denied_actions") or []])
        if out is None:
            err = result.get("error")
            err = err.get("message", str(err)) if isinstance(err, dict) else err
            raise AgyError(f"agy gave no structured answer ({result.get('status') or 'no status'}"
                           f"{': ' + str(err)[:300] if err else ''})")
        return out
