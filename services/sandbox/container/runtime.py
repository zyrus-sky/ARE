"""Thin wrapper over a Docker-compatible container CLI: Podman (preferred: daemonless, rootless) or Docker.

Every call passes an argument list (never a shell string) and a timeout.
Engine choice: ARE_CONTAINER_ENGINE = auto (default: first engine that is running, Podman first) | podman | docker;
ARE_DOCKER = explicit path to the CLI executable (overrides both).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

_WINDOWS_CLIS = {
    "podman": Path(r"C:\Program Files\RedHat\Podman\podman.exe"),
    "docker": Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"),
}


def find_cli(engine: str) -> str | None:
    if exe := shutil.which(engine):
        return exe
    win = _WINDOWS_CLIS.get(engine)
    return str(win) if win and win.exists() else None


def _server_up(exe: str) -> bool:
    try:
        return subprocess.run([exe, "version", "--format", "{{.Server.Version}}"], capture_output=True,
                              timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


_running_pick: str | None = None  # auto mode: the first engine found running, remembered for the process


def pick_cli() -> str | None:
    """ARE_DOCKER, else the configured engine, else the first installed engine that is running (Podman first),
    else the first installed one (so error messages name a real CLI)."""
    global _running_pick
    if exe := os.environ.get("ARE_DOCKER"):
        return exe
    engine = os.environ.get("ARE_CONTAINER_ENGINE", "auto").lower()
    if engine in _WINDOWS_CLIS:
        return find_cli(engine)
    if _running_pick:
        return _running_pick
    installed = [exe for exe in (find_cli("podman"), find_cli("docker")) if exe]
    _running_pick = next((exe for exe in installed if _server_up(exe)), None)
    return _running_pick or (installed[0] if installed else None)


@dataclass
class Result:
    code: int
    out: str
    err: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out


class DockerCLI:
    def __init__(self, exe: str | None = None):
        self.exe = exe or pick_cli()
        self.engine = "podman" if self.exe and "podman" in Path(self.exe).name.lower() else "docker"

    def __call__(self, args: list[str], timeout: float = 60, input_text: str | None = None) -> Result:
        if not self.exe:
            return Result(127, "", "no container engine found (install Podman or Docker)")
        try:
            p = subprocess.run([self.exe, *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, input=input_text)
            return Result(p.returncode, p.stdout, p.stderr)
        except subprocess.TimeoutExpired as e:
            return Result(124, (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""),
                          "timed out", timed_out=True)

    def available(self, retries: int = 1, delay_s: float = 10) -> bool:
        """``retries`` > 1 rides out an engine that is briefly busy (e.g. still finishing a large commit)."""
        for i in range(retries):
            if self(["version", "--format", "{{.Server.Version}}"], timeout=15).ok:
                return True
            if i < retries - 1:
                time.sleep(delay_s)
        return False

    def gpu_available(self) -> bool:
        """NVIDIA runtime registered with the engine and a driver on the host (Docker Desktop WSL2 / Linux).
        Podman uses CDI specs that `podman info` does not report: opt in with ARE_CONTAINER_GPU=1 once the
        NVIDIA Container Toolkit is set up in the Podman machine."""
        if not shutil.which("nvidia-smi"):
            return False
        if self.engine == "podman":
            return os.environ.get("ARE_CONTAINER_GPU") == "1"
        r = self(["info", "--format", "{{json .Runtimes}}"], timeout=15)
        try:
            return r.ok and "nvidia" in json.loads(r.out or "{}")
        except ValueError:
            return False

    def ensure_image(self, image: str, timeout: float = 900) -> Result:
        if self(["image", "inspect", image], timeout=30).ok:
            return Result(0, "present", "")
        return self(["pull", image], timeout=timeout)

    def ensure_internal_network(self, name: str) -> Result:
        r = self(["network", "inspect", name, "--format", "{{.Internal}}"], timeout=15)
        if r.ok:
            if r.out.strip() != "true":
                return Result(1, "", f"network {name} exists but is not --internal; refusing to use it")
            return r
        return self(["network", "create", "--internal", name], timeout=30)

    def ensure_egress_network(self, name: str) -> Result:
        """A bridge with outbound access and DNS, for the build proxy only (never for build or run containers)."""
        r = self(["network", "inspect", name, "--format", "{{.Internal}}"], timeout=15)
        if r.ok:
            return r if r.out.strip() == "false" else Result(1, "", f"network {name} is --internal; it cannot be the egress network")
        return self(["network", "create", name], timeout=30)

    def remove(self, name: str, retries: int = 3, delay_s: float = 10) -> None:
        """Force-remove; retried so a briefly busy engine does not leave build or proxy containers behind."""
        for i in range(retries):
            r = self(["rm", "-f", name], timeout=60)
            if r.ok or "no such container" in (r.err or "").lower():
                return
            if i < retries - 1:
                time.sleep(delay_s)

    def exec(self, container: str, cmd: list[str], timeout: float = 600, user: str | None = None,
             env: dict[str, str] | None = None, workdir: str | None = None) -> Result:
        env_args = [a for k, v in (env or {}).items() for a in ("--env", f"{k}={v}")]
        return self(["exec", *(["--user", user] if user else []), *(["--workdir", workdir] if workdir else []),
                     *env_args, container, *cmd], timeout=timeout)
