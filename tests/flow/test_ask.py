"""Ask (F4): suggestions without an LLM, question → plan → run → answer, repair from real engine errors, plan checks,
and the Ask / Home / Activity API."""

from __future__ import annotations

import json
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.data import ingest
from services.data.catalog import Catalog
from services.flow import agent, engine, llm


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from services.data import api
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(api, "_catalog", cat)
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    csv = tmp_path / "sales.csv"
    rows = ["region,product,price,qty,day,lat,lon"]
    for d in range(1, 41):
        rows.append(f"{'North' if d % 2 else 'South'},{'A' if d % 3 else 'B'},{10 + d % 7},{d % 5 + 1},2026-01-{(d % 28) + 1:02d},{10 + d / 10},{70 + d / 10}")
    csv.write_text("\n".join(rows) + "\n", encoding="utf-8")
    [info] = ingest.import_file(cat, csv)
    return {"cat": cat, "sales": info.id, "tmp": tmp_path}


def no_llm(system, user, schema):
    raise llm.LLMUnavailable("none in tests")


class Scripted:
    """A fake model: plans come from ``plans`` in order; answer requests get a fixed answer. Records every prompt."""

    def __init__(self, *plans):
        self.plans = list(plans)
        self.prompts: list[tuple[str, str]] = []

    def __call__(self, system, user, schema):
        self.prompts.append((system, user))
        if "caveats" in schema["required"]:
            return {"answer": "North sells more units than South.", "caveats": ["Only 40 rows."]}, "fake"
        return self.plans.pop(0) if len(self.plans) > 1 else self.plans[0], "fake"


def store(isolated, complete):
    return agent.AskStore(isolated["tmp"] / "ask", complete=complete, catalog=isolated["cat"])


def units_plan(ds, field="qty"):
    return {"title": "Units by region", "summary": "Sums units per region.",
            "nodes": [{"id": "src", "type": "dataset_source", "params": {"dataset": ds}, "why": "data"},
                      {"id": "agg", "type": "aggregate", "params": {"group_by": ["region"], "aggregations": [{"fn": "sum", "field": field, "alias": "units"}]}, "why": "sum"},
                      {"id": "chart", "type": "chart", "params": {"mark": "bar", "x": "region", "y": ["units"]}, "why": "plot"}],
            "edges": [{"source": "src", "sourceHandle": "out", "target": "agg", "targetHandle": "in"},
                      {"source": "agg", "sourceHandle": "out", "target": "chart", "targetHandle": "in"}],
            "answer": ["chart", "agg"]}


def test_suggestions_run_without_any_llm(isolated):
    info = isolated["cat"].get(isolated["sales"])
    sugg = agent.suggestions([info], 10)
    kinds = {s["kind"] for s in sugg}
    assert {"by_category", "trend", "outliers", "segments", "distribution"} <= kinds
    assert all(s["dataset_id"] == info.id and s["id"] for s in sugg)
    st = store(isolated, no_llm)
    for s in sugg:
        sess = st.start(s["title"], [s["dataset_id"]], plan=s["plan"], origin="suggestion", background=False)
        assert sess.status == "done", (s["kind"], sess.error, sess.log)
        assert sess.run["status"] == "done"
        assert sess.answer == "" and any("No language model" in e["text"] for e in sess.log)
        assert all("position" in n for n in sess.graph["nodes"])


def test_question_is_planned_run_and_answered(isolated):
    fake = Scripted(units_plan(isolated["sales"]))
    sess = store(isolated, fake).start("Which region sells more units?", [isolated["sales"]], background=False)
    assert sess.status == "done", sess.error
    assert sess.attempts == 1 and sess.answer.startswith("North") and sess.caveats == ["Only 40 rows."]
    assert sess.answer_nodes == ["chart", "agg"]
    assert sess.run["states"]["agg"]["outputs"]["out"]["rows"] == 2
    plan_prompt, answer_prompt = fake.prompts[0][1], fake.prompts[1][1]
    assert "region (VARCHAR, dimension" in plan_prompt and "- aggregate [" in plan_prompt
    assert "save_dataset" not in plan_prompt               # side-effect nodes are not offered
    assert '"units"' in answer_prompt and "North" in answer_prompt   # the answer reads real outputs
    assert ": 40 rows" in answer_prompt                                # and knows how much data is behind them
    assert agent._tidy({"a": [0.007500000000009, 25.075000000000003, 3]}) == {"a": [0.0075, 25.08, 3]}


def test_repairs_from_the_engines_real_error(isolated):
    fake = Scripted(units_plan(isolated["sales"], field="quantity"), units_plan(isolated["sales"]))
    sess = store(isolated, fake).start("Units per region?", [isolated["sales"]], background=False)
    assert sess.status == "done", sess.error
    assert sess.attempts == 2
    repair_prompt = fake.prompts[1][1]
    assert "quantity" in repair_prompt and "received columns" in repair_prompt and "qty BIGINT" in repair_prompt
    assert any(e["text"].startswith("Problem: node 'agg'") for e in sess.log)


def test_gives_up_after_the_repair_budget(isolated):
    fake = Scripted(units_plan(isolated["sales"], field="nope"))
    sess = store(isolated, fake).start("Units?", [isolated["sales"]], background=False)
    assert sess.status == "error" and "still fails" in sess.error
    assert sess.attempts == agent.MAX_REPAIRS + 1


def test_question_without_llm_explains_what_to_do(isolated):
    sess = store(isolated, no_llm).start("Units?", [], background=False)
    assert sess.status == "error" and "No language model" in sess.error and "suggestion" in sess.error


def test_check_reports_every_kind_of_problem(isolated):
    cat = isolated["cat"]
    ds = {d.id: d for d in cat.list()}
    name = cat.get(isolated["sales"]).name
    plan = {"nodes": [
        {"id": "Src 1", "type": "dataset_source", "params": {"dataset": name, "bogus": 1}},   # name → id; unknown param
        {"id": "save", "type": "save_dataset", "params": {}},                                   # hidden
        {"id": "x", "type": "no_such_node", "params": {}},
        {"id": "lim", "type": "limit_rows", "params": {"mode": "middle", "n": "5"}},             # bad option; "5" → 5
        {"id": "a", "type": "sort_rows", "params": {"columns": "price"}},                        # str → list
        {"id": "b", "type": "describe", "params": {}}],
        "edges": [{"source": "Src 1", "target": "lim"}, {"source": "a", "target": "b"}, {"source": "b", "target": "a"}]}
    graph, why, answer, problems, notes = agent.check(plan, ds)
    ids = {n["id"]: n for n in graph["nodes"]}
    assert set(ids) == {"src_1", "lim", "a", "b"}
    assert ids["src_1"]["data"]["params"] == {"dataset": isolated["sales"]}
    assert ids["lim"]["data"]["params"] == {"n": 5}
    assert ids["a"]["data"]["params"]["columns"] == ["price"]
    text = "\n".join(problems)
    assert "'save': unknown node type" in text and "no_such_node" in text
    assert "must be one of first, random" in text and "cycle" in text
    assert any("bogus" in n for n in notes)
    assert graph["edges"][0]["sourceHandle"] == "out" and graph["edges"][0]["targetHandle"] == "in"   # handles inferred


def test_sessions_persist_and_interrupted_ones_are_marked(isolated):
    st = store(isolated, Scripted(units_plan(isolated["sales"])))
    sess = st.start("Units?", [isolated["sales"]], background=False)
    again = agent.AskStore(isolated["tmp"] / "ask", catalog=isolated["cat"])
    loaded = again.get(sess.id)
    assert loaded.status == "done" and loaded.answer == sess.answer and loaded.graph == sess.graph
    raw = json.loads((isolated["tmp"] / "ask" / f"{sess.id}.json").read_text(encoding="utf-8"))
    raw["status"] = "running"
    (isolated["tmp"] / "ask" / f"{sess.id}.json").write_text(json.dumps(raw), encoding="utf-8")
    assert again.get(sess.id).status == "error"
    assert [s.id for s in again.list()] == [sess.id]
    assert again.delete(sess.id) and again.list() == []


# ─── API ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(isolated, monkeypatch):
    from services.flow.api import router as flow_router
    from services.flow.ask_api import router as ask_router
    from services.orchestrator.home_api import router as home_router
    monkeypatch.setattr(agent, "_store", store(isolated, Scripted(units_plan(isolated["sales"]))))
    app = FastAPI()
    for r in (flow_router, ask_router, home_router):
        app.include_router(r)
    return TestClient(app)


H = {"X-ARE-Client": "test"}


def wait(client, sid):
    for _ in range(200):
        s = client.get(f"/api/ask/{sid}").json()
        if s["status"] not in agent.ACTIVE:
            return s
        time.sleep(0.05)
    raise AssertionError("session did not finish")


def test_api_ask_flow_and_home(client, isolated):
    sugg = client.get("/api/ask/suggestions").json()
    assert sugg and client.post("/api/ask", json={"suggestion_id": sugg[0]["id"]}).status_code == 403   # header required
    r = client.post("/api/ask", json={"suggestion_id": sugg[0]["id"]}, headers=H)
    assert r.status_code == 202
    s1 = wait(client, r.json()["id"])
    assert s1["status"] == "done" and s1["origin"] == "suggestion" and s1["run"]["status"] == "done"
    s2 = wait(client, client.post("/api/ask", json={"question": "Units by region?"}, headers=H).json()["id"])
    assert s2["answer"].startswith("North")
    assert client.post("/api/ask", json={"question": "  "}, headers=H).status_code == 400
    assert client.post("/api/ask", json={"question": "x", "dataset_ids": ["nope"]}, headers=H).status_code == 404
    assert client.post("/api/ask", json={"suggestion_id": "stale"}, headers=H).status_code == 404
    assert {s["id"] for s in client.get("/api/ask").json()} == {s1["id"], s2["id"]}

    recent = client.get("/api/home/recent?limit=50").json()
    kinds = {(i["kind"], i["id"]) for i in recent}
    assert ("dataset", isolated["sales"]) in kinds and ("ask", s2["id"]) in kinds
    act = client.get("/api/activity?limit=100").json()
    runs = [a for a in act if a["kind"] == "run" and a["id"] == s2["run_id"]]
    assert runs and runs[0]["title"].startswith("Ask run") and all(sp["duration_ms"] is not None for sp in runs[0]["spans"])
    asks = [a for a in act if a["kind"] == "ask" and a["id"] == s2["id"]]
    assert asks and any("Plan proposed" in sp["name"] for sp in asks[0]["spans"])

    assert client.delete(f"/api/ask/{s1['id']}", headers=H).json() == {"deleted": s1["id"]}
    assert client.get(f"/api/ask/{s1['id']}").status_code == 404


def test_api_transcribe(client, monkeypatch):
    from services.flow import ask_api

    class Seg:
        text = " units by region "

    class Info:
        language = "en"

    class Model:
        def transcribe(self, path, vad_filter):
            assert path.endswith(".webm")
            return iter([Seg()]), Info()

    monkeypatch.setattr(ask_api, "_model", lambda: Model())
    r = client.post("/api/ask/transcribe", content=b"\x1aE\xdf\xa3fake", headers={**H, "Content-Type": "audio/webm;codecs=opus"})
    assert r.json() == {"text": "units by region", "language": "en", "model": ask_api.ASR_MODEL}
    assert client.post("/api/ask/transcribe", content=b"", headers=H).status_code == 400
