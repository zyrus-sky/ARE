"""Container tier policy: what a build may reach and how a run is locked down (implementation_plan.md §7).

Everything here is pure (no Docker calls) so the security-relevant flags are unit-testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# ─── Build phase network (DECISION-010 / plan decision D2, approved 2026-09-30) ──────────────
# Suffix match: "huggingface.co" allows huggingface.co and *.huggingface.co.
BUILD_ALLOWLIST: tuple[str, ...] = (
    "pypi.org", "files.pythonhosted.org",            # pip
    "download.pytorch.org", "download-r2.pytorch.org",  # CPU / CUDA torch wheels (index links to the r2 mirror)
    "conda.anaconda.org", "repo.anaconda.com", "conda-forge.org",
    "huggingface.co", "hf.co",                        # model weights (+ CDN subdomains)
    "github.com", "codeload.github.com", "githubusercontent.com",  # release assets, raw files
    "zenodo.org",
    # OpenMMLab's compiled mmcv wheels (mmcv-full 1.x for mmsegmentation/mmdetection), per torch version; PyPI only
    # has sources that do not build without CUDA tooling (implementation_plan.md §21.11, hls-foundation-os)
    "download.openmmlab.com",
)
# Added for R runtimes only (CRAN packages): Posit Package Manager binaries, CRAN for sources and metadata
# (Package Manager answers on p3m.dev and redirects binary downloads to its CDN, rspm-sync.rstudio.com)
R_BUILD_HOSTS: tuple[str, ...] = ("p3m.dev", "rspm-sync.rstudio.com", "packagemanager.posit.co", "cloud.r-project.org",
                                  "cran.r-project.org")

_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


def normalise_host(host: str) -> str:
    return host.strip().lower().rstrip(".")


def host_allowed(host: str, allowlist: tuple[str, ...] | list[str]) -> bool:
    """True if ``host`` equals an allowlisted domain or is a subdomain of one. IP literals never match."""
    h = normalise_host(host)
    if not _HOST_RE.match(h) or re.fullmatch(r"[0-9.]+", h):
        return False
    return any(h == d or h.endswith("." + d) for d in (normalise_host(x) for x in allowlist))


def extra_hosts_for(urls: list[str]) -> list[str]:
    """Hosts named in the Readiness Report (weight links) that should be added to one build's allowlist."""
    out = []
    for u in urls:
        if m := re.match(r"s3://([A-Za-z0-9.-]+)/", u):
            out.append(f"{m.group(1)}.s3.amazonaws.com")
        elif m := re.match(r"https://([^/:]+)/", u):
            out.append(normalise_host(m.group(1)))
    return [h for h in dict.fromkeys(out) if _HOST_RE.match(h)]


# ─── Resource limits ─────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Limits:
    memory: str = "4g"
    cpus: str = "2"
    pids: int = 256
    timeout_s: float = 600.0
    tmpfs_size: str = "1g"
    shm_size: str = "256m"         # /dev/shm: POSIX semaphores and shared memory (Python multiprocessing, PyTorch loaders)


BUILD_LIMITS = Limits(memory="6g", cpus="4", pids=2048, timeout_s=1800.0, tmpfs_size="2g")
RUN_LIMITS = Limits()

# The only variables a run container sees; nothing is inherited from the host environment.
RUN_ENV = {
    "HOME": "/tmp",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUNBUFFERED": "1",
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "MPLCONFIGDIR": "/tmp/matplotlib",
}
RUN_USER = "65534:65534"  # nobody


@dataclass
class Mount:
    source: Path
    target: str
    read_only: bool = True

    def arg(self) -> str:
        return f"type=bind,source={self.source},target={self.target}" + (",readonly" if self.read_only else "")


@dataclass
class RunSpec:
    image: str
    command: list[str]
    name: str
    mounts: list[Mount] = field(default_factory=list)
    limits: Limits = RUN_LIMITS
    gpu: bool = False
    workdir: str = "/opt/block/src"


def run_args(spec: RunSpec, engine: str = "docker") -> list[str]:
    """``docker run`` arguments for the run phase. No network, read-only root, no capabilities,
    unprivileged user, bounded resources, only explicitly listed mounts and environment."""
    args = [
        "run", "--rm", "--name", spec.name,
        "--network", "none",
        "--read-only",
        # Podman otherwise adds writable tmpfs mounts on /run, /var/tmp and /dev/shm to read-only containers
        *(["--read-only-tmpfs=false"] if engine == "podman" else []),
        "--tmpfs", f"/tmp:rw,nosuid,nodev,size={spec.limits.tmpfs_size}",
        # Docker keeps a writable /dev/shm on read-only containers; Podman's --read-only-tmpfs=false removes it, which
        # breaks multiprocessing (semaphores live there). Give both the same bounded, noexec /dev/shm.
        *(["--tmpfs", f"/dev/shm:rw,nosuid,nodev,noexec,size={spec.limits.shm_size}"] if engine == "podman"
          else ["--shm-size", spec.limits.shm_size]),
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", str(spec.limits.pids),
        "--memory", spec.limits.memory, "--memory-swap", spec.limits.memory,
        "--cpus", spec.limits.cpus,
        "--user", RUN_USER,
        "--workdir", spec.workdir,
    ]
    for k, v in RUN_ENV.items():
        args += ["--env", f"{k}={v}"]
    for m in spec.mounts:
        args += ["--mount", m.arg()]
    if spec.gpu:
        args += ["--gpus", "all"]
    return args + [spec.image] + spec.command


def build_container_args(name: str, image: str, network: str, proxy_url: str, mounts: list[Mount],
                         limits: Limits = BUILD_LIMITS) -> list[str]:
    """``docker run -d`` arguments for a build container: attached only to the internal build network,
    with the allowlisting proxy as its sole way out. Root inside the container (to install packages)
    but with every Linux capability dropped and no privilege escalation."""
    args = [
        "run", "-d", "--name", name,
        "--network", network,
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", str(limits.pids),
        "--memory", limits.memory, "--memory-swap", limits.memory,
        "--cpus", limits.cpus,
        "--env", f"HTTP_PROXY={proxy_url}", "--env", f"HTTPS_PROXY={proxy_url}",
        "--env", f"http_proxy={proxy_url}", "--env", f"https_proxy={proxy_url}",
        "--env", "PIP_DISABLE_PIP_VERSION_CHECK=1", "--env", "PIP_NO_CACHE_DIR=1",
        "--env", "PYTHONDONTWRITEBYTECODE=1",
    ]
    for m in mounts:
        args += ["--mount", m.arg()]
    return args + [image, "sleep", "infinity"]
