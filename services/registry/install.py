"""Installing a shared block (implementation_plan.md §22.2): signature and files checked, the image rebuilt from the
pinned commit in the build sandbox, the block registered as unverified, then verified on this computer. Each install
is a background job with stages (services/blocks/stages.py), shown with the Stepper.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from services.blocks import stages
from services.registry import share

log = logging.getLogger(__name__)
INSTALL_STAGES = (("check", "Checking the signature and the files"), ("build", "Building the image from the pinned commit"),
                  ("verify", "Verifying on this computer"))


def build_request_for(files: dict[str, bytes]):
    """What to build: the repository at its commit and the weight sources the publisher built with (build.json)."""
    from services.common.are_types import BlockManifest
    from services.sandbox.container.builder import BuildRequest
    m = BlockManifest.model_validate_json(files["block.json"])
    repo = m.source.repo or {}
    if not repo.get("url") or not re.fullmatch(r"[0-9a-f]{40}", str(repo.get("commit") or "")):
        raise share.ShareError("the block names no repository at a pinned commit, so it cannot be rebuilt here")
    build = json.loads(files["build.json"]) if "build.json" in files else {}
    weights = [w for w in build.get("weights") or [] if isinstance(w, str)]
    slug = re.sub(r"[^a-z0-9]+", "-", repo["url"].rstrip("/").split("github.com/")[-1].lower()).strip("-") or m.id
    return m, BuildRequest(block_id=slug, repo_url=repo["url"], commit=repo["commit"], weights=weights, gpu=False)


class InstallStore:
    def __init__(self, root: Path = share.ROOT, builder_factory: Callable | None = None, keys: share.Keys | None = None,
                 registry=None, wraps=None):
        self.root = root
        self._builder_factory = builder_factory
        self._keys = keys
        self._registry = registry
        self._wraps = wraps
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    @property
    def keys(self) -> share.Keys:
        return self._keys or share.Keys(self.root)

    def _save(self, job: dict) -> None:
        d = self.root / "installs"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{job['id']}.json").write_text(json.dumps(job, indent=1), encoding="utf-8")

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            if job_id in self._jobs:
                return json.loads(json.dumps(self._jobs[job_id]))
        if not re.fullmatch(r"[0-9a-f]{12}", job_id):
            return None
        f = self.root / "installs" / f"{job_id}.json"
        if not f.is_file():
            return None
        job = json.loads(f.read_text(encoding="utf-8"))
        if job["status"] == "running":
            job["status"], job["error"] = "failed", "interrupted: the backend restarted"
            stages.finish(job["stages"], False, job["error"])
        return job

    def list(self, limit: int = 20) -> list[dict]:
        d = self.root / "installs"
        files = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit] if d.is_dir() else []
        return [j for f in files if (j := self.get(f.stem))]

    def _update(self, job_id: str, step: str | None = None, detail: str | None = None, **fields: Any) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.update(fields)
            if step:
                stages.advance(job["stages"], step, detail)
            elif detail:
                stages.note(job["stages"], detail)
            if fields.get("status") == "done":
                stages.finish(job["stages"], True)
            elif fields.get("status") == "failed":
                stages.finish(job["stages"], False, (fields.get("error") or "")[:300])
            self._save(job)

    def start(self, where: str, block_id: str, wait: bool = False) -> dict:
        job = {"id": uuid.uuid4().hex[:12], "where": where, "block_id": block_id, "status": "running", "error": None,
               "signed_by": None, "image": None, "trust": None, "notes": [], "created": time.time(),
               "stages": stages.new(*INSTALL_STAGES)}
        with self._lock:
            self._jobs[job["id"]] = job
            self._save(job)
        if wait:
            self._run(job["id"])
        else:
            threading.Thread(target=self._run, args=(job["id"],), daemon=True, name=f"block-install-{job['id']}").start()
        return self.get(job["id"])

    def _run(self, job_id: str) -> None:
        from services.blocks import wrap
        from services.blocks.registry import get_registry
        job = self._jobs[job_id]
        try:
            self._update(job_id, "check")
            index = share.read_index(job["where"], self.keys)
            entry = next((e for e in index["blocks"] if e["block_id"] == job["block_id"]), None)
            if not entry:
                raise share.ShareError("the index has no such block")
            signer = share.as_trusted_entry(entry, self.keys)
            files = share.open_bundle(share._fetch(share.bundle_url(job["where"], entry), share.MAX_BUNDLE_BYTES), entry)
            manifest, req = build_request_for(files)
            self._update(job_id, None, f"signed by {signer}; {len(files)} files match", signed_by=signer)

            self._update(job_id, "build", f"{req.repo_url} at {req.commit[:12]}")
            builder = (self._builder_factory or _container_builder)()
            result = builder.build(req)
            if result.status != "built" or not result.image:
                raise share.ShareError(f"the build {result.status}: " + "; ".join(result.notes[-2:])[:400])
            notes = _compare_weights(files, result.to_dict())

            reg = self._registry or get_registry()
            manifest.runtime.image = result.image
            manifest.trust = {"level": "unverified", "installed_from": job["where"], "signed_by": signer}
            card = json.loads(files["method_card.json"]) if "method_card.json" in files else None
            shared = json.loads(files["verification.json"]) if "verification.json" in files else {}
            reg.save(manifest, files["are_block.py"].decode("utf-8"), card,
                     {"trust": "unverified", "example": shared.get("example"), "publisher_trust": shared.get("trust"),
                      "image": result.image, "commit": req.commit},
                     result.lockfile or (files.get("lockfile.txt") or b"").decode("utf-8"))
            self._update(job_id, "verify", None, image=result.image, notes=notes)
            v = (self._wraps or wrap.get_store()).submit(result.image, block_id=manifest.id, mode="verify", wait=True)
            if v.status != "done":
                raise share.ShareError(f"verification here failed: {v.error or v.status}")
            self._update(job_id, None, f"trust here: {v.trust}", trust=v.trust, status="done")
        except Exception as e:                  # recorded on the job; never takes the API down
            log.exception("block install %s failed", job_id)
            self._update(job_id, None, None, status="failed", error=f"{e}"[:1000])
        finally:
            with self._lock:
                self._jobs.pop(job_id, None)


def _container_builder():
    from services.sandbox.container.builder import ContainerBuilder
    return ContainerBuilder()


def _compare_weights(files: dict[str, bytes], result: dict) -> list[str]:
    """Weight files whose fingerprint differs from the publisher's (a changed or different download)."""
    try:
        theirs = {w.get("file"): w.get("sha256") for w in json.loads(files.get("verification.json") or b"{}").get("weights") or []}
    except ValueError:
        return []
    ours = {str(f.get("path", "")).removeprefix("/opt/block/weights/"): f.get("sha256") for f in (result.get("weights") or {}).get("files") or []}
    return [f"weight file {name} differs from the publisher's" for name, digest in theirs.items()
            if digest and name in ours and ours[name] != digest]


_store: InstallStore | None = None


def get_store() -> InstallStore:
    global _store
    if _store is None:
        _store = InstallStore()
    return _store
