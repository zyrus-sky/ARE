"""S0: classify what the user pasted."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ARXIV_ID_RE = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(v\d+)?(?![\d])")
# arXiv ids from before 2007 name the archive: physics/0508025, hep-th/9711200, math.AG/0101001
ARXIV_OLD_ID = r"[a-z][a-z-]*(?:\.[A-Za-z]{2})?/\d{7}"
ARXIV_OLD_RE = re.compile(rf"({ARXIV_OLD_ID})(v\d+)?", re.I)
ARXIV_URL_RE = re.compile(rf"arxiv\.org/(?:abs|pdf|html)/(\d{{4}}\.\d{{4,5}}|{ARXIV_OLD_ID})(v\d+)?", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>\[\]]+[^\s\"<>.,;)\[\]])", re.I)
GITHUB_RE = re.compile(r"github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})", re.I)
HF_MODEL_RE = re.compile(r"huggingface\.co/(?!papers/|datasets/|spaces/|docs/|blog/)([\w.-]+)/([\w.-]+)", re.I)

Kind = Literal["arxiv", "doi", "github", "hf_model", "text"]


@dataclass(frozen=True)
class Query:
    raw: str
    kind: Kind
    value: str  # arXiv id, DOI, "owner/repo", "org/model" or the free text


def classify(raw: str) -> Query:
    q = raw.strip()
    if m := ARXIV_URL_RE.search(q):
        return Query(q, "arxiv", m.group(1))
    if m := GITHUB_RE.search(q):
        return Query(q, "github", f"{m.group(1)}/{m.group(2).removesuffix('.git')}")
    if m := HF_MODEL_RE.search(q):
        return Query(q, "hf_model", f"{m.group(1)}/{m.group(2)}")
    if m := DOI_RE.search(q):
        doi = m.group(1)
        arxiv_doi = re.match(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", doi, re.I)
        return Query(q, "arxiv", arxiv_doi.group(1)) if arxiv_doi else Query(q, "doi", doi)
    bare = re.sub(r"^arxiv:\s*", "", q, flags=re.I)
    if ARXIV_ID_RE.fullmatch(bare):
        return Query(q, "arxiv", ARXIV_ID_RE.fullmatch(bare).group(1))
    if m := ARXIV_OLD_RE.fullmatch(bare):
        return Query(q, "arxiv", m.group(1))
    return Query(q, "text", q)
