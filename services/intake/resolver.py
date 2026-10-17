"""S1 Resolve: query → paper metadata, full text, code repo (pinned), weights, licenses, Readiness Report.

Host-side and network-enabled, but only text/JSON is fetched and parsed — no repository
code is imported or executed (implementation_plan.md §3 S1, §7).
"""

from __future__ import annotations

import html
import logging
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from services.common.are_types import (
    Availability, PaperMeta, ReadinessReport, RepoRef, WeightRef,
)
from services.intake import latex
from services.intake import links as L
from services.intake import repo_scan
from services.intake.http import Http, HttpError, HttpxClient
from services.intake.pdf import PaperText, extract_pdf
from services.intake.query import DOI_RE, Query, classify

log = logging.getLogger(__name__)

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"
S2_FIELDS = "title,authors,year,venue,externalIds,abstract,openAccessPdf,url"
DL_FRAMEWORKS = {"pytorch", "tensorflow", "jax"}
README_NAMES = ("README.md", "readme.md", "README.rst", "README")
ON_REQUEST_RE = re.compile(r"(available|provided)\s+(up)?on\s+(reasonable\s+)?request", re.I)
VRAM_RE = re.compile(
    r"(\d{1,3})\s?(?:GB|GiB|G)\b[^.\n]{0,50}?\b(?:GPUs?|VRAM|video memory|graphics memory)"
    r"|\b(?:GPUs?|VRAM)\b[^.\n]{0,50}?\b(\d{1,3})\s?(?:GB|GiB)\b",
    re.I,
)
MAX_CODE_CANDIDATES = 10
OFFICIAL_RE = re.compile(r"(?<!un)official\s+(\w+\s+){0,2}(implementation|code|repository|repo|release)\b", re.I)
UNOFFICIAL_RE = re.compile(
    r"\bunofficial\b|\bre-?implementation\b|\breproduction of\b|\bported\b"
    r"|\b(pytorch|tensorflow|keras|jax|paddle|mxnet|chainer)\s+(re-?)?implementation of\b",
    re.I,
)
AUTO_DOWNLOAD_RE = re.compile(
    r"(weights?|checkpoints?|models?)[^.\n]{0,80}\b(automatically|auto-?)\s*download|"
    r"\b(automatically|auto-?)\s*download(s|ed)?\b[^.\n]{0,80}(weights?|checkpoints?|models?)",
    re.I,
)


@dataclass
class ResolvedBundle:
    """Everything S2 (Method Card) needs, plus the user-facing report."""

    report: ReadinessReport
    paper_text: PaperText | None = None
    pdf_bytes: bytes | None = None        # the paper itself, for extractors that read PDFs natively
    latex_text: str | None = None         # flattened arXiv LaTeX source (exact text and maths), when available
    repo: RepoRef | None = None
    scan: repo_scan.RepoScan | None = None
    repo_texts: dict[str, str] = field(default_factory=dict)
    # How the code repo was chosen: linked | search-confirmed | search | weak
    code_match: str | None = None
    license_checked: bool = False  # False when the GitHub repo lookup failed (e.g. rate limit)


_SOURCE_LABELS = {
    "query": "your link", "paper": "link in paper", "hf_paper": "Hugging Face paper page",
    "hf_query_card": "model card you linked", "hf_card": "Hugging Face model card citing the paper", "search": "GitHub search",
}
# Sources that speak for the paper's authors (or for you). "hf_card" is any model tagged with the paper and
# "hf_paper" is the paper page's community-editable GitHub field; both can point at unrelated repos, so
# they are treated like search results.
AUTHORITATIVE_SOURCES = {"query", "paper", "hf_query_card"}


@dataclass
class _Candidate:
    full: str  # "owner/repo"
    sources: set[str] = field(default_factory=set)
    mentions: int = 0
    readme_name: str = ""
    readme: str = ""
    score: int = 0
    confirmed: bool = False
    official: bool = False
    same_org: bool = False
    strong_evidence: bool = False  # named after the method, cites the paper and has it as its heading
    stars: int = 0
    reasons: list[str] = field(default_factory=list)

    @property
    def via(self) -> str:
        return ", ".join(_SOURCE_LABELS[s] for s in _SOURCE_LABELS if s in self.sources)


class Resolver:
    def __init__(self, http: Http | None = None, budget_s: float = 55.0, clock=time.monotonic):
        self.http = http or HttpxClient()
        self.budget_s = budget_s
        self.clock = clock
        self._t0 = 0.0
        self._notes: list[str] = []
        self._hf_models_cache: dict[str, list[dict]] = {}

    # ─── helpers ──────────────────────────────────────────────────────────

    def _left(self) -> float:
        return self.budget_s - (self.clock() - self._t0)

    def _try(self, fn, *args, note: str | None = None):
        try:
            return fn(*args)
        except HttpError as e:
            host = urllib.parse.urlparse(e.url).netloc
            if e.status == 429 or (e.status == 403 and host == "api.github.com"):
                hint = {"api.github.com": "set GITHUB_TOKEN", "api.semanticscholar.org": "set S2_API_KEY"}.get(host, "retry later")
                self._notes.append(f"Rate limited by {host} ({hint})")
            elif e.status in (401, 403):
                self._notes.append(f"{host} refused access (paywall or login required)")
            elif note and e.status != 404:
                self._notes.append(f"{note}: {e}")
            return None
        except (ValueError, KeyError, ET.ParseError) as e:
            if note:
                self._notes.append(f"{note}: {type(e).__name__}")
            return None

    # ─── paper metadata ───────────────────────────────────────────────────

    def arxiv_meta(self, arxiv_id: str) -> PaperMeta | None:
        """arXiv API first; Hugging Face's paper API when arXiv is rate limiting or down."""
        try:
            entries = _parse_arxiv_feed(self.http.get_text(f"https://export.arxiv.org/api/query?id_list={arxiv_id}"))
            if entries:
                return entries[0]
        except (HttpError, ET.ParseError) as e:
            self._notes.append(f"arXiv API unavailable ({getattr(e, 'status', None) or type(e).__name__}); used Hugging Face paper metadata")
        hf = self._try(self.http.get_json, f"https://huggingface.co/api/papers/{arxiv_id}")
        if not hf or not hf.get("title"):
            return None
        published = hf.get("publishedAt") or ""
        return PaperMeta(
            title=" ".join(hf["title"].split()), authors=[a.get("name", "") for a in hf.get("authors") or []],
            year=int(published[:4]) if published[:4].isdigit() else None, abstract=hf.get("summary"),
            arxiv_id=arxiv_id, url=f"https://arxiv.org/abs/{arxiv_id}", pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
        )

    def arxiv_search(self, text: str) -> PaperMeta | None:
        q = urllib.parse.quote(f'all:"{text}"')
        entries = _parse_arxiv_feed(self.http.get_text(f"https://export.arxiv.org/api/query?search_query={q}&max_results=3"))
        return entries[0] if entries else None

    def s2_paper(self, pid: str) -> PaperMeta | None:
        data = self.http.get_json(f"https://api.semanticscholar.org/graph/v1/paper/{urllib.parse.quote(pid, safe=':/')}?fields={S2_FIELDS}")
        return _s2_to_meta(data)

    def s2_search(self, text: str) -> PaperMeta | None:
        q = urllib.parse.quote(text)
        data = self.http.get_json(f"https://api.semanticscholar.org/graph/v1/paper/search?query={q}&limit=3&fields={S2_FIELDS}")
        hits = data.get("data") or []
        return _s2_to_meta(hits[0]) if hits else None

    def crossref(self, doi: str) -> PaperMeta | None:
        msg = self.http.get_json(f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='/')}").get("message") or {}
        if not msg:
            return None
        year = (((msg.get("issued") or {}).get("date-parts") or [[None]])[0] or [None])[0]
        return PaperMeta(
            title=" ".join(_strip_tags((msg.get("title") or [""])[0]).split()),  # Crossref titles carry JATS markup
            authors=[f"{a.get('given', '')} {a.get('family', '')}".strip() for a in msg.get("author") or []],
            year=year, venue=(msg.get("container-title") or [None])[0],
            abstract=_strip_tags(msg.get("abstract") or "") or None,
            doi=doi, url=msg.get("URL"),
        )

    def hf_model(self, model_id: str) -> dict[str, Any] | None:
        return self.http.get_json(f"https://huggingface.co/api/models/{model_id}")

    # ─── main ─────────────────────────────────────────────────────────────

    def resolve(self, query: str, pdf_bytes: bytes | None = None) -> ResolvedBundle:
        self._t0 = self.clock()
        self._notes = []
        q = classify(query) if query.strip() else Query("", "text", "")
        report = ReadinessReport(query=query or "(uploaded PDF)")
        bundle = ResolvedBundle(report=report)

        paper, hf_model_info = self._resolve_paper(q, pdf_bytes, bundle)
        report.paper = paper
        self._fetch_text(bundle, paper, pdf_bytes)

        # Code (for a repo query, the paper is found through the README afterwards)
        self._resolve_code(q, paper, bundle, hf_model_info)
        if not paper and bundle.scan and bundle.scan.readme_text:
            paper = report.paper = self._paper_from_text(bundle.scan.readme_text)
            if paper:
                self._notes.append(f"Paper identified from the repository README: {paper.title!r}")
                self._fetch_text(bundle, paper, None)
        if not bundle.paper_text:
            self._notes.append("Paper full text unavailable: Method Card evidence limited to abstract, README and code")
        # Weights, example data, licenses, compute
        self._resolve_weights(q, paper, bundle, hf_model_info)
        self._resolve_rest(bundle)
        self._verdict(bundle)

        report.elapsed_s = round(self.clock() - self._t0, 2)
        report.notes.extend(dict.fromkeys(self._notes))
        return bundle

    def _fetch_text(self, bundle: ResolvedBundle, paper: PaperMeta | None, pdf_bytes: bytes | None) -> None:
        if pdf_bytes:
            bundle.pdf_bytes = pdf_bytes
            bundle.paper_text = self._try(extract_pdf, pdf_bytes, note="PDF parse failed")
        elif paper and (paper.arxiv_id or paper.pdf_url) and self._left() > 10:
            url = f"https://arxiv.org/pdf/{paper.arxiv_id}" if paper.arxiv_id else paper.pdf_url
            data = self._try(self.http.get_bytes, url, note="Paper PDF download failed")
            if data:
                bundle.pdf_bytes = data
                bundle.paper_text = self._try(extract_pdf, data, note="PDF parse failed")
        if paper and paper.arxiv_id and not bundle.latex_text and self._left() > 10:
            # Author-uploaded LaTeX: exact wording and equations, no PDF/OCR artefacts. Parsed in memory only.
            data = self._try(self.http.get_bytes, f"https://arxiv.org/e-print/{paper.arxiv_id}", note="LaTeX source download failed")
            if data:
                files = self._try(latex.tex_files, data, note="LaTeX source unreadable") or {}
                bundle.latex_text = latex.flatten(files)

    def _paper_from_text(self, text: str) -> PaperMeta | None:
        """First arXiv id, else first non-software DOI (Zenodo/Figshare DOIs usually cite the code itself)."""
        for arxiv_id in L.arxiv_ids_in(text)[:2]:
            if paper := self._try(self.arxiv_meta, arxiv_id):
                return paper
        for doi in dict.fromkeys(m.group(1) for m in DOI_RE.finditer(text)):
            if doi.startswith(("10.5281/", "10.6084/")):
                continue
            paper = self._try(self.s2_paper, f"DOI:{doi}") or self._try(self.crossref, doi)
            if paper:
                return paper.model_copy(update={"doi": paper.doi or doi})
        return None

    def _resolve_paper(self, q: Query, pdf_bytes: bytes | None, bundle: ResolvedBundle) -> tuple[PaperMeta | None, dict | None]:
        paper: PaperMeta | None = None
        hf_info: dict | None = None
        if q.kind == "arxiv":
            paper = self._try(self.arxiv_meta, q.value, note="arXiv lookup failed")
        elif q.kind == "doi":
            paper = self._try(self.s2_paper, f"DOI:{q.value}") or self._try(self.crossref, q.value, note="Crossref lookup failed")
            if paper and paper.arxiv_id:
                paper = self._try(self.arxiv_meta, paper.arxiv_id) or paper
        elif q.kind == "hf_model":
            hf_info = self._try(self.hf_model, q.value, note="Hugging Face lookup failed")
            arxiv_ids = [t.split(":", 1)[1] for t in (hf_info or {}).get("tags", []) if t.startswith("arxiv:")]
            if arxiv_ids:
                paper = self._try(self.arxiv_meta, arxiv_ids[0])
        elif q.kind == "text" and q.value:
            paper = self._try(self.s2_search, q.value) or self._try(self.arxiv_search, q.value, note="Paper search failed")
            if paper:
                self._notes.append(f"Matched free-text query to: {paper.title!r} — check this is the paper you meant")
        if pdf_bytes and not paper:
            text = self._try(extract_pdf, pdf_bytes)
            if text:
                head = "\n".join(text.pages[:2])
                ids = L.arxiv_ids_in(head)
                if ids:
                    paper = self._try(self.arxiv_meta, ids[0])
                if not paper:
                    title = next((l.strip() for l in (text.pages[0] if text.pages else "").splitlines() if len(l.strip()) > 15), "Untitled PDF")
                    paper = PaperMeta(title=title)
        return paper, hf_info

    # ─── code ─────────────────────────────────────────────────────────────

    def _readme(self, owner: str, repo: str, ref: str = "HEAD") -> tuple[str, str] | None:
        for name in README_NAMES:
            try:
                return name, self.http.get_text(f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{name}")
            except HttpError as e:
                if e.status != 404:
                    raise
        return None

    def _resolve_code(self, q: Query, paper: PaperMeta | None, bundle: ResolvedBundle, hf_info: dict | None) -> None:
        report = bundle.report
        paper_text = bundle.paper_text.full if bundle.paper_text else ""
        paper_urls = (bundle.paper_text.links if bundle.paper_text else []) + L.urls_in(paper_text)

        # Tier 1: repos linked by an authoritative source (you, the paper, its HF paper page, HF model cards)
        cands: dict[str, _Candidate] = {}

        def add(full: str, source: str, mentions: int = 1) -> None:
            c = cands.setdefault(full, _Candidate(full))
            c.sources.add(source)
            c.mentions += mentions

        if q.kind == "github":
            add(q.value, "query")
        if paper and paper.arxiv_id:
            hf_paper = self._try(self.http.get_json, f"https://huggingface.co/api/papers/{paper.arxiv_id}")
            for r in L.github_repos_in((hf_paper or {}).get("githubRepo") or ""):
                add(r, "hf_paper")
        for r in L.github_repos_in("\n".join(bundle.paper_text.links) if bundle.paper_text else ""):
            add(r, "paper")
        for r in L.github_repos_in(paper_text + "\n" + ((paper.abstract or "") if paper else "")):
            add(r, "paper")
        card_models = [q.value] if q.kind == "hf_model" else [m["id"] for m in self._hf_models_citing(paper)[:2]]
        for r, n in self._hf_card_repos(card_models).items():
            add(r, "hf_query_card" if q.kind == "hf_model" else "hf_card", n)

        first_in_text = next(iter(L.github_repos_in(paper_text)), None)
        linked_owners = {c.full.split("/")[0].lower() for c in cands.values() if c.sources & AUTHORITATIVE_SOURCES}
        scored = self._score_candidates(list(cands.values())[:MAX_CODE_CANDIDATES], paper, paper_urls, first_in_text,
                                        linked_owners=linked_owners)
        linked = [c for c in scored if c.sources & AUTHORITATIVE_SOURCES]
        # Repos only a third-party model card or the community-edited HF paper field point to rank with search hits
        secondary = [c for c in scored if c.confirmed and not c.sources & AUTHORITATIVE_SOURCES]
        chosen = next((c for c in linked if c.confirmed), None)
        bundle.code_match = "linked" if chosen else None

        # Tier 2: papers often link only dependencies (or nothing) — ask GitHub search, with stricter rules
        if not chosen and paper and q.kind != "github" and self._left() > 15:
            secondary += [c for c in self._score_candidates(self._search_github(paper, set(cands)), paper, paper_urls, None,
                                                            linked_owners=linked_owners) if c.confirmed]
        # Every secondary candidate already passed the evidence bar; among copies the most-starred is the original
        secondary.sort(key=lambda c: (-c.same_org, -c.official, -c.strong_evidence, -c.stars, -c.score))
        searched = secondary
        if not chosen:
            strong = [c for c in secondary if c.same_org or c.official or c.strong_evidence]
            if strong:
                chosen, bundle.code_match = strong[0], "search-confirmed"
        # A bare, unconfirmed paper link is only a plausible guess when the paper links few repos (not a survey);
        # it still ranks above a search hit from an unrelated owner
        paper_linked = [c for c in cands.values() if c.sources & AUTHORITATIVE_SOURCES]
        weak = [c for c in linked if c.sources & AUTHORITATIVE_SOURCES] if len(paper_linked) <= 3 else []
        if not chosen and weak:
            chosen, bundle.code_match = weak[0], "weak"
        if not chosen and searched:
            chosen, bundle.code_match = searched[0], "search"

        if not chosen:
            report.code.status = "missing"
            report.code.notes.append("No code repository found (checked paper links, Hugging Face paper page and model cards, GitHub search)")
            return
        best, via, readme_name, readme_text, reasons = chosen.full, chosen.via, chosen.readme_name, chosen.readme, chosen.reasons
        owner, repo = best.split("/", 1)
        for other in [c for c in linked + searched if c is not chosen][:5]:
            report.code.notes.append(f"Also considered {other.full} ({other.via})")

        # Commit + default branch via git smart-HTTP (not API rate-limited); the API call only for licence/stars
        refs = self._try(self.http.get_text, f"https://github.com/{owner}/{repo}.git/info/refs?service=git-upload-pack")
        head_sha, head_branch = _parse_info_refs(refs or "")
        info = self._try(self.http.get_json, f"https://api.github.com/repos/{owner}/{repo}", note="Code: GitHub repo lookup failed") or {}
        branch = info.get("default_branch") or head_branch or "HEAD"
        commit = head_sha or self._try(self.http.get_text, f"https://api.github.com/repos/{owner}/{repo}/commits/{branch}",
                                       {"Accept": "application/vnd.github.sha"})
        lic = (info.get("license") or {}).get("spdx_id")
        ref = RepoRef(
            url=f"https://github.com/{owner}/{repo}", owner=owner, repo=repo, default_branch=info.get("default_branch") or head_branch,
            commit=commit.strip() if commit and re.fullmatch(r"[0-9a-f]{40}\s*", commit) else None,
            license=lic, stars=info.get("stargazers_count"), found_via=via,
        )
        bundle.license_checked = bool(info)
        report.code.status = "found"
        report.code.items = [ref]
        report.code.notes.append("Why this repo: " + "; ".join(reasons))
        if info.get("fork"):
            report.code.notes.append("Repository is a fork — the original may be the official code")
        if info.get("archived"):
            report.code.notes.append("Repository is archived (read-only upstream)")
        bundle.repo = ref

        # Tree + small text files at the pinned commit
        pin = ref.commit or branch
        tree = self._try(self.http.get_json, f"https://api.github.com/repos/{owner}/{repo}/git/trees/{pin}?recursive=1",
                         note="Code: file tree unavailable")
        paths = [t["path"] for t in (tree or {}).get("tree", []) if t.get("type") == "blob"]
        if tree and tree.get("truncated"):
            report.code.notes.append("Repository tree is very large; listing truncated")
        texts: dict[str, str] = {readme_name: readme_text} if readme_text else {}
        wanted = [p for p in repo_scan.files_to_fetch(paths) if p not in texts]
        if wanted and self._left() > 5:
            def fetch(p: str):
                return p, self._try(self.http.get_text, f"https://raw.githubusercontent.com/{owner}/{repo}/{pin}/{urllib.parse.quote(p)}")
            with ThreadPoolExecutor(max_workers=6) as pool:
                for p, t in pool.map(fetch, wanted):
                    if t is not None:
                        texts[p] = t
        bundle.repo_texts = texts
        bundle.scan = repo_scan.scan(paths or list(texts), texts)
        if not bundle.scan.readme_text and readme_text:
            bundle.scan.readme_text, bundle.scan.readme_path = readme_text, readme_name

    def _hf_models_citing(self, paper: PaperMeta | None) -> list[dict]:
        """HF models tagged with the paper's arXiv id, most downloaded first (cached: code and weights both use it)."""
        if not paper or not paper.arxiv_id:
            return []
        if paper.arxiv_id not in self._hf_models_cache:
            models = self._try(self.http.get_json, f"https://huggingface.co/api/models?filter=arxiv:{paper.arxiv_id}&sort=downloads&limit=10") or []
            models.sort(key=lambda m: -(m.get("downloads") or 0))
            self._hf_models_cache[paper.arxiv_id] = models
        return self._hf_models_cache[paper.arxiv_id]

    def _hf_card_repos(self, model_ids: list[str]) -> dict[str, int]:
        """GitHub repos linked from Hugging Face model cards, with mention counts."""
        counts: dict[str, int] = {}
        for mid in model_ids:
            text = self._try(self.http.get_text, f"https://huggingface.co/{mid}/raw/main/README.md") or ""
            for owner, repo in L.GITHUB_RE.findall(text):
                full = f"{owner}/{re.sub(r'[.]git$', '', repo).rstrip('.')}"
                if owner.lower() not in L.NOT_CODE_OWNERS:
                    counts[full] = counts.get(full, 0) + 1
        return counts

    def _search_github(self, paper: PaperMeta, exclude: set[str]) -> list["_Candidate"]:
        """GitHub search by arXiv id in READMEs, method-named repos and the quoted title (search API: 10/min unauthenticated)."""
        terms = []
        if paper.arxiv_id:
            terms.append(f"{paper.arxiv_id} in:readme")
        if len(method := _method_name(paper.title)) >= 4:
            terms.append(f"{method} in:name")
        phrase = " ".join(re.findall(r"[A-Za-z0-9-]+", paper.title)[:6])
        if len(phrase) > 15:
            terms.append(f'"{phrase}" in:readme')
        found: dict[str, _Candidate] = {}
        for term in terms:
            data = self._try(self.http.get_json, f"https://api.github.com/search/repositories?q={urllib.parse.quote(term)}&sort=stars&per_page=3")
            for item in (data or {}).get("items", []):
                if item["full_name"] not in exclude and item["full_name"] not in found:
                    if item.get("fork"):
                        continue  # a fork is never the original code
                    found[item["full_name"]] = _Candidate(item["full_name"], sources={"search"}, mentions=1,
                                                          stars=item.get("stargazers_count") or 0)
        return list(found.values())

    def _score_candidates(self, cands: list["_Candidate"], paper: PaperMeta | None, paper_urls: list[str],
                          first_in_text: str | None, linked_owners: set[str] | None = None) -> list["_Candidate"]:
        """Fetch each candidate's README (raw host, not rate-limited) and score how clearly it is the paper's code.

        ``confirmed`` for a linked repo means something beyond a bare link ties it to this paper: the README
        cites it, the repo (or the folder the paper links) is named after the method, or an HF model card links it.
        A search result needs more: same organisation as a repo the paper links, or it cites the paper and
        either claims to be the official implementation or has the paper as its heading.
        """
        title_words = _title_key(paper.title) if paper else []
        surnames = _distinctive_surnames(paper.authors) if paper else []
        method = _method_name(paper.title) if paper else ""

        def score(c: _Candidate) -> _Candidate | None:
            owner, repo = c.full.split("/", 1)
            got = self._try(self._readme, owner, repo)
            if not got:
                return None
            c.readme_name, c.readme = got
            low = c.readme.lower()
            s, reasons, refs = 0, [], False
            explicit = "query" in c.sources
            if not explicit and len(set(L.arxiv_ids_in(c.readme))) > 8:
                return None  # a reading list / "awesome" list, not an implementation
            if explicit:
                s, reasons = s + 10, reasons + ["you linked it directly"]
            if paper and paper.arxiv_id and paper.arxiv_id in c.readme:
                s, refs, reasons = s + 3, True, reasons + [f"README cites arXiv {paper.arxiv_id}"]
            if paper and paper.doi and paper.doi.lower() in low:
                s, refs, reasons = s + 3, True, reasons + ["README cites the paper's DOI"]
            hits = sum(w in low for w in title_words)
            if title_words and hits == len(title_words):
                s, refs, reasons = s + 3, True, reasons + ["README mentions the paper title"]
            elif hits >= 3:
                s, reasons = s + 1, reasons + ["README shares most title words"]
            named = bool(method and len(method) >= 4 and method in re.sub(r"[^a-z0-9]", "", repo.lower()))
            if named:
                s, reasons = s + 4, reasons + [f"repository is named after the method ({repo})"]
            prefix = f"github.com/{c.full}/".lower()
            folder = bool(method and len(method) >= 4 and any(
                prefix in u.lower() and method in re.sub(r"[^a-z0-9]", "", u.lower().split(prefix, 1)[1]) for u in paper_urls))
            if folder:
                s, reasons = s + 4, reasons + ["the paper links a folder named after the method"]
            if c.sources & {"paper", "hf_paper"}:
                s, reasons = s + 2, reasons + ["linked from the paper" if "paper" in c.sources else "linked from the Hugging Face paper page"]
            if "hf_query_card" in c.sources:
                s, reasons = s + 3 + (c.mentions >= 2), reasons + ["linked from the model card you gave"]
            elif "hf_card" in c.sources:
                s, reasons = s + 2 + (c.mentions >= 2), reasons + ["linked from a Hugging Face model card citing the paper"]
            if c.full == first_in_text:
                s, reasons = s + 1, reasons + ["first repository the paper mentions"]
            c.official = bool(OFFICIAL_RE.search(low)) and "unofficial" not in low
            if c.official:
                s, reasons = s + 2, reasons + ["README says it is the official implementation"]
            if not c.sources & AUTHORITATIVE_SOURCES:
                # Only search or a third-party HF model card points here. Famous papers are cited by, and famous
                # methods re-implemented in, many unrelated repos, so a citation or a matching name is not enough.
                head = " ".join(c.readme.lower().splitlines()[:15])
                about_paper = sum(w in head for w in title_words) >= min(3, len(title_words) or 3)
                c.same_org = owner.lower() in (linked_owners or set())
                unofficial = not c.official and bool(UNOFFICIAL_RE.search(low))
                if c.same_org:
                    s, reasons = s + 3, reasons + ["same organisation as a repository the paper links"]
                if about_paper:
                    reasons.append("README heading is about this paper")
                if unofficial:
                    s, reasons = s - 3, reasons + ["README reads like a third-party re-implementation"]
                # Re-implementations are also named after the method, cite it and put it in the heading;
                # the authors' own code usually credits them by name
                author_hits = sum(n in low for n in surnames)
                if author_hits:
                    reasons.append(f"README names {author_hits} of the paper's authors")
                c.strong_evidence = (named and refs and about_paper and not unofficial
                                     and author_hits >= min(2, len(surnames)) and bool(surnames))
                # The authors' own organisation outweighs wording like "implementation of" in its README
                c.confirmed = (c.same_org and (named or refs or about_paper)) or (not unofficial and (
                    (refs and (c.official or about_paper))
                    or (bool(c.sources & {"hf_card", "hf_paper"}) and (named or about_paper))
                ))
            else:
                c.confirmed = explicit or refs or named or folder or c.official or bool(c.sources & {"hf_card", "hf_paper", "hf_query_card"})
                # (a paper link that a model card or the HF paper page also points to is corroborated)
            if c.sources & {"paper"} and not c.confirmed:
                reasons.append("README never mentions the paper (possibly a dependency)")
            c.score, c.reasons = s, reasons
            return c

        if not cands or self._left() < 5:
            return []
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = [c for c in pool.map(score, cands) if c and c.score >= 2]
        # Search results arrive sorted by stars, so a stable sort keeps the original above same-scoring forks
        results.sort(key=lambda c: (-c.same_org, -c.score, -len(c.sources)))
        return results

    # ─── weights ──────────────────────────────────────────────────────────

    def _resolve_weights(self, q: Query, paper: PaperMeta | None, bundle: ResolvedBundle, hf_info: dict | None) -> None:
        w = bundle.report.weights
        items: dict[str, WeightRef] = {}
        manual_links: list[str] = []

        repo_owner = bundle.repo.owner.lower() if bundle.repo else ""

        def add_hf(info: dict, via: str):
            files = [s.get("rfilename", "") for s in info.get("siblings") or []]
            if files and not any(L.WEIGHT_EXT_RE.search(f) for f in files):
                return
            gated = bool(info.get("gated"))
            lic = (info.get("cardData") or {}).get("license") or next(
                (t.split(":", 1)[1] for t in info.get("tags", []) if t.startswith("license:")), None)
            readme = (bundle.scan.readme_text or "").lower() if bundle.scan else ""
            if via != "query" and info["id"].split("/")[0].lower() != repo_owner and info["id"].lower() in readme:
                # a different org name (e.g. lab "wanglab" vs GitHub "bowang-lab"), but the official README links it
                via = "Hugging Face model linked from the official README"
            elif via != "query" and info["id"].split("/")[0].lower() != repo_owner:
                via = ("third-party Hugging Face model citing the paper" if repo_owner
                       else "third-party? Hugging Face model citing the paper (no official code to compare publishers)")
            items.setdefault(info["id"], WeightRef(uri=f"hf://{info['id']}", host="huggingface", license=lic, gated=gated, found_via=via))

        if hf_info:
            add_hf(hf_info, "query")
        if paper and paper.arxiv_id and self._left() > 5:
            models = sorted(self._hf_models_citing(paper), key=lambda m: m["id"].split("/")[0].lower() != repo_owner)
            for m in models[:3]:
                if self._left() < 5:
                    break
                info = self._try(self.hf_model, m["id"])
                if info:
                    add_hf(info, "Hugging Face model citing the paper")

        texts = [bundle.scan.readme_text if bundle.scan else ""]
        if bundle.paper_text:
            texts.append(bundle.paper_text.full)
        hf_lookups = 0
        for text in texts:
            for link in L.weight_links_in(text):
                if link.manual:
                    manual_links.append(link.url)
                elif link.host == "huggingface":
                    m = re.search(r"huggingface\.co/([\w.-]+/[\w.-]+)", link.url)
                    mid = m.group(1) if m else None
                    if not mid or mid in items or mid.startswith(("papers/", "datasets/", "spaces/")):
                        continue
                    # Look the model up (HF API, not GitHub-limited) so gating and licence are known
                    info = self._try(self.hf_model, mid) if hf_lookups < 3 and self._left() > 5 else None
                    hf_lookups += 1
                    if info:
                        add_hf(info, "link in README/paper")
                    else:
                        items.setdefault(mid, WeightRef(uri=f"hf://{mid}", host="huggingface", found_via="link in README/paper"))
                else:
                    items.setdefault(link.url, WeightRef(uri=link.url, host=link.host, found_via="link in README/paper"))

        # Releases cost a rate-limited GitHub API call; only look when nothing open was found yet
        releases_checked = True
        if bundle.repo and self._left() > 5 and not any(not i.gated for i in items.values()):
            rels = self._try(self.http.get_json, f"https://api.github.com/repos/{bundle.repo.owner}/{bundle.repo.repo}/releases?per_page=10")
            releases_checked = rels is not None
            rels = rels or []
            for rel in rels:
                for a in rel.get("assets", []):
                    name = a.get("name", "")
                    if L.WEIGHT_EXT_RE.search(name) or re.search(r"(weight|ckpt|checkpoint|model|pretrained)", name, re.I):
                        items.setdefault(a["browser_download_url"], WeightRef(
                            uri=a["browser_download_url"], host="github-release", found_via=f"GitHub release {rel.get('tag_name')}"))
        if bundle.scan:
            for p in bundle.scan.weight_files[:5]:
                uri = f"{bundle.repo.url}/blob/{bundle.repo.commit or 'HEAD'}/{p}" if bundle.repo else p
                items.setdefault(uri, WeightRef(uri=uri, host="other", found_via="file committed in repo"))

        third_party = [i for i in items.values() if i.found_via.startswith("third-party")]
        w.items = [i for i in items.values() if i not in third_party] + third_party
        official = [i for i in w.items if i not in third_party]
        open_items = [i for i in official if not i.gated]
        on_request = any(ON_REQUEST_RE.search(t or "") for t in texts)
        framework = bundle.scan.framework if bundle.scan else None
        if open_items:
            w.status = "found"
        elif official:
            w.status = "gated"
            w.notes.append("Weights are gated: accept the licence on Hugging Face and set HF_TOKEN")
        elif bundle.scan and AUTO_DOWNLOAD_RE.search(bundle.scan.readme_text):
            w.status = "found"
            line = next(l.strip() for l in bundle.scan.readme_text.splitlines() if AUTO_DOWNLOAD_RE.search(l))
            w.notes.append(f"README says the package downloads its weights at runtime: \"{line[:160]}\"")
        elif manual_links or on_request:
            w.status = "manual"
            w.notes.extend(f"Manual download: {u}" for u in manual_links[:3])
            if on_request:
                w.notes.append("Paper or README says weights/code are available on request")
        elif third_party:
            w.status = "unknown"
            w.notes.append("Only third-party weights found (not published by the paper's authors): check them before use")
        elif not releases_checked:
            w.status = "unknown"
            w.notes.append("GitHub releases could not be checked (rate limit): weights may be published there")
        elif framework in DL_FRAMEWORKS:
            w.status = "missing"
            w.notes.append("No released weights found; a learned model would have to be trained")
        else:
            w.status = "unknown"
            w.notes.append("No weights found; the method may not need any (no deep-learning framework detected)")
        if manual_links and w.status == "found":
            w.notes.extend(f"Also linked (manual download): {u}" for u in manual_links[:2])

    # ─── example data, licences, compute ──────────────────────────────────

    def _resolve_rest(self, bundle: ResolvedBundle) -> None:
        r = bundle.report
        scan = bundle.scan
        if scan and scan.example_data:
            r.example_data.status = "found"
            r.example_data.items = scan.example_data[:10]
        else:
            r.example_data.status = "unknown" if scan else "missing"
            if scan and re.search(r"\b(demo|example|sample)\b[^\n]{0,80}(data|image|scan|file)", scan.readme_text, re.I):
                r.example_data.notes.append("README mentions demo/example data; download location needs a manual check")

        if bundle.repo and not bundle.license_checked:
            r.licenses.notes.append("Code licence unknown: the GitHub repository lookup failed")
        elif bundle.repo:
            lic = bundle.repo.license
            if lic in (None, ""):
                r.licenses.notes.append("Repository has no licence file: code is all-rights-reserved by default")
            elif lic == "NOASSERTION":
                r.licenses.code = "custom (see LICENSE file)"
            else:
                r.licenses.code = lic
        wl = next((i.license for i in r.weights.items if i.license and not i.found_via.startswith("third-party")), None)
        r.licenses.weights = wl
        if wl and re.search(r"nc|non-?commercial|research", wl, re.I):
            r.licenses.notes.append(f"Weights licence '{wl}' restricts commercial use")

        fw = scan.framework if scan else None
        r.compute.framework = fw if fw != "none" else None
        readme_vram, readme_train = vram_mentions(scan.readme_text if scan else "")
        paper_vram, paper_train = vram_mentions(bundle.paper_text.full if bundle.paper_text else "")
        if not readme_vram and readme_train:
            r.notes.append(f"README mentions {max(readme_train)} GB GPUs for training (not used as the inference requirement)")
        if not readme_vram and not paper_vram and paper_train:
            r.notes.append(f"Paper mentions {max(paper_train)} GB GPUs for training (not used as the inference requirement)")
        if readme_vram:
            r.compute.est_vram_gb = float(min(readme_vram))
        elif paper_vram:
            r.compute.est_vram_gb = float(min(paper_vram))
            r.notes.append(f"GPU memory estimate ({min(paper_vram)} GB) comes from the paper and may describe training hardware")
        vram = readme_vram or paper_vram or readme_train or paper_train
        r.compute.gpu_likely = True if fw in DL_FRAMEWORKS or vram else (False if fw == "none" else None)

    def _verdict(self, bundle: ResolvedBundle) -> None:
        r = bundle.report
        if not r.paper and r.code.status != "found":
            r.blockers.append("Could not identify the paper")
        if r.code.status != "found":
            r.blockers.append("No code repository found")
        elif bundle.code_match == "search":
            via = bundle.repo.found_via if bundle.repo else "search"
            r.blockers.append(f"No official code: the closest match was found via {via}, not linked from the paper, and may be "
                              "unofficial (a re-implementation); confirm it before building")
        elif bundle.code_match == "weak":
            r.blockers.append("Weak code match: the paper links this repository, but nothing ties it to this paper (it may be a "
                              "tool or dependency the paper uses); confirm it is the official code before building")
        if r.weights.status in ("missing", "gated", "manual"):
            r.blockers.append({"missing": "No released model weights", "gated": "Weights are gated (licence acceptance needed)",
                               "manual": "Weights need a manual download"}[r.weights.status])
        if bundle.repo and bundle.license_checked and not bundle.repo.license:
            r.blockers.append("Code has no licence")
        # A candidate nothing ties to the paper stays listed (it can still be built once confirmed), but the paper has no
        # official code as far as ARE can tell, which is what "blocked" means
        if r.code.status != "found" or bundle.code_match in ("search", "weak"):
            r.verdict = "blocked"
        elif r.blockers:
            r.verdict = "partial"
        else:
            r.verdict = "ready"


# ─── parsing helpers ──────────────────────────────────────────────────────────

def _strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).strip()


TRAINING_RE = re.compile(r"\btrain(ed|ing)?\b|\bpre-?train|\bfine-?tun", re.I)


def vram_mentions(text: str) -> tuple[list[int], list[int]]:
    """GPU-memory figures (GB) in ``text``, split into (inference-or-unspecified, training) by the line they appear on."""
    general, training = [], []
    for line in (text or "").splitlines():
        for a, b in VRAM_RE.findall(line):
            gb = int(a or b)
            if 2 <= gb <= 96:
                (training if TRAINING_RE.search(line) else general).append(gb)
    return general, training


def _parse_info_refs(text: str) -> tuple[str | None, str | None]:
    """(HEAD commit sha, default branch) from a git-upload-pack ref advertisement."""
    sha = re.search(r"([0-9a-f]{40}) HEAD\x00", text)
    branch = re.search(r"symref=HEAD:refs/heads/(\S+)", text)
    return (sha.group(1) if sha else None, branch.group(1) if branch else None)


def _distinctive_surnames(authors: list[str]) -> list[str]:
    """Author surnames long enough not to match by accident (skips e.g. Xu, Yang, Zhao, Wang)."""
    names = []
    for a in authors:
        parts = a.replace(",", " ").split()
        if parts and len(last := parts[-1].strip(".").lower()) >= 5:
            names.append(last)
    return list(dict.fromkeys(names))


def _method_name(title: str) -> str:
    """The method's short name, when the title is "Name: description" (e.g. "nnU-Net: ..." -> "nnunet")."""
    head = title.split(":", 1)[0] if ":" in title else ""
    return re.sub(r"[^a-z0-9]", "", head.lower()) if 0 < len(head.split()) <= 3 else ""


def _title_key(title: str) -> list[str]:
    stop = {"a", "an", "the", "of", "for", "and", "in", "on", "with", "to", "via", "from", "by", "using"}
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in stop and len(w) > 2]
    return words[:5]


def _parse_arxiv_feed(xml: str) -> list[PaperMeta]:
    root = ET.fromstring(xml)
    out = []
    for e in root.findall(f"{ATOM}entry"):
        title = " ".join((e.findtext(f"{ATOM}title") or "").split())
        id_url = e.findtext(f"{ATOM}id") or ""
        # "http://arxiv.org/abs/2304.12306v2", or before 2007 "http://arxiv.org/abs/physics/0508025v5"
        m = re.search(r"arxiv\.org/abs/(\d{4}\.\d{4,5}|[a-z][a-z-]*(?:\.[A-Za-z]{2})?/\d{7})", id_url) or re.search(r"(\d{4}\.\d{4,5})", id_url)
        if not m or title.lower() == "error":
            continue
        pdf = next((l.get("href") for l in e.findall(f"{ATOM}link") if l.get("title") == "pdf"), None)
        published = e.findtext(f"{ATOM}published") or ""
        out.append(PaperMeta(
            title=title,
            authors=[a.findtext(f"{ATOM}name") or "" for a in e.findall(f"{ATOM}author")],
            year=int(published[:4]) if published[:4].isdigit() else None,
            venue=e.findtext(f"{ARXIV_NS}journal_ref"),
            abstract=" ".join((e.findtext(f"{ATOM}summary") or "").split()) or None,
            arxiv_id=m.group(1), doi=e.findtext(f"{ARXIV_NS}doi"),
            url=f"https://arxiv.org/abs/{m.group(1)}", pdf_url=pdf,
        ))
    return out


def _s2_to_meta(d: dict[str, Any]) -> PaperMeta | None:
    if not d or not d.get("title"):
        return None
    ext = d.get("externalIds") or {}
    return PaperMeta(
        title=d["title"], authors=[a.get("name", "") for a in d.get("authors") or []],
        year=d.get("year"), venue=d.get("venue") or None, abstract=d.get("abstract"),
        arxiv_id=ext.get("ArXiv"), doi=ext.get("DOI"), url=d.get("url"),
        pdf_url=(d.get("openAccessPdf") or {}).get("url"),
    )
