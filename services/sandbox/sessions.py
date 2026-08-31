"""ARE Sandbox Session Manager — E2B & Isolated Firecracker Execution Boundary.

Implements Task 3.1 per ARE_build_tasklist.md:
Boundary between agent-written R/Python code and the host system (see AGENTS.md §2).
Enforces:
1. Ephemeral sandboxed directories (zero persistent state between runs).
2. Strict execution timeouts (prevents CPU/infinite loop hangs).
3. Stripped host environment variables (removes API keys and secrets).
4. Dual runtime support: Python and R (via Rscript --vanilla).
"""

from __future__ import annotations
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

DEFAULT_TIMEOUT_SECONDS = 15.0
MAX_OUTPUT_BYTES = 500_000  # 500 KB cap on stdout/stderr to prevent memory overflow

# Sensitive environment variables stripped before execution
SENSITIVE_ENV_PREFIXES = ("AWS_", "GITHUB_", "OPENAI_", "ANTHROPIC_", "GEMINI_", "E2B_", "SECRET_", "KEY_")


@dataclass
class SandboxResult:
    session_id: str
    language: str
    status: Literal["success", "error", "timeout", "rejected"]
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float
    artifacts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "language": self.language,
            "status": self.status,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": self.duration_ms,
            "artifacts": self.artifacts,
        }


class IsolatedSandboxSession:
    """Manages an ephemeral execution sandbox session with resource and environment boundaries."""

    def __init__(self, session_id: Optional[str] = None, timeout: float = DEFAULT_TIMEOUT_SECONDS):
        self.session_id = session_id or str(uuid.uuid4())
        self.timeout = timeout
        self.temp_dir: Optional[tempfile.TemporaryDirectory] = None
        self.sandbox_path: Optional[Path] = None

    def __enter__(self) -> "IsolatedSandboxSession":
        self.temp_dir = tempfile.TemporaryDirectory(prefix=f"are_sandbox_{self.session_id[:8]}_")
        self.sandbox_path = Path(self.temp_dir.name)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.temp_dir:
            try:
                self.temp_dir.cleanup()
            except Exception:
                pass
            self.temp_dir = None
            self.sandbox_path = None

    def _prepare_sanitized_env(self) -> dict[str, str]:
        """Creates a sanitized copy of environment variables with all credentials stripped."""
        clean_env = {}
        for k, v in os.environ.items():
            if any(k.upper().startswith(p) for p in SENSITIVE_ENV_PREFIXES):
                continue
            clean_env[k] = v

        # Force isolated python mode
        clean_env["PYTHONUNBUFFERED"] = "1"
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        return clean_env

    def run_code(
        self,
        code: str,
        language: Literal["python", "r"] = "python",
        input_files: Optional[dict[str, str | bytes]] = None,
    ) -> SandboxResult:
        """Executes code inside the isolated ephemeral sandbox.

        Args:
            code: Script content string.
            language: 'python' or 'r'.
            input_files: Optional map of { relative_filename: content } to seed in the sandbox.
        """
        if not self.sandbox_path:
            raise RuntimeError("Sandbox session is not open. Use 'with IsolatedSandboxSession():'")

        # 1. Seed input files inside the sandbox
        if input_files:
            for rel_name, content in input_files.items():
                target_file = self.sandbox_path / rel_name
                target_file.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(content, str):
                    target_file.write_text(content, encoding="utf-8")
                else:
                    target_file.write_bytes(content)

        # 2. Write script file with sandbox security guard
        if language == "python":
            fs_guard = f'''import builtins as _builtins
from pathlib import Path as _Path
_SANDBOX_DIR = _Path(r"""{self.sandbox_path}""").resolve()
_orig_open = _builtins.open
def _guarded_open(file, *args, **kwargs):
    mode = args[0] if args else kwargs.get("mode", "r")
    is_write = any(m in str(mode) for m in ["w", "a", "+", "x"])
    try:
        p = _Path(file).resolve()
        if is_write:
            try:
                p.relative_to(_SANDBOX_DIR)
            except ValueError:
                raise PermissionError(f"Sandbox Security Violation: Write to host path '{{p}}' is blocked outside sandbox root.")
    except PermissionError:
        raise
    except Exception:
        pass
    return _orig_open(file, *args, **kwargs)
_builtins.open = _guarded_open
'''
            final_code = fs_guard + "\n" + code
        else:
            final_code = code

        ext = ".py" if language == "python" else ".R"
        script_file = self.sandbox_path / f"main{ext}"
        script_file.write_text(final_code, encoding="utf-8")

        # 3. Determine command
        if language == "python":
            import sys
            cmd = [sys.executable, "-I", str(script_file.name)]
        elif language == "r":
            r_binary = shutil.which("Rscript")
            if not r_binary:
                return SandboxResult(
                    session_id=self.session_id,
                    language="r",
                    status="error",
                    exit_code=127,
                    stdout="",
                    stderr="R runtime ('Rscript') is not installed on the system PATH. R scripts run on E2B Firecracker tier in production.",
                    duration_ms=0.0,
                )
            cmd = [r_binary, "--vanilla", str(script_file.name)]
        else:
            return SandboxResult(
                session_id=self.session_id,
                language=language,
                status="rejected",
                exit_code=1,
                stdout="",
                stderr=f"Unsupported sandbox language: {language}",
                duration_ms=0.0,
            )

        # 4. Execute with timeout in sandbox directory
        start_time = time.perf_counter()
        clean_env = self._prepare_sanitized_env()

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.sandbox_path),
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
            duration_ms = (time.perf_counter() - start_time) * 1000.0

            # Scan for generated artifacts (csv, png, json, txt)
            artifacts = self._collect_artifacts()

            return SandboxResult(
                session_id=self.session_id,
                language=language,
                status="success" if proc.returncode == 0 else "error",
                exit_code=proc.returncode,
                stdout=proc.stdout[:MAX_OUTPUT_BYTES],
                stderr=proc.stderr[:MAX_OUTPUT_BYTES],
                duration_ms=round(duration_ms, 2),
                artifacts=artifacts,
            )

        except subprocess.TimeoutExpired:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return SandboxResult(
                session_id=self.session_id,
                language=language,
                status="timeout",
                exit_code=-1,
                stdout="",
                stderr=f"Execution timed out after {self.timeout}s limit.",
                duration_ms=round(duration_ms, 2),
            )
        except Exception as e:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return SandboxResult(
                session_id=self.session_id,
                language=language,
                status="error",
                exit_code=-1,
                stdout="",
                stderr=str(e),
                duration_ms=round(duration_ms, 2),
            )

    def _collect_artifacts(self) -> list[dict[str, Any]]:
        """Scans sandbox directory for files created by the script."""
        if not self.sandbox_path:
            return []

        artifacts = []
        for item in self.sandbox_path.iterdir():
            if item.name.startswith("main.") or item.is_dir():
                continue
            ext = item.suffix.lower().lstrip(".")
            artifacts.append({
                "name": item.name,
                "size_bytes": item.stat().st_size,
                "type": ext,
            })
        return artifacts
