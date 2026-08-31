"""Tailoring pack tools (§13): the model's copy is checked, tested on the original's kept golden cases, repaired from
the sandbox output, and installed only when the user approves.

The model is a scripted fake; the sandbox is replaced by a runner that executes on the host (as in test_packs.py).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from services.packs import tailor
from services.sandbox.container.runner import RunResult
from test_packs import DOUBLE, host_runner, pack_dir, registry  # noqa: F401 (fixtures)

ROUNDED = DOUBLE.replace('''                        "label": "x" + df["id"].astype(str)})''',
                         '''                        "label": "x" + df["id"].astype(str)})
    out["doubled"] = out["doubled"].round(int(p.get("digits", 2)))''')
TRIPLED = DOUBLE.replace('float(p.get("factor", 2))', "3.0")
BAD_IMPORT = "import nonexistent_pkg_xyz\n" + DOUBLE

MANIFEST = {
    "inputs": [{"name": "data", "type": "Table"}], "outputs": [{"name": "result", "type": "Table"}],
    "params": [{"name": "value", "type": "column", "port": "data", "required": True}, {"name": "factor", "type": "float", "default": 2},
               {"name": "digits", "type": "int", "default": 2, "label": "Decimals"}],
}


def answer(code: str, **kw) -> dict:
    return {"id": "double_rounded", "name": "Double (rounded)", "description": "Doubles a column and rounds it.",
            "summary": "Rounds the doubled values to a chosen number of decimals.", **MANIFEST, "code": code,
            "keep_cases": ["basic"], "dropped_cases": [], **kw}


def sandbox_runner(image, command, inputs_dir, outputs_dir, **kw) -> RunResult:
    """host_runner for tool scripts, plus the import check (``python -c ...``) with /in mapped to the staged folder."""
    if command[1] == "-c":
        args = [a.replace("/in", str(inputs_dir)) if a.startswith("/in") else a for a in command[2:]]
        r = subprocess.run([sys.executable, "-c", *args], capture_output=True, text=True, timeout=60, env=dict(os.environ))
        return RunResult("ok" if r.returncode == 0 else "error", r.returncode, r.stdout, r.stderr, 0.1)
    return host_runner(image, command, inputs_dir, outputs_dir, **kw)


class Model:
    def __init__(self, *answers: dict):
        self.answers, self.prompts = list(answers), []

    def __call__(self, system, user, schema, timeout):
        self.prompts.append(user)
        return self.answers.pop(0), "fake-model"


@pytest.fixture
def built(registry, monkeypatch):
    monkeypatch.setattr(registry, "runtime_image", lambda pack, rid: "are-block/demo-core:abc")
    return registry


def store(reg, tmp_path, model) -> tailor.TailorStore:
    return tailor.TailorStore(reg, tmp_path / "tailor", complete=model, runner=sandbox_runner)


def test_a_tested_copy_waits_for_review_and_is_installed_on_approval(built, tmp_path):
    from services.flow.core import REGISTRY
    model = Model(answer(ROUNDED))
    s = store(built, tmp_path, model)
    job = s.submit("demo.double", "Round the doubled values to two decimals", wait=True)
    assert job.status == "review", job.error
    assert (job.variant_id, job.trust, job.kept_cases, job.backend) == ("double_rounded", "tested", ["basic"], "fake-model")
    assert "+    out[\"doubled\"] = out[\"doubled\"].round" in job.diff["main.py"] and '"digits"' in job.diff["tool.json"]
    # the model saw the original's code, the helper module, the runtime's packages and the golden cases
    prompt = model.prompts[0]
    assert "def main():" in prompt and "def write_table" in prompt and "pandas" in prompt and '"basic"' in prompt
    assert built.tool("demo.double_rounded") is None and "tool:demo.double_rounded" not in REGISTRY   # nothing installed yet

    job = s.approve(job.id)
    assert job.status == "approved"
    tool = built.tool("demo.double_rounded")
    assert tool.origin["derived_from"] == "demo.double" and tool.origin["request"].startswith("Round")
    assert built.tool_trust(tool) == "tested"          # the approved files are the ones that were tested
    assert "tailored" in tool.spec.tags and tool.spec.runtime == "core"
    node = REGISTRY["tool:demo.double_rounded"]
    assert node.badge["tailored_from"] == "demo.double" and "Tailored from demo.double" in node.description
    assert not s.staged(job.id).exists()
    with pytest.raises(tailor.TailorError):
        s.approve(job.id)

    s.remove_variant("demo.double_rounded")
    assert built.tool("demo.double_rounded") is None and "tool:demo.double_rounded" not in REGISTRY
    with pytest.raises(tailor.TailorError):
        s.remove_variant("demo.double")                # shipped tools cannot be removed this way


def test_missing_imports_and_failing_cases_go_back_to_the_model(built, tmp_path):
    model = Model(answer(BAD_IMPORT), answer(TRIPLED), answer(ROUNDED))
    job = store(built, tmp_path, model).submit("demo.double", "Round the doubled values", wait=True)
    assert job.status == "review" and job.attempts == 3 and job.trust == "tested", job.error
    assert "'nonexistent_pkg_xyz' cannot be imported on the runtime image" in model.prompts[1]
    assert "Kept test cases that failed in the sandbox" in model.prompts[2] and "doubled[3] = -3.0, expected -2.0" in model.prompts[2]
    assert any("basic: fail" in e["text"] for e in job.log)


def test_a_copy_that_still_fails_is_reviewable_but_marked_failed(built, tmp_path):
    job = store(built, tmp_path, Model(*[answer(TRIPLED)] * 3)).submit("demo.double", "Triple instead", wait=True)
    assert job.status == "review" and job.trust == "failed" and job.tests["status"] == "fail"


def test_dropping_a_case_is_explained_and_leaves_the_copy_untested(built, tmp_path):
    a = answer(TRIPLED, id="triple", keep_cases=[], dropped_cases=[{"case": "basic", "reason": "it checks doubling"}])
    s = store(built, tmp_path, Model(a))
    job = s.submit("demo.double", "Triple instead of double", wait=True)
    assert job.status == "review" and job.trust == "untested" and job.dropped_cases == {"basic": "it checks doubling"}
    job = s.reject(job.id)
    assert job.status == "rejected" and not s.staged(job.id).exists() and built.tool("demo.triple") is None


def test_check_refuses_unusable_proposals(built):
    parent = built.tool("demo.double")
    spec, problems = tailor.check(parent, answer(DOUBLE, id="double", inputs=[{"name": "table", "type": "Table"}]), set(built.packs()["demo"].tools))
    assert spec.id == "double_2"                         # never overwrites the original
    assert "kept case 'basic' feeds input 'data', which the new tool does not have" in problems
    _, problems = tailor.check(parent, answer("def main(:\n"), set())
    assert any("syntax error" in p for p in problems)
    spec, problems = tailor.check(parent, answer(DOUBLE, outputs=[{"name": "result", "type": "NotAType"}]), set())
    assert spec is None and "manifest is invalid" in problems[0]
    _, problems = tailor.check(parent, answer(DOUBLE, keep_cases=["basic", "ghost"]), set())
    assert problems == ["keep_cases names 'ghost', which is not a test case of the original"]


def test_unusable_answers_fail_the_job(built, tmp_path):
    bad = answer(DOUBLE, outputs=[{"name": "result", "type": "NotAType"}])
    job = store(built, tmp_path, Model(bad, bad, bad)).submit("demo.double", "anything", wait=True)
    assert job.status == "failed" and "did not produce a usable tool" in job.error


def test_api_serves_code_and_review(built, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.packs.api import router
    app = FastAPI()
    app.include_router(router)
    s = store(built, tmp_path, Model(answer(ROUNDED)))
    monkeypatch.setattr(tailor, "_store", s)
    c = TestClient(app, headers={"X-ARE-Client": "test"})
    code = c.get("/api/packs/tools/demo.double/code").json()
    assert "def main():" in code["files"]["main.py"] and "tests/basic/case.json" in code["files"] and "lib/are_io.py" in code["lib"]
    assert c.post("/api/packs/tools/demo.double/tailor", json={"request": " "}).status_code == 400
    job = s.submit("demo.double", "Round it", wait=True)
    assert c.get(f"/api/packs/tailor/{job.id}").json()["status"] == "review"
    assert c.post(f"/api/packs/tailor/{job.id}/approve").json()["status"] == "approved"
    assert c.post(f"/api/packs/tailor/{job.id}/approve").status_code == 409
    listed = {t["key"]: t for p in c.get("/api/packs").json() for t in p["tools"]}
    assert listed["demo.double_rounded"]["origin"]["derived_from"] == "demo.double" and listed["demo.double_rounded"]["trust"] == "tested"
    assert c.delete("/api/packs/tools/demo.double_rounded").status_code == 200
    assert c.delete("/api/packs/tools/demo.double").status_code == 400


def test_ask_keeps_only_tailor_suggestions_for_installed_tools(built):
    from services.flow.agent import tailor_suggestions
    plan = {"tailor": [{"tool": "tool:demo.double", "request": "  round   the values "}, {"tool": "demo.ghost", "request": "x"},
                       {"tool": "demo.double", "request": ""}, "junk"]}
    assert tailor_suggestions(plan) == [{"tool": "demo.double", "name": "Double", "request": "round the values"}]
    assert tailor_suggestions({}) == []
