"""S3 Build: turn a paper's repository (pinned commit) into a sandboxed image (implementation_plan.md §3, §7).

Flow: the host downloads the repo archive (size-capped, safely extracted, never executed) → a
build container on an ``--internal`` network, whose only way out is the allowlisting proxy,
installs the dependencies (with a bounded, rule-based repair loop that only edits ARE's copy of
the dependency list, never repository code) → weights are fetched inside the container → pickle
files are scanned statically → the container is committed as ``are-block/<id>:<commit>``.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from services.sandbox.container import policy
from services.sandbox.container.deps import IMPORT_TO_PYPI, core_modules, scan_imports, to_requirements
from services.sandbox.container.policy import Mount
from services.sandbox.container.runner import run_in_block
from services.sandbox.container.runtime import DockerCLI

log = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORK_ROOT = _PROJECT_ROOT / "data" / "sandbox" / "builds"
TOOLS_DIR = Path(__file__).resolve().parent / "tools"
BUILD_NETWORK = "are-build-net"
EGRESS_NETWORK = "are-egress-net"  # Podman only: the proxy's way out
PROXY_IMAGE = "docker.io/library/python:3.11-slim"  # fully qualified: Podman has no default registry
DEFAULT_BASE = "docker.io/library/python:3.11-slim"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
MAX_ATTEMPTS = 5
MAX_SOURCE_BYTES = 300 * 1024 * 1024
PIP_TIMEOUT_S = 1500
FIND_LINKS_TIMEOUT_S = 90       # pip's socket timeout when an EnvOverride adds a wheel index (pip's default is 15)
COMMIT_TIMEOUT_S = 1800
_PIN_CONFLICT_RE = re.compile(r"No matching distribution found|Could not find a version that satisfies|"
                              r"ResolutionImpossible|conflicting dependencies")
TORCH_PACKAGES = ("torch", "torchvision", "torchaudio")
# R runtimes (packs): R on Ubuntu with CRAN binaries from Posit Package Manager, via the same allowlisting proxy
R_BASE = "docker.io/rocker/r-ver:4.6.1"
R_REPO = "https://p3m.dev/cran/__linux__/noble/{snapshot}"     # snapshot: a date (reproducible) or "latest"
R_PACKAGE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9.]*[A-Za-z0-9])\s*(\(\s*>=\s*[0-9][0-9.-]*\s*\))?\s*$")
R_SNAPSHOT_RE = re.compile(r"^(latest|\d{4}-\d{2}-\d{2})$")
R_PKGS_PATH = "/opt/block/r-packages.are.txt"
R_INSTALL_PATH = "/opt/block/are_install.R"
R_CHECK_PATH = "/opt/block/are_check.R"
R_LOCK_PATH = "/opt/block/are_lock.R"
# Each line the R scripts print: "ARE-R <OK|MISSING|OLD|FAIL> <package> [version or message]"
_R_INSTALL = r"""args <- commandArgs(trailingOnly = TRUE)
want <- trimws(readLines(args[1]))
want <- want[nzchar(want)]
m <- regmatches(want, regexec("^([A-Za-z][A-Za-z0-9.]*[A-Za-z0-9])\\s*(\\(\\s*>=\\s*([0-9][0-9.-]*)\\s*\\))?$", want))
pkgs <- vapply(m, function(x) x[2], "")
mins <- vapply(m, function(x) x[4], "")
options(repos = c(CRAN = args[2]), Ncpus = 4L, timeout = 900)
install.packages(pkgs)
for (i in seq_along(pkgs)) {
  v <- tryCatch(as.character(packageVersion(pkgs[i])), error = function(e) NA_character_)
  if (is.na(v)) {
    cat("ARE-R MISSING", pkgs[i], "\n")
  } else if (nzchar(mins[i]) && package_version(v) < package_version(mins[i])) {
    cat("ARE-R OLD", pkgs[i], v, "<", mins[i], "\n")
  } else {
    cat("ARE-R OK", pkgs[i], v, "\n")
  }
}
"""
_R_CHECK = r"""for (p in commandArgs(trailingOnly = TRUE)) {
  err <- tryCatch({
    suppressPackageStartupMessages(library(p, character.only = TRUE))
    ""
  }, error = function(e) conditionMessage(e))
  if (nzchar(err)) cat("ARE-R FAIL", p, gsub("[\r\n]+", " ", err), "\n") else cat("ARE-R OK", p, "\n")
}
"""
_R_LOCK = r"""ip <- installed.packages()
cat(sprintf("%s==%s", ip[, "Package"], ip[, "Version"]), sep = "\n")
"""
REQS_PATH = "/opt/block/requirements.are.txt"
CONSTRAINTS_PATH = "/opt/block/constraints.are.txt"
SMOKE_LIMITS = policy.Limits(memory="4g", timeout_s=300)
# Run inside the build container: which top-level modules are absent (find_spec locates without importing)
_FIND_MISSING = (
    "import importlib.util, json, sys\n"
    "def missing(m):\n"
    "    try:\n"
    "        return importlib.util.find_spec(m) is None\n"
    "    except (ImportError, ValueError):\n"
    "        return True\n"
    "print(json.dumps([m for m in sys.argv[1:] if missing(m)]))\n"
)
# Run in the run-phase sandbox (no network, read-only): can the block's core modules be imported?
_SMOKE = (
    "import importlib, json, sys\n"
    "failed = {}\n"
    "for m in sys.argv[1:]:\n"
    "    try:\n"
    "        importlib.import_module(m)\n"
    "    except BaseException as e:\n"
    "        failed[m] = (type(e).__name__ + ': ' + str(e))[:300]\n"
    "print(json.dumps(failed))\n"
)


def cpu_torch_pins(dry_run_report: str) -> list[str]:
    """From a ``pip install --dry-run --report`` JSON: pin the +cpu build of each torch package pip planned to
    take as a CUDA build (PyPI's default Linux wheels pull ~4-5 GB of nvidia libraries)."""
    try:
        planned = json.loads(dry_run_report).get("install", [])
    except (ValueError, AttributeError):
        return []
    pins = []
    for item in planned:
        meta = item.get("metadata") or {}
        name, version = str(meta.get("name", "")).lower(), str(meta.get("version", ""))
        if name in TORCH_PACKAGES and version and "+" not in version:
            pins.append(f"{name}=={version}+cpu")
    return pins

try:
    from telemetry.tracer import trace_span
except ImportError:  # pragma: no cover
    from contextlib import contextmanager

    @contextmanager
    def trace_span(name, attributes=None):
        yield {}


# ─── Requests / results ──────────────────────────────────────────────────────

@dataclass
class BuildRequest:
    block_id: str
    repo_url: str          # https://github.com/<owner>/<repo>
    commit: str            # pinned 40-char sha
    weights: list[str] = field(default_factory=list)   # hf://…, https://…, s3://…
    gpu: bool = False
    extra_hosts: list[str] = field(default_factory=list)
    language: str = "python"                           # "r": an R runtime of CRAN packages (packs), see _build_r_once
    r_packages: list[str] = field(default_factory=list)   # "survival", "metafor (>= 4.6)"
    r_snapshot: str = "latest"                         # Posit Package Manager snapshot date, e.g. "2026-10-01"


@dataclass
class BuildResult:
    status: str                         # built | failed | blocked | unavailable
    image: str | None = None
    env_spec: str | None = None
    attempts: list[dict] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)
    hosts: list[dict] = field(default_factory=list)
    lockfile: str = ""
    weights: dict = field(default_factory=dict)
    scan: dict = field(default_factory=dict)
    smoke: dict = field(default_factory=dict)  # {"modules": [...], "failed": {module: error}, "status": run status}
    skipped_imports: list = field(default_factory=list)  # imported modules that cannot be installed here
    notes: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


# ─── Environment detection (host side, text only) ────────────────────────────

@dataclass
class EnvSpec:
    kind: str                            # requirements | package | environment.yml | none
    requirements: list[str] = field(default_factory=list)
    installable: bool = False
    notes: list[str] = field(default_factory=list)
    python: str | None = None            # e.g. "3.7" when the environment file names one (3.7–3.12)
    constraints: list[str] = field(default_factory=list)  # pip -c pins (versions recorded by a conda export)


@dataclass
class EnvOverride:
    """A rebuild on another Python with extra version pins and an extra wheel index that every pip call sees
    (nested installs from a setup.py included)."""
    python: str
    constraints: list[str]
    find_links: str
    why: str
    # packages inferred from imports that must come as another distribution under this override
    inferred: dict[str, str] = field(default_factory=dict)


# mmcv 1.x (mmcv-full) has compiled CPU wheels only on OpenMMLab's index, for torch ≤ 1.13 and Python ≤ 3.10
OPENMMLAB_CPU = EnvOverride(
    python="3.9", constraints=["torch==1.13.1", "torchvision==0.14.1"],
    find_links="https://download.openmmlab.com/mmcv/dist/cpu/torch1.13/index.html",
    why="mmcv 1.x has compiled wheels only on OpenMMLab's own index, for torch 1.13 and older and Python 3.10 and older",
    # `import mmcv` from PyPI is mmcv 2.x, which mmseg 0.x rejects and which has no mmcv.runner (hls-foundation-os)
    inferred={"mmcv": "mmcv-full>=1.3.13,<1.8.0"})

_MMCV_BUILD_FAILED_RE = re.compile(r"Failed (?:to build|building wheel for) mmcv", re.I)


_NO_MMCV_RE = re.compile(r"No module named 'mmcv[.']")


def needs_openmmlab(smoke_failed: dict[str, str], install_logs: str) -> bool:
    """mmcv failed to build or to import (itself, or inside a module that needs it, such as mmseg): its compiled
    wheels must come from OpenMMLab's index."""
    return (any(m.split(".")[0] == "mmcv" or _NO_MMCV_RE.search(str(e)) for m, e in smoke_failed.items())
            or bool(_MMCV_BUILD_FAILED_RE.search(install_logs)))


def apply_override(env: "EnvSpec", override: EnvOverride) -> "EnvSpec":
    """The environment with the override's Python, and its pins in place of the environment's own for those packages."""
    names = {_req_name(c) for c in override.constraints}
    return EnvSpec(kind=env.kind, requirements=list(env.requirements), installable=env.installable, notes=list(env.notes),
                   python=override.python,
                   constraints=[c for c in env.constraints if _req_name(c) not in names] + list(override.constraints))


_REQ_SKIP_RE = re.compile(r"(dev|test|doc|lint|ci|example|optional)", re.I)
_CONDA_TO_PIP = {"pytorch": "torch", "pytorch-cpu": "torch", "opencv": "opencv-python", "pillow": "Pillow",
                 "scikit-learn": "scikit-learn", "gdal": None, "cudatoolkit": None, "cudnn": None, "python": None,
                 "pip": None, "nvidia": None, "mkl": None, "yaml": None, "py-opencv": "opencv-python"}
# Conda packages that are system libraries or tooling, not pip-installable Python packages
_CONDA_SYSTEM = {
    "setuptools", "wheel", "certifi", "ca-certificates", "openssl", "ncurses", "readline", "sqlite", "tk", "xz",
    "zlib", "bzip2", "tzdata", "intel-openmp", "mkl-service", "mkl_fft", "mkl_random", "blas", "ld_impl_linux-64",
    "jpeg", "freetype", "lcms2", "lz4-c", "zstd", "gmp", "mpfr", "mpc", "pcre", "expat", "icu", "krb5", "dbus",
    "fontconfig", "glib", "gettext", "giflib", "gnutls", "lame", "nettle", "openh264", "x264", "ffmpeg", "pytorch-mutex",
    "cpuonly", "nccl", "magma", "cudatoolkit-dev", "openjpeg", "lerc", "olefile", "brotli", "c-ares", "tbb", "gst-plugins-base",
    "gstreamer", "qt", "sip", "pyqt", "pthread-stubs", "xorg-libxau", "xorg-libxdmcp", "nspr", "nss", "zeromq",
}
_LIB_PYTHON = {"librosa", "libpysal", "libsvm"}  # "lib…" names that are Python packages


def _conda_dep_to_pip(spec: str, keep_pin: bool) -> str | None:
    """``numpy=1.21.2=py38h…`` → ``numpy==1.21.2`` (or ``numpy`` without pins); system packages → None."""
    m = re.match(r"^([A-Za-z0-9_.\-]+)\s*(?:(==|=|>=|<=|>|<|!=|~=)\s*([^=\s#,]+))?", spec)
    if not m:
        return None
    name = m.group(1).lower()
    if name.startswith("_") or name in _CONDA_SYSTEM or (name.startswith("lib") and name not in _LIB_PYTHON):
        return None
    pip_name = _CONDA_TO_PIP.get(name, name)
    if not pip_name:
        return None
    op, ver = m.group(2), m.group(3)
    if not (keep_pin and op and ver):
        return pip_name
    if op in ("=", "=="):
        # conda "=1.8" means 1.8.*; a full version is an exact pin
        return f"{pip_name}=={ver}" if re.fullmatch(r"\d+(\.\d+){2,3}", ver) else f"{pip_name}=={ver}.*"
    return f"{pip_name}{op}{ver}"


def _read_requirements(path: Path, root: Path, depth: int = 0) -> list[str]:
    out: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-r ", "--requirement")) and depth < 2:
            inc = (path.parent / line.split(maxsplit=1)[1]).resolve()
            if inc.is_file() and inc.is_relative_to(root):
                out += _read_requirements(inc, root, depth + 1)
            continue
        if line.startswith(("-e", "--index-url", "-i ", "--extra-index-url", "--find-links", "-f ", "--trusted-host")):
            continue  # editable self-installs are handled separately; custom indexes are not allowlisted
        if line in (".", "./"):
            continue
        out.append(line)
    return out


_CONDA_NAMES = ("environment.yml", "environment.yaml", "env.yml", "env.yaml", "conda.yml", "conda.yaml",
                "conda_env.yml", "conda_env.yaml", "environment_cpu.yml", "environment-cpu.yml")


def find_conda_env(src: Path) -> Path | None:
    """A conda environment file at the repo root: the usual names first, then any root YAML that looks like one."""
    for name in _CONDA_NAMES:
        if (src / name).is_file():
            return src / name
    for p in sorted([*src.glob("*.yml"), *src.glob("*.yaml")]):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")[:20_000]
        except OSError:
            continue
        if re.search(r"(?m)^dependencies:", text) and re.search(r"(?m)^channels:", text):
            return p
    return None


def detect_env(src: Path) -> EnvSpec:
    installable = any((src / f).is_file() for f in ("pyproject.toml", "setup.py", "setup.cfg"))
    candidates = [p for p in src.glob("requirements*.txt") if not _REQ_SKIP_RE.search(p.stem.replace("requirements", ""))]
    candidates += [p for p in (src / "requirements").glob("*.txt") if p.stem.lower() in ("base", "main", "prod", "runtime", "requirements", "common")] \
        if (src / "requirements").is_dir() else []
    candidates.sort(key=lambda p: (p.name != "requirements.txt", len(p.parts), p.name))
    notes = []
    if (src / "Dockerfile").is_file():
        notes.append("Repository has a Dockerfile; it is not used (builds must go through the allowlisting proxy)")
    if candidates:
        return EnvSpec("requirements", _read_requirements(candidates[0], src), installable,
                       notes + [f"dependencies from {candidates[0].relative_to(src).as_posix()}"])
    if installable:
        return EnvSpec("package", [], True, notes + ["dependencies from the package metadata (pyproject/setup)"])
    env = find_conda_env(src)
    if env:
        notes.append(f"dependencies from {env.name}")
        text = env.read_text(encoding="utf-8", errors="replace")
        # `conda env export` output lists every package of one machine with a build string (numpy=1.21.2=py38h…),
        # mostly C libraries. From such files keep only what the code imports (with its version) and the pip section.
        exported = len(re.findall(r"(?m)^\s*- [A-Za-z0-9_.\-]+=[^=\s]+=\S+", text)) >= 5
        imported = {r.lower() for r in to_requirements(set(scan_imports(src).counts))[0]} if exported else set()
        conda_reqs: list[str] = []
        conda_pins: list[str] = []
        pip_reqs: list[str] = []
        python = None
        section, in_pip = "", False
        for raw in text.splitlines():
            if top := re.match(r"^([A-Za-z_]+):", raw):
                section, in_pip = top.group(1), False
                continue
            line = raw.strip()
            if section != "dependencies" or not line.startswith("- "):
                continue
            if line.startswith("- pip:"):
                in_pip = True
                continue
            if in_pip and raw.startswith(" " * 4):
                pip_reqs.append(line[2:].split(" #", 1)[0].strip())
                continue
            in_pip = False
            if m := re.match(r"^- python\s*=+\s*(3\.\d+)", line):
                python = m.group(1)
            dep = _conda_dep_to_pip(line[2:].strip(), keep_pin=True)
            if dep and exported and "==" in dep:
                conda_pins.append(dep)  # transitive versions (e.g. protobuf for an old wandb) become constraints
            if dep and (not exported or re.split(r"[=<>!~ ]", dep, maxsplit=1)[0].lower() in imported):
                conda_reqs.append(dep)
        pip_names = {re.split(r"[=<>!~\[ ]", r, maxsplit=1)[0].lower() for r in pip_reqs}
        reqs = [r for r in dict.fromkeys(conda_reqs) if re.split(r"[=<>!~ ]", r, maxsplit=1)[0].lower() not in pip_names] + pip_reqs
        notes.append("conda environment approximated with pip (system and conda-only packages dropped"
                     + ("; from an exported environment only the packages the code imports are installed, the other "
                        "recorded versions are used as constraints)" if exported else ")"))
        spec = EnvSpec("environment.yml", reqs, False, notes)
        spec.constraints = [p for p in dict.fromkeys(conda_pins) if p.split("==")[0].lower() not in pip_names]
        if python and (3, 7) <= tuple(map(int, python.split("."))) <= (3, 12):
            spec.python = python
            notes.append(f"Python {python} as in {env.name}")
        return spec
    return EnvSpec("none", [], False, notes + ["no dependency specification found"])


# ─── Repair rules (pure; only ever edit ARE's copy of the dependency list or the base image) ─

_NAME_RE = r"[A-Za-z0-9][A-Za-z0-9_.\-]*(?:\[[^\]]+\])?"


def _req_name(line: str) -> str:
    m = re.match(_NAME_RE, line)
    return re.sub(r"[-_.]+", "-", re.sub(r"\[.*\]", "", m.group(0))).lower() if m else ""


def _unpin(line: str) -> str:
    m = re.match(_NAME_RE, line)
    return m.group(0) if m else line


_DOWNLOAD_FAILED_RE = re.compile(r"DO NOT MATCH THE HASHES|IncompleteRead|Connection broken|ConnectionResetError|"
                                 r"ReadTimeoutError|Read timed out|ProtocolError")


_MISSING_LIB_RE = re.compile(r"(lib[\w.+-]+\.so[\w.]*): cannot open shared object file")
_NO_MODULE_RE = re.compile(r"No module named '([^']+)'")


def missing_system_libraries(failed_imports: dict[str, str]) -> list[str]:
    """Shared libraries named by import errors (e.g. rasterio → libexpat.so.1)."""
    return sorted({lib for err in failed_imports.values() for lib in _MISSING_LIB_RE.findall(str(err))})


# The X11/OpenGL libraries only opencv-python's GUI build loads. A package that imports cv2 (mmcv, under mmseg in
# hls-foundation-os) fails with one of them and never names cv2 in its error.
_OPENCV_GUI_LIBS = frozenset({"libGL.so.1", "libgthread-2.0.so.0", "libSM.so.6", "libICE.so.6", "libXext.so.6",
                              "libXrender.so.1", "libX11.so.6", "libxcb.so.1"})


def opencv_gui_failure(failed_imports: dict[str, str]) -> bool:
    """An import failed on a library that opencv's GUI build needs: cv2 named in it, or one of its GUI libraries."""
    return any(_MISSING_LIB_RE.search(str(e)) and ("cv2" in m or "cv2" in str(e)
                                                   or _OPENCV_GUI_LIBS.intersection(_MISSING_LIB_RE.findall(str(e))))
               for m, e in failed_imports.items())


def r_status(text: str) -> dict[str, tuple[str, str]]:
    """{package: (status, detail)} from the "ARE-R ..." lines the R scripts print."""
    out: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        parts = line.strip().split(maxsplit=3)
        if len(parts) >= 3 and parts[0] == "ARE-R":
            out[parts[2]] = (parts[1], parts[3].strip() if len(parts) > 3 else "")
    return out


# ─── Known patches for installed dependencies (P3 "approved patch", implementation_plan.md §21.11) ─────────────
# Each one is reviewed by hand and fixes a released package version that no longer imports with today's libraries.
# It is applied only when an import fails with exactly its error, only to that package's installed files (never the
# repository's own code), and it is recorded in the build's repairs so the report names it.
KNOWN_PATCHES: tuple[dict, ...] = (
    {
        "id": "timm-0.3-torch-six",
        "package": "timm",
        "versions": ("0.3.2",),
        "error": "cannot import name 'container_abcs' from 'torch._six'",
        "file": "models/layers/helpers.py",
        "replace": (("from torch._six import container_abcs", "import collections.abc as container_abcs"),),
        "why": "timm 0.3.2 imports torch._six.container_abcs, which torch 1.9 removed; the MAE and SatMAE authors "
               "make the same one-line change (github.com/facebookresearch/mae#readme)",
    },
)

_PATCH_SCRIPT = r'''
import importlib.util as u, json, os, sys
try:                                     # Python 3.8+
    from importlib.metadata import PackageNotFoundError as Missing, version as version_of
except ImportError:                      # Python 3.7 images (e.g. SatMAE's recorded environment)
    import pkg_resources
    Missing = pkg_resources.DistributionNotFound
    def version_of(name):
        return pkg_resources.get_distribution(name).version
p = json.loads(sys.argv[1])
try:
    version = version_of(p["package"])
except Missing:
    print(json.dumps({"applied": False, "why": "not installed"})); raise SystemExit
if version not in p["versions"]:
    print(json.dumps({"applied": False, "why": "version " + version})); raise SystemExit
spec = u.find_spec(p["package"])
path = os.path.join(list(spec.submodule_search_locations)[0], p["file"])
text = open(path, encoding="utf-8").read()
new = text
for old, rep in p["replace"]:
    new = new.replace(old, rep)
if new == text:
    print(json.dumps({"applied": False, "why": "text not found"})); raise SystemExit
open(path, "w", encoding="utf-8").write(new)
print(json.dumps({"applied": True, "version": version, "file": path}))
'''


def known_patches_for(failed_imports: dict[str, str]) -> list[dict]:
    """The known patches whose error an import failed with (each at most once)."""
    errors = " ".join(str(e) for e in failed_imports.values())
    return [p for p in KNOWN_PATCHES if p["error"] in errors]


def missing_python_modules(failed_imports: dict[str, str], allowed: set[str]) -> list[str]:
    """Top-level modules named by ``No module named`` errors that may be installed: only names the repository imports
    itself or that have a known PyPI mapping, never an arbitrary name from an error message (no guessing on PyPI)."""
    names = {m.group(1).split(".")[0] for err in failed_imports.values() for m in _NO_MODULE_RE.finditer(str(err))}
    return sorted(n for n in names if n in allowed or IMPORT_TO_PYPI.get(n))


def propose_repair(log_text: str, reqs: list[str], base: str, used: set[str]) -> tuple[str, list[str], str] | None:
    """Return (description, new_requirements, new_base) or None when no rule applies."""
    if _DOWNLOAD_FAILED_RE.search(log_text) and "retry-download" not in used:
        used.add("retry-download")   # a truncated or corrupted download: the same attempt again, once
        return ("retried after a failed or corrupted download", reqs, base)
    m = re.search(rf"(?:No matching distribution found for|Could not find a version that satisfies the requirement)\s+({_NAME_RE})\s*(==|<=|>=|~=|<|>|!=)",
                  log_text)
    if m and f"unpin:{_req_name(m.group(1))}" not in used:
        target = _req_name(m.group(1))
        if any(_req_name(r) == target and r != _unpin(r) for r in reqs):
            used.add(f"unpin:{target}")
            return (f"relaxed version pin on '{target}' (pinned version not available for this Python)",
                    [(_unpin(r) if _req_name(r) == target else r) for r in reqs], base)
    if re.search(r"error: command '[^']*gcc[^']*' failed|gcc: not found|unable to execute 'gcc'|fatal error: Python\.h|"
                 r"No such file or directory: 'gcc'|cc1plus|error: Microsoft Visual C\+\+|g\+\+: not found|"
                 r"CMake must be installed|could not find a working compiler", log_text, re.I) \
            and base.endswith("-slim") and "compilers" not in used:
        used.add("compilers")
        return ("switched to a base image with compilers (a dependency builds from source)", reqs, base[: -len("-slim")])
    if re.search(r"Cannot find command 'git'|git: not found|No such file or directory: 'git'", log_text) \
            and base.endswith("-slim") and "git" not in used:
        used.update({"git", "compilers"})
        return ("switched to a base image with git (a dependency installs from a git URL)", reqs, base[: -len("-slim")])
    py = re.search(r"python:(3\.\d+)", base)
    if re.search(r"requires a different Python|Requires-Python|Ignored the following versions that require a different python",
                 log_text, re.I) and py:
        older = {"3.11": "3.10", "3.10": "3.9", "3.9": "3.8"}.get(py.group(1))
        if older and f"python:{older}" not in used:
            used.add(f"python:{older}")
            return (f"switched to Python {older} (dependencies require an older Python)", reqs, base.replace(py.group(1), older))
    m = re.search(rf"No matching distribution found for ({_NAME_RE})\s*$", log_text, re.M)
    if m and f"drop:{_req_name(m.group(1))}" not in used:
        target = _req_name(m.group(1))
        if any(_req_name(r) == target and r == _unpin(r) for r in reqs):  # unpinned and still not on PyPI
            used.add(f"drop:{target}")
            return (f"dropped '{target}' (not available on PyPI for this platform)",
                    [r for r in reqs if _req_name(r) != target], base)
    if re.search(r"ResolutionImpossible|conflicting dependencies|Cannot install .* because these package versions have conflicting",
                 log_text) and "unpin-all" not in used:
        used.add("unpin-all")
        return ("relaxed all version pins (the pinned set cannot be resolved together)", [_unpin(r) for r in reqs], base)
    return None


# ─── Builder ──────────────────────────────────────────────────────────────────

def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", s.lower()).strip("-.")[:100] or "block"


class ContainerBuilder:
    def __init__(self, docker: DockerCLI | None = None, work_root: Path = WORK_ROOT, fetch_bytes=None,
                 allowlist: tuple[str, ...] = policy.BUILD_ALLOWLIST, limits: policy.Limits = policy.BUILD_LIMITS):
        self.docker = docker or DockerCLI()
        self.work_root = work_root
        self.allowlist = allowlist
        self.limits = limits
        if fetch_bytes is None:
            from services.intake.http import HttpxClient
            client = HttpxClient(timeout=60)
            fetch_bytes = lambda url: client.get_bytes(url, max_bytes=MAX_SOURCE_BYTES)  # noqa: E731
        self.fetch_bytes = fetch_bytes

    # ── host side: source ──
    def fetch_source(self, req: BuildRequest, workdir: Path) -> Path:
        from services.orchestrator.plugin_install import safe_extract

        m = re.match(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$", req.repo_url)
        if not m or not re.fullmatch(r"[0-9a-f]{40}", req.commit):
            raise ValueError("repo_url must be https://github.com/<owner>/<repo> and commit a 40-character sha")
        data = self.fetch_bytes(f"https://codeload.github.com/{m.group(1)}/{m.group(2)}/zip/{req.commit}")
        zip_path = workdir / "src.zip"
        zip_path.write_bytes(data)
        extract = workdir / "extract"
        extract.mkdir()
        safe_extract(zip_path, extract)
        zip_path.unlink()
        tops = [p for p in extract.iterdir() if p.is_dir()]
        return tops[0] if len(tops) == 1 else extract

    # ── container side ──
    def _start_proxy(self, name: str, hosts: list[str]) -> str | None:
        # The proxy sits on two networks: one with internet access and the internal build network. On rootless
        # Podman the default network ("pasta") cannot join a bridge later and the "podman" bridge has no DNS, so
        # the proxy gets a dedicated egress bridge (DNS on) and the build network, both at creation.
        nets: list[str] = []
        if self.docker.engine == "podman":
            e = self.docker.ensure_egress_network(EGRESS_NETWORK)
            if not e.ok:
                return f"egress network unavailable: {e.err.strip()[:300]}"
            nets = ["--network", EGRESS_NETWORK, "--network", BUILD_NETWORK]
        args = ["run", "-d", "--name", name, *nets, "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--memory", "256m", "--pids-limit", "256", "--user", "65534:65534",
                "--mount", Mount(TOOLS_DIR, "/are-tools").arg(), PROXY_IMAGE,
                "python", "-u", "/are-tools/proxy.py", "--port", "3128"]
        for h in hosts:
            args += ["--allow", h]
        r = self.docker(args, timeout=120)
        if not r.ok:
            return f"proxy failed to start: {r.err.strip()[:300]}"
        if nets:
            return None
        c = self.docker(["network", "connect", BUILD_NETWORK, name], timeout=60)
        return None if c.ok else f"proxy could not join the build network: {c.err.strip()[:300]}"

    def _hosts_contacted(self, proxy: str) -> list[dict]:
        r = self.docker(["logs", proxy], timeout=60)
        summary: dict[tuple[str, bool], dict] = {}
        for line in (r.out + "\n" + r.err).splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if "host" not in ev:
                continue
            key = (ev["host"], bool(ev.get("allowed")))
            s = summary.setdefault(key, {"host": ev["host"], "allowed": bool(ev.get("allowed")), "count": 0,
                                         "reason": ev.get("reason")})
            s["count"] += 1
        return sorted(summary.values(), key=lambda s: (s["allowed"], -s["count"], s["host"]))

    def _exec_json(self, container: str, cmd: list[str], timeout: float) -> tuple[dict, str]:
        r = self.docker.exec(container, cmd, timeout=timeout)
        for line in reversed(r.out.strip().splitlines()):
            try:
                return json.loads(line), r.err
            except ValueError:
                continue
        return {}, (r.err or r.out)[-2000:]

    def _write(self, container: str, path: str, lines: list[str]) -> bool:
        return self.docker(["exec", "-i", container, "sh", "-c", f"cat > {path}"], timeout=60,
                           input_text="\n".join(lines) + "\n").ok

    def _install(self, container: str, env: EnvSpec, reqs: list[str], gpu: bool, find_links: str | None = None) -> tuple[bool, str]:
        index = [] if gpu else ["--extra-index-url", TORCH_CPU_INDEX]
        pip = ["python", "-m", "pip", "install", "--progress-bar", "off", *index]
        # A setup.py that runs `pip install` itself (MedSAM's does, with CUDA constraints) never sees our flags; the
        # environment reaches it, so nested installs also prefer CPU torch and honour our pins.
        pip_env = {} if gpu else {"PIP_EXTRA_INDEX_URL": TORCH_CPU_INDEX}
        if find_links:          # an extra wheel index from an EnvOverride, on an allowlisted host
            # OpenMMLab's index page is slow to answer: pip's 15 s read timeout gave up on it (hls-foundation-os)
            pip_env = {**pip_env, "PIP_FIND_LINKS": find_links, "PIP_DEFAULT_TIMEOUT": str(FIND_LINKS_TIMEOUT_S)}
        if reqs and not self._write(container, REQS_PATH, reqs):
            return False, "could not write the requirements file into the build container"
        env_pins = list(env.constraints)
        cpu_pins: list[str] = []
        if not gpu:
            # What the dependencies would pull in: never let a CPU build take PyPI's CUDA torch silently
            targets = [*(["-r", REQS_PATH] if reqs else []), *(["/opt/block/src"] if env.installable and not reqs else [])]
            plan_pip = [*pip, "-c", CONSTRAINTS_PATH] if env_pins and self._write(container, CONSTRAINTS_PATH, env_pins) else pip
            if targets:
                plan = self.docker.exec(container, [*plan_pip, "--dry-run", "--quiet", "--report", "-", *targets], timeout=PIP_TIMEOUT_S)
                cpu_pins = cpu_torch_pins(plan.out) if plan.ok else []
        # Try with every pin, then without the environment's pins, then without any; only retry when the pins
        # themselves are the problem.
        ladder = [(k, c) for k, c in (("env", env_pins + cpu_pins), ("cpu", cpu_pins)) if c and (k == "cpu" or env_pins)]
        ladder.append(("none", []))
        out = ""
        for kind, constraints in dict((k, c) for k, c in ladder).items():
            args = pip
            if constraints:
                if not self._write(container, CONSTRAINTS_PATH, constraints):
                    continue
                args = [*pip, "-c", CONSTRAINTS_PATH]
            ok, out = self._install_steps(container, env, reqs, args,
                                          {**pip_env, "PIP_CONSTRAINT": CONSTRAINTS_PATH} if constraints else pip_env)
            if ok:
                notes = []
                if cpu_pins:
                    notes.append(f"[ARE] pinned CPU builds: {', '.join(cpu_pins)}" if kind != "none"
                                 else f"[ARE] CPU builds of {', '.join(cpu_pins)} unavailable; installed without the pin")
                if env_pins:
                    notes.append(f"[ARE] honoured {len(env_pins)} version pins from {env.kind}" if kind == "env"
                                 else f"[ARE] the version pins from {env.kind} could not all be honoured; installed without them")
                return True, "\n".join([*notes, out])
            pin_problem = (kind == "env" and _PIN_CONFLICT_RE.search(out)) or (kind == "cpu" and "+cpu" in out)
            if not pin_problem:
                return False, out
        return False, out

    def _install_steps(self, container: str, env: EnvSpec, reqs: list[str], pip: list[str],
                       pip_env: dict[str, str] | None = None) -> tuple[bool, str]:
        logs = []
        if reqs:
            r = self.docker.exec(container, [*pip, "-r", REQS_PATH], timeout=PIP_TIMEOUT_S, env=pip_env)
            logs.append(r.out[-6000:] + r.err[-6000:])
            if not r.ok:
                return False, "\n".join(logs) + ("\n[timed out]" if r.timed_out else "")
        if env.installable:
            # Install the repository itself; without a requirements file its metadata supplies the dependencies
            extra = [] if not reqs else ["--no-deps"]
            r = self.docker.exec(container, [*pip, *extra, "/opt/block/src"], timeout=PIP_TIMEOUT_S, env=pip_env)
            logs.append(r.out[-4000:] + r.err[-4000:])
            if not r.ok and not reqs:
                return False, "\n".join(logs)
        return True, "\n".join(logs)

    def _missing_modules(self, container: str, modules: list[str]) -> list[str]:
        if not modules:
            return []
        r = self.docker.exec(container, ["python", "-c", _FIND_MISSING, *modules], timeout=120)
        try:
            return [m for m in json.loads(r.out.strip().splitlines()[-1]) if m in modules]
        except (ValueError, IndexError):
            return []

    def _install_inferred(self, container: str, reqs: list[str], gpu: bool,
                          override: EnvOverride | None = None) -> tuple[list[str], list[str]]:
        """Install packages inferred from imports: all at once, else one by one. Returns (installed, failed).
        Under an override they get its pins, its wheel index and its distributions (mmcv-full for mmcv); the names
        returned are the inferred ones."""
        spec = {r: override.inferred.get(_req_name(r), r) if override else r for r in reqs}
        pins = list(override.constraints) if override else []
        links = override.find_links if override else None
        if self._install(container, EnvSpec("imports", list(spec.values()), constraints=pins), list(spec.values()), gpu, links)[0]:
            return reqs, []
        installed, failed = [], []
        for r, s in spec.items():
            (installed if self._install(container, EnvSpec("imports", [s], constraints=pins), [s], gpu, links)[0] else failed).append(r)
        return installed, failed

    def _infer_dependencies(self, container: str, src: Path, env: EnvSpec, gpu: bool, result: BuildResult,
                            override: EnvOverride | None = None):
        """Fill gaps the repo's own dependency list leaves: every third-party import when it declares nothing,
        otherwise only the modules its core code needs."""
        imports = scan_imports(src)
        wanted = sorted(imports.counts) if env.kind == "none" else core_modules(imports)
        missing = self._missing_modules(container, wanted)
        if not missing:
            return imports
        reqs, unavailable = to_requirements(missing)
        result.skipped_imports += unavailable
        if reqs:
            log.info("installing %d package(s) inferred from imports: %s", len(reqs), ", ".join(reqs))
            installed, failed = self._install_inferred(container, reqs, gpu, override)
            result.skipped_imports += [m for m in missing if to_requirements([m])[0][:1] and to_requirements([m])[0][0] in failed]
            if installed:
                result.env_spec = f"{env.kind}+imports"
                result.notes.append("dependencies inferred from imports (the repository does not declare them): "
                                    + ", ".join(installed))
            if failed:
                result.notes.append("imported but could not be installed: " + ", ".join(failed))
        if unavailable:
            result.notes.append("imported modules that need system libraries or CUDA (not installed): " + ", ".join(unavailable))
        return imports

    def _check_imports(self, container: str, modules: list[str]) -> dict[str, str] | None:
        """Import ``modules`` in the build container with its network detached, as the run sandbox would.
        None when the container could not be isolated (the post-build smoke test still runs)."""
        if not self.docker(["network", "disconnect", BUILD_NETWORK, container], timeout=60).ok:
            return None
        try:
            r = self.docker.exec(container, ["python", "-c", _SMOKE, *modules], timeout=600, workdir="/opt/block/src")
            try:
                return json.loads(r.out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                return None
        finally:
            self.docker(["network", "connect", BUILD_NETWORK, container], timeout=60)

    def _swap_opencv(self, container: str, failed: dict[str, str], result: BuildResult) -> bool:
        """cv2 failing on a missing GUI library: the headless build is the same module without X11/OpenGL."""
        if not opencv_gui_failure(failed):
            return False
        r = self.docker.exec(container, ["python", "-m", "pip", "list", "--format", "json"], timeout=120)
        try:
            pkgs = {p["name"].lower(): p["version"] for p in json.loads(r.out)}
        except (ValueError, KeyError, TypeError):
            return False
        gui = [n for n in ("opencv-python", "opencv-contrib-python") if n in pkgs]
        if not gui:
            return False
        headless = "opencv-contrib-python-headless" if "opencv-contrib-python" in gui else "opencv-python-headless"
        pip = ["python", "-m", "pip"]
        self.docker.exec(container, [*pip, "uninstall", "-y", *gui, "opencv-python-headless", "opencv-contrib-python-headless"],
                         timeout=PIP_TIMEOUT_S)
        ok = any(self.docker.exec(container, [*pip, "install", "--progress-bar", "off", spec], timeout=PIP_TIMEOUT_S).ok
                 for spec in (f"{headless}=={pkgs[gui[0]]}", headless))
        if ok:
            result.notes.append(f"replaced {', '.join(gui)} with {headless} (the same cv2 module without GUI system libraries)")
        return ok

    def _apply_known_patches(self, container: str, failed: dict[str, str], result: BuildResult, done: set[str]) -> bool:
        """Known patches (KNOWN_PATCHES) for the errors the imports failed with; each is tried once."""
        acted = False
        for p in known_patches_for(failed):
            if p["id"] in done:
                continue
            done.add(p["id"])
            spec = {k: p[k] for k in ("package", "versions", "file", "replace")}
            r = self.docker.exec(container, ["python", "-c", _PATCH_SCRIPT, json.dumps(spec)], timeout=120)
            try:
                out = json.loads(r.out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                out = {"applied": False, "why": (r.err or r.out).strip()[-200:]}
            if out.get("applied"):
                result.repairs.append(f"known patch {p['id']}: {p['package']} {out.get('version')} ({p['why']})")
                acted = True
            else:
                result.notes.append(f"known patch {p['id']} not applied: {out.get('why')}")
        return acted

    def _settle_imports(self, container: str, modules: list[str], allowed: set[str], gpu: bool,
                        result: BuildResult, override: EnvOverride | None = None) -> dict[str, str]:
        """Before the image is saved, import what the smoke test will import and fix what can be fixed in place:
        a module the code needs indirectly is installed, opencv's GUI build is swapped for the headless one, and a
        known patch fixes a released dependency that no longer imports.
        Returns the imports that still fail ({} when all import, or when the check could not run)."""
        failed: dict[str, str] = {}
        patched: set[str] = set()
        for _ in range(3):
            checked = self._check_imports(container, modules)
            if checked is None:
                return {}
            failed = checked
            if not failed:
                return {}
            acted = False
            if missing := missing_python_modules(failed, allowed):
                reqs, _ = to_requirements(missing)
                installed, _ = self._install_inferred(container, reqs, gpu, override)
                if installed:
                    result.notes.append("installed modules the code needs indirectly: " + ", ".join(installed))
                    acted = True
            acted = self._swap_opencv(container, failed, result) or acted
            acted = self._apply_known_patches(container, failed, result, patched) or acted
            if not acted:
                break
        return failed

    def _smoke_test(self, image: str, modules: list[str], result: BuildResult) -> bool:
        self.docker.available(retries=6, delay_s=10)   # the engine is often still busy finishing the commit
        r = run_in_block(image, ["python", "-c", _SMOKE, *modules], None, None, limits=SMOKE_LIMITS, docker=self.docker)
        try:
            failed = json.loads(r.stdout.strip().splitlines()[-1]) if r.status == "ok" else {}
        except (ValueError, IndexError):
            failed = {}
        result.smoke = {"modules": modules, "failed": failed, "status": r.status}
        if r.status != "ok":
            result.notes.append(f"smoke test {r.status}: {(r.stderr or r.stdout).strip()[-300:]}")
            return False
        if failed:
            result.notes.append("smoke test: could not import " + "; ".join(f"{m} ({e})" for m, e in list(failed.items())[:5]))
            return False
        return True

    def _strip_cuda(self, container: str) -> str:
        """CPU builds: swap CUDA torch wheels for the matching +cpu builds and remove NVIDIA/Triton packages, however
        they got in (a dependency's pin, an inferred import). Keeps images small enough to commit reliably."""
        r = self.docker.exec(container, ["python", "-m", "pip", "list", "--format", "json"], timeout=120)
        try:
            pkgs = {p["name"].lower(): p["version"] for p in json.loads(r.out)}
        except (ValueError, KeyError, TypeError):
            return "CUDA libraries found in a CPU-only build; could not list packages to remove them"
        pins = [f"{n}=={v.split('+')[0]}+cpu" for n, v in pkgs.items() if n in TORCH_PACKAGES and "+cpu" not in v]
        cuda = sorted(n for n in pkgs if n.startswith(("nvidia-", "triton")))
        if pins:
            rr = self.docker.exec(container, ["python", "-m", "pip", "install", "--progress-bar", "off", "--no-deps",
                                              "--force-reinstall", "--index-url", TORCH_CPU_INDEX, *pins], timeout=PIP_TIMEOUT_S)
            if not rr.ok:
                return (f"CUDA libraries in a CPU-only build ({len(cuda)} packages); the CPU builds {', '.join(pins)} "
                        f"could not be installed: {(rr.err or rr.out).strip().splitlines()[-1][:200] if (rr.err or rr.out).strip() else 'unknown error'}")
        if cuda:
            self.docker.exec(container, ["python", "-m", "pip", "uninstall", "-y", *cuda], timeout=900)
        return (f"replaced CUDA builds with CPU builds ({', '.join(pins) or 'torch was already CPU'}) and removed "
                f"{len(cuda)} NVIDIA/Triton package(s)")

    def _cuda_libraries(self, container: str) -> list[str]:
        r = self.docker.exec(container, ["python", "-m", "pip", "list", "--format", "json"], timeout=120)
        try:
            return sorted(p["name"] for p in json.loads(r.out) if p["name"].lower().startswith(("nvidia-", "triton")))
        except (ValueError, KeyError, TypeError):
            return []

    def build(self, req: BuildRequest) -> BuildResult:
        if req.language == "r":
            return self._build_r_once(req)
        result = self._build_once(req)
        libs = missing_system_libraries(result.smoke.get("failed") or {})
        slim = next((a["base_image"] for a in reversed(result.attempts) if a.get("ok")), "")
        if result.status != "built" and libs and slim.endswith("-slim"):
            full = slim[: -len("-slim")]
            log.info("[%s] imports need %s; rebuilding on %s", req.block_id, ", ".join(libs), full)
            first = result
            result = self._build_once(req, base_override=full)
            result.repairs.insert(0, f"rebuilt on {full}: the slim image lacks {', '.join(libs)}")
            result.attempts = first.attempts + result.attempts
            result.duration_s = round(first.duration_s + result.duration_s, 1)
        logs = "\n".join([*(a.get("log_tail", "") for a in result.attempts), *result.notes])
        if result.status != "built" and not req.gpu and needs_openmmlab(result.smoke.get("failed") or {}, logs):
            log.info("[%s] mmcv needs OpenMMLab's wheels; rebuilding on Python %s", req.block_id, OPENMMLAB_CPU.python)
            first = result
            result = self._build_once(req, override=OPENMMLAB_CPU)
            result.repairs.insert(0, f"rebuilt on Python {OPENMMLAB_CPU.python} with CPU torch 1.13 and OpenMMLab's mmcv "
                                     f"wheels ({OPENMMLAB_CPU.why})")
            result.attempts = first.attempts + result.attempts
            result.duration_s = round(first.duration_s + result.duration_s, 1)
        return result

    def _build_once(self, req: BuildRequest, base_override: str | None = None, override: EnvOverride | None = None) -> BuildResult:
        t0 = time.monotonic()
        result = BuildResult(status="failed")
        if not self.docker.available(retries=3):
            result.status = "unavailable"
            result.notes.append("No container engine is running: start the Podman machine (podman machine start) or Docker Desktop")
            return result
        build_id = uuid.uuid4().hex[:10]
        workdir = self.work_root / f"{_slug(req.block_id)}-{build_id}"
        workdir.mkdir(parents=True, exist_ok=True)
        builder, proxy = f"are-build-{build_id}", f"are-proxy-{build_id}"
        hosts = list(dict.fromkeys([*self.allowlist, *req.extra_hosts, *policy.extra_hosts_for(req.weights)]))
        with trace_span("sandbox.container.build", {"block_id": req.block_id, "commit": req.commit[:12], "gpu": req.gpu}):
            try:
                src = self.fetch_source(req, workdir)
                env = detect_env(src)
                if override:
                    env = apply_override(env, override)
                result.env_spec = env.kind
                result.notes += env.notes
                if env.kind == "none":
                    result.notes.append("Nothing to install; building the source alone")
                for step in (self.docker.ensure_internal_network(BUILD_NETWORK), self.docker.ensure_image(PROXY_IMAGE)):
                    if not step.ok:
                        result.notes.append(step.err.strip()[:300])
                        return result
                if err := self._start_proxy(proxy, hosts):
                    result.notes.append(err)
                    return result

                base = base_override or (DEFAULT_BASE.replace(":3.11-", f":{env.python}-") if env.python else DEFAULT_BASE)
                reqs, used = list(env.requirements), set()
                proxy_url = f"http://{proxy}:3128"
                mounts = [Mount(src, "/src"), Mount(TOOLS_DIR, "/are-tools")]
                ok = False
                for n in range(1, MAX_ATTEMPTS + 1):
                    self.docker.remove(builder)
                    pulled = self.docker.ensure_image(base)
                    if not pulled.ok:
                        result.notes.append(f"could not pull {base}: {pulled.err.strip()[:200]}")
                        break
                    r = self.docker(policy.build_container_args(builder, base, BUILD_NETWORK, proxy_url, mounts, self.limits), timeout=120)
                    if not r.ok:
                        result.notes.append(f"build container failed to start: {r.err.strip()[:300]}")
                        break
                    self.docker.exec(builder, ["sh", "-c", "mkdir -p /opt/block && cp -a /src /opt/block/src"], timeout=600)
                    log.info("[%s] attempt %d on %s: installing %d requirement(s) (%s)", req.block_id, n, base, len(reqs), env.kind)
                    ok, install_log = self._install(builder, env, reqs, req.gpu, override.find_links if override else None)
                    log.info("[%s] attempt %d %s", req.block_id, n, "succeeded" if ok else "failed: " + install_log.strip().splitlines()[-1][:200] if install_log.strip() else "failed")
                    attempt = {"n": n, "base_image": base, "ok": ok, "log_tail": install_log[-3000:]}
                    result.attempts.append(attempt)
                    if ok:
                        break
                    repair = propose_repair(install_log, reqs, base, used)
                    if not repair:
                        result.notes.append("dependency installation failed and no automatic repair applies; needs a human")
                        break
                    desc, reqs, base = repair
                    log.info("[%s] repair: %s", req.block_id, desc)
                    attempt["repair"] = desc
                    result.repairs.append(desc)
                if not ok:
                    return result
                result.notes += [line[6:].strip() for line in install_log.splitlines() if line.startswith("[ARE] ")]
                imports = self._infer_dependencies(builder, src, env, req.gpu, result, override)
                # modules that could not be installed (optional desktop plugins, CUDA-only) are reported, not smoke-tested
                smoke_modules = [m for m in (*imports.packages, *core_modules(imports)) if m not in result.skipped_imports]
                if smoke_modules:
                    still = self._settle_imports(builder, smoke_modules, set(imports.counts), req.gpu, result, override)
                    if still and missing_system_libraries(still) and base.endswith("-slim"):
                        # build() rebuilds on the full image; saving this one would be wasted
                        result.smoke = {"modules": smoke_modules, "failed": still, "status": "before-commit"}
                        result.notes.append("imports need system libraries the slim image lacks: "
                                            + ", ".join(missing_system_libraries(still)))
                        return result
                if not req.gpu and self._cuda_libraries(builder):
                    result.notes.append(self._strip_cuda(builder))

                log.info("[%s] dependencies installed; fetching %d weight source(s) and scanning", req.block_id, len(req.weights))
                if req.weights:
                    report, err = self._exec_json(builder, ["python", "/are-tools/fetch_weights.py", "--out", "/opt/block/weights", *req.weights],
                                                  timeout=3600)
                    result.weights = report or {"error": err[-500:]}
                scan, err = self._exec_json(builder, ["python", "/are-tools/picklescan.py", "/opt/block/weights", "/opt/block/src"], timeout=1800)
                result.scan = scan or {"verdict": "review", "error": err[-500:]}
                result.lockfile = self.docker.exec(builder, ["python", "-m", "pip", "freeze", "--all"], timeout=120).out
                if result.scan.get("verdict") == "unsafe":
                    result.status = "blocked"
                    result.notes.append("A pickle file imports dangerous functions; the image was not kept")
                    return result

                self.docker(["stop", "-t", "5", builder], timeout=60)
                image = f"are-block/{_slug(req.block_id)}:{req.commit[:12]}"
                c = self.docker(["commit",
                                 "--change", "WORKDIR /opt/block/src",
                                 "--change", 'CMD ["python"]',
                                 "--change", "ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1",
                                 "--change", f"LABEL are.block={_slug(req.block_id)} are.repo={req.repo_url} are.commit={req.commit}",
                                 builder, image], timeout=COMMIT_TIMEOUT_S)
                if not c.ok:
                    result.notes.append(f"docker commit failed: {c.err.strip()[:300]}")
                    return result
                # An image whose core imports fail is not a usable block (e.g. the repo never declared torch)
                if smoke_modules and not self._smoke_test(image, smoke_modules, result):
                    self.docker(["rmi", "-f", image], timeout=300)
                    return result
                result.image, result.status = image, "built"
                return result
            except Exception as e:  # report, never leave containers behind
                log.exception("container build failed")
                result.notes.append(f"{type(e).__name__}: {str(e)[:300]}")
                return result
            finally:
                result.hosts = self._hosts_contacted(proxy)
                self.docker.remove(builder)
                self.docker.remove(proxy)
                shutil.rmtree(workdir, ignore_errors=True)
                result.duration_s = round(time.monotonic() - t0, 1)

    # ── R runtimes ──
    def _scan_source(self, src: Path) -> dict:
        """The pickle scan for an image without Python: the same scanner, run in the run sandbox on the proxy's
        Python image with the source mounted read-only (no network, nothing executed from the source)."""
        code = (TOOLS_DIR / "picklescan.py").read_text(encoding="utf-8")
        r = run_in_block(PROXY_IMAGE, ["python", "-c", code, "/in"], src, None, limits=SMOKE_LIMITS, docker=self.docker,
                         workdir="/in")   # the Python image has no /opt/block/src
        for line in reversed(r.stdout.strip().splitlines()):
            try:
                return json.loads(line)
            except ValueError:
                continue
        return {"verdict": "review", "error": (r.stderr or r.stdout)[-500:]}

    def _smoke_test_r(self, image: str, packages: list[str], result: BuildResult) -> bool:
        self.docker.available(retries=6, delay_s=10)
        r = run_in_block(image, ["Rscript", R_CHECK_PATH, *packages], None, None, limits=SMOKE_LIMITS, docker=self.docker)
        status = r_status(r.stdout)
        failed = {p: status[p][1] if p in status else "not checked" for p in packages if status.get(p, ("",))[0] != "OK"}
        result.smoke = {"modules": packages, "failed": failed if r.status == "ok" else {}, "status": r.status}
        if r.status != "ok":
            result.notes.append(f"smoke test {r.status}: {(r.stderr or r.stdout).strip()[-300:]}")
            return False
        if failed:
            result.notes.append("smoke test: could not load " + "; ".join(f"{p} ({e})" for p, e in list(failed.items())[:5]))
            return False
        return True

    def _build_r_once(self, req: BuildRequest) -> BuildResult:
        """An R runtime: CRAN packages (Posit Package Manager binaries) on rocker/r-ver, installed through the same
        allowlisting proxy, loaded once with the network detached, scanned for pickles and smoke-tested in the run
        sandbox. No pip and no repository code: the source is a prepared runtime folder (services/packs/runtimes.py)."""
        t0 = time.monotonic()
        result = BuildResult(status="failed", env_spec="r-packages")
        bad = [p for p in req.r_packages if not R_PACKAGE_RE.match(p)]
        if bad or not req.r_packages or not R_SNAPSHOT_RE.match(req.r_snapshot):
            result.notes.append(f"R packages must be CRAN names with an optional (>= version): {bad}" if bad else
                                "no R packages requested" if not req.r_packages else
                                f"r_snapshot must be a date (YYYY-MM-DD) or 'latest', got {req.r_snapshot!r}")
            return result
        packages = [R_PACKAGE_RE.match(p).group(1) for p in req.r_packages]
        if not self.docker.available(retries=3):
            result.status = "unavailable"
            result.notes.append("No container engine is running: start the Podman machine (podman machine start) or Docker Desktop")
            return result
        build_id = uuid.uuid4().hex[:10]
        workdir = self.work_root / f"{_slug(req.block_id)}-{build_id}"
        workdir.mkdir(parents=True, exist_ok=True)
        builder, proxy = f"are-build-{build_id}", f"are-proxy-{build_id}"
        hosts = list(dict.fromkeys([*self.allowlist, *policy.R_BUILD_HOSTS, *req.extra_hosts]))
        with trace_span("sandbox.container.build", {"block_id": req.block_id, "commit": req.commit[:12], "language": "r"}):
            try:
                src = self.fetch_source(req, workdir)
                for step in (self.docker.ensure_internal_network(BUILD_NETWORK), self.docker.ensure_image(PROXY_IMAGE),
                             self.docker.ensure_image(R_BASE)):
                    if not step.ok:
                        result.notes.append(step.err.strip()[:300])
                        return result
                if err := self._start_proxy(proxy, hosts):
                    result.notes.append(err)
                    return result
                r = self.docker(policy.build_container_args(builder, R_BASE, BUILD_NETWORK, f"http://{proxy}:3128",
                                                            [Mount(src, "/src")], self.limits), timeout=120)
                if not r.ok:
                    result.notes.append(f"build container failed to start: {r.err.strip()[:300]}")
                    return result
                self.docker.exec(builder, ["sh", "-c", "mkdir -p /opt/block && cp -a /src /opt/block/src"], timeout=600)
                for path, lines in ((R_PKGS_PATH, [p.strip() for p in req.r_packages]), (R_INSTALL_PATH, _R_INSTALL.splitlines()),
                                    (R_CHECK_PATH, _R_CHECK.splitlines()), (R_LOCK_PATH, _R_LOCK.splitlines())):
                    if not self._write(builder, path, lines):
                        result.notes.append(f"could not write {path} into the build container")
                        return result
                repo = R_REPO.format(snapshot=req.r_snapshot)
                log.info("[%s] installing %d R package(s) from %s", req.block_id, len(packages), repo)
                inst = self.docker.exec(builder, ["Rscript", R_INSTALL_PATH, R_PKGS_PATH, repo], timeout=PIP_TIMEOUT_S)
                status = r_status(inst.out)
                problems = [f"{p}: {' '.join(status.get(p, ('MISSING', '')))}".strip() for p in packages if status.get(p, ("",))[0] != "OK"]
                result.attempts.append({"n": 1, "base_image": R_BASE, "ok": inst.ok and not problems,
                                        "log_tail": (inst.out[-1500:] + inst.err[-1500:])})
                if problems or not inst.ok:
                    result.notes.append("R packages not installed: " + ("; ".join(problems) or (inst.err or inst.out).strip()[-300:]))
                    return result
                result.notes.append(f"R packages from {repo}: " + ", ".join(f"{p} {status[p][1]}" for p in packages))
                # load every package once with the network detached, as the run sandbox will
                if self.docker(["network", "disconnect", BUILD_NETWORK, builder], timeout=60).ok:
                    try:
                        chk = self.docker.exec(builder, ["Rscript", R_CHECK_PATH, *packages], timeout=600, workdir="/opt/block/src")
                    finally:
                        self.docker(["network", "connect", BUILD_NETWORK, builder], timeout=60)
                    failed = {p: d for p, (s, d) in r_status(chk.out).items() if s != "OK"}
                    if failed:
                        libs = missing_system_libraries(failed)
                        result.smoke = {"modules": packages, "failed": failed, "status": "before-commit"}
                        result.notes.append("R packages fail to load" + (f" (missing system libraries: {', '.join(libs)})" if libs else "")
                                            + ": " + "; ".join(f"{p} ({e[:150]})" for p, e in list(failed.items())[:5]))
                        return result
                result.scan = self._scan_source(src)
                result.lockfile = self.docker.exec(builder, ["Rscript", R_LOCK_PATH], timeout=120).out
                if result.scan.get("verdict") == "unsafe":
                    result.status = "blocked"
                    result.notes.append("A pickle file imports dangerous functions; the image was not kept")
                    return result
                self.docker(["stop", "-t", "5", builder], timeout=60)
                image = f"are-block/{_slug(req.block_id)}:{req.commit[:12]}"
                c = self.docker(["commit",
                                 "--change", "WORKDIR /opt/block/src",
                                 "--change", 'CMD ["Rscript"]',
                                 "--change", f"LABEL are.block={_slug(req.block_id)} are.repo={req.repo_url} are.commit={req.commit} are.language=r",
                                 builder, image], timeout=COMMIT_TIMEOUT_S)
                if not c.ok:
                    result.notes.append(f"docker commit failed: {c.err.strip()[:300]}")
                    return result
                if not self._smoke_test_r(image, packages, result):
                    self.docker(["rmi", "-f", image], timeout=300)
                    return result
                result.image, result.status = image, "built"
                return result
            except Exception as e:  # report, never leave containers behind
                log.exception("R container build failed")
                result.notes.append(f"{type(e).__name__}: {str(e)[:300]}")
                return result
            finally:
                result.hosts = self._hosts_contacted(proxy)
                self.docker.remove(builder)
                self.docker.remove(proxy)
                shutil.rmtree(workdir, ignore_errors=True)
                result.duration_s = round(time.monotonic() - t0, 1)
