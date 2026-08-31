"""Third-party packs (§13): checked by the plugin SDK's pack validator, installed from a ZIP or GitHub, uninstalled.

Until docs/proposals/2026-10-02-plugin-sdk-pack-validator.diff is approved, ``validate_pack_folder`` is taken from
the proposal itself (the added lines run on top of the current validator), so these tests check exactly the code that
is waiting for approval. Once it is applied, the real module is used.
"""

from __future__ import annotations

import io
import json
import types
import zipfile
from pathlib import Path

import pytest

from services.orchestrator.plugin_install import PluginInstallError, _validator
from services.packs import install
from test_packs import DOUBLE, pack_dir, registry  # noqa: F401 (fixtures)

ROOT = Path(__file__).resolve().parents[2]
PROPOSAL = ROOT / install.PROPOSAL


def proposed_validator():
    v = _validator()
    if hasattr(v, "validate_pack_folder"):
        return v
    added = "\n".join(line[1:] for line in PROPOSAL.read_text(encoding="utf-8").splitlines()
                      if line.startswith("+") and not line.startswith("+++"))
    mod = types.ModuleType("proposed_validator")
    exec(compile(Path(v.__file__).read_text(encoding="utf-8") + "\n" + added, "proposed_validator", "exec"), mod.__dict__)
    return mod


def write_pack(root: Path, pid: str = "ext-demo", **changes) -> Path:
    """A small valid third-party pack; ``changes`` patch its files: {"relative/path.json": dict or str}."""
    (root / "tools" / "double" / "tests" / "basic").mkdir(parents=True)
    (root / "runtimes" / "tables").mkdir(parents=True)
    (root / "templates").mkdir()
    files: dict[str, object] = {
        "pack.json": {"id": pid, "name": "External demo", "version": "0.1.0", "domain": "Testing tables", "description": "d",
                      "license": "MIT", "playbook": "playbook.md"},
        "playbook.md": "# External demo\n- double every measurement\n",
        "lib/are_io.py": (ROOT / "packs" / "medical" / "lib" / "are_io.py").read_text(encoding="utf-8"),
        "runtimes/tables/runtime.json": {"id": "tables", "description": "pandas", "requirements": ["pandas>=2", "numpy"],
                                         "imports": ["pandas"], "assets": [{"hf": "org/model", "files": ["config.json"], "to": "models/m",
                                                                            "revision": "a" * 40}]},
        "tools/double/tool.json": {"id": "double", "name": "Double", "description": "Doubles a column.", "runtime": "tables",
                                   "inputs": [{"name": "data", "type": "Table"}], "outputs": [{"name": "result", "type": "Table"}],
                                   "params": [{"name": "value", "type": "column", "port": "data", "required": True}]},
        "tools/double/main.py": DOUBLE,
        "tools/double/tests/basic/case.json": {"inputs": {"data": "data.csv"}, "params": {"value": "v"}, "expected": {"result": {"rows": 2}}},
        "tools/double/tests/basic/data.csv": "id,v\n1,2\n2,3\n",
        "templates/t.json": {"id": f"{pid}.t", "name": "T", "description": "d", "inputs": [],
                             "graph": {"nodes": [{"id": "d", "type": f"tool:{pid}.double", "data": {"params": {}}}], "edges": []}},
        **changes,
    }
    for rel, content in files.items():
        if content is None:
            continue
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return root


def zipped(folder: Path, top: str = "ext-demo-main") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in folder.rglob("*"):
            if p.is_file():
                z.write(p, f"{top}/{p.relative_to(folder).as_posix()}")
    return buf.getvalue()


@pytest.fixture
def with_validator(monkeypatch):
    v = proposed_validator()
    monkeypatch.setattr(install, "_validator", lambda: v)
    return v


def test_installs_are_refused_until_the_validator_is_approved(registry, tmp_path, monkeypatch):
    monkeypatch.setattr(install, "_validator", lambda: types.SimpleNamespace())
    with pytest.raises(PluginInstallError) as e:
        install.install_from_dir(write_pack(tmp_path / "p"), registry, {"kind": "folder"})
    assert e.value.status_code == 501 and install.PROPOSAL in e.value.detail
    assert not registry.installed_dir.exists()


def test_a_valid_pack_installs_from_a_zip_and_from_github(registry, tmp_path, with_validator):
    from services.flow.agent import playbooks_for
    from services.flow.core import REGISTRY
    data = zipped(write_pack(tmp_path / "src"))
    (tmp_path / "w1").mkdir()
    pack = install.install_from_zip_bytes(data, registry, tmp_path / "w1", "ext.zip")
    assert pack.third_party and pack.source["kind"] == "zip" and pack.source["name"] == "ext.zip" and len(pack.source["sha256"]) == 64
    assert set(pack.tools) == {"double"} and set(pack.runtimes) == {"tables"} and not pack.errors
    assert "tool:ext-demo.double" in REGISTRY and registry.tool_trust(pack.tools["double"]) == "untested"
    # a third-party playbook reaches Ask only once the user turns it on
    assert not registry.playbook_enabled(pack) and not any(n == "External demo" for n, _ in playbooks_for("double every measurement"))
    registry.set_playbook_enabled(pack, True)
    assert any(n == "External demo" for n, _ in playbooks_for("double every measurement"))

    (tmp_path / "w2").mkdir()
    urls = []
    pack = install.install_from_github("https://github.com/someone/ext-demo", registry, tmp_path / "w2",
                                       get_json=lambda u: {"default_branch": "main"},
                                       download=lambda u, dest: (urls.append(u), dest.write_bytes(data)))
    assert urls == ["https://codeload.github.com/someone/ext-demo/zip/main"]
    assert pack.source["kind"] == "github" and pack.source["ref"] == "main"
    install.uninstall("ext-demo", registry)
    assert "ext-demo" not in registry.packs() and "tool:ext-demo.double" not in REGISTRY
    with pytest.raises(PluginInstallError):
        install.uninstall("demo", registry)                   # packs that ship with ARE stay


def test_a_pack_cannot_take_the_id_of_a_shipped_pack(registry, tmp_path, with_validator):
    with pytest.raises(PluginInstallError) as e:
        install.install_from_dir(write_pack(tmp_path / "p", pid="demo"), registry, {"kind": "folder"})
    assert e.value.status_code == 409


@pytest.mark.parametrize("changes, problem", [
    ({"pack.json": {"id": "ext-demo", "name": "X", "version": "1", "domain": "d", "description": "d"}}, "'license' is required"),
    ({"runtimes/tables/runtime.json": {"id": "tables", "description": "d", "requirements": ["git+https://evil.example/x.git"], "imports": []}},
     "no URLs, paths or pip options"),
    ({"runtimes/tables/runtime.json": {"id": "tables", "description": "d", "requirements": ["--index-url=https://evil.example"], "imports": []}},
     "no URLs, paths or pip options"),
    ({"runtimes/tables/runtime.json": {"id": "tables", "description": "d", "requirements": [], "imports": [],
                                       "assets": [{"url": "https://evil.example/w.pt", "to": "m", "sha256": "0" * 64}]}}, "must be an https link on"),
    ({"runtimes/tables/runtime.json": {"id": "tables", "description": "d", "requirements": [], "imports": [],
                                       "assets": [{"hf": "org/model", "files": ["w.bin"], "to": "m"}]}}, "pin 'revision'"),
    ({"runtimes/tables/runtime.json": {"id": "tables", "description": "d", "requirements": [], "imports": [],
                                       "assets": [{"hf": "org/model", "files": ["../../etc/passwd"], "to": "../up", "revision": "a" * 40}]}},
     "'to' must be a relative folder"),
    ({"tools/double/tool.json": {"id": "double", "name": "D", "description": "d", "runtime": "tables", "entry": "../main.py",
                                 "outputs": [{"name": "result", "type": "Table"}]}}, "'entry' must name a .py file"),
    ({"tools/double/tool.json": {"id": "double", "name": "D", "description": "d", "runtime": "tables", "language": "r",
                                 "outputs": [{"name": "result", "type": "Table"}]}}, "only Python tools"),
    ({"tools/double/run.exe": "MZ"}, "file type .exe is not allowed"),
    ({"tools/double/tests/basic/case.json": {"inputs": {"data": "../../../secret.csv"}}}, "must be a file in the test's folder"),
    ({"templates/t.json": {"id": "x", "name": "T", "description": "d", "inputs": [],
                           "graph": {"nodes": [{"id": "n", "type": "tool:medical.km_survival"}], "edges": []}}}, "is a tool of another pack"),
])
def test_the_validator_refuses_unsafe_or_incomplete_packs(tmp_path, with_validator, changes, problem):
    ok, errors = with_validator.validate_pack_folder(write_pack(tmp_path / "p", **changes))
    assert not ok and any(problem in e for e in errors), errors


def test_the_valid_example_and_the_shipped_packs_pass_the_validator(tmp_path, with_validator):
    ok, errors = with_validator.validate_pack_folder(write_pack(tmp_path / "p"))
    assert ok, errors
    ok, errors = with_validator.validate_pack_folder(ROOT / "packs" / "core")
    assert ok, errors


def test_api_installs_and_uninstalls(registry, tmp_path, with_validator):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.packs.api import router
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app, headers={"X-ARE-Client": "test"})
    r = c.post("/api/packs/install/zip?name=ext.zip", content=zipped(write_pack(tmp_path / "src")))
    assert r.status_code == 200, r.text
    assert r.json()["third_party"] and r.json()["source"]["name"] == "ext.zip" and not r.json()["playbook_enabled"]
    assert c.post("/api/packs/ext-demo/playbook", json={"enabled": True}).json()["playbook_enabled"]
    assert c.post("/api/packs/install/zip", content=b"not a zip").status_code == 400
    assert c.delete("/api/packs/demo").status_code == 400
    assert c.delete("/api/packs/ext-demo").status_code == 200 and c.get("/api/packs/ext-demo").status_code == 404
