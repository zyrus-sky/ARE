"""Reports (implementation_plan.md §20): data, methods, results and sources from a pipeline's run; charts drawn from
the chart's rows; plugin templates and the v2 placeholders; the sandbox; Markdown, HTML and Word exports; /api/reports."""

from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.data import ingest
from services.data.catalog import Catalog
from services.flow import engine
from services.reports import api as reports_api
from services.reports import pipeline_report
from services.reports.pipeline_report import ReportStore
from services.reports.render import ReportTemplateError, list_templates, md

H = {"X-ARE-Client": "test"}


def n(id, type, **params):
    return {"id": id, "type": type, "data": {"params": params}}


def e(src, dst):
    return {"source": src, "target": dst, "sourceHandle": None, "targetHandle": None}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    from services.data import api
    cat = Catalog(tmp_path / "datasets")
    monkeypatch.setattr(api, "_catalog", cat)
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    csv = tmp_path / "sales.csv"
    rows = ["region,product,price,qty"]
    for d in range(1, 41):
        rows.append(f"{'North' if d % 3 else 'South'},{'A' if d % 2 else 'B'},{10 + d % 7},{d % 5 + 1}")
    csv.write_text("\n".join(rows) + "\n", encoding="utf-8")
    [info] = ingest.import_file(cat, csv)
    graph = {"nodes": [
        n("src", "dataset_source", dataset=info.id),
        n("agg", "aggregate", group_by=["region"], aggregations=[{"fn": "sum", "field": "qty", "alias": "units"}]),
        n("chart", "chart", mark="bar", x="region", y=["units"], agg="sum", title="Units by region"),
        n("sql", "sql_query", sql="SELECT product, avg(price) AS mean_price FROM input GROUP BY product ORDER BY product"),
    ], "edges": [e("src", "agg"), e("agg", "chart"), e("src", "sql")]}
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    return SimpleNamespace(cat=cat, info=info, graph=graph, store=ReportStore(tmp_path / "reports", plugins), plugins=plugins, tmp=tmp_path)


def test_full_report_from_a_pipeline(ws):
    rep = ws.store.create(ws.graph, title="Sales review", pipeline="Sales")
    text = rep["markdown"]
    assert text.startswith("# Sales review")
    assert "## Data" in text and f"**{ws.info.name}** [1]: 40 rows, 4 columns." in text
    assert "File sales.csv." in text
    # methods: every node in run order with the settings it ran with
    assert "2. **Group & aggregate**. Takes Dataset. Group by: `region`; Aggregations: sum(`qty`) as `units`. Ran in" in text
    assert "SQL query" in text and "Ran in" in text
    # results: the chart drawn from its rows, the SQL table's rows
    assert rep["charts"] == 1 and "![Units by region](charts/chart-1.png)" in text
    assert (ws.store.root / rep["id"] / "charts" / "chart-1.png").read_bytes()[:4] == b"\x89PNG"

    assert "| product | mean_price |" in text and "| A | 12.85 |" in text
    # the code ran, in the appendix; the sources; the run made for the report
    assert "```sql\nSELECT product" in text
    assert "## Sources" in text and "- [1] sales: 40 rows, 4 columns; file sales.csv" in text and "(cited in Data, Results)" in text
    assert "Sources: [1]." in text and "- [2]" not in text          # results cite their data, not themselves
    assert rep["ran_now"] and "the pipeline was run to make this report" in text
    assert "Environmental" not in text and "NDVI" not in text


def test_uses_the_run_it_is_given(ws):
    run = engine.register(json.loads(json.dumps(ws.graph)))
    engine.execute(run)
    rep = ws.store.create(ws.graph, title="R", run_id=run.id)
    assert not rep["ran_now"] and rep["run_id"] == run.id and f"run {run.id}" in rep["markdown"]


def test_failed_steps_are_reported(ws):
    g = json.loads(json.dumps(ws.graph))
    g["nodes"][3]["data"]["params"]["sql"] = "SELECT nope FROM input"
    rep = ws.store.create(g, title="F")
    assert "Failed:" in rep["markdown"] and "No result: failed." in rep["markdown"]
    assert any("SQL query" in w for w in rep["warnings"])


def test_markdown_escaping():
    assert md("snake_case and _emph_ *bold* a|b [x](y) <b>") == r"snake_case and \_emph\_ \*bold\* a\|b \[x\](y) \<b\>"


def test_user_text_is_escaped(ws):
    ws.cat.put(ws.info.model_copy(update={"name": "a|b *x* <script>"}))
    rep = ws.store.create(ws.graph, title="T")
    assert md("a|b *x* <script>") in rep["markdown"]
    page = ws.store.export(rep["id"], "html")[0].read_text(encoding="utf-8")
    assert "<script>" not in page


def test_plugin_template_with_v2_placeholders(ws):
    pdir = ws.plugins / "eia"
    (pdir / "report_templates").mkdir(parents=True)
    (pdir / "report_templates" / "summary.md").write_text(
        "# {{ report_title }}\n{{ generated_date }}\n## Summary\n{{ executive_summary }}\n## Method\n{{ methodology }}\n"
        "## Findings\n{{ findings_table }}\n{{ risk_overlay_image }}\n## Sources\n{{ source_citations }}\n{{ not_a_section }}\n",
        encoding="utf-8")
    (ws.tmp / "outside.md").write_text("x", encoding="utf-8")
    (pdir / "plugin.json").write_text(json.dumps({"id": "eia", "name": "EIA plugin", "report_templates": [
        {"id": "summary", "label": "EIA summary", "file": "report_templates/summary.md", "sections": ["methodology", "risk_map"]},
        {"id": "escape", "label": "Escape", "file": "../../outside.md"}]}), encoding="utf-8")
    ids = [t.id for t in list_templates(ws.plugins)]
    assert ids[:2] == ["builtin:brief", "builtin:full"] and "plugin:eia:summary" in ids and "plugin:eia:escape" not in ids
    rep = ws.store.create(ws.graph, title="Site 4", template="plugin:eia:summary")
    text = rep["markdown"]
    assert text.startswith("# Site 4") and "This report covers 1 dataset, 4 steps and 2 results." in text
    assert "1. **Dataset**. Dataset: sales" in text and "| Result | Step | What it holds | Sources |" in text
    assert "![Units by region](charts/chart-1.png)" in text and "- [1] " in text
    assert rep["unfilled"] == ["risk_map"]


def test_templates_are_sandboxed(ws):
    pdir = ws.plugins / "bad"
    pdir.mkdir()
    (pdir / "t.md").write_text("{{ ''.__class__.__mro__[1].__subclasses__() }}", encoding="utf-8")
    (pdir / "plugin.json").write_text(json.dumps({"report_templates": [{"id": "t", "file": "t.md"}]}), encoding="utf-8")
    with pytest.raises(ReportTemplateError):
        ws.store.create(ws.graph, title="x", template="plugin:bad:t")
    assert not any(ws.store.root.iterdir())                 # nothing is left behind


def test_exports(ws):
    rep = ws.store.create(ws.graph, title="Exports")
    path, media = ws.store.export(rep["id"], "html")
    page = path.read_text(encoding="utf-8")
    assert media == "text/html" and '<img src="data:image/png;base64,' in page and "<table>" in page and "<title>Exports</title>" in page
    assert "Content-Security-Policy\" content=\"default-src 'none'" in page
    path, _ = ws.store.export(rep["id"], "docx")
    from docx import Document
    doc = Document(str(path))
    assert doc.paragraphs[0].text == "Exports" and len(doc.tables) == 1 and len(doc.inline_shapes) == 1
    path, media = ws.store.export(rep["id"], "md")
    assert media == "application/zip"
    with zipfile.ZipFile(path) as z:
        assert sorted(z.namelist()) == ["charts/chart-1.png", "report.md"]
    with pytest.raises(pipeline_report.ReportError):
        ws.store.export(rep["id"], "pdf")


def test_api(ws, monkeypatch):
    monkeypatch.setattr(pipeline_report, "_store", ws.store)
    app = FastAPI()
    app.include_router(reports_api.router)
    c = TestClient(app)
    assert {"builtin:full", "builtin:brief"} <= {t["id"] for t in c.get("/api/reports/templates").json()}
    assert c.post("/api/reports", json={"graph": ws.graph}).status_code == 403
    assert c.post("/api/reports", json={}, headers=H).status_code == 400
    rep = c.post("/api/reports", json={"graph": ws.graph, "pipeline_name": "Sales", "template": "builtin:brief"}, headers=H).json()
    assert rep["title"] == "Sales" and rep["template"] == "builtin:brief" and "## How it was made" in rep["markdown"]
    assert c.get("/api/reports").json()[0]["id"] == rep["id"]
    view = c.get(f"/api/reports/{rep['id']}/view")
    assert view.status_code == 200 and "default-src 'none'" in view.headers["content-security-policy"]
    dl = c.get(f"/api/reports/{rep['id']}/download?format=docx")
    assert dl.status_code == 200 and 'filename="Sales.docx"' in dl.headers["content-disposition"]
    assert c.get("/api/reports/../x").status_code in (400, 404)
    assert c.get("/api/reports/zzzzzzzzzzzz").status_code == 400
    assert c.post("/api/reports", json={"graph": ws.graph, "template": "builtin:nope"}, headers=H).status_code == 400

    # an Ask answer: its question, answer and caveats, and only its answer nodes as results
    run = engine.register(json.loads(json.dumps(ws.graph)), source="ask")
    engine.execute(run)
    session = SimpleNamespace(graph=ws.graph, run_id=run.id, answer="The North sold more units.", caveats=["Only 40 rows."],
                              answer_nodes=["chart"], question="Where were more units sold?", title="Units by region",
                              to_dict=lambda: {"run": run.to_dict()})
    from services.flow import agent
    monkeypatch.setattr(agent, "get_store", lambda: SimpleNamespace(get=lambda sid: session if sid == "s1" else None))
    rep = c.post("/api/reports", json={"ask_session": "s1"}, headers=H).json()
    text = rep["markdown"]
    assert rep["source"] == "ask" and rep["title"] == "Units by region"
    assert "**Question:** Where were more units sold?" in text and "The North sold more units." in text and "- Only 40 rows." in text
    assert "Written by the Ask agent" in text
    results = text.split("## Results")[1].split("## Sources")[0]
    assert results.count("### ") == 1 and "mean_price" not in results
    assert c.post("/api/reports", json={"ask_session": "nope"}, headers=H).status_code == 404
    assert io.BytesIO(dl.content).read(2) == b"PK"


def test_dashboard_report(ws, monkeypatch):
    """§21.2: each widget in reading order, its chart from its own rows and a table, the filters in force."""
    from services.common.are_types import DashboardSpec, DashboardWidget, Filter, ShelfField, SheetSpec
    from services.data import workbook_api
    from services.data.sheets import WorkbookStore
    wb = WorkbookStore(ws.tmp / "wb.db")
    monkeypatch.setattr(workbook_api, "_store", wb)
    bar = wb.save_sheet(SheetSpec(name="Units by region", dataset_id=ws.info.id, mark="bar", filters=[], calculated=[],
                                  columns=[ShelfField(field="region")], rows=[ShelfField(field="qty", agg="sum")]))
    table = wb.save_sheet(SheetSpec(name="By product", dataset_id=ws.info.id, mark="table", filters=[], calculated=[],
                                    columns=[ShelfField(field="product")], rows=[ShelfField(field="price", agg="avg")]))
    dash = DashboardSpec(id="d1", name="Sales board", filters=[], widgets=[
        DashboardWidget(id="t", kind="sheet", sheet_id=table.id, x=0, y=5, w=12, h=4),
        DashboardWidget(id="b", kind="sheet", sheet_id=bar.id, x=0, y=0, w=6, h=5),
        DashboardWidget(id="n", kind="text", text="# Notes\n- check the **South**", x=6, y=0, w=6, h=2),
        DashboardWidget(id="gone", kind="sheet", sheet_id="000000000000", title="Old chart", x=0, y=9, w=6, h=4),
    ])
    rep = ws.store.create_dashboard(dash, [Filter(field="region", op="in", value=["North"]), Filter(field="nope", op="eq", value=1)])
    text = rep["markdown"]
    assert rep["source"] == "dashboard" and rep["title"] == "Sales board" and rep["charts"] == 1
    assert "- region is North" in text and "- nope = 1" in text
    widgets = text.split("## Widgets")[1]
    # reading order: top row left to right, then down; the note's heading sits below the report's own
    assert widgets.index("### Units by region") < widgets.index("#### Notes") < widgets.index("### By product") < widgets.index("### Old chart")
    assert "filtered by region is North." in widgets and "filtered by nope" not in widgets
    assert "![Units by region](charts/chart-1.png)" in widgets and (ws.store._dir(rep["id"]) / "charts" / "chart-1.png").is_file()
    units = widgets.split("### Units by region")[1].split("####")[0]
    assert "| North |" in units and "South" not in units          # the chart's table, filtered
    assert rep["warnings"] == ["“Old chart”: its sheet no longer exists."]
    with pytest.raises(pipeline_report.ReportError):
        ws.store.create_dashboard(DashboardSpec(name="Empty", widgets=[], filters=[]), [])

    monkeypatch.setattr(pipeline_report, "_store", ws.store)
    app = FastAPI()
    app.include_router(reports_api.router)
    c = TestClient(app)
    got = c.post("/api/reports", json={"dashboard": dash.model_dump(), "filters": [], "title": "Board"}, headers=H).json()
    assert got["title"] == "Board" and got["dashboard_id"] == "d1" and "- None: every widget shows all its rows." in got["markdown"]
    assert c.get(f"/api/reports/{got['id']}/view").status_code == 200


def test_paper_block_details(ws, tmp_path, monkeypatch):
    """§21.8: a block's code at its full commit, image, adapter, last check, weight fingerprints and licences."""
    from services.blocks.registry import BlockRegistry
    from services.common.are_types import BlockLicense, BlockManifest, BlockRuntime, BlockSource, PortSpec
    from services.flow import nodes_blocks
    from services.flow.core import REGISTRY
    reg = BlockRegistry(tmp_path / "registry")
    monkeypatch.setattr("services.blocks.registry._registry", reg)
    reg.on_change(nodes_blocks.sync)
    commit = "dca509fe793f601edb92606367a655c15ac00fdf"

    def block(bid, weights):
        return BlockManifest(id=bid, name="Segment Anything", version="dca509f+ae76ed63",
                             source=BlockSource(paper={"title": "Segment Anything", "arxiv": "2304.02643"},
                                                repo={"url": "https://github.com/facebookresearch/segment-anything", "commit": commit},
                                                weights=weights or []),
                             inputs=[PortSpec(name="image", type="Image2D")], outputs=[PortSpec(name="masks", type="LabelMap")],
                             runtime=BlockRuntime(tier="container", image="are-block/sam:dca509fe793f"),
                             trust={"level": "smoke", "adapter": "ae76ed635454"},
                             license=BlockLicense(code="Apache-2.0", weights="Apache-2.0", commercial_use=True))
    try:
        w = [{"file": "sam_vit_b.pth", "bytes": "375042383", "sha256": "ec2df62732614e57411cdcf32a23ffdf28910380d03139ee0f4fcbe91eb8c912"}]
        reg.save(block("paper.sam.new", w), "print(1)", None, {"levels": [{"level": "L0", "status": "pass"}],
                                                                "verified_at": "2026-10-01T16:54:46+00:00", "weights": w})
        reg.save(block("paper.sam.old", None), "print(1)", None, {"levels": [{"level": "L0", "status": "pass"}]})
        graph = {"nodes": [n("a", "block:paper.sam.new"), n("b", "block:paper.sam.old")], "edges": []}
        text = ws.store.create(graph, title="Masks", states={})["markdown"]
        part = text.split("## Paper blocks")[1].split("## Results")[0]
        assert f"at commit `{commit}`" in part and "`are-block/sam:dca509fe793f`" in part and "`ae76ed635454`" in part
        assert "Weights: `sam_vit_b.pth` (357.7 MB), SHA-256" in part
        assert "SHA-256 `ec2df62732614e57411cdcf32a23ffdf28910380d03139ee0f4fcbe91eb8c912`" in part and "357.7 MB" in part
        assert "Last check: ran on a synthetic input and produced valid output (L0 pass), 2026-10-01" in part
        assert "Licences: code Apache-2.0; weights Apache-2.0; commercial use allowed" in part
        assert "arXiv:2304.02643" in part and "not recorded (the block was wrapped before" in part
    finally:
        for k in [k for k in REGISTRY if k.startswith("block:paper.sam")]:
            REGISTRY.pop(k)
