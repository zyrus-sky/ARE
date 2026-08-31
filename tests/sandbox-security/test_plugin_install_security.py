"""Security tests for plugin installation (ZIP, GitHub, folder) and uninstall.

Plugin install is the entry point for third-party code, so these tests pin down:
1. A manifest id can never place or delete files outside PLUGINS_DIR.
2. Invalid manifests are rejected before PLUGINS_DIR is touched.
3. Archives with traversal entries, symlinks or oversized contents are refused.
4. GitHub installs honour the repo's default branch and explicit refs.
5. The HTTP API rejects traversal ids and cross-origin requests from non-local sites.
"""

import io
import json
import shutil
import stat
import urllib.error
import zipfile
from pathlib import Path

import pytest

from services.orchestrator import plugin_install as pi
from services.orchestrator.plugin_install import PluginInstallError

EXAMPLE_PLUGIN = Path("plugins/example-biotech")


def _valid_manifest(plugin_id: str = "demo-plugin") -> dict:
    return {
        "id": plugin_id,
        "plugin_id": plugin_id,
        "name": "Demo",
        "version": "0.1.0",
        "sector": "Test",
        "ui_components": {"left_panel": [], "right_panel": []},
        "backend_tools": [{"name": "t", "entry": "agent_tools.py:t", "sandbox_tier": "wasm"}],
        "permissions": {"filesystem": "sandbox-scoped-only"},
    }


def _write_plugin(root: Path, manifest: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "plugin.json").write_text(json.dumps(manifest))
    (root / "agent_tools.py").write_text("def t():\n    return 1\n")
    return root


def _zip_bytes(entries: dict[str, str], symlinks: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, target)
    return buf.getvalue()


@pytest.fixture
def plugins_dir(tmp_path: Path) -> Path:
    d = tmp_path / "plugins"
    d.mkdir()
    return d


# ─── Plugin ids ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["", ".", "..", "../x", "a/b", "a\\b", "..\\..\\x", "-lead", "x" * 65, None, 5])
def test_invalid_plugin_ids_rejected(bad):
    with pytest.raises(PluginInstallError):
        pi.validate_plugin_id(bad)


def test_valid_plugin_id_resolves_inside_plugins_dir(plugins_dir):
    assert pi.plugin_dest(plugins_dir, "eia-environmental") == (plugins_dir / "eia-environmental").resolve()


# ─── install_from_dir ─────────────────────────────────────────────────────────

def test_real_example_plugin_installs(plugins_dir):
    plugin_id, manifest = pi.install_from_dir(EXAMPLE_PLUGIN, plugins_dir)
    assert (plugins_dir / plugin_id / "plugin.json").exists()
    assert manifest["name"]


def test_traversal_id_cannot_write_outside(tmp_path, plugins_dir):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("precious")
    src = _write_plugin(tmp_path / "src", _valid_manifest("../victim"))
    with pytest.raises(PluginInstallError):
        pi.install_from_dir(src, plugins_dir)
    assert (victim / "keep.txt").read_text() == "precious"
    assert list(plugins_dir.iterdir()) == []


def test_invalid_manifest_rejected_before_touching_plugins_dir(tmp_path, plugins_dir):
    manifest = _valid_manifest()
    del manifest["permissions"]
    src = _write_plugin(tmp_path / "src", manifest)
    with pytest.raises(PluginInstallError) as exc:
        pi.install_from_dir(src, plugins_dir)
    assert exc.value.status_code == 422
    assert list(plugins_dir.iterdir()) == []


def test_mismatched_ids_rejected(tmp_path, plugins_dir):
    manifest = _valid_manifest("a")
    manifest["id"] = "b"
    src = _write_plugin(tmp_path / "src", manifest)
    with pytest.raises(PluginInstallError):
        pi.install_from_dir(src, plugins_dir)


def test_reinstall_replaces_previous_version(tmp_path, plugins_dir):
    src = _write_plugin(tmp_path / "src", _valid_manifest())
    pi.install_from_dir(src, plugins_dir)
    (plugins_dir / "demo-plugin" / "stale.txt").write_text("old")
    pi.install_from_dir(src, plugins_dir)
    assert not (plugins_dir / "demo-plugin" / "stale.txt").exists()
    assert [p.name for p in plugins_dir.iterdir()] == ["demo-plugin"]  # no staging/backup leftovers


def test_folder_install_requires_absolute_path(plugins_dir):
    with pytest.raises(PluginInstallError):
        pi.install_from_folder("plugins/example-biotech", plugins_dir)


def test_folder_with_symlink_rejected(tmp_path, plugins_dir):
    src = _write_plugin(tmp_path / "src", _valid_manifest())
    try:
        (src / "leak").symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this host")
    with pytest.raises(PluginInstallError):
        pi.install_from_folder(str(src.resolve()), plugins_dir)


# ─── ZIP archives ─────────────────────────────────────────────────────────────

def test_zip_install_valid(tmp_path, plugins_dir):
    data = _zip_bytes({"pkg/plugin.json": json.dumps(_valid_manifest()), "pkg/agent_tools.py": "x=1"})
    work = tmp_path / "work"
    work.mkdir()
    plugin_id, _ = pi.install_from_zip_bytes(data, plugins_dir, work)
    assert (plugins_dir / plugin_id / "agent_tools.py").exists()


def test_zip_traversal_entry_rejected(tmp_path, plugins_dir):
    data = _zip_bytes({"plugin.json": json.dumps(_valid_manifest()), "../../evil.txt": "pwned"})
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(PluginInstallError):
        pi.install_from_zip_bytes(data, plugins_dir, work)
    assert not (tmp_path / "evil.txt").exists()


def test_zip_symlink_entry_rejected(tmp_path, plugins_dir):
    data = _zip_bytes({"plugin.json": json.dumps(_valid_manifest())}, symlinks={"link": "/etc/passwd"})
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(PluginInstallError):
        pi.install_from_zip_bytes(data, plugins_dir, work)


def test_zip_bomb_guard(tmp_path, plugins_dir, monkeypatch):
    monkeypatch.setattr(pi, "MAX_UNCOMPRESSED_BYTES", 1000)
    data = _zip_bytes({"plugin.json": json.dumps(_valid_manifest()), "big.bin": "0" * 5000})
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(PluginInstallError):
        pi.install_from_zip_bytes(data, plugins_dir, work)


def test_not_a_zip_rejected(tmp_path, plugins_dir):
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(PluginInstallError):
        pi.install_from_zip_bytes(b"definitely not a zip", plugins_dir, work)


def test_find_manifest_prefers_shallowest_and_skips_macosx(tmp_path):
    (tmp_path / "__MACOSX" / "x").mkdir(parents=True)
    (tmp_path / "__MACOSX" / "x" / "plugin.json").write_text("{}")
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "plugin.json").write_text("{}")
    (tmp_path / "a" / "plugin.json").write_text("{}")
    assert pi.find_manifest(tmp_path) == tmp_path / "a" / "plugin.json"


# ─── GitHub ───────────────────────────────────────────────────────────────────

def test_parse_github_url_variants():
    assert pi.parse_github_url("https://github.com/o/r.git/") == pi.GitHubRef("o", "r")
    assert pi.parse_github_url("https://github.com/o/r/tree/dev/plugins/x") == pi.GitHubRef("o", "r", "dev", "plugins/x")


@pytest.mark.parametrize("bad", [
    "http://github.com/o/r", "https://evil.com/o/r", "https://github.com/o",
    "https://github.com/o/r/tree/main/../../x", "https://github.com/o/r/blob/main/x",
])
def test_parse_github_url_rejects(bad):
    with pytest.raises(PluginInstallError):
        pi.parse_github_url(bad)


def test_resolve_ref_uses_default_branch_then_falls_back():
    gh = pi.GitHubRef("o", "r")
    assert pi.resolve_ref(gh, lambda url: {"default_branch": "master"}) == "master"

    def offline(url):
        raise urllib.error.URLError("offline")
    assert pi.resolve_ref(gh, offline) == "main"
    assert pi.resolve_ref(pi.GitHubRef("o", "r", "v1.2"), offline) == "v1.2"


def test_github_install_default_branch_and_subdir(tmp_path, plugins_dir):
    archive = _zip_bytes({
        "r-master/README.md": "hi",
        "r-master/plugins/x/plugin.json": json.dumps(_valid_manifest("x")),
        "r-master/plugins/x/agent_tools.py": "x=1",
    })
    seen = {}

    def fake_download(url, dest):
        seen["url"] = url
        dest.write_bytes(archive)

    work = tmp_path / "work"
    work.mkdir()
    plugin_id, _, ref = pi.install_from_github(
        "https://github.com/o/r", plugins_dir, work,
        get_json=lambda url: {"default_branch": "master"}, download=fake_download,
    )
    assert (plugin_id, ref) == ("x", "master")
    assert seen["url"].endswith("/o/r/zip/master")
    assert (plugins_dir / "x" / "agent_tools.py").exists()


# ─── Uninstall + HTTP API ─────────────────────────────────────────────────────

def test_uninstall_traversal_rejected(tmp_path, plugins_dir):
    (tmp_path / "keep.txt").write_text("precious")
    for bad in ["..", "../plugins", "."]:
        with pytest.raises(PluginInstallError):
            pi.uninstall(bad, plugins_dir)
    assert (tmp_path / "keep.txt").exists()


@pytest.fixture
def api_client(plugins_dir, monkeypatch):
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from services.orchestrator import api
    monkeypatch.setattr(api, "PLUGINS_DIR", plugins_dir)
    monkeypatch.setattr(api, "_SCRIPT_INDEXER_AVAILABLE", False)  # don't re-index the real script library
    return fastapi_testclient.TestClient(api.app)


def test_api_uninstall_encoded_traversal_rejected(api_client, plugins_dir, tmp_path):
    (tmp_path / "keep.txt").write_text("precious")
    for path in ["/api/plugins/%2E%2E", "/api/plugins/.%2E"]:
        res = api_client.delete(path)
        assert res.status_code in (400, 404, 405)
    assert (tmp_path / "keep.txt").exists()
    assert plugins_dir.exists()


def test_api_folder_install_roundtrip(api_client, plugins_dir):
    res = api_client.post("/api/plugins/install/folder", json={"path": str(EXAMPLE_PLUGIN.resolve())})
    assert res.status_code == 200, res.text
    plugin_id = res.json()["plugin_id"]
    assert (plugins_dir / plugin_id).is_dir()
    assert api_client.delete(f"/api/plugins/{plugin_id}").status_code == 200
    assert not (plugins_dir / plugin_id).exists()


def test_api_cors_blocks_foreign_origins(api_client):
    preflight = {"Access-Control-Request-Method": "DELETE"}
    evil = api_client.options("/api/plugins/x", headers={"Origin": "https://evil.example", **preflight})
    assert evil.headers.get("access-control-allow-origin") != "https://evil.example"
    local = api_client.options("/api/plugins/x", headers={"Origin": "http://localhost:1420", **preflight})
    assert local.headers.get("access-control-allow-origin") == "http://localhost:1420"
