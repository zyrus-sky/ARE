"""S1b web research: URL policy, restricted fetching, host-side verification, gap detection, job stage."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

from services.common.are_types import Availability, PaperMeta, ReadinessReport, RepoRef
from services.intake import research
from services.intake.agy import AgyError
from services.intake.research import (
    RESEARCH_AGENT_MD, WebResearcher, build_prompt, fetch_restricted, gaps, plausible_url, research_domain, verify,
)
from services.intake.resolver import ResolvedBundle

README = ('<article><h1>SegModel</h1><p>Pretrained weights: '
          '<a href="https://github.com/acme/segmodel/releases/download/v1/model.pt">model.pt</a></p>'
          '<a href="/acme/segmodel/tree/main/demo">demo data for a quick test</a><script>var x="not text";</script></article>')
PAGES = {"https://github.com/acme/segmodel": README}


def fake_fetch(url):
    if url not in PAGES:
        raise ValueError(f"HTTP 404 for {url}")
    return PAGES[url].encode()


# ─── URL policy ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url, ok", [
    ("https://github.com/a/b", True), ("https://raw.githubusercontent.com/a/b/main/README.md", True),
    ("https://export.arxiv.org/abs/1", True), ("http://github.com/a/b", False), ("https://127.0.0.1/x", False),
    ("https://[::1]/x", False), ("https://evilgithub.com/a", False), ("https://github.com.evil.com/a", False),
    ("https://localhost/x", False), ("https://example.com/x", False),
])
def test_research_domain(url, ok):
    assert research_domain(url) is ok


@pytest.mark.parametrize("url, ok", [
    ("https://dl.fbaipublicfiles.com/sam.pth", True), ("http://x.com/a", False), ("https://10.0.0.1/a", False),
    ("https://printer.local/a", False), ("https://intranet/a", False),
])
def test_plausible_url(url, ok):
    assert plausible_url(url) is ok


# ─── restricted fetch ─────────────────────────────────────────────────────────

def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_fetch_follows_allowed_redirects_only():
    def handler(req):
        if req.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://arxiv.org/abs/1"})
        if req.url.path == "/to-local":
            return httpx.Response(302, headers={"location": "http://127.0.0.1:8000/api/plugins"})
        if req.url.path == "/to-other":
            return httpx.Response(301, headers={"location": "https://example.com/"})
        return httpx.Response(200, text="final page")
    c = _client(handler)
    assert fetch_restricted("https://doi.org/start", c, resolves_public=lambda h: True) == b"final page"
    for path in ("/to-local", "/to-other"):
        with pytest.raises(ValueError, match="not an allowed research page"):
            fetch_restricted(f"https://doi.org{path}", c, resolves_public=lambda h: True)


def test_fetch_refuses_private_resolution_and_caps_size(monkeypatch):
    c = _client(lambda req: httpx.Response(200, content=b"x" * 100))
    with pytest.raises(ValueError, match="not an allowed"):
        fetch_restricted("https://github.com/a/b", c, resolves_public=lambda h: False)
    monkeypatch.setattr(research, "MAX_PDF_BYTES", 10)
    with pytest.raises(ValueError, match="too large"):
        fetch_restricted("https://github.com/a/b", c, resolves_public=lambda h: True)


def test_redirect_loop_is_bounded():
    c = _client(lambda req: httpx.Response(302, headers={"location": "https://github.com/loop"}))
    with pytest.raises(ValueError, match="too many redirects"):
        fetch_restricted("https://github.com/loop", c, resolves_public=lambda h: True)


# ─── verification ─────────────────────────────────────────────────────────────

def _f(**kw):
    return {"kind": "weights", "url": "https://github.com/acme/segmodel/releases/download/v1/model.pt",
            "quote": "Pretrained weights: model.pt", "source_url": "https://github.com/acme/segmodel", **kw}


def test_verified_when_quote_and_link_are_on_the_page():
    f = verify(_f(), fake_fetch)
    assert f.verified and f.note is None


@pytest.mark.parametrize("raw, note", [
    (_f(quote="Weights are available on request from us"), "Quote not found"),
    (_f(url="https://huggingface.co/acme/other"), "Link not found"),
    (_f(quote='var x="not text"'), "Quote not found"),  # script contents are not page text
    (_f(source_url="https://example.com/blog"), "not on the research domain list"),
    (_f(source_url="https://github.com/acme/missing"), "could not be checked"),
    (_f(url="http://insecure.example/model.pt"), "Not a public https link"),
])
def test_unverified_findings_say_why(raw, note):
    f = verify(raw, fake_fetch)
    assert not f.verified and note in f.note


def test_relative_and_same_repository_links_count():
    assert verify(_f(kind="example_data", url="https://github.com/acme/segmodel/tree/main/demo",
                  quote="demo data for a quick test"),
                  fake_fetch).verified
    PAGES["https://raw.githubusercontent.com/acme/segmodel/main/README.md"] = "# SegModel official code"
    f = verify(_f(kind="code", url="https://github.com/acme/segmodel", quote="SegModel official code",
                  source_url="https://raw.githubusercontent.com/acme/segmodel/main/README.md"), fake_fetch)
    assert f.verified


def test_pdf_sources_are_read_as_text(monkeypatch):
    monkeypatch.setattr(research, "extract_pdf", lambda b: type("T", (), {"full": "Code is at https://github.com/acme/segmodel today"})())
    raw = _f(kind="code", url="https://github.com/acme/segmodel", quote="Code is at https://github.com/acme/segmodel",
             source_url="https://zenodo.org/record/1/paper.pdf")
    assert verify(raw, lambda url: b"%PDF-1.7 binary").verified


def test_own_paper_sources_use_the_paper_text_without_downloading():
    assert research.own_paper_source("https://arxiv.org/abs/2401.00001v2", "2401.00001")
    assert research.own_paper_source("https://arxiv.org/pdf/2401.00001.pdf", "2401.00001")
    assert not research.own_paper_source("https://arxiv.org/abs/2401.00002", "2401.00001")
    b = _bundle()
    b.report.paper.abstract = "Code: https://github.com/acme/segmodel is released."
    rows = [_f(kind="code", url="https://github.com/acme/segmodel", quote="Code: https://github.com/acme/segmodel",
               source_url="https://arxiv.org/abs/2401.00001")]

    def no_fetch(url):
        raise AssertionError("the paper's own page must not be downloaded")
    out = WebResearcher(FakeRunner({"findings": rows}), fetch=no_fetch).research(b, gaps(b))
    assert out[0].verified


def test_code_must_be_a_github_repository_and_bad_rows_are_dropped():
    f = verify(_f(kind="code", url="https://monai.io/research/x"), fake_fetch)
    assert "not a GitHub repository" in f.note
    assert verify({"kind": "paper", "url": "https://a.b/c", "quote": "q" * 20, "source_url": ""}, fake_fetch) is None
    assert verify(_f(quote=""), fake_fetch) is None


# ─── gaps, prompt, agent ──────────────────────────────────────────────────────

def _bundle(code="missing", weights="unknown", example="found", match=None, paper=True):
    r = ReadinessReport(query="x", paper=PaperMeta(title="SegModel", authors=["A. Author"], arxiv_id="2401.00001") if paper else None)
    r.code = Availability[RepoRef](status=code, items=[RepoRef(url="https://github.com/x/y", owner="x", repo="y", found_via="search")] if code == "found" else [])
    r.weights.status, r.example_data.status = weights, example
    return ResolvedBundle(report=r, code_match=match)


def test_gaps():
    assert [g.split(":")[0] for g in gaps(_bundle())] == ["code", "weights"]
    assert gaps(_bundle(code="found", weights="found", match="linked")) == []
    assert "may be unofficial" in gaps(_bundle(code="found", weights="found", match="search"))[0]
    assert gaps(_bundle(paper=False)) == []


def test_prompt_has_budget_domains_and_known_links():
    b = _bundle(code="found", match="weak")
    p = build_prompt(b, gaps(b))
    assert "at most 3 web searches" in p and "at most 4 pages" in p and "github.com" in p
    assert "Already known (do not report again): https://github.com/x/y" in p and "arXiv 2401.00001" in p


def test_research_agent_is_read_only_web_only():
    front = RESEARCH_AGENT_MD.split("---")[1]
    tools = {l.strip()[2:] for l in front.splitlines() if l.strip().startswith("- ")}
    assert tools == {"search_web", "read_url_content", "finish"}
    assert "commandExecutionPolicy: off" in front and "excludeDefaultComponents: true" in front


class FakeRunner:
    def __init__(self, out=None, error=None):
        self.out, self.error, self.messages = out, error, []

    def run(self, schema, build_message, files=None):
        self.messages.append(build_message([]))
        if self.error:
            raise self.error
        return self.out


def test_researcher_dedups_drops_known_and_sorts_verified_first():
    rows = [_f(url="https://github.com/x/y", kind="code"),                     # already known
            _f(quote="nothing like this on the page at all"),                   # unverified
            _f(kind="code", url="https://github.com/acme/segmodel", quote="Pretrained weights: model.pt"),
            _f(), _f()]                                                          # duplicate
    b = _bundle(code="found", match="search")
    out = WebResearcher(FakeRunner({"findings": rows}), fetch=fake_fetch).research(b, gaps(b))
    assert [(f.kind, f.verified) for f in out] == [("code", True), ("weights", False)]


# ─── job stage ────────────────────────────────────────────────────────────────

def _job(tmp_path, researcher):
    sys.path.insert(0, str(Path(__file__).parent))
    from test_intake import _store
    store = _store(tmp_path, resolver_factory=lambda: type("R", (), {"resolve": lambda self, q, pdf=None: _bundle()})(),
                   researcher_factory=lambda: researcher)
    return store.submit("x", wait=True)


def test_job_records_findings(tmp_path):
    job = _job(tmp_path, WebResearcher(FakeRunner({"findings": [_f()]}), fetch=fake_fetch))
    stage = next(s for s in job.stages if s.name == "researching")
    assert job.status == "done" and stage.state == "done" and "1 of 1" in stage.detail
    assert job.readiness.web_findings[0].verified and job.readiness.verdict == "blocked"  # suggestions only


def test_job_survives_research_failure_and_reports_off(tmp_path):
    job = _job(tmp_path, WebResearcher(FakeRunner(error=AgyError("quota exhausted")), fetch=fake_fetch))
    stage = next(s for s in job.stages if s.name == "researching")
    assert job.status == "done" and stage.state == "failed" and "quota" in stage.detail
    job = _job(tmp_path, None)
    assert next(s for s in job.stages if s.name == "researching").state == "skipped"


def test_allow_rules_tool_merges_without_dropping_settings():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    from agy_allow_research import merge_rules
    data, added = merge_rules({"trustedWorkspaces": ["D:/x"], "permissions": {"deny": ["command(rm)"], "allow": ["read_url(arxiv.org)"]}})
    assert data["trustedWorkspaces"] == ["D:/x"] and data["permissions"]["deny"] == ["command(rm)"]
    assert "read_url(arxiv.org)" not in added and "read_url(github.com)" in added
    assert data["permissions"]["allow"].count("read_url(arxiv.org)") == 1
