"""Methods from papers (§17): the model's description of a method is checked against the paper (quotes and numbers),
its tests are written to disk, the tool is tested in the (host-run) sandbox and repaired from failures, fine-tuning
methods are not tested and carry a warning, and approval installs the tool into My methods with the right trust.

The model is a scripted fake; the sandbox is replaced by a runner that executes on the host (as in test_packs.py).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import services.flow.api  # noqa: F401  (registers the built-in nodes the catalog check can name)
from services.packs import methods
from services.packs.registry import PackRegistry
from test_tailor import sandbox_runner

ROOT = Path(__file__).resolve().parents[2]
H = {"X-ARE-Client": "test"}

PAPER = r"""\section{Method}
The body mass index is defined as $\mathrm{BMI} = w / h^{2}$ (Eq. 1), where $w$ is the weight in kilograms and $h$ the
height in metres. For ex-
ample, a person weighing 70 kg and 1.75 m tall has a BMI of 22.86, which lies in the normal range.
Table 2 reports a mean BMI of 24.1 in the cohort."""

GOOD = '''import pandas as pd
from are_io import run, table, write_table


def main():
    df = table("data")
    out = df.copy()
    out["bmi"] = df["weight_kg"] / df["height_m"] ** 2
    write_table("results", out)


if __name__ == "__main__":
    run(main)
'''
WRONG = GOOD.replace('df["height_m"] ** 2', 'df["height_m"] ** 3')


def extract(kind="formula", tests=None) -> dict:
    return {"name": "Body mass index", "kind": kind, "summary": "Weight over height squared.",
            "equations": [{"label": "Eq. 1", "latex": r"\mathrm{BMI} = w / h^{2}", "meaning": "w: kg, h: m"}],
            "inputs": [{"name": "data", "columns": [{"name": "weight_kg"}, {"name": "height_m"}]}], "params": [],
            "outputs": [{"name": "results", "columns": [{"name": "bmi"}]}], "assumptions": ["adults"],
            "tests": tests if tests is not None else [
                {"id": "paper example", "kind": "paper_example", "description": "The worked example", "source": "Section 1",
                 "quote": "a person weighing 70 kg and 1.75 m tall has a BMI of 22.86",
                 "inputs": {"data": [{"weight_kg": 70, "height_m": 1.75}]}, "expected": {"results": {"rows": [{"bmi": 22.86}]}}},
                {"id": "unit height", "kind": "special_case", "description": "With h = 1 the BMI equals the weight",
                 "inputs": {"data": [{"weight_kg": 50, "height_m": 1.0}]}, "expected": {"results": {"rows": [{"bmi": 50}], "rtol": 1e-6}}},
                {"id": "positive", "kind": "invariant", "description": "BMI is positive",
                 "inputs": {"data": [{"weight_kg": 60, "height_m": 1.6}, {"weight_kg": 90, "height_m": 1.9}]},
                 "expected": {"results": {"range": {"bmi": [0, 200]}, "n_rows": 2}}},
                {"id": "invented", "kind": "paper_example", "description": "Not in the paper", "quote": "a BMI of 31.4 was the maximum",
                 "inputs": {"data": [{"weight_kg": 100, "height_m": 1.78}]}, "expected": {"results": {"rows": [{"bmi": 31.4}]}}},
                {"id": "cohort mean", "kind": "paper_example", "description": "A number not in its quote", "quote": "Table 2 reports a mean BMI",
                 "inputs": {"data": [{"weight_kg": 70, "height_m": 1.7}]}, "expected": {"results": {"rows": [{"bmi": 24.22}]}}},
                {"id": "no rows", "kind": "invariant", "description": "An empty table gives an empty result",
                 "inputs": {"data": []}, "expected": {"results": {"n_rows": 0}}},
                {"id": "echo", "kind": "paper_example", "description": "Only repeats its inputs", "quote": "a person weighing 70 kg and 1.75 m tall",
                 "inputs": {"data": [{"weight_kg": 70, "height_m": 1.75}]}, "expected": {"results": {"rows": [{"weight_kg": 70, "height_m": 1.75}]}}},
            ]}


def write(code=GOOD, **kw) -> dict:
    return {"id": "bmi", "name": "Body mass index", "description": "BMI from weight and height.", "summary": "Vectorised Eq. 1.",
            "inputs": [{"name": "data", "type": "Table"}], "outputs": [{"name": "results", "type": "Table"}], "params": [],
            "code": code, "equation_map": [{"equation": "Eq. 1", "code": 'out["bmi"] = df["weight_kg"] / df["height_m"] ** 2'}], **kw}


class Model:
    def __init__(self, *answers: dict):
        self.answers, self.prompts = list(answers), []

    def __call__(self, system, user, schema):
        self.prompts.append((system, user))
        return self.answers.pop(0), "agy:fake"


class FakeIntake:
    def __init__(self, text=PAPER):
        paper = SimpleNamespace(title="Indices of obesity", abstract="BMI.", authors=["A. Quetelet"], year=1832, url=None, arxiv_id="1234.5678")
        self.job = SimpleNamespace(status="done", error=None, query="arxiv:1234.5678", readiness=SimpleNamespace(paper=paper),
                                   stages=[SimpleNamespace(name="resolving", state="done", detail="ok")])
        self.text = text

    def get(self, job_id):
        return self.job if job_id == "paper1" else None

    def paper_text(self, job_id, refetch=False):
        return self.text


@pytest.fixture
def reg(tmp_path, monkeypatch):
    packs = tmp_path / "packs"
    shutil.copytree(ROOT / "packs" / "methods", packs / "methods")
    med = packs / "medical"
    (med / "lib").mkdir(parents=True)
    shutil.copy(ROOT / "packs" / "medical" / "lib" / "are_io.py", med / "lib" / "are_io.py")
    (med / "pack.json").write_text(json.dumps({"id": "medical", "name": "Medical", "version": "1", "domain": "m", "description": "m"}), encoding="utf-8")
    for rid, reqs in (("medical-core", ["pandas", "numpy", "scipy"]), ("clinical-nlp", ["torch", "transformers", "pandas"])):
        (med / "runtimes" / rid).mkdir(parents=True)
        (med / "runtimes" / rid / "runtime.json").write_text(json.dumps({"id": rid, "description": rid, "requirements": reqs,
            **({"assets": [{"hf": "d4data/biomedical-ner-all", "files": ["config.json"], "to": "models/ner"}]} if rid == "clinical-nlp" else {})}), encoding="utf-8")
    r = PackRegistry(packs, tmp_path / "data")
    monkeypatch.setattr("services.packs.registry._registry", r)
    from services.flow import nodes_tools
    r.on_change(nodes_tools.sync)
    r.reload()
    built = {"medical-core", "clinical-nlp"}
    monkeypatch.setattr(r, "runtime_image", lambda pack, rid: f"img:{rid.split('/')[-1]}" if rid.split("/")[-1] in built else None)
    yield r
    from services.flow.core import REGISTRY
    for k in [k for k in REGISTRY if k.startswith(("tool:methods.", "tool:medical."))]:
        REGISTRY.pop(k)


def make(reg, tmp_path, model, intake=None) -> methods.MethodStore:
    return methods.MethodStore(reg, tmp_path / "jobs", complete=model, runner=sandbox_runner, intake=intake or FakeIntake())


def test_quote_and_number_checks():
    assert methods.quote_in_paper("For example, a person weighing 70 kg", PAPER)        # across a hyphenated line break
    assert methods.quote_in_paper(r"defined as $\mathrm{BMI} = w / h^{2}$", PAPER)      # LaTeX commands ignored
    assert not methods.quote_in_paper("a BMI of 31.4 was the maximum", PAPER)
    assert not methods.quote_in_paper("BMI", PAPER)                                     # too short to mean anything
    written = methods.numbers_in("a BMI of 22.86, 1.75 m, 53% and −0.4")
    assert (22.86, 2) in written and (-0.4, 1) in written
    assert methods.value_in(22.857, written) and not methods.value_in(22.9, written)   # rounding to the written decimals
    assert methods.value_in(0.53, written) and methods.value_in(-0.4, written)         # a share written as a percentage


def test_a_formula_is_reproduced_reviewed_and_installed(reg, tmp_path):
    from services.flow.core import REGISTRY
    model = Model(extract(), write())
    s = make(reg, tmp_path, model)
    job = s.submit("paper1", "the BMI formula", wait=True)
    assert job.status == "review", job.error
    assert (job.kind, job.runtime, job.trust, job.tool_id, job.backend) == ("formula", "medical/medical-core", "reproduced", "bmi", "agy:fake")
    kinds = {c["id"]: (c["kind"], c["verified"]) for c in job.cases}
    assert kinds == {"paper_example": ("paper_example", True), "unit_height": ("special_case", False),
                     "positive": ("invariant", False), "cohort_mean": ("derived", False), "echo": ("derived", False),
                     "no_rows": ("invariant", False)}
    assert "only repeat the inputs" in next(c["note"] for c in job.cases if c["id"] == "echo")
    assert "not found in the paper" in job.dropped["invented"]
    assert job.tests["status"] == "pass" and len(job.tests["cases"]) == 6
    assert job.equation_map == [{"equation": "Eq. 1", "code": 'out["bmi"] = df["weight_kg"] / df["height_m"] ** 2', "found": True}]
    assert [(st["key"], st["state"]) for st in job.stages] == [("paper", "done"), ("extract", "done"), ("write", "done"),
                                                                ("test", "done"), ("review", "running")]
    assert next(st for st in job.stages if st["key"] == "test")["detail"] == "6 of 6 checks pass"
    # the writer saw the method, the tests, the runtime's packages and the helper module; the extractor saw the paper
    system, user = model.prompts[0]
    assert "ONE method" in system and "22.86" in user and "The user asks for: the BMI formula" in user
    assert "scipy" in model.prompts[1][1] and "def write_table" in model.prompts[1][1] and '"paper_example"' in model.prompts[1][1]
    assert reg.tool("methods.bmi") is None                          # nothing installed before the review

    job = s.approve(job.id)
    assert job.status == "approved" and job.stages[-1]["state"] == "done"
    tool = reg.tool("methods.bmi")
    assert tool.spec.runtime == "medical/medical-core" and tool.origin["paper_job"] == "paper1" and tool.origin["kind"] == "formula"
    assert reg.runtime("methods", "medical/medical-core").spec.id == "medical-core"   # another pack's runtime
    assert reg.tool_trust(tool) == "reproduced"
    case = json.loads((tool.folder / "tests" / "paper_example" / "case.json").read_text(encoding="utf-8"))
    assert case["reproduces"]["quote"].startswith("a person weighing") and case["expected"]["results"]["rtol"] == 0.01
    assert tool.spec.references[0].text.startswith("A. Quetelet Indices of obesity (1832)")
    node = REGISTRY["tool:methods.bmi"]
    assert node.category == "My methods" and node.badge["from_paper"] == "Indices of obesity"
    assert "Implemented from the paper “Indices of obesity”" in node.description
    with pytest.raises(methods.MethodError):
        s.approve(job.id)


def test_failed_checks_are_repaired_from_the_sandbox_output(reg, tmp_path):
    model = Model(extract(), write(WRONG), write())
    job = make(reg, tmp_path, model).submit("paper1", wait=True)
    assert job.status == "review" and job.trust == "reproduced" and job.attempts == 2
    assert [st["key"] for st in job.stages] == ["paper", "extract", "write", "fix", "test", "review"]
    feedback = model.prompts[2][1]
    assert "Checks that failed in the sandbox" in feedback and "paper_example" in feedback and "** 3" in feedback


def test_a_test_the_model_shows_is_wrong_can_be_dropped_when_repairing(reg, tmp_path):
    bad = extract(tests=[{"id": "wrong", "kind": "special_case", "description": "Mistaken by hand",
                          "inputs": {"data": [{"weight_kg": 50, "height_m": 2.0}]}, "expected": {"results": {"rows": [{"bmi": 25}]}}}])
    model = Model(bad, write(), write(drop_tests=[{"id": "wrong", "reason": "50 / 2^2 is 12.5, not 25"}]))
    job = make(reg, tmp_path, model).submit("paper1", wait=True)
    assert job.status == "review" and job.trust == "untested" and job.cases == []   # nothing left to check: not "tested"
    assert "12.5" in job.dropped["wrong"]


def test_fine_tuning_is_written_but_not_tested_and_warns(reg, tmp_path):
    from services.flow.core import REGISTRY
    ml = extract(kind="ml_training", tests=[{"id": "loss", "kind": "invariant", "description": "loss falls",
                                            "inputs": {"data": []}, "expected": {"results": {"n_rows": 1}}}])
    model = Model(ml, write(id="lora_variant", name="LoRA variant"))
    s = make(reg, tmp_path, model)
    job = s.submit("paper1", wait=True)
    assert job.status == "review" and job.trust == "untested" and job.runtime == "medical/clinical-nlp"
    assert job.warnings == [methods.ML_WARNING] and job.tests == {"status": "none", "cases": []}
    assert "not tested here" in job.dropped["loss"]
    test = next(st for st in job.stages if st["key"] == "test")
    assert test["state"] == "skipped" and "CPU only" in test["detail"]
    assert "/opt/block/src/models/ner" in model.prompts[1][1] and "torch" in model.prompts[1][1]
    s.approve(job.id)
    tool = reg.tool("methods.lora_variant")
    assert reg.tool_trust(tool) == "untested" and "may not handle it" in REGISTRY["tool:methods.lora_variant"].description


def test_unusable_answers_and_missing_imports_go_back_to_the_model(reg, tmp_path):
    no_outputs = {**write(), "outputs": [{"name": "results", "type": "Spreadsheet"}]}   # not a data type: unusable
    model = Model(extract(), no_outputs, write("import nonexistent_pkg_xyz\n" + GOOD), write())
    job = make(reg, tmp_path, model).submit("paper1", wait=True)
    assert job.status == "review" and job.attempts == 3
    assert "could not be used" in model.prompts[2][1] and "nonexistent_pkg_xyz' cannot be imported" in model.prompts[3][1]


def test_failures_end_the_job_and_an_unbuilt_runtime_is_reported(reg, tmp_path, monkeypatch):
    job = make(reg, tmp_path, Model(extract(), write(WRONG), write(WRONG), write(WRONG))).submit("paper1", wait=True)
    assert job.status == "review" and job.trust == "failed"            # the user still sees what failed, and can reject it
    assert make(reg, tmp_path, Model()).reject(job.id).status == "rejected"
    monkeypatch.setattr(reg, "runtime_image", lambda pack, rid: None)
    job = make(reg, tmp_path, Model(extract())).submit("paper1", wait=True)
    assert job.status == "failed" and "runtime is not built" in job.error
    with pytest.raises(methods.MethodError, match="unknown paper"):
        make(reg, tmp_path, Model()).submit("nope")


def test_api(reg, tmp_path, monkeypatch):
    from services.packs import api
    monkeypatch.setattr(methods, "_store", make(reg, tmp_path, Model(extract(), write())))
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    assert client.post("/api/methods", json={"paper_job": "paper1"}).status_code == 403
    assert client.post("/api/methods", json={"paper_job": "nope"}, headers=H).status_code == 400
    job = methods.get_store().submit("paper1", wait=True)
    assert client.get(f"/api/methods/{job.id}").json()["status"] == "review"
    assert client.get("/api/methods").json()[0]["id"] == job.id
    assert client.post(f"/api/methods/{job.id}/maybe", headers=H).status_code == 400
    assert client.post(f"/api/methods/{job.id}/approve", headers=H).json()["status"] == "approved"
    assert client.post(f"/api/methods/{job.id}/approve", headers=H).status_code == 409
    assert client.get("/api/methods/zzz").status_code == 404


def test_a_method_an_existing_node_already_does_is_not_rewritten(reg, tmp_path):
    model = Model({"name": "Bar chart of means", "kind": "formula", "summary": "Plots group means.",
                   "covered_by": {"node": "chart", "reason": "The Chart node draws bars of an aggregated measure."}})
    job = make(reg, tmp_path, model).submit("paper1", "the figure of group means", wait=True)
    assert job.status == "covered" and job.covered_by == {"node": "chart", "label": "Chart",
                                                         "reason": "The Chart node draws bars of an aggregated measure."}
    assert [(st["key"], st["state"]) for st in job.stages] == [("paper", "done"), ("extract", "done"), ("write", "skipped"),
                                                                ("test", "skipped"), ("review", "skipped")]
    assert "Node catalog:" in model.prompts[0][1] and "tool:" not in job.covered_by["node"]
    # a node the model names that is not in the catalog does not count: the method is written as usual
    model = Model({**extract(), "covered_by": {"node": "no_such_node", "reason": "?"}}, write())
    assert make(reg, tmp_path, model).submit("paper1", wait=True).status == "review"


def test_expectations_in_the_shapes_models_write():
    t = {"id": "a", "kind": "special_case", "description": "d", "inputs": {"data": [{"weight_kg": 50, "height_m": 1.0}]}}
    as_list = methods.build_cases({"kind": "formula", "tests": [{**t, "expected": {"results": [{"bmi": 50}]}}]}, PAPER)[0]
    as_row = methods.build_cases({"kind": "formula", "tests": [{**t, "id": "b", "expected": {"results": {"bmi": 50}}}]}, PAPER)[0]
    assert as_list[0]["case"]["expected"]["results"]["file"] == as_row[0]["case"]["expected"]["results"]["file"] == "expected_results.csv"
    unnamed = methods.build_cases({"kind": "formula", "outputs": [{"name": "results"}],
                                   "tests": [{**t, "id": "d", "expected": {"range": {"bmi": [0, 100]}, "n_rows": 1}}]}, PAPER)[0]
    assert unnamed[0]["case"]["expected"] == {"results": {"rtol": 1e-3, "range": {"bmi": [0.0, 100.0]}, "rows": 1}}
    cases, dropped = methods.build_cases({"kind": "formula", "tests": [{**t, "id": "c", "expected": {"results": "about 50"}}]}, PAPER)
    assert not cases and 'it gave: {"results": "about 50"}' in dropped["c"]
