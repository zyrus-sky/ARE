"""Sharing paper blocks (implementation_plan.md §22.2; decision D6: a GitHub-backed index, only you publish).

**Publishing** makes a *bundle* of a registered block: its manifest, adapter, Method Card, verification and lockfile,
with the SHA-256 of each file (not the container image, which is rebuilt from the pinned commit, and not the weights,
fetched from their sources and checked against their fingerprints). The bundle's hash and identity are signed with the
publisher's ed25519 key, and an *index entry* names it. You add the bundle and the entry to your index repository
(e.g. github.com/zyrus-sky/are-blocks) by pull request; nothing is pushed from here.

**Installing** reads an index (a URL or a file), checks that the entry is signed by a key you trust and that the bundle
matches its hash and every file its own, then registers the block as *unverified*: it is usable only after it has been
rebuilt and verified on this computer (services/registry/install.py). Trust is never copied from the publisher.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = _PROJECT_ROOT / "data" / "registry"
FORMAT = 1
BUNDLE_FILES = ("block.json", "are_block.py", "method_card.json", "verification.json", "lockfile.txt", "build.json")
MAX_BUNDLE_BYTES = 20 * 1024 * 1024
MAX_INDEX_BYTES = 5 * 1024 * 1024
_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}$")


class ShareError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(entry: dict) -> bytes:
    """What the signature covers: the entry's identity and the bundle's hash, in a fixed order."""
    keys = ("format", "block_id", "version", "bundle", "bundle_sha256", "publisher")
    return json.dumps({k: entry.get(k) for k in keys}, sort_keys=True, separators=(",", ":")).encode("utf-8")


# ─── keys ─────────────────────────────────────────────────────────────────────

class Keys:
    """The publisher key of this computer (data/registry/keys) and the keys trusted for installing."""

    def __init__(self, root: Path = ROOT):
        self.root = root
        self.dir = root / "keys"

    def _private(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        f = self.dir / "publisher.key"
        if not f.is_file():
            self.dir.mkdir(parents=True, exist_ok=True)
            key = Ed25519PrivateKey.generate()
            f.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()))
            try:
                f.chmod(0o600)
            except OSError:
                pass
            self.trust("you (this computer)", self.public_key(key))
        return serialization.load_pem_private_key(f.read_bytes(), password=None)

    @staticmethod
    def public_key(private=None, raw: bytes | None = None) -> str:
        from cryptography.hazmat.primitives import serialization
        if raw is None:
            raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return base64.b64encode(raw).decode("ascii")

    @staticmethod
    def key_id(public_key: str) -> str:
        return sha256(base64.b64decode(public_key))[:16]

    def mine(self) -> dict:
        pub = self.public_key(self._private())
        return {"key_id": self.key_id(pub), "public_key": pub}

    def sign(self, message: bytes) -> str:
        return base64.b64encode(self._private().sign(message)).decode("ascii")

    def trusted(self) -> dict[str, dict]:
        try:
            return json.loads((self.root / "trusted.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def trust(self, name: str, public_key: str) -> dict:
        try:
            raw = base64.b64decode(public_key, validate=True)
        except ValueError as e:
            raise ShareError("the public key is not base64") from e
        if len(raw) != 32:
            raise ShareError("an ed25519 public key is 32 bytes")
        kid = self.key_id(public_key)
        t = self.trusted()
        t[kid] = {"name": " ".join(str(name).split())[:80] or kid, "public_key": public_key, "added": _now()}
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "trusted.json").write_text(json.dumps(t, indent=1), encoding="utf-8")
        return {"key_id": kid, **t[kid]}

    def untrust(self, key_id: str) -> bool:
        t = self.trusted()
        if key_id not in t:
            return False
        del t[key_id]
        (self.root / "trusted.json").write_text(json.dumps(t, indent=1), encoding="utf-8")
        return True

    def verify(self, entry: dict) -> str | None:
        """The trusted signer's name, or None when the signature is missing, wrong or by an unknown key."""
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        signer = self.trusted().get(str(entry.get("publisher") or ""))
        if not signer or not entry.get("signature"):
            return None
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(signer["public_key"])).verify(
                base64.b64decode(entry["signature"]), canonical(entry))
        except (InvalidSignature, ValueError):
            return None
        return signer["name"]


# ─── publishing ───────────────────────────────────────────────────────────────

def make_bundle(block_id: str, registry=None, keys: Keys | None = None, root: Path = ROOT) -> dict:
    """The block as a signed bundle in data/registry/outbox, with its index entry."""
    from services.blocks.registry import get_registry
    reg = registry or get_registry()
    keys = keys or Keys(root)
    m = reg.get(block_id)
    if not m:
        raise ShareError("no such block")
    d = reg._dir(block_id)
    files = {name: (d / name).read_bytes() for name in BUNDLE_FILES if (d / name).is_file()}
    files["build.json"] = json.dumps(build_info(m), indent=1).encode("utf-8")
    if "block.json" not in files or "are_block.py" not in files:
        raise ShareError("the block has no manifest or adapter to share")
    manifest = {"format": FORMAT, "block_id": m.id, "version": m.version, "created": _now(),
                "files": {name: sha256(data) for name, data in files.items()}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bundle.json", json.dumps(manifest, indent=1))
        for name, data in files.items():
            z.writestr(name, data)
    data = buf.getvalue()
    name = f"{m.id}-{re.sub(r'[^A-Za-z0-9.+_-]', '_', m.version)}.zip"
    out = root / "outbox"
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_bytes(data)
    me = keys.mine()
    repo = (m.source.repo or {})
    entry = {"format": FORMAT, "block_id": m.id, "version": m.version, "name": m.name, "bundle": f"bundles/{name}",
             "bundle_sha256": sha256(data), "publisher": me["key_id"], "repo": repo.get("url"), "commit": repo.get("commit"),
             "trust_at_publish": (m.trust or {}).get("level"), "inputs": [p.type for p in m.inputs],
             "outputs": [p.type for p in m.outputs], "published": _now()}
    entry["signature"] = keys.sign(canonical(entry))
    (out / f"{m.id}.entry.json").write_text(json.dumps(entry, indent=1), encoding="utf-8")
    return {"bundle": str(out / name), "bundle_name": name, "entry": entry, "public_key": me["public_key"]}


def build_info(m) -> dict:
    """What an installer rebuilds: the repository at its commit and the weight sources this block was built with
    (from its wrap's build; empty when that build is no longer recorded)."""
    repo = m.source.repo or {}
    info = {"repo_url": repo.get("url"), "commit": repo.get("commit"), "weights": [], "gpu": False}
    try:
        from services.blocks import jobs as builds, wrap
        for w in wrap.get_store().list(200):
            if w.block_id == m.id and w.build_id and (b := builds.get_store().get(w.build_id)):
                info["weights"], info["gpu"] = list(b.weights), bool(b.gpu)
                break
    except Exception:                  # the wrap or build records are unreadable
        pass
    if not info["weights"]:
        info["weights"] = _weights_from_intake(m)
    return info


def _weights_from_intake(m) -> list[str]:
    """The weight sources a build of this paper uses (the Library's Readiness Report: official, open), when the
    block's own build is no longer recorded."""
    paper = m.source.paper or {}
    try:
        from services.blocks.jobs import request_from_intake
        from services.intake.jobs import get_store as intake
        for job in intake().list(200):
            p = job.readiness.paper if job.readiness else None
            same = p and ((paper.get("arxiv") and p.arxiv_id == paper.get("arxiv")) or (paper.get("title") and p.title == paper.get("title")))
            if same:
                try:
                    return list(request_from_intake(job).weights)
                except Exception:      # that intake cannot be built (no pinned commit): try an older one
                    continue
    except Exception:
        pass
    return []


def merge_index(index: dict | None, entry: dict) -> dict:
    """The index with this entry added (or replacing the same block's earlier version)."""
    index = index or {"format": FORMAT, "blocks": []}
    blocks = [b for b in index.get("blocks") or [] if b.get("block_id") != entry["block_id"]]
    return {"format": FORMAT, "updated": _now(), "blocks": sorted([*blocks, entry], key=lambda b: b["block_id"])}


# ─── reading an index and a bundle ────────────────────────────────────────────

def _fetch(where: str, limit: int) -> bytes:
    """An https URL (raw.githubusercontent.com and the like) or a local file."""
    if where.startswith("https://"):
        import httpx
        with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "ARE/0.1"}) as c:
            with c.stream("GET", where) as r:
                if r.status_code != 200:
                    raise ShareError(f"HTTP {r.status_code} for {where}")
                chunks, size = [], 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > limit:
                        raise ShareError(f"{where} is larger than {limit // (1024 * 1024)} MB")
                    chunks.append(chunk)
                return b"".join(chunks)
    if where.startswith(("http://", "file:")):
        raise ShareError("use an https URL or a file path")
    p = Path(where)
    if not p.is_file():
        raise ShareError(f"no such file: {where}")
    if p.stat().st_size > limit:
        raise ShareError(f"{where} is too large")
    return p.read_bytes()


def read_index(where: str, keys: Keys | None = None) -> dict:
    """The index's entries, each marked with who signed it (when trusted) and whether it is installed here."""
    from services.blocks.registry import get_registry
    keys = keys or Keys()
    try:
        index = json.loads(_fetch(where, MAX_INDEX_BYTES))
    except ValueError as e:
        raise ShareError(f"the index is not JSON: {e}") from e
    reg = get_registry()
    out = []
    for e in index.get("blocks") or []:
        if not isinstance(e, dict) or not _ID.match(str(e.get("block_id") or "")):
            continue
        have = reg.get(e["block_id"])
        out.append({**e, "signed_by": keys.verify(e), "installed_version": have.version if have else None})
    return {"where": where, "updated": index.get("updated"), "blocks": out}


def bundle_url(index_where: str, entry: dict) -> str:
    """Where an entry's bundle lives: next to the index (its path is relative to the index)."""
    rel = str(entry.get("bundle") or "")
    if not re.fullmatch(r"bundles/[A-Za-z0-9.+_-]+\.zip", rel):
        raise ShareError("the entry's bundle path is not bundles/<name>.zip")
    if index_where.startswith("https://"):
        return index_where.rsplit("/", 1)[0] + "/" + rel
    return str(Path(index_where).parent / rel)


def open_bundle(data: bytes, entry: dict) -> dict[str, bytes]:
    """The bundle's files, after checking its hash against the signed entry and each file against bundle.json."""
    if sha256(data) != entry.get("bundle_sha256"):
        raise ShareError("the bundle does not match the hash in its signed entry")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        manifest = json.loads(z.read("bundle.json"))
        files = {}
        for name, digest in (manifest.get("files") or {}).items():
            if name not in BUNDLE_FILES:
                raise ShareError(f"unexpected file in the bundle: {name}")
            content = z.read(name)
            if sha256(content) != digest:
                raise ShareError(f"{name} does not match its hash")
            files[name] = content
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise ShareError(f"not a block bundle: {e}") from e
    if manifest.get("block_id") != entry.get("block_id") or manifest.get("version") != entry.get("version"):
        raise ShareError("the bundle is for another block or version than its entry")
    if "block.json" not in files or "are_block.py" not in files:
        raise ShareError("the bundle has no manifest or adapter")
    return files


def as_trusted_entry(entry: dict, keys: Keys) -> str:
    signer = keys.verify(entry)
    if not signer:
        raise ShareError("the entry is not signed by a key you trust (add the publisher's key first)")
    return signer


def describe(entry: dict) -> dict[str, Any]:
    return {k: entry.get(k) for k in ("block_id", "name", "version", "repo", "commit", "trust_at_publish", "inputs", "outputs")}
