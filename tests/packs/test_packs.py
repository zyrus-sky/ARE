"""Domain packs (§13): loading, runtime sources, golden tests, jobs, canvas nodes, templates and the shipped packs.

The sandbox is replaced by a runner that executes the tool script on the host with ARE_IN / ARE_OUT pointing at the
staged folders (the tools used here only need pandas).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from services.packs import jobs as jobs_mod, runtimes, tools
from services.packs.registry import PackRegistry
from services.sandbox.container.builder import BuildResult
from services.sandbox.container.runner import RunResult

ROOT = Path(__file__).resolve().parents[2]

DOUBLE = '''import pandas as pd
from are_io import column, need, params, run, table, write_table


def main():
    p = params()
    df = table("data")
    col = need(p, "value")
    out = pd.DataFrame({"id": df["id"], "doubled": column(df, col) * float(p.get("factor", 2)),
                        "label": "x" + df["id"].astype(str)})
    write_table("result", out)


if __name__ == "__main__":
    run(main)
'''


def host_runner(image, command, inputs_dir, outputs_dir, **kw) -> RunResult:
    """Run the staged tool on the host, the way the sandbox would (same layout, no network needed)."""
    entry = Path(inputs_dir) / command[1].removeprefix("/in/")
    env = {**os.environ, "ARE_IN": str(inputs_dir), "ARE_OUT": str(outputs_dir), "PYTHONPATH": str(entry.parent)}
    Path(outputs_dir).mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, str(entry)], env=env, capture_output=True, text=True, timeout=60)
    return RunResult("ok" if r.returncode == 0 else "error", r.returncode, r.stdout, r.stderr, 0.1)


@pytest.fixture
def pack_dir(tmp_path):
    root = tmp_path / "packs" / "demo"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "are_io.py").write_text((ROOT / "packs" / "medical" / "lib" / "are_io.py").read_text(encoding="utf-8"), encoding="utf-8")
    (root / "pack.json").write_text(json.dumps({"id": "demo", "name": "Demo", "version": "1", "domain": "Testing tables",
                                                "description": "d", "playbook": "playbook.md"}), encoding="utf-8")
    (root / "playbook.md").write_text("# Demo\n- double the values\n", encoding="utf-8")
    rt = root / "runtimes" / "core"
    rt.mkdir(parents=True)
    (rt / "runtime.json").write_text(json.dumps({"id": "core", "description": "pandas", "requirements": ["pandas"], "imports": ["pandas"],
                                                 "assets": [{"hf": "org/model", "files": ["config.json"], "to": "models/m"},
                                                            {"url": "https://example.org/w.zip", "unzip": True, "to": "models/w"}]}), encoding="utf-8")
    tool = root / "tools" / "double"
    tool.mkdir(parents=True)
    (tool / "main.py").write_text(DOUBLE, encoding="utf-8")
    (tool / "tool.json").write_text(json.dumps({
        "id": "double", "name": "Double", "description": "Doubles a column.", "runtime": "core",
        "inputs": [{"name": "data", "type": "Table"}], "outputs": [{"name": "result", "type": "Table"}],
        "params": [{"name": "value", "type": "column", "port": "data", "required": True}, {"name": "factor", "type": "float", "default": 2}],
        "tags": ["doubling"]}), encoding="utf-8")
    case = tool / "tests" / "basic"
    case.mkdir(parents=True)
    pd.DataFrame({"id": [1, 2, 3], "v": [1.5, 2.0, -1.0]}).to_csv(case / "data.csv", index=False)
    pd.DataFrame({"id": [3, 1], "doubled": [-2.0, 3.0]}).to_csv(case / "expected.csv", index=False)
    (case / "case.json").write_text(json.dumps({"description": "doubles", "inputs": {"data": "data.csv"}, "params": {"value": "v"},
                                                "expected": {"result": {"file": "expected.csv", "key": "id", "columns": ["doubled"],
                                                                        "rows": 3, "contains": {"label": ["x2"]},
                                                                        "not_contains": {"label": ["secret"]}, "range": {"doubled": [-5, 5]}}}}),
                                    encoding="utf-8")
    bad = root / "tools" / "broken"
    bad.mkdir()
    (bad / "tool.json").write_text(json.dumps({"id": "broken", "name": "B", "description": "", "runtime": "nope",
                                               "outputs": [{"name": "o", "type": "Table"}]}), encoding="utf-8")
    tdir = root / "templates"
    tdir.mkdir()
    (tdir / "t.json").write_text(json.dumps({
        "id": "demo.double_it", "name": "Double it", "description": "d",
        "inputs": [{"key": "dataset", "label": "Dataset", "kind": "dataset", "targets": [{"node": "data", "param": "dataset"}]}],
        "graph": {"nodes": [{"id": "data", "type": "dataset_source", "data": {"params": {}}},
                            {"id": "dbl", "type": "tool:demo.double", "data": {"params": {"value": "v"}}}],
                  "edges": [{"source": "data", "sourceHandle": "out", "target": "dbl", "targetHandle": "data"}]}}), encoding="utf-8")
    return tmp_path


@pytest.fixture
def registry(pack_dir, monkeypatch):
    reg = PackRegistry(pack_dir / "packs", pack_dir / "data")
    monkeypatch.setattr("services.packs.registry._registry", reg)
    monkeypatch.setattr(runtimes, "CACHE", pack_dir / "data" / "cache")
    monkeypatch.setattr(runtimes, "SOURCES", pack_dir / "data" / "runtimes")
    from services.flow import nodes_tools
    reg.on_change(nodes_tools.sync)
    reg.reload()                              # loads the packs and syncs the canvas tool nodes
    yield reg
    from services.flow.core import REGISTRY
    for k in [k for k in REGISTRY if k.startswith("tool:demo.")]:
        REGISTRY.pop(k)


def fake_fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if url.endswith(".zip"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Dataset1/weights.pth", b"weights")
        dest.write_bytes(buf.getvalue())
    else:
        dest.write_text('{"ok": true}', encoding="utf-8")


def test_loading_reports_bad_tools(registry):
    pack = registry.packs()["demo"]
    assert set(pack.tools) == {"double", "broken"} and set(pack.runtimes) == {"core"} and set(pack.templates) == {"demo.double_it"}
    assert any("unknown runtime nope" in e for e in pack.errors)
    assert "double the values" in pack.playbook()


def test_runtime_source_and_build_go_through_the_builder(registry):
    rt = registry.runtime("demo", "core")
    src, record = runtimes.prepare_source(rt, fetch=fake_fetch)
    assert (src / "requirements.txt").read_text().split() == ["pandas"]
    assert "import pandas" in (src / "main.py").read_text()
    assert (src / "models" / "w" / "Dataset1" / "weights.pth").read_bytes() == b"weights"
    assert (src / "models" / "m" / "config.json").is_file() and all("sha256" in v for v in record.values())

    seen = {}

    class FakeBuilder:
        def build(self, req):
            seen["req"], seen["src"] = req, (src / "main.py").is_file()
            return BuildResult(status="built", image=f"are-block/{req.block_id}:{req.commit[:12]}")
    res, _, content = runtimes.build(rt, fetch=fake_fetch, builder_factory=lambda s: FakeBuilder())
    assert res.status == "built" and len(seen["req"].commit) == 40 and seen["req"].block_id == "demo-core"


def test_pinned_hash_and_zip_slip_are_refused(registry, tmp_path):
    rt = registry.runtime("demo", "core")
    rt.spec.assets[1].sha256 = "0" * 64
    with pytest.raises(ValueError, match="does not match"):
        runtimes.prepare_source(rt, fetch=fake_fetch)
    rt.spec.assets[1].sha256 = None

    def evil(url: str, dest: Path) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../../escape.txt", b"x")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(buf.getvalue())
    rt.spec.assets[1].url = "https://example.org/evil.zip"
    with pytest.raises(ValueError, match="unsafe"):
        runtimes.prepare_source(rt, fetch=evil)


def test_golden_tests_pass_and_fail(registry, tmp_path):
    tool = registry.tool("demo.double")
    assert tools.run_tests(tool, "img", tmp_path / "w", runner=host_runner)["status"] == "pass"
    case = json.loads((tool.folder / "tests" / "basic" / "case.json").read_text())
    case["params"]["factor"] = 3
    (tool.folder / "tests" / "basic" / "case.json").write_text(json.dumps(case))
    result = tools.run_tests(tool, "img", tmp_path / "w2", runner=host_runner)
    assert result["status"] == "fail"
    text = " ".join(result["cases"][0]["problems"])
    assert "doubled[3] = -3.0, expected -2.0" in text and "outside [-5, 5]" in text   # 2 x 3 = 6 leaves the range too


def test_input_errors_reach_the_user_without_a_traceback(registry, tmp_path):
    tool = registry.tool("demo.double")

    def stage(d: Path) -> None:
        pd.DataFrame({"id": [1]}).to_parquet(d / "data.parquet")
    r, _ = tools.execute(tool, "img", {}, stage, tmp_path / "w", runner=host_runner)
    assert r.status == "error" and "ERROR: set the 'value' parameter" in r.stderr and "Traceback" not in r.stderr


def test_runtime_job_builds_tests_and_updates_the_canvas(registry, monkeypatch, pack_dir):
    from services.flow.core import REGISTRY
    assert REGISTRY["tool:demo.double"].badge["trust"] == "untested" and REGISTRY["tool:demo.double"].version.endswith("|unbuilt")
    monkeypatch.setattr(runtimes, "build", lambda rt, log_fn=None, **kw: (BuildResult(status="built", image="are-block/demo-core:abc"), {}, "c" * 40))
    monkeypatch.setattr(tools.test_tool, "__defaults__", (host_runner, tools.test_tool.__defaults__[1]))
    job = jobs_mod.PackJobs(registry, pack_dir / "data" / "jobs").submit("runtime", "demo", "core", wait=True)
    assert job.status == "done", job.error
    assert job.result["tests"] == {"double": "pass"}
    assert registry.runtime_image("demo", "core") == "are-block/demo-core:abc"
    spec = REGISTRY["tool:demo.double"]
    assert spec.badge["trust"] == "tested" and spec.version.endswith("are-block/demo-core:abc")
    assert spec.category == "Demo" and [(p.key, p.type, p.port) for p in spec.params][0] == ("value", "column", "data")


def test_api_lists_packs_and_template_readiness(registry):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.packs.api import router
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    packs = c.get("/api/packs").json()
    assert packs[0]["id"] == "demo" and packs[0]["runtimes"][0]["status"] == "not built"
    t = c.get("/api/templates").json()[0]
    assert t["id"] == "demo.double_it" and not t["ready"] and "runtime demo/core is not built" in t["missing"]
    assert c.post("/api/packs/demo/runtimes/core/build").status_code == 403   # mutations need the client header
    assert c.get("/api/templates/nope").status_code == 404


# ─── the packs shipped in the repository ───────────────────────────────────────

def test_shipped_templates_reference_real_nodes_ports_and_params(monkeypatch):
    from services.flow import engine, nodes_tools  # noqa: F401 — registers every node
    from services.flow.core import REGISTRY
    from services.packs.registry import PackRegistry as Reg
    reg = Reg(ROOT / "packs", ROOT / "data" / "packs")
    monkeypatch.setattr("services.packs.registry._registry", reg)
    nodes_tools.sync()                       # tool nodes of the shipped packs (other tests may have swapped them)
    problems = []
    for pack, t in reg.templates():
        types = {n["id"]: n["type"] for n in t.graph["nodes"]}
        for n in t.graph["nodes"]:
            spec = REGISTRY.get(n["type"])
            if not spec:
                problems.append(f"{t.id}: unknown node {n['type']}")
                continue
            problems += [f"{t.id}: {n['id']}.{k}" for k in n["data"]["params"] if k not in {p.key for p in spec.params}]
        for e in t.graph["edges"]:
            s, d = REGISTRY.get(types.get(e["source"])), REGISTRY.get(types.get(e["target"]))
            if not s or e["sourceHandle"] not in {p.id for p in s.outputs} or not d or e["targetHandle"] not in {p.id for p in d.inputs}:
                problems.append(f"{t.id}: edge {e['source']}.{e['sourceHandle']} -> {e['target']}.{e['targetHandle']}")
        for i in t.inputs:
            for tg in i.targets:
                spec = REGISTRY.get(types.get(tg.node))
                if not spec or tg.param not in {p.key for p in spec.params}:
                    problems.append(f"{t.id}: input {i.key} -> {tg.node}.{tg.param}")
    assert problems == []
    assert len(list(reg.templates())) >= 16


def test_every_shipped_tool_has_golden_tests_and_references(tmp_path):
    from services.packs.registry import PackRegistry as Reg
    reg = Reg(ROOT / "packs", tmp_path)      # shipped packs only: not the tools a user approved (data/packs/variants)
    for pack in reg.packs().values():
        assert pack.errors == [], pack.errors
        for tool in pack.tools.values():
            assert list((tool.folder / "tests").glob("*/case.json")), f"{tool.key} has no golden test"
            if pack.spec.id == "medical":
                assert tool.spec.references, f"{tool.key} cites no method"


# ─── R runtimes and tools ──────────────────────────────────────────────────────

def _add_r(pack_dir):
    root = pack_dir / "packs" / "demo"
    (root / "runtimes" / "rstats").mkdir(parents=True)
    (root / "runtimes" / "rstats" / "runtime.json").write_text(json.dumps({
        "id": "rstats", "language": "r", "description": "R", "r_packages": ["jsonlite", "metafor (>= 4.6)"], "cran_snapshot": "2026-10-01"}))
    tool = root / "tools" / "double_r"
    tool.mkdir(parents=True)
    (tool / "main.R").write_text('source("are_io.R")\nrun(function() write_table("result", table_in("data")))\n')
    (tool / "tool.json").write_text(json.dumps({"id": "double_r", "name": "Double (R)", "description": "d", "runtime": "rstats",
                                                "language": "r", "entry": "main.R", "inputs": [{"name": "data", "type": "Table"}],
                                                "outputs": [{"name": "result", "type": "Table"}]}))
    (root / "lib" / "are_io.R").write_text("# R helpers\n")


def test_an_r_runtime_is_prepared_and_built_as_r(registry, pack_dir, monkeypatch):
    import dataclasses
    from services.sandbox.container.builder import BuildRequest
    py_hash = registry.tool("demo.double").hash
    _add_r(pack_dir)
    registry.reload()
    assert registry.tool("demo.double").hash == py_hash               # an R helper in lib/ does not touch Python tools
    rt = registry.runtime("demo", "rstats")
    assert rt.spec.language == "r" and rt.spec.requirements == []
    src, _ = runtimes.prepare_source(rt, fetch=fake_fetch)
    assert (src / "r-packages.txt").read_text().split() == ["jsonlite", "metafor", "(>=", "4.6)"]
    assert not (src / "requirements.txt").exists() and not (src / "main.py").exists()
    seen = []

    class Builder:
        def build(self, req):
            seen.append(req)
            return BuildResult(status="built", image="are-block/demo-rstats:x")
    if {"language", "r_packages", "r_snapshot"} <= {f.name for f in dataclasses.fields(BuildRequest)}:
        runtimes.build(rt, fetch=fake_fetch, builder_factory=lambda s: Builder())
        assert (seen[0].language, seen[0].r_packages, seen[0].r_snapshot) == ("r", ["jsonlite", "metafor (>= 4.6)"], "2026-10-01")
    else:                                    # the builder change is still a proposal: never build R as Python
        with pytest.raises(ValueError, match="2026-10-04-builder-r-runtimes.diff"):
            runtimes.build(rt, fetch=fake_fetch, builder_factory=lambda s: Builder())
        assert seen == []


def test_tools_get_only_the_helpers_in_their_language(registry, pack_dir, tmp_path):
    _add_r(pack_dir)
    registry.reload()
    r_tool, py_tool = registry.tool("demo.double_r"), registry.tool("demo.double")
    assert tools.command(r_tool) == ["Rscript", "/in/.are/tool/main.R"]
    staged = {}

    def runner(image, command, inputs_dir, outputs_dir, **kw):
        staged[command[0]] = sorted(p.name for p in (Path(inputs_dir) / ".are" / "tool").iterdir())
        return RunResult("ok", 0, "", "", 0.1)
    for tool in (r_tool, py_tool):
        tools.execute(tool, "img", {}, lambda d: None, tmp_path / tool.spec.id, runner=runner)
    assert "are_io.R" in staged["Rscript"] and "are_io.py" not in staged["Rscript"]
    assert "are_io.py" in staged["python"] and "are_io.R" not in staged["python"]
