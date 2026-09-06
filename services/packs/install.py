"""Installing third-party domain packs from a ZIP or a GitHub repository (§13, DECISION-016).

Every path ends in ``install_from_dir``. Before anything is copied, the pack is checked by
packages/plugin-sdk/validator.py (``validate_pack_folder``) and by ARE's own manifest models. It is then swapped in
through a staging folder under ``data/packs/installed/<id>/``. Nothing from the pack runs on the host: its tools run
in the run sandbox, and its runtimes are built by the hardened builder when the user presses Build. Its tools start
untested; their golden tests run after the build like any pack's.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.error
import uuid
from pathlib import Path
from typing import Any, Callable

from services.orchestrator.plugin_install import (MAX_ARCHIVE_BYTES, PluginInstallError, _http_get_json, _reject_symlinks,
                                                  _validator, download_limited, parse_github_url, resolve_ref, safe_extract)
from services.packs.registry import Pack, PackRegistry, _load, now

PROPOSAL = "docs/proposals/2026-10-02-plugin-sdk-pack-validator.diff"
SOURCE_FILE = ".are-source.json"


def find_pack_json(root: Path) -> Path:
    """The shallowest pack.json under ``root`` (ignoring hidden and __MACOSX folders)."""
    found = [p for p in root.rglob("pack.json")
             if not any(part.startswith((".", "__MACOSX")) for part in p.relative_to(root).parts[:-1])]
    if not found:
        raise PluginInstallError("No pack.json found: a pack is a folder with pack.json, tools/ and runtimes/")
    return min(found, key=lambda p: (len(p.relative_to(root).parts), str(p)))


def validate(root: Path) -> dict[str, Any]:
    """pack.json of a valid pack, or PluginInstallError with every problem found."""
    check = getattr(_validator(), "validate_pack_folder", None)
    if check is None:                                   # an older plugin SDK without the pack check
        raise PluginInstallError("Installing third-party packs needs validate_pack_folder in packages/plugin-sdk/validator.py "
                                 f"({PROPOSAL}).", status_code=501)
    ok, errors = check(root)
    if not ok:
        raise PluginInstallError("The pack is not valid:\n- " + "\n- ".join(errors[:25]))
    pack = _load(root)                                 # ARE's own models (stricter types for ports and parameters)
    if pack is None or pack.errors:
        raise PluginInstallError("The pack is not valid:\n- " + "\n- ".join((pack.errors if pack else ["invalid pack.json"])[:25]))
    return json.loads((root / "pack.json").read_text(encoding="utf-8"))


def install_from_dir(root: Path, registry: PackRegistry, source: dict[str, Any]) -> Pack:
    root = root.resolve()
    _reject_symlinks(root)
    manifest = validate(root)
    pid = manifest["id"]
    if (registry.packs_dir / pid / "pack.json").is_file():
        raise PluginInstallError(f"'{pid}' is the id of a pack that ships with ARE", status_code=409)
    dest_dir = registry.installed_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / pid
    token = uuid.uuid4().hex[:8]
    staging, backup = dest_dir / f".staging-{pid}-{token}", dest_dir / f".backup-{pid}-{token}"
    shutil.copytree(root, staging, ignore=shutil.ignore_patterns(".*", "__MACOSX", "__pycache__"))
    (staging / SOURCE_FILE).write_text(json.dumps({**source, "version": manifest.get("version"), "installed_at": now()}, indent=1),
                                       encoding="utf-8")
    try:
        if dest.exists():
            dest.rename(backup)
        staging.rename(dest)
    except Exception:
        if backup.exists() and not dest.exists():
            backup.rename(dest)
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    registry.reload()
    return registry.packs()[pid]


def install_from_zip_bytes(data: bytes, registry: PackRegistry, workdir: Path, name: str = "upload.zip") -> Pack:
    if len(data) > MAX_ARCHIVE_BYTES:
        raise PluginInstallError("Archive exceeds the upload size limit", status_code=413)
    zip_path = workdir / "pack.zip"
    zip_path.write_bytes(data)
    extract = workdir / "extracted"
    extract.mkdir()
    safe_extract(zip_path, extract)
    return install_from_dir(find_pack_json(extract).parent, registry,
                            {"kind": "zip", "name": name, "sha256": hashlib.sha256(data).hexdigest()})


def install_from_github(url: str, registry: PackRegistry, workdir: Path, get_json: Callable[[str], Any] = _http_get_json,
                        download: Callable[[str, Path], None] = download_limited) -> Pack:
    gh = parse_github_url(url)
    ref = resolve_ref(gh, get_json)
    zip_path = workdir / "repo.zip"
    try:
        download(f"https://codeload.github.com/{gh.owner}/{gh.repo}/zip/{ref}", zip_path)
    except urllib.error.HTTPError as e:
        raise PluginInstallError(f"Could not download {gh.owner}/{gh.repo}@{ref} (HTTP {e.code})", status_code=502) from e
    extract = workdir / "extracted"
    extract.mkdir()
    safe_extract(zip_path, extract)
    tops = [p for p in extract.iterdir() if p.is_dir()]
    repo_root = tops[0] if len(tops) == 1 else extract
    if gh.subdir:
        root = (repo_root / gh.subdir).resolve()
        if not root.is_relative_to(repo_root.resolve()) or not (root / "pack.json").is_file():
            raise PluginInstallError(f"No pack.json in sub-folder '{gh.subdir}'")
    else:
        root = find_pack_json(repo_root).parent
    return install_from_dir(root, registry, {"kind": "github", "url": url, "ref": ref,
                                             "sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest()})


def uninstall(pid: str, registry: PackRegistry) -> None:
    pack = registry.packs().get(pid)
    if not pack:
        raise PluginInstallError("Pack not found", status_code=404)
    if not pack.third_party:
        raise PluginInstallError("Packs that ship with ARE cannot be uninstalled", status_code=400)
    shutil.rmtree(pack.folder)
    registry.reload()
