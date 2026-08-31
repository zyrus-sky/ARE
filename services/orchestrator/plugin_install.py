"""Safe plugin installation helpers (ZIP upload, GitHub repo, local folder).

Every install path funnels through ``install_from_dir``, which:
  * validates the manifest with packages/plugin-sdk/validator.py BEFORE touching PLUGINS_DIR,
  * rejects plugin ids that are not plain slugs (no path traversal via ``id``),
  * refuses symlinks (a symlink could smuggle host files into the plugin copy),
  * swaps the new plugin in via a staging directory so a failed copy never leaves
    a half-installed plugin behind.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import stat
import urllib.error
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_VALIDATOR_PATH = _PROJECT_ROOT / "packages" / "plugin-sdk" / "validator.py"

PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
GITHUB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")

MAX_ARCHIVE_BYTES = 100 * 1024 * 1024        # compressed upload / download
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024   # zip-bomb guard
MAX_ARCHIVE_MEMBERS = 20_000


class PluginInstallError(Exception):
    """Install failure that maps to an HTTP status code."""

    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


# ─── Validation ───────────────────────────────────────────────────────────────

_validator_mod = None


def _validator():
    global _validator_mod
    if _validator_mod is None:
        spec = importlib.util.spec_from_file_location("plugin_sdk_validator", _VALIDATOR_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _validator_mod = mod
    return _validator_mod


def validate_plugin_id(plugin_id: Any) -> str:
    if not isinstance(plugin_id, str) or not PLUGIN_ID_RE.match(plugin_id):
        raise PluginInstallError(
            f"Invalid plugin id {plugin_id!r}: use 1-64 letters, digits, '.', '_' or '-', starting with a letter or digit"
        )
    return plugin_id


def plugin_dest(plugins_dir: Path, plugin_id: str) -> Path:
    """Resolve the install directory for ``plugin_id``, guaranteed to sit directly inside ``plugins_dir``."""
    validate_plugin_id(plugin_id)
    root = plugins_dir.resolve()
    dest = (root / plugin_id).resolve()
    if dest.parent != root:
        raise PluginInstallError(f"Plugin id {plugin_id!r} resolves outside the plugins directory")
    return dest


def manifest_plugin_id(manifest: dict[str, Any]) -> str:
    ids = {manifest.get("plugin_id"), manifest.get("id")} - {None}
    if not ids:
        raise PluginInstallError("plugin.json has neither 'plugin_id' nor 'id'")
    if len(ids) > 1:
        raise PluginInstallError(f"plugin.json 'plugin_id' and 'id' disagree: {sorted(ids)}")
    return validate_plugin_id(ids.pop())


def load_and_validate_manifest(manifest_path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise PluginInstallError(f"plugin.json is not valid JSON: {e}")
    if not isinstance(manifest, dict):
        raise PluginInstallError("plugin.json must be a JSON object")
    ok, errors = _validator().validate_plugin_manifest(manifest)
    if not ok:
        raise PluginInstallError("Invalid plugin manifest: " + "; ".join(errors), status_code=422)
    manifest_plugin_id(manifest)
    return manifest


# ─── Archives ─────────────────────────────────────────────────────────────────

def safe_extract(zip_path: Path, target: Path) -> None:
    """Extract a ZIP with explicit guards against traversal, symlinks and zip bombs."""
    target = target.resolve()
    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile:
        raise PluginInstallError("Upload is not a valid ZIP archive")
    with zf:
        members = zf.infolist()
        if len(members) > MAX_ARCHIVE_MEMBERS:
            raise PluginInstallError(f"Archive has too many files ({len(members)} > {MAX_ARCHIVE_MEMBERS})")
        total = 0
        for m in members:
            total += m.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise PluginInstallError("Archive expands beyond the size limit")
            mode = m.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise PluginInstallError(f"Archive contains a symlink: {m.filename}")
            name = m.filename.replace("\\", "/")
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in name.split("/"):
                raise PluginInstallError(f"Archive entry escapes the extraction directory: {m.filename}")
            if not (target / name).resolve().is_relative_to(target):
                raise PluginInstallError(f"Archive entry escapes the extraction directory: {m.filename}")
        zf.extractall(target)


def find_manifest(root: Path) -> Path:
    """Return the shallowest plugin.json under ``root`` (ignoring __MACOSX / hidden dirs)."""
    candidates = [
        p for p in root.rglob("plugin.json")
        if not any(part.startswith((".", "__MACOSX")) for part in p.relative_to(root).parts[:-1])
    ]
    if not candidates:
        raise PluginInstallError("No plugin.json found")
    return min(candidates, key=lambda p: (len(p.relative_to(root).parts), str(p)))


def _reject_symlinks(root: Path) -> None:
    for p in root.rglob("*"):
        if p.is_symlink():
            raise PluginInstallError(f"Plugin folder contains a symlink: {p.relative_to(root)}")


# ─── Install ──────────────────────────────────────────────────────────────────

def install_from_dir(plugin_root: Path, plugins_dir: Path) -> tuple[str, dict[str, Any]]:
    """Validate ``plugin_root`` and copy it into ``plugins_dir/<plugin_id>`` atomically."""
    plugin_root = plugin_root.resolve()
    manifest = load_and_validate_manifest(plugin_root / "plugin.json")
    plugin_id = manifest_plugin_id(manifest)
    _reject_symlinks(plugin_root)

    plugins_dir.mkdir(parents=True, exist_ok=True)
    dest = plugin_dest(plugins_dir, plugin_id)
    if dest == plugin_root or plugin_root.is_relative_to(dest):
        raise PluginInstallError("Plugin is already installed at this location")

    token = uuid.uuid4().hex[:8]
    staging = plugins_dir / f".staging-{plugin_id}-{token}"
    backup = plugins_dir / f".backup-{plugin_id}-{token}"
    shutil.copytree(plugin_root, staging, ignore=shutil.ignore_patterns(".git"))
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
    return plugin_id, manifest


def install_from_zip_bytes(data: bytes, plugins_dir: Path, workdir: Path) -> tuple[str, dict[str, Any]]:
    if len(data) > MAX_ARCHIVE_BYTES:
        raise PluginInstallError("Archive exceeds the upload size limit", status_code=413)
    zip_path = workdir / "plugin.zip"
    zip_path.write_bytes(data)
    extract_dir = workdir / "extracted"
    extract_dir.mkdir()
    safe_extract(zip_path, extract_dir)
    return install_from_dir(find_manifest(extract_dir).parent, plugins_dir)


def install_from_folder(folder: str, plugins_dir: Path) -> tuple[str, dict[str, Any]]:
    root = Path(folder).expanduser()
    if not root.is_absolute():
        raise PluginInstallError("Folder path must be absolute")
    if not root.is_dir():
        raise PluginInstallError(f"Folder not found: {folder}", status_code=404)
    manifest_path = root / "plugin.json"
    if not manifest_path.exists():
        raise PluginInstallError("Folder has no plugin.json at its top level")
    return install_from_dir(root, plugins_dir)


# ─── GitHub ───────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class GitHubRef:
    owner: str
    repo: str
    ref: str | None = None      # branch / tag / commit; None → repo default branch
    subdir: str | None = None   # plugin lives in a sub-folder of the repo


def parse_github_url(url: str) -> GitHubRef:
    """Accept https://github.com/<owner>/<repo>[.git][/tree/<ref>[/<subdir>]]."""
    url = (url or "").strip().rstrip("/")
    prefix = "https://github.com/"
    if not url.startswith(prefix):
        raise PluginInstallError("Must be a https://github.com/ URL")
    parts = [p for p in url[len(prefix):].split("/") if p]
    if len(parts) < 2:
        raise PluginInstallError("GitHub URL must include owner and repository")
    owner, repo = parts[0], parts[1].removesuffix(".git")
    for name in (owner, repo):
        if not GITHUB_NAME_RE.match(name):
            raise PluginInstallError(f"Invalid GitHub owner/repo name: {name!r}")
    ref = subdir = None
    if len(parts) > 2:
        if parts[2] != "tree" or len(parts) < 4:
            raise PluginInstallError("Only repo URLs or .../tree/<ref>[/<path>] URLs are supported")
        ref = parts[3]
        if len(parts) > 4:
            subdir = "/".join(parts[4:])
            if ".." in parts[4:]:
                raise PluginInstallError("Sub-folder path may not contain '..'")
    return GitHubRef(owner, repo, ref, subdir)


def _http_get_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "ARE-plugin-installer"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_ref(gh: GitHubRef, get_json: Callable[[str], Any] = _http_get_json) -> str:
    """Return the explicit ref, else the repo's default branch (falls back to 'main' if the API is unreachable)."""
    if gh.ref:
        return gh.ref
    try:
        return get_json(f"https://api.github.com/repos/{gh.owner}/{gh.repo}").get("default_branch") or "main"
    except (urllib.error.URLError, TimeoutError, ValueError):
        return "main"


def download_limited(url: str, dest: Path, max_bytes: int = MAX_ARCHIVE_BYTES) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "ARE-plugin-installer"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        read = 0
        while chunk := resp.read(1 << 16):
            read += len(chunk)
            if read > max_bytes:
                raise PluginInstallError("Repository archive exceeds the size limit", status_code=413)
            out.write(chunk)


def install_from_github(
    url: str,
    plugins_dir: Path,
    workdir: Path,
    get_json: Callable[[str], Any] = _http_get_json,
    download: Callable[[str, Path], None] = download_limited,
) -> tuple[str, dict[str, Any], str]:
    """Download the repo archive for the resolved ref and install it. Returns (plugin_id, manifest, ref)."""
    gh = parse_github_url(url)
    ref = resolve_ref(gh, get_json)
    archive_url = f"https://codeload.github.com/{gh.owner}/{gh.repo}/zip/{ref}"
    zip_path = workdir / "repo.zip"
    try:
        download(archive_url, zip_path)
    except urllib.error.HTTPError as e:
        raise PluginInstallError(f"Could not download {gh.owner}/{gh.repo}@{ref} (HTTP {e.code})", status_code=502)
    extract_dir = workdir / "extracted"
    extract_dir.mkdir()
    safe_extract(zip_path, extract_dir)

    tops = [p for p in extract_dir.iterdir() if p.is_dir()]
    repo_root = tops[0] if len(tops) == 1 else extract_dir
    if gh.subdir:
        plugin_root = (repo_root / gh.subdir).resolve()
        if not plugin_root.is_relative_to(repo_root.resolve()) or not (plugin_root / "plugin.json").exists():
            raise PluginInstallError(f"No plugin.json in sub-folder '{gh.subdir}'")
    else:
        plugin_root = find_manifest(repo_root).parent
    plugin_id, manifest = install_from_dir(plugin_root, plugins_dir)
    return plugin_id, manifest, ref


def uninstall(plugin_id: str, plugins_dir: Path) -> None:
    dest = plugin_dest(plugins_dir, plugin_id)
    if not dest.is_dir():
        raise PluginInstallError("Plugin not found", status_code=404)
    shutil.rmtree(dest)
