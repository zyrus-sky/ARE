"""Find data and papers online (§19): the agent's results are checked on the host (quote and link on the page,
file type and size from its server), web pages posing as data are rejected, nothing is imported without a request,
and an import re-checks the address."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.intake import finder

H = {"X-ARE-Client": "test"}
MB = 1024 * 1024

QUAKES_PAGE = ("<html><body><h1>Earthquake Hazards Program</h1><p>Spreadsheet format: All earthquakes, past 30 days.</p>"
               '<a href="https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.csv">all_month.csv</a></body></html>')
ARXIV_PAGE = "<html><blockquote>Maximum likelihood or restricted maximum likelihood (REML) estimates of the parameters in linear mixed-effects models</blockquote></html>"


class Runner:
    def __init__(self, out: dict):
        self.out, self.prompts, self.model_used = out, [], "gemini-test"

    def run(self, schema, prompt_fn):
        self.prompts.append((schema, prompt_fn([])))
        return self.out


def fetch_from(pages: dict[str, str]):
    def fetch(url: str) -> bytes:
        if url not in pages:
            raise ValueError(f"HTTP 404 for {url}")
        return pages[url].encode()
    return fetch


def heads(table: dict[str, dict]):
    calls = []

    def head(url: str) -> dict:
        calls.append(url)
        if url not in table:
            raise ValueError("unreachable")
        return {"url": url, "status": 200, "content_type": "", "size": None, **table[url]}
    head.calls = calls
    return head


def ds(title, page, file_url="", quote="", **kw):
    return {"title": title, "page_url": page, "file_url": file_url, "quote": quote, **kw}


QUAKES = ds("USGS earthquakes, past 30 days", "https://earthquake.usgs.gov/earthquakes/feed/v1.0/csv.php",
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.csv", "All earthquakes, past 30 days",
            license="Public domain", coverage="about 10,000 events")


def store(tmp_path, out, pages=None, head_table=None, **kw):
    pages = pages if pages is not None else {QUAKES["page_url"]: QUAKES_PAGE}
    h = heads(head_table if head_table is not None else {QUAKES["file_url"]: {"content_type": "text/csv", "size": 2 * MB}})
    s = finder.FindStore(tmp_path / "find", runner_factory=lambda: Runner(out), fetch=fetch_from(pages), head_fn=h, **kw)
    return s, h


def test_a_verified_dataset_can_be_added_and_comes_first(tmp_path):
    out = {"results": [
        ds("Copy on a blog", "https://example.com/quakes", "https://example.com/q.csv", "quakes"),
        QUAKES,
        {**QUAKES, "title": "duplicate"},                                    # same file: reported once
    ]}
    s, h = store(tmp_path, out, head_table={QUAKES["file_url"]: {"content_type": "text/csv", "size": 2 * MB},
                                            "https://example.com/q.csv": {"content_type": "text/csv", "size": 100}})
    job = s.start("recent earthquakes worldwide with magnitude", "datasets", wait=True)
    assert job.status == "done" and job.backend == "agy:gemini-test" and len(job.results) == 2
    r = job.results[0]
    assert (r.title, r.verified, r.importable, r.format, r.size, r.license) == (QUAKES["title"], True, True, "csv", 2 * MB, "Public domain")
    assert r.note == ""
    other = job.results[1]
    assert not other.verified and "not on the list of sites" in other.note and other.importable   # reachable, but unverified
    assert [st["state"] for st in job.stages] == ["done", "done"] and job.stages[1]["detail"] == "1 of 2 verified on their page"


@pytest.mark.parametrize("change,head_info,note,importable", [
    ({"quote": "Something else entirely here"}, {"content_type": "text/csv", "size": 10}, "the quote is not on its page", True),
    ({"file_url": "https://earthquake.usgs.gov/other.csv"}, {"content_type": "text/csv", "size": 10}, "the file link is not on its page", True),
    ({}, {"content_type": "text/html", "size": 10}, "opens a web page, not a data file", False),
    ({}, {"content_type": "text/csv", "size": 5000 * MB}, "larger than ARE's import limit", False),
    ({"file_url": "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.zip"}, {"content_type": "application/zip", "size": 10},
     "a zip: download it", False),
    ({}, {"content_type": "text/csv", "size": 10, "status": 404}, "answers HTTP 404", False),
])
def test_what_stops_a_direct_import(tmp_path, change, head_info, note, importable):
    raw = {**QUAKES, **change}
    s, _ = store(tmp_path, {"results": [raw]}, head_table={raw["file_url"]: head_info})
    [r] = s.start("earthquakes", "datasets", wait=True).results
    assert note in r.note and r.importable is importable


def test_sign_in_and_page_only_datasets_are_listed_without_contacting_the_file(tmp_path):
    out = {"results": [{**QUAKES, "needs_login": True}, ds("Page only", QUAKES["page_url"], "", "All earthquakes, past 30 days")]}
    s, h = store(tmp_path, out)
    rs = s.start("earthquakes", "datasets", wait=True).results
    assert {r.title: r.note for r in rs} == {QUAKES["title"]: "downloading needs an account: open its page",
                                              "Page only": "no direct file link: open its page to download"}
    assert not any(r.importable for r in rs) and h.calls == []


def test_papers_are_checked_on_paper_sites(tmp_path):
    out = {"results": [
        {"title": "Fitting Linear Mixed-Effects Models using lme4", "url": "https://arxiv.org/abs/1406.5823", "year": 2015,
         "authors": ["D. Bates"], "quote": "Maximum likelihood or restricted maximum likelihood (REML) estimates", "why": "the methods paper"},
        {"title": "A blog post", "url": "https://example.com/lme4", "quote": "mixed models are great"},
    ]}
    s, _ = store(tmp_path, out, pages={"https://arxiv.org/abs/1406.5823": ARXIV_PAGE})
    job = s.start("how to fit linear mixed models", "papers", wait=True)
    a, b = job.results
    assert (a.kind, a.verified, a.year, a.authors, a.importable) == ("paper", True, 2015, ["D. Bates"], True)
    assert not b.verified and b.note == "not on a paper site ARE checks"


def test_the_prompt_sets_the_budget_and_sites(tmp_path):
    r = Runner({"results": []})
    s = finder.FindStore(tmp_path / "find", runner_factory=lambda: r, fetch=fetch_from({}), head_fn=heads({}))
    job = s.start("  air quality   in Indian cities  ", "datasets", wait=True)
    assert job.query == "air quality in Indian cities" and job.results == []
    schema, text = r.prompts[0]
    assert "file_url" in schema["properties"]["results"]["items"]["properties"]
    assert "at most 4 web searches" in text and "archive.ics.uci.edu" in text and "air quality in Indian cities" in text
    with pytest.raises(ValueError):
        s.start("   ", "datasets")
    with pytest.raises(ValueError):
        s.start("x", "videos")


def test_a_failed_search_is_recorded(tmp_path):
    class Broken:
        def run(self, schema, prompt_fn):
            raise RuntimeError("agy timed out")
    s = finder.FindStore(tmp_path / "find", runner_factory=lambda: Broken(), fetch=fetch_from({}), head_fn=heads({}))
    job = s.start("anything", "papers", wait=True)
    assert job.status == "failed" and "timed out" in job.error and job.stages[0]["state"] == "failed"


def test_import_rechecks_the_address_and_records_the_dataset(tmp_path):
    calls = []

    def importer(catalog, url, name=None, tags=None):
        calls.append((url, name, tags))
        return [SimpleNamespace(id="ds1")]
    s, _ = store(tmp_path, {"results": [QUAKES, {**QUAKES, "file_url": "", "title": "page only"}]}, importer=importer,
                 resolves_public=lambda host: True)
    job = s.start("earthquakes", "datasets", wait=True)
    assert [i.id for i in s.import_result(job.id, 0, catalog="cat")] == ["ds1"]
    assert calls == [(QUAKES["file_url"], QUAKES["title"], ["from-web", "earthquake.usgs.gov"])]
    assert s.get(job.id).results[0].imported == ["ds1"]
    reused = s.import_result(job.id, 0, catalog=SimpleNamespace(get=lambda i: SimpleNamespace(id=i)))   # already added: no second copy
    assert [d.id for d in reused] == ["ds1"] and len(calls) == 1
    with pytest.raises(ValueError, match="no direct file link"):
        s.import_result(job.id, 1, catalog="cat")
    with pytest.raises(ValueError):
        s.import_result(job.id, 9, catalog="cat")
    s._public = lambda host: False                       # the name now points at a private address
    with pytest.raises(ValueError, match="public https"):
        s.import_result(job.id, 0, catalog="cat")


def test_head_follows_redirects_by_hand_and_falls_back_to_get():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if str(request.url) == "https://data.example.org/a.csv":
            return httpx.Response(302, headers={"location": "https://cdn.example.org/a.csv"})
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(200, headers={"content-type": "text/csv; charset=utf-8", "content-length": "1234"}, content=b"x")
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    h = finder.head("https://data.example.org/a.csv", resolves_public=lambda host: True, client=client)
    assert h == {"url": "https://cdn.example.org/a.csv", "status": 200, "content_type": "text/csv", "size": 1234}
    assert seen == [("HEAD", "https://data.example.org/a.csv"), ("HEAD", "https://cdn.example.org/a.csv"), ("GET", "https://cdn.example.org/a.csv")]
    with pytest.raises(ValueError, match="public https"):
        finder.head("https://data.example.org/a.csv", resolves_public=lambda host: False, client=client)
    with pytest.raises(ValueError, match="public https"):
        finder.head("http://data.example.org/a.csv", resolves_public=lambda host: True, client=client)


def test_api(tmp_path, monkeypatch):
    from services.intake import find_api
    s, _ = store(tmp_path, {"results": [QUAKES]})
    monkeypatch.setattr(finder, "_store", s)
    app = FastAPI()
    app.include_router(find_api.router)
    client = TestClient(app)
    assert client.post("/api/find", json={"query": "quakes"}).status_code == 403
    assert client.post("/api/find", json={"query": " "}, headers=H).status_code == 400
    job = s.start("quakes", "datasets", wait=True)
    assert client.get(f"/api/find/{job.id}").json()["results"][0]["verified"] is True
    assert client.get("/api/find").json()[0]["id"] == job.id
    assert client.get("/api/find/nope1").status_code == 404
    assert client.post(f"/api/find/{job.id}/results/5/import", headers=H).status_code == 400
