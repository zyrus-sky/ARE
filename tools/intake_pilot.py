"""Run paper intake (S1 Readiness Report + static Method Card) on the P1 pilot set and print a results table.

    python tools/intake_pilot.py            # all pilot entries
    python tools/intake_pilot.py 0 10       # entries [0, 10)
    python tools/intake_pilot.py --only 3,5 --pause 20
    python tools/intake_pilot.py --fresh    # ignore the response cache

Uses live network. Successful responses are cached in data/intake/pilot-cache/ (failures, such as rate limits, are
not), so a run that hit a limit can simply be repeated later and a rerun after a resolver change costs no requests. Set GITHUB_TOKEN (60 → 5000 GitHub API calls/hour) and optionally S2_API_KEY for a
full run; without them later entries report rate-limit notes. The "expected" column is what a
careful manual check should find; it is a starting point, re-check any mismatch by hand.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.intake.http import HttpxClient, MAX_PDF_BYTES  # noqa: E402
from services.intake.method_card import static_card  # noqa: E402
from services.intake.resolver import Resolver  # noqa: E402

CACHE = Path(__file__).resolve().parents[1] / "data" / "intake" / "pilot-cache"


class CachedHttp:
    """The live client with a disk cache of successful responses (keyed by URL and request headers)."""

    def __init__(self, inner: HttpxClient | None = None, root: Path = CACHE):
        import hashlib
        self.inner, self.root, self._key = inner or HttpxClient(), root, hashlib.sha256
        root.mkdir(parents=True, exist_ok=True)

    def _cached(self, url: str, headers: dict | None, fetch) -> bytes:
        f = self.root / self._key(f"{url}|{sorted((headers or {}).items())}".encode()).hexdigest()
        if f.is_file():
            return f.read_bytes()
        body = fetch()
        f.write_bytes(body)
        return body

    def get_json(self, url, headers=None):
        import json
        return json.loads(self._cached(url, headers, lambda: self.inner._get(url, headers, 5 * 1024 * 1024)))

    def get_text(self, url, headers=None):
        return self._cached(url, headers, lambda: self.inner._get(url, headers, 5 * 1024 * 1024)).decode("utf-8", errors="replace")

    def get_bytes(self, url, max_bytes=MAX_PDF_BYTES):
        return self._cached(url, None, lambda: self.inner._get(url, None, max_bytes))

# (query, expected code repo or None, expected verdict, why it is in the set)
PILOT: list[tuple[str, str | None, str, str]] = [
    ("2208.05868", "wasserth/TotalSegmentator", "ready", "medical: CT segmentation, weights via GitHub releases"),
    ("https://arxiv.org/abs/2304.12306", "bowang-lab/MedSAM", "ready", "medical: SAM for medical images"),
    ("1809.10486", "MIC-DKFZ/nnUNet", "partial", "medical: framework, no single released model"),
    ("2201.01266", "Project-MONAI/research-contributions", "ready", "medical: Swin UNETR"),
    ("2504.03600", "bowang-lab/MedSAM2", "ready", "medical: 2025 paper, HF weights"),
    ("2405.12971", "microsoft/BiomedParse", "partial", "medical: gated HF weights (negative control)"),
    ("https://github.com/weecology/DeepForest", "weecology/DeepForest", "ready", "EO: tree crowns, repo query -> paper via README DOI"),
    ("2310.18660", "NASA-IMPACT/hls-foundation-os", "ready", "EO: Prithvi foundation model"),
    ("2304.07213", "facebookresearch/HighResCanopyHeight", "ready", "EO: Meta/WRI canopy height"),
    ("https://github.com/opengeos/segment-geospatial", "opengeos/segment-geospatial", "partial",
     "EO: samgeo; wraps SAM and its README never says where weights come from (the code fetches SAM's at runtime)"),
    ("https://github.com/Clay-foundation/model", "Clay-foundation/model", "ready", "EO: Clay foundation model, no arXiv"),
    ("2207.08051", "sustainlab-group/SatMAE", "ready", "EO: SatMAE"),
    ("2304.02643", "facebookresearch/segment-anything", "ready", "general: SAM, direct weight links"),
    ("10.1111/2041-210X.13472", "weecology/DeepForest", "ready", "DOI query"),
    ("TotalSegmentator robust segmentation of 104 anatomical structures in CT images", "wasserth/TotalSegmentator", "ready", "free-text query"),
    ("https://huggingface.co/ibm-nasa-geospatial/Prithvi-EO-1.0-100M", None, "ready", "HF model query"),
    ("1505.04597", None, "blocked", "U-Net: no official repo (negative control)"),
    ("2303.08774", None, "blocked", "GPT-4 report: no code (negative control)"),
    ("2108.07258", None, "blocked", "foundation-models survey: no code (negative control)"),
    ("2106.09685", "microsoft/LoRA", "ready", "general ML method with code (LoRA)"),
]


def main(entries: list[tuple[str, str | None, str, str]], pause_s: float = 0.0, cache: bool = True) -> None:
    import time

    rows = []
    for n, (query, exp_repo, exp_verdict, why) in enumerate(entries):
        if n and pause_s:
            time.sleep(pause_s)  # GitHub search allows 10 requests/minute without a token
        bundle = Resolver(http=CachedHttp() if cache else None).resolve(query)
        r = bundle.report
        repo = r.code.items[0] if r.code.items else None
        got_repo = f"{repo.owner}/{repo.repo}" if repo else None
        card = static_card(bundle)
        repo_ok = exp_repo is None or (got_repo or "").lower() == exp_repo.lower()
        verdict_ok = r.verdict == exp_verdict
        rows.append((
            query[:48], (r.paper.title[:40] if r.paper else "—"), got_repo or "—", bundle.code_match or "—",
            r.weights.status, r.verdict, "✓" if repo_ok and verdict_ok else f"✗ expected {exp_repo or '-'} / {exp_verdict}",
            len(card.params.value or []), len(card.entry_points.value or []), r.elapsed_s,
            "; ".join(r.blockers + [n for n in r.notes if "Rate limited" in n]),
        ))
        print(f"done: {query[:60]} -> {r.verdict} ({r.elapsed_s}s)", file=sys.stderr)
    print("| query | paper | code | matched by | weights | verdict | check | params | entries | s | blockers / notes |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        print("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")
    ok = sum(1 for row in rows if row[6] == "✓")
    print(f"\n{ok}/{len(rows)} match the expected code repo and verdict")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")       # the table has check marks; Windows consoles default to cp1252
    # tools/intake_pilot.py [start end] | tools/intake_pilot.py --only 3,5,7 [--pause 20]
    argv = sys.argv[1:]
    pause = float(argv[argv.index("--pause") + 1]) if "--pause" in argv else 0.0
    option_values = {argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("--pause", "--only")}
    if "--only" in argv:
        chosen = [PILOT[int(i)] for i in argv[argv.index("--only") + 1].split(",")]
    else:
        nums = [int(a) for a in argv if a.isdigit() and a not in option_values][:2]
        chosen = PILOT[slice(*nums)] if nums else PILOT
    main(chosen, pause, cache="--fresh" not in argv)
