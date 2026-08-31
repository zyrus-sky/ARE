"""P2 acceptance: build the pilot repositories in the container sandbox and print a results table.

    python tools/build_pilot.py              # all entries
    python tools/build_pilot.py --only 0,3   # selected entries
    python tools/build_pilot.py --keep       # keep the images (default: remove after recording)

Needs a running Docker engine and internet access (through the allowlisting proxy). Commits are the
repositories' current default-branch heads, read over git's smart-HTTP endpoint (no GitHub API quota).
Weights are fetched only where listed below, to keep bandwidth reasonable; every build still runs the
pickle scan over files committed in the repository.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from services.intake.resolver import _parse_info_refs  # noqa: E402
from services.sandbox.container.builder import BuildRequest, ContainerBuilder  # noqa: E402

# (github repo, weights to fetch, note)
PILOT: list[tuple[str, list[str], str]] = [
    ("wasserth/TotalSegmentator", [], "CT segmentation (nnU-Net based)"),
    ("bowang-lab/MedSAM", [], "SAM for medical images"),
    ("MIC-DKFZ/nnUNet", [], "segmentation framework"),
    ("bowang-lab/MedSAM2", [], "3D medical SAM2"),
    ("weecology/DeepForest", [], "tree crowns, RGB"),
    ("NASA-IMPACT/hls-foundation-os", [], "Prithvi fine-tuning (mmcv/mmseg)"),
    ("facebookresearch/HighResCanopyHeight", [], "canopy height"),
    ("opengeos/segment-geospatial", [], "samgeo"),
    ("sustainlab-group/SatMAE", [], "SatMAE (old timm pin)"),
    ("facebookresearch/segment-anything", ["https://dl.fbaipublicfiles.com/segment_anything/sam_vit_b_01ec64.pth"],
     "SAM — full demo: weights fetched and pickle-scanned"),
]


def _smoke(smoke: dict) -> str:
    if not smoke:
        return "—"
    failed = smoke.get("failed") or {}
    if smoke.get("status") != "ok":
        return smoke.get("status", "?")
    return f"ok ({len(smoke.get('modules', []))})" if not failed else "failed: " + ", ".join(failed)


def head_commit(repo: str) -> str:
    text = httpx.get(f"https://github.com/{repo}.git/info/refs?service=git-upload-pack", timeout=30,
                     headers={"User-Agent": "git/2.40"}).text
    sha, _branch = _parse_info_refs(text)
    if not sha:
        raise RuntimeError(f"could not read HEAD of {repo}")
    return sha


def main() -> None:
    import logging
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    argv = sys.argv[1:]
    keep = "--keep" in argv
    chosen = [PILOT[int(i)] for i in argv[argv.index("--only") + 1].split(",")] if "--only" in argv else PILOT
    builder = ContainerBuilder()
    rows = []
    for repo, weights, note in chosen:
        try:
            commit = head_commit(repo)
            res = builder.build(BuildRequest(block_id=repo.replace("/", "-"), repo_url=f"https://github.com/{repo}",
                                             commit=commit, weights=weights))
        except Exception as e:  # a network or engine failure on one repo must not lose the others' results
            print(f"done: {repo} -> error before or during build: {type(e).__name__}: {e}", file=sys.stderr)
            rows.append((repo, "—", "error", "—", 0, "—", "—", "—", "—", 0, 0, f"{type(e).__name__}: {e}"[:200]))
            continue
        denied = sorted({h["host"] for h in res.hosts if not h["allowed"]})
        nfiles = len(res.weights.get("files", [])) if res.weights else 0
        rows.append((repo, commit[:7], res.status, res.env_spec, len(res.attempts), "; ".join(res.repairs) or "—",
                     ", ".join(denied) or "—", res.scan.get("verdict", "—"), _smoke(res.smoke), nfiles, res.duration_s,
                     "; ".join(res.notes[-2:])[:200]))
        print(f"done: {repo} -> {res.status} ({res.duration_s}s)", file=sys.stderr)
        print(json.dumps({"repo": repo, "status": res.status, "smoke": _smoke(res.smoke), "notes": res.notes[-4:],
                          "last_log": res.attempts[-1]["log_tail"][-1500:] if res.status != "built" and res.attempts else ""}),
              file=sys.stderr, flush=True)
        if res.image and not keep and not weights:
            builder.docker(["rmi", "-f", res.image], timeout=300)
    print("| repo | commit | status | deps from | attempts | automatic repairs | refused hosts | pickle scan | smoke import | weight files | s | note |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        print("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")
    built = sum(1 for r in rows if r[2] == "built")
    print(f"\n{built}/{len(rows)} built without human help")


if __name__ == "__main__":
    main()
