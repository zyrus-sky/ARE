"""Building a pack runtime: an ARE-owned image with a pinned package set and model files (§13).

The source folder is prepared on the host: ``requirements.txt``, the model files (downloaded from their official
source with sha256 recorded, never executed here) and a ``main.py`` importing what the smoke test must import.
The build then runs through the hardened container builder unchanged: only ``fetch_source`` is replaced, so the
allowlisting proxy, CPU torch pinning, the pickle scan and the smoke import all still apply.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import shutil
import urllib.parse
import zipfile
from pathlib import Path
from typing import Callable

from services.packs.registry import DATA_DIR, Runtime
from services.sandbox.container.builder import BuildRequest, BuildResult, ContainerBuilder

log = logging.getLogger(__name__)

CACHE = DATA_DIR / "cache"
SOURCES = DATA_DIR / "runtimes"
MAX_ASSET_BYTES = 6 * 1024 ** 3

Fetch = Callable[[str, Path], None]


def _download(url: str, dest: Path) -> None:
    import httpx
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    size = 0
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60, read=300),
                      headers={"User-Agent": "ARE-pack-runtime/0.1"}) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                size += len(chunk)
                if size > MAX_ASSET_BYTES:
                    raise ValueError(f"{url} is larger than {MAX_ASSET_BYTES >> 30} GB")
                f.write(chunk)
    tmp.replace(dest)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _cached(url: str, fetch: Fetch) -> Path:
    key = hashlib.sha256(url.encode()).hexdigest()[:24]
    name = Path(urllib.parse.urlparse(url).path).name or "file"
    dest = CACHE / key / name
    if not dest.is_file():
        log.info("downloading %s", url)
        fetch(url, dest)
    return dest


def _safe_rel(rel: str) -> Path:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"unsafe asset path {rel!r}")
    return p


def prepare_source(rt: Runtime, fetch: Fetch = _download, log_fn: Callable[[str], None] = lambda m: None) -> tuple[Path, dict]:
    """Assemble the runtime's source folder. Returns (folder, record of every asset file with its sha256)."""
    src = SOURCES / rt.key / "src"
    shutil.rmtree(src, ignore_errors=True)
    src.mkdir(parents=True)
    if rt.spec.language == "r":
        (src / "r-packages.txt").write_text("\n".join(rt.spec.r_packages) + "\n", encoding="utf-8")
    else:
        (src / "requirements.txt").write_text("\n".join(rt.spec.requirements) + "\n", encoding="utf-8")
        (src / "main.py").write_text(
            f'"""Runtime {rt.key}: imports checked by the build\'s smoke test."""\n'
            + "".join(f"import {m}  # noqa: F401\n" for m in rt.spec.imports)
            + "\n\ndef main() -> None:\n    pass\n", encoding="utf-8")
    record: dict[str, dict] = {}
    for asset in rt.spec.assets:
        target = src / _safe_rel(asset.to)
        target.mkdir(parents=True, exist_ok=True)
        if asset.hf:
            for f in asset.files:
                url = f"https://huggingface.co/{asset.hf}/resolve/{urllib.parse.quote(asset.revision)}/{urllib.parse.quote(f)}"
                log_fn(f"model file {asset.hf}/{f}")
                cached = _cached(url, fetch)
                dest = target / _safe_rel(f)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cached, dest)
                record[f"{asset.to}/{f}"] = {"url": url, "sha256": sha256_file(dest), "bytes": dest.stat().st_size}
        elif asset.url:
            log_fn(f"model file {asset.url}")
            cached = _cached(asset.url, fetch)
            digest = sha256_file(cached)
            if asset.sha256 and digest != asset.sha256:
                raise ValueError(f"{asset.url}: sha256 {digest} does not match the pinned {asset.sha256}")
            if asset.unzip:
                with zipfile.ZipFile(cached) as z:
                    for m in z.infolist():
                        _safe_rel(m.filename)          # no zip-slip
                    z.extractall(target)
            else:
                shutil.copyfile(cached, target / cached.name)
            record[f"{asset.to}/{cached.name}"] = {"url": asset.url, "sha256": digest, "bytes": cached.stat().st_size,
                                                   "unzipped": asset.unzip}
    (src / "ASSETS.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return src, record


class LocalSourceBuilder(ContainerBuilder):
    """The standard builder, with the source taken from a prepared local folder instead of a GitHub archive."""

    def __init__(self, source: Path, **kw):
        super().__init__(**kw)
        self._source = source

    def fetch_source(self, req: BuildRequest, workdir: Path) -> Path:
        return self._source


def build(rt: Runtime, fetch: Fetch = _download, log_fn: Callable[[str], None] = lambda m: None,
          builder_factory: Callable[[Path], ContainerBuilder] | None = None) -> tuple[BuildResult, dict, str]:
    """Prepare and build. Returns (build result, asset record, content hash used as the image tag)."""
    r_fields = {"language", "r_packages", "r_snapshot"}
    if rt.spec.language == "r" and not r_fields <= {f.name for f in dataclasses.fields(BuildRequest)}:
        raise ValueError("R runtimes need the R build path in the container builder "
                         "(docs/proposals/2026-10-04-builder-r-runtimes.diff, waiting for approval)")
    src, record = prepare_source(rt, fetch, log_fn)
    content = hashlib.sha1((rt.hash + json.dumps(record, sort_keys=True)).encode()).hexdigest()
    log_fn("building the image in the sandbox builder (allowlisting proxy, CPU torch, pickle scan, smoke import)")
    builder = (builder_factory or (lambda s: LocalSourceBuilder(s)))(src)
    extra = {"language": "r", "r_packages": rt.spec.r_packages, "r_snapshot": rt.spec.cran_snapshot} if rt.spec.language == "r" else {}
    req = BuildRequest(block_id=rt.key, repo_url=f"https://github.com/are-packs/{rt.key}", commit=content, **extra)
    return builder.build(req), record, content
