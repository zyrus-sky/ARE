"""Find and classify URLs in paper / README text (code repos, weight hosts)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.intake.query import ARXIV_ID_RE, GITHUB_RE

URL_RE = re.compile(r"https?://[^\s<>\"'`)\]}]+", re.I)
# PDF text often breaks URLs across lines or inserts spaces after "github.com/"
GITHUB_LOOSE_RE = re.compile(r"github\s*\.\s*com\s*/\s*([A-Za-z0-9][A-Za-z0-9-]{0,38})\s*/\s*([A-Za-z0-9._-]{1,100})", re.I)

S3_RE = re.compile(r"(?:s3|gs)://[A-Za-z0-9._-]+/[^\s\"'`)\]]*", re.I)
NOT_CODE_OWNERS = {"features", "topics", "sponsors", "marketplace", "orgs", "settings", "login", "about"}
WEIGHT_EXT_RE = re.compile(r"\.(pth|pt|ckpt|safetensors|onnx|h5|hdf5|pkl|pb|tflite|bin|npz)(\?|$)", re.I)


@dataclass(frozen=True)
class WeightLink:
    url: str
    host: str  # huggingface | github-release | zenodo | gdrive | dropbox | other
    manual: bool  # requires a browser / account (Drive, Dropbox, Baidu, "upon request")


def urls_in(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for u in URL_RE.findall(text or ""):
        seen[u.rstrip(".,;:")] = None
    return list(seen)


def github_repos_in(text: str) -> list[str]:
    """Ordered, de-duplicated "owner/repo" mentions (URLs and PDF-mangled forms)."""
    out: dict[str, None] = {}
    for rx in (GITHUB_RE, GITHUB_LOOSE_RE):
        for owner, repo in rx.findall(text or ""):
            repo = re.sub(r"\.git$", "", repo).rstrip(".")
            if owner.lower() in NOT_CODE_OWNERS or not repo:
                continue
            out.setdefault(f"{owner}/{repo}", None)
    return list(out)


def arxiv_ids_in(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in ARXIV_ID_RE.finditer(text or "")))


IMAGE_RE = re.compile(r"\.(svg|png|jpe?g|gif|webp)(\?|$)", re.I)


def weight_links_in(text: str) -> list[WeightLink]:
    links: list[WeightLink] = []
    for u in urls_in(text):
        low = u.lower()
        if IMAGE_RE.search(low) or "/badge" in low or "shields.io" in low:
            continue
        if "huggingface.co/" in low and "/datasets/" not in low and "/spaces/" not in low and "/papers/" not in low:
            links.append(WeightLink(u, "huggingface", False))
        elif "github.com/" in low and "/releases/download/" in low:
            links.append(WeightLink(u, "github-release", False))
        elif "zenodo.org/" in low:
            links.append(WeightLink(u, "zenodo", False))
        elif "drive.google.com" in low or "docs.google.com" in low:
            links.append(WeightLink(u, "gdrive", True))
        elif "dropbox.com" in low or "pan.baidu.com" in low or "onedrive" in low or "1drv.ms" in low:
            links.append(WeightLink(u, "dropbox" if "dropbox" in low else "other", True))
        elif WEIGHT_EXT_RE.search(low):
            links.append(WeightLink(u, "other", False))
    # Public cloud buckets, often given as CLI commands rather than links (e.g. "aws s3 cp s3://bucket/model.pth .")
    for bucket in dict.fromkeys(S3_RE.findall(text or "")):
        links.append(WeightLink(bucket, "other", False))
    return links
