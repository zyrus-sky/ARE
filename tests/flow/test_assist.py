"""Canvas assistant (implementation_plan.md §16): turns keep canvas ids and report what changed, questions change
nothing, the host test-runs and repairs from real engine errors, untestable pipelines are only checked, papers come
from intake's text, agy is tried first, and the /api/assist routes."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.data import ingest
from services.data.catalog import Catalog
from services.flow import assist, engine, llm

H = {"X-ARE-Client": "test"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from services.data import api
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(api, "_catalog", cat)
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    csv = tmp_path / "sales.csv"
    rows = ["region,product,price,qty"]
    for d in range(1, 41):
        rows.append(f"{'North' if d % 2 else 'South'},{'A' if d % 3 else 'B'},{10 + d % 7},{d % 5 + 1}")
    csv.write_text("\n".join(rows) + "\n", encoding="utf-8")
    [info] = ingest.import_file(cat, csv)
    return {"cat": cat, "sales": info.id, "tmp": tmp_path}


class Scripted:
    """A fake model: answers come from ``outs`` in order (the last one repeats). Records every prompt."""

    def __init__(self, *outs):
        self.outs = list(outs)
        self.prompts: list[tuple[str, str]] = []

    def __call__(self, system, user, schema):
        self.prompts.append((system, user))
        return (self.outs.pop(0) if len(self.outs) > 1 else self.outs[0]), "agy:fake"


class FakeMethods:
    """Records the method jobs a paper turn starts for its gaps (§18)."""

    def __init__(self):
        self.started: list[tuple[str, str]] = []

    def submit(self, paper_job, focus=""):
        self.started.append((paper_job, focus))
        return SimpleNamespace(id=f"m{len(self.started)}")


def make(isolated, complete, intake=None, methods=None):
    return assist.AssistStore(isolated["tmp"] / "assist", complete=complete, catalog=isolated["cat"], intake=intake,
                              methods=methods or FakeMethods())


# The canvas as the user has it: ids made by the Canvas, with characters a fresh id would not have
CANVAS_SRC = "dataset_source_lx3k1:0"


def canvas(ds):
    return {"nodes": [{"id": CANVAS_SRC, "type": "dataset_source", "position": {"x": 0, "y": 0},
                       "data": {"label": "Sales", "params": {"dataset": ds}}}],
            "edges": []}


def add_chart(ds_params=None, field="qty"):
    return {"reply": "Added a sum of units by region and a bar chart.", "change": True, "title": "Units by region",
            "nodes": [{"id": CANVAS_SRC, "type": "dataset_source", "params": ds_params or {}, "why": "data"},
                      {"id": "agg", "type": "aggregate", "params": {"group_by": ["region"], "aggregations": [{"fn": "sum", "field": field, "alias": "units"}]}, "why": "sum"},
                      {"id": "chart", "type": "chart", "params": {"mark": "bar", "x": "region", "y": ["units"]}, "why": "plot"}],
            "edges": [{"source": CANVAS_SRC, "sourceHandle": "out", "target": "agg", "targetHandle": "in"},
                      {"source": "agg", "sourceHandle": "out", "target": "chart", "targetHandle": "in"}]}


def test_change_keeps_canvas_ids_and_settings_and_reports_the_diff(isolated):
    fake = Scripted(add_chart())                     # the model leaves out the source's parameters
    c = make(isolated, fake).send("Sum units by region and chart it", canvas(isolated["sales"]), background=False)
    t = c.turns[-1]
    assert t.status == "done", t.error
    ch = t.change
    ids = [n["id"] for n in ch["graph"]["nodes"]]
    assert CANVAS_SRC in ids                          # kept as it was, not re-slugged
    src = next(n for n in ch["graph"]["nodes"] if n["id"] == CANVAS_SRC)
    assert src["data"]["params"]["dataset"] == isolated["sales"]     # the setting the model did not repeat is kept
    assert (ch["added"], ch["changed"], ch["removed"]) == (["agg", "chart"], [], [])
    assert ch["tested"] and engine.get_run(ch["run_id"]).status == "done"
    assert [s["state"] for s in t.stages] == ["done", "done", "done"]
    assert t.backend == "agy:fake" and "Pipeline on the canvas" in fake.prompts[0][1]
    assert CANVAS_SRC in fake.prompts[0][1] and "sales" in fake.prompts[0][1].lower()


def test_a_question_changes_nothing(isolated):
    fake = Scripted({"reply": "The Dataset node reads the sales table.", "change": False})
    t = make(isolated, fake).send("What does this do?", canvas(isolated["sales"]), background=False).turns[-1]
    assert t.status == "done" and t.change is None and t.reply.startswith("The Dataset node")
    assert [s["state"] for s in t.stages if s["key"] in ("check", "test")] == ["skipped", "skipped"]


def test_a_failing_test_run_is_repaired_from_the_engine_error(isolated):
    fake = Scripted(add_chart(field="qtty"), add_chart(field="qty"))
    t = make(isolated, fake).send("Sum units by region", canvas(isolated["sales"]), background=False).turns[-1]
    assert t.status == "done", t.error
    assert [s["key"] for s in t.stages] == ["plan", "fix", "check", "test"]
    assert all(s["state"] == "done" for s in t.stages)
    assert "qtty" in fake.prompts[1][1] and "Return a corrected complete plan" in fake.prompts[1][1]
    assert "received columns" in fake.prompts[1][1]


def test_conversation_history_and_a_second_turn(isolated):
    fake = Scripted(add_chart(), {"reply": "Removed the chart.", "change": True,
                                  "nodes": add_chart()["nodes"][:2], "edges": add_chart()["edges"][:1]})
    st = make(isolated, fake)
    c = st.send("Sum units by region and chart it", canvas(isolated["sales"]), background=False)
    first = c.turns[-1].change["graph"]
    c = st.send("Remove the chart", first, cid=c.id, background=False)
    assert len(c.turns) == 2 and c.turns[-1].change["removed"] == ["chart"]
    assert "Conversation so far" in fake.prompts[-1][1] and "added agg, chart" in fake.prompts[-1][1]


def test_untestable_pipelines_are_checked_not_run(isolated):
    out = add_chart()
    out["nodes"][0]["params"] = {}
    fake = Scripted(out)
    empty_src = {"nodes": [], "edges": []}             # a new pipeline with no dataset chosen
    t = make(isolated, fake).send("Sum units by region", empty_src, background=False).turns[-1]
    assert t.status == "done", t.error
    test = next(s for s in t.stages if s["key"] == "test")
    assert test["state"] == "skipped" and "no dataset chosen" in test["detail"]
    assert t.change["tested"] is False and any("not set yet" in n for n in t.change["notes"])
    assert t.change["graph"]["nodes"][0]["id"] == "dataset_source_lx3k1_0"   # new ids are slugged


def test_an_unknown_node_type_is_repaired_then_reported(isolated):
    bad = {"reply": "x", "change": True, "nodes": [{"id": "z", "type": "no_such_node", "params": {}, "why": "?"}], "edges": []}
    t = make(isolated, Scripted(bad)).send("Do something", canvas(isolated["sales"]), background=False).turns[-1]
    assert t.status == "error" and "unknown node type" in t.error
    assert sum(1 for s in t.stages if s["key"] in ("plan", "fix")) == 2


class FakeIntake:
    def __init__(self, text: str | None, abstract: str | None = None):
        self.text = text
        paper = SimpleNamespace(title="Sleep deprivation and reaction time", abstract=abstract)
        self.job = SimpleNamespace(status="running", error=None, readiness=SimpleNamespace(paper=paper),
                                   query="arxiv:1234", stages=[SimpleNamespace(name="resolving", state="done", detail="ok")])

    def get(self, job_id):
        return self.job if job_id == "job1" else None

    def paper_text(self, job_id, refetch=False):
        return self.text


def test_a_paper_turn_plans_from_the_text_intake_read(isolated):
    out = {**add_chart(), "gaps": ["The paper's mixed model with random slopes per subject."]}
    fake = Scripted(out)
    intake = FakeIntake("<paper_latex>We compare mean reaction times by group.</paper_latex>")
    t = make(isolated, fake, intake).send("", canvas(isolated["sales"]), paper_job="job1", background=False).turns[-1]
    assert t.status == "done", t.error
    assert t.paper == {"job_id": "job1", "title": "Sleep deprivation and reaction time"}
    assert [s["key"] for s in t.stages] == ["paper", "plan", "check", "test"]
    system, user = fake.prompts[0]
    assert "attached a research paper" in system and "<paper title=\"Sleep deprivation" in user
    assert "mean reaction times" in user and "applies this paper" in user
    assert t.change["gaps"] == ["The paper's mixed model with random slopes per subject."]


def test_a_paper_without_text_falls_back_to_its_abstract(isolated):
    fake = Scripted(add_chart())
    t = make(isolated, fake, FakeIntake(None, abstract="Reaction times rise with lost sleep.")).send(
        "", canvas(isolated["sales"]), paper_job="job1", background=False).turns[-1]
    assert t.status == "done"
    assert next(s for s in t.stages if s["key"] == "paper")["detail"] == "Only the abstract was available"
    assert "Reaction times rise" in fake.prompts[0][1]


def test_complete_tries_agy_first_when_preferred(monkeypatch):
    calls = []

    class Claude:
        name = "claude"

        def extract(self, *a):
            calls.append("claude")
            return {"ok": "claude"}

    class Runner:
        def __init__(self, *a, **k):
            self.model_used = "gemini"

        def run(self, schema, prompt):
            calls.append("agy")
            return {"ok": "agy"}

    monkeypatch.setattr(llm.ClaudeExtractor, "create", staticmethod(lambda: Claude()))
    monkeypatch.setattr(llm.agy, "find_agy", lambda: "agy.exe")
    monkeypatch.setattr(llm.agy, "AgyRunner", Runner)
    assert llm.complete("s", "u", {}, prefer="agy") == ({"ok": "agy"}, "agy:gemini") and calls == ["agy"]
    assert llm.complete("s", "u", {}) == ({"ok": "claude"}, "claude") and calls == ["agy", "claude"]


def wait(client, cid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        c = client.get(f"/api/assist/{cid}").json()
        if c["turns"][-1]["status"] != "working":
            return c
        time.sleep(0.05)
    raise AssertionError("turn did not finish")


def test_api(isolated, monkeypatch):
    from services.flow import assist_api
    st = make(isolated, Scripted(add_chart()))
    monkeypatch.setattr(assist, "_store", st)
    app = FastAPI()
    app.include_router(assist_api.router)
    client = TestClient(app)
    g = canvas(isolated["sales"])
    assert client.post("/api/assist", json={"message": "hi", "graph": g}).status_code == 403
    assert client.post("/api/assist", json={"message": "  ", "graph": g}, headers=H).status_code == 400
    assert client.post("/api/assist", json={"message": "x", "graph": g, "dataset_ids": ["nope"]}, headers=H).status_code == 404
    assert client.post("/api/assist", json={"message": "x", "graph": g, "conversation_id": "nope1"}, headers=H).status_code == 404
    r = client.post("/api/assist", json={"message": "Sum units by region", "graph": g}, headers=H)
    assert r.status_code == 202
    c = wait(client, r.json()["id"])
    assert c["turns"][0]["status"] == "done" and c["turns"][0]["change"]["added"] == ["agg", "chart"]
    assert client.delete(f"/api/assist/{c['id']}", headers=H).json() == {"deleted": c["id"]}
    assert client.get(f"/api/assist/{c['id']}").status_code == 404


def test_a_papers_missing_steps_start_method_jobs_and_follow_ups_are_recorded(isolated):
    gaps = ["Profile likelihood confidence intervals (Section 5.1.2).", "Likelihood-ratio test between fm1 and fm2."]
    methods = FakeMethods()
    st = make(isolated, Scripted({**add_chart(), "gaps": gaps}), FakeIntake("<paper_latex>Mixed models.</paper_latex>"), methods)
    c = st.send("", canvas(isolated["sales"]), paper_job="job1", background=False)
    t = c.turns[-1]
    assert t.status == "done", t.error
    assert t.gap_jobs == [{"gap": gaps[0], "job_id": "m1"}, {"gap": gaps[1], "job_id": "m2"}]
    assert [p for p, _ in methods.started] == ["job1", "job1"]
    for (_, focus), g in zip(methods.started, gaps):   # each job is told what the pipeline has, to take its data directly
        assert focus.startswith(f"Only this step of the paper's analysis: {g}") and "The tool will be added to this pipeline" in focus
        assert "region (VARCHAR)" in focus and "qty (BIGINT)" in focus and "intermediate" in focus
    # the Canvas places an approved node with a follow-up turn, recorded so it happens once
    c = st.send("Place the new node for the likelihood-ratio test", t.change["graph"], cid=c.id, for_job="m2", background=False)
    assert c.turns[-1].for_job == "m2" and c.turns[-1].gap_jobs == []
    # without a paper, or when asked not to, nothing is started
    methods2 = FakeMethods()
    st2 = make(isolated, Scripted({**add_chart(), "gaps": gaps}), FakeIntake("<paper_latex>x</paper_latex>"), methods2)
    st2.send("", canvas(isolated["sales"]), paper_job="job1", background=False, implement_gaps=False)
    assert methods2.started == []


def test_a_gap_job_that_cannot_start_is_reported_not_fatal(isolated):
    class Broken:
        def submit(self, paper_job, focus=""):
            raise RuntimeError("the My methods pack is missing")
    st = make(isolated, Scripted({**add_chart(), "gaps": ["A step."]}), FakeIntake("<paper_latex>x</paper_latex>"), Broken())
    t = st.send("", canvas(isolated["sales"]), paper_job="job1", background=False).turns[-1]
    assert t.status == "done" and t.gap_jobs == [{"gap": "A step.", "job_id": None, "error": "the My methods pack is missing"}]
