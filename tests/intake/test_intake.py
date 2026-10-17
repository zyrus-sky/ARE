"""Offline tests for paper intake (implementation_plan.md P1): query parsing, link finding, the
resolver's Readiness Report, the static repo scan, quote verification, Method Card assembly,
the job store and the HTTP API. All network access goes through a fake Http.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services.intake import links as L
from services.intake import repo_scan
from services.intake.http import HttpError
from services.intake.llm import ExtractionError
from services.intake.method_card import CARD_SCHEMA, Sources, build_method_card, static_card
from services.intake.pdf import PaperText
from services.intake.query import classify
from services.intake.resolver import Resolver

fitz = pytest.importorskip("fitz")

ARXIV_ID = "2401.00001"
SHA = "a" * 40
TITLE = "SegModel: Robust Organ Segmentation in CT Volumes"

PAPER_PAGES = [
    f"{TITLE}\nWe present SegModel, a network that segments 12 organs in abdominal CT scans.\n"
    "Code and weights: https://github.com/acme/segmodel",
    "Input volumes are resampled to 1.5 mm isotropic spacing and intensities are clipped to the range\n"
    "-1000 to 1000 Hounsfield units. SegModel reaches a mean Dice score of 0.91 on the held-\nout test set (Table 2).\n"
    "Training used 4 NVIDIA A100 GPUs with 80 GB of memory each.",
]

README = f"""# SegModel
Official code for [SegModel](https://arxiv.org/abs/{ARXIV_ID}).
Inference needs a GPU with 8 GB of VRAM.
Pretrained weights: https://huggingface.co/acme/segmodel-weights
![badge](https://zenodo.org/badge/DOI/10.5281/zenodo.1.svg)
"""

INFER_PY = '''import argparse
import torch

def predict(volume):
    return volume

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=str, help="Path to a NIfTI CT volume")
    p.add_argument("--threshold", type=float, default=0.5, help="Mask probability threshold")
    p.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    p.add_argument("--fast", action="store_true")
    open("SHOULD_NOT_EXIST.txt", "w")
'''

TRAIN_PY = '''import argparse
p = argparse.ArgumentParser()
p.add_argument("--epochs", type=int, default=100)
'''


def _atom(arxiv_id: str, title: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/{arxiv_id}v1</id>
    <published>2024-01-01T00:00:00Z</published>
    <title>{title}</title>
    <summary>We present SegModel for CT organ segmentation.</summary>
    <author><name>Ada Lovelace</name></author>
    <link title="pdf" href="http://arxiv.org/pdf/{arxiv_id}v1" rel="related"/>
  </entry>
</feed>"""


def _pdf(pages: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(40, 40, 560, 800), text, fontsize=9)
    return doc.tobytes()


class FakeHttp:
    def __init__(self, routes: dict[str, object]):
        self.routes = routes
        self.calls: list[str] = []

    def _get(self, url: str):
        self.calls.append(url)
        for key, val in self.routes.items():
            if url.startswith(key):
                if isinstance(val, Exception):
                    raise val
                return val
        raise HttpError(url, 404)

    def get_json(self, url, headers=None):
        return self._get(url)

    def get_text(self, url, headers=None):
        v = self._get(url)
        return v if isinstance(v, str) else json.dumps(v)

    def get_bytes(self, url, max_bytes=0):
        return self._get(url)


def full_routes(**overrides) -> dict[str, object]:
    base = "https://raw.githubusercontent.com/acme/segmodel"
    routes: dict[str, object] = {
        f"https://export.arxiv.org/api/query?id_list={ARXIV_ID}": _atom(ARXIV_ID, TITLE),
        f"https://arxiv.org/pdf/{ARXIV_ID}": _pdf(PAPER_PAGES),
        f"https://huggingface.co/api/papers/{ARXIV_ID}": {"id": ARXIV_ID},
        f"https://huggingface.co/api/models?filter=arxiv:{ARXIV_ID}": [{"id": "acme/segmodel-weights", "downloads": 10}],
        "https://huggingface.co/api/models/acme/segmodel-weights": {
            "id": "acme/segmodel-weights", "gated": False, "cardData": {"license": "apache-2.0"},
            "siblings": [{"rfilename": "model.safetensors"}], "tags": [f"arxiv:{ARXIV_ID}"],
        },
        f"{base}/HEAD/README.md": README,
        "https://api.github.com/repos/acme/segmodel/commits/main": SHA,
        "https://api.github.com/repos/acme/segmodel/git/trees/": {"tree": [
            {"path": p, "type": "blob"} for p in
            ["README.md", "requirements.txt", "infer.py", "train.py", "examples/case1.nii.gz", "docs/fig.png"]
        ]},
        "https://api.github.com/repos/acme/segmodel/releases": [],
        "https://api.github.com/repos/acme/segmodel": {
            "default_branch": "main", "license": {"spdx_id": "MIT"}, "stargazers_count": 5, "fork": False,
        },
        f"{base}/{SHA}/requirements.txt": "torch>=2.0\nnibabel\n",
        f"{base}/{SHA}/infer.py": INFER_PY,
        f"{base}/{SHA}/train.py": TRAIN_PY,
    }
    routes.update(overrides)
    return routes


# ─── query + links ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,kind,value", [
    ("https://arxiv.org/abs/2304.12306v2", "arxiv", "2304.12306"),
    ("arXiv:2208.05868", "arxiv", "2208.05868"),
    ("2208.05868", "arxiv", "2208.05868"),
    ("https://arxiv.org/abs/physics/0508025", "arxiv", "physics/0508025"),     # ids from before 2007 name the archive
    ("arXiv:hep-th/9711200v3", "arxiv", "hep-th/9711200"),
    ("math.AG/0101001", "arxiv", "math.AG/0101001"),
    ("https://doi.org/10.48550/arXiv.2304.12306", "arxiv", "2304.12306"),
    ("10.1111/2041-210X.13472", "doi", "10.1111/2041-210X.13472"),
    ("https://github.com/weecology/DeepForest.git", "github", "weecology/DeepForest"),
    ("https://huggingface.co/ibm-nasa-geospatial/Prithvi-EO-1.0-100M", "hf_model", "ibm-nasa-geospatial/Prithvi-EO-1.0-100M"),
    ("segment anything in medical images", "text", "segment anything in medical images"),
])
def test_classify(raw, kind, value):
    q = classify(raw)
    assert (q.kind, q.value) == (kind, value)


def test_github_repos_in_handles_pdf_mangled_urls():
    text = "code at https://github.com/acme/segmodel. Also github. com/ other / tool and github.com/features/x"
    assert L.github_repos_in(text) == ["acme/segmodel", "other/tool"]


def test_weight_links_classification():
    text = ("https://huggingface.co/acme/m https://drive.google.com/file/d/xyz "
            "https://zenodo.org/badge/DOI/10.5281/zenodo.1.svg https://example.com/model_final.pth")
    got = {(l.host, l.manual) for l in L.weight_links_in(text)}
    assert got == {("huggingface", False), ("gdrive", True), ("other", False)}


# ─── resolver ─────────────────────────────────────────────────────────────────

def test_resolver_ready_report():
    http = FakeHttp(full_routes())
    bundle = Resolver(http=http).resolve(f"https://arxiv.org/abs/{ARXIV_ID}")
    r = bundle.report
    assert r.paper.title == TITLE
    assert r.code.status == "found"
    repo = r.code.items[0]
    assert (repo.url, repo.commit, repo.license) == ("https://github.com/acme/segmodel", SHA, "MIT")
    assert r.weights.status == "found"
    assert r.weights.items[0].uri == "hf://acme/segmodel-weights"
    assert r.example_data.status == "found" and r.example_data.items == ["examples/case1.nii.gz"]
    assert r.licenses.code == "MIT" and r.licenses.weights == "apache-2.0"
    assert r.compute.framework == "pytorch" and r.compute.est_vram_gb == 8.0  # README beats the paper's training GPUs
    assert r.verdict == "ready" and r.blockers == []
    assert not any("zenodo.org/badge" in w.uri for w in r.weights.items)


def test_resolver_no_code_is_blocked():
    routes = full_routes()
    routes[f"https://arxiv.org/pdf/{ARXIV_ID}"] = _pdf(["A paper with no code link at all."])
    for k in [k for k in routes if "github" in k]:
        del routes[k]
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.verdict == "blocked"
    assert "No code repository found" in r.blockers


def test_resolver_manual_weights_is_partial():
    routes = full_routes(**{
        f"https://huggingface.co/api/models?filter=arxiv:{ARXIV_ID}": [],
        "https://raw.githubusercontent.com/acme/segmodel/HEAD/README.md":
            f"Official code for arXiv {ARXIV_ID}. Weights: https://drive.google.com/file/d/abc/view",
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.weights.status == "manual"
    assert r.verdict == "partial"
    assert "Weights need a manual download" in r.blockers


def test_resolver_github_query_finds_paper_via_readme():
    bundle = Resolver(http=FakeHttp(full_routes())).resolve("https://github.com/acme/segmodel")
    assert bundle.report.paper and bundle.report.paper.arxiv_id == ARXIV_ID
    assert bundle.paper_text is not None


def test_resolver_rate_limit_is_reported_not_fatal():
    routes = full_routes(**{"https://api.github.com/repos/acme/segmodel": HttpError("https://api.github.com/repos/acme/segmodel", 403)})
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.status == "found"
    assert any("GITHUB_TOKEN" in n for n in r.notes)


# ─── repo scan ────────────────────────────────────────────────────────────────

def test_repo_scan_extracts_params_and_entries_without_executing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scan = repo_scan.scan(["infer.py", "train.py", "pyproject.toml"], {
        "infer.py": INFER_PY, "train.py": TRAIN_PY,
        "pyproject.toml": '[project]\nname = "seg"\n[project.scripts]\nsegmodel = "seg.cli:main"\n',
        "broken.py": "def (:\n",
    })
    assert not (tmp_path / "SHOULD_NOT_EXIST.txt").exists()
    params = {p.spec.name: p.spec for p in scan.params if p.path == "infer.py"}
    assert params["threshold"].type == "float" and params["threshold"].default == 0.5
    assert params["device"].type == "enum" and params["device"].choices == ["cpu", "cuda"]
    assert params["fast"].type == "bool" and params["fast"].default is False
    kinds = {(e.path, e.kind, e.symbol) for e, _ in scan.entry_points}
    assert ("infer.py", "function", "predict") in kinds
    assert ("pyproject.toml", "console_script", "segmodel = seg.cli:main") in kinds
    assert scan.framework == "pytorch"
    assert all(ev.verified and ev.loc.startswith(("infer.py:", "train.py:", "pyproject.toml:")) for _, ev in scan.entry_points)


# ─── method card ──────────────────────────────────────────────────────────────

def _bundle():
    return Resolver(http=FakeHttp(full_routes())).resolve(ARXIV_ID)


def test_quote_verification():
    src = Sources(_bundle())
    ok = src.locate("paper", "SegModel reaches a mean Dice score of 0.91 on the held-out test set")
    assert ok.verified and ok.loc == "p.2"  # hyphenated line break re-joined
    assert src.locate("readme", "Inference needs a GPU with 8 GB of VRAM.").verified
    assert src.locate("code", 'p.add_argument("--threshold", type=float, default=0.5').loc.startswith("infer.py:")
    fake = src.locate("paper", "SegModel achieves state-of-the-art results on every benchmark")
    assert not fake.verified
    assert not src.locate("paper", "CT scans").verified  # too short to count as evidence


def test_static_card_uses_primary_entry_params():
    card = static_card(_bundle())
    names = [p.name for p in card.params.value]
    assert names == ["input", "threshold", "device", "fast"]  # train.py --epochs excluded
    assert card.params.confidence == "high"
    assert card.hardware.value.min_vram_gb == 8.0


class FakeExtractor:
    name = "fake"
    max_source_chars = None

    def __init__(self, raw=None, error=None):
        self.raw, self.error = raw, error
        self.seen_user = ""

    def extract(self, system, user, schema):
        assert schema is CARD_SCHEMA
        self.seen_user = user
        if self.error:
            raise self.error
        return self.raw


def _field(value, *quotes):
    return {"value": value, "quotes": [{"source": s, "quote": q} for s, q in quotes]}


def test_llm_values_kept_only_with_verified_quotes():
    raw = {
        "task": _field("organ segmentation", ("paper", "a network that segments 12 organs in abdominal CT scans")),
        "modality": _field("CT", ("paper", "SegModel is the best model ever made for everything")),
        "inputs": _field([{"name": "ct", "type": "Volume", "format": "NIfTI",
                           "constraints": [{"key": "spacing_mm", "value": "1.5"}], "preprocessing": ["clip HU to [-1000, 1000]"]}],
                         ("paper", "Input volumes are resampled to 1.5 mm isotropic spacing")),
        "outputs": _field(None),
        "reported_metrics": _field([{"name": "Dice", "value": "0.91", "dataset": "held-out test set", "reference": "Table 2"}],
                                   ("paper", "reaches a mean Dice score of 0.91")),
        "hardware": _field({"gpu_required": True, "min_vram_gb": 80, "notes": None}, ("paper", "4 NVIDIA A100 GPUs with 80 GB")),
        "training_data": _field(None),
        "limitations": _field(None),
        "param_docs": _field([{"name": "--threshold", "doc": "Mask probability threshold"}],
                             ("code", 'help="Mask probability threshold"')),
        "preferred_entry_point": "infer.py",
    }
    ext = FakeExtractor(raw)
    card = build_method_card(_bundle(), ext)
    assert card.extractor == "fake"
    assert card.task.value == "organ segmentation" and card.task.evidence[0].loc == "p.1"
    assert card.modality.value is None and card.modality.unverified_value == "CT"  # fabricated quote
    assert card.inputs.value[0].constraints == {"spacing_mm": "1.5"}
    assert card.reported_metrics.value[0].reference == "Table 2"
    assert card.hardware.value.min_vram_gb == 8.0  # static README evidence wins over training hardware
    assert next(p for p in card.params.value if p.name == "threshold").doc == "Mask probability threshold"
    assert card.entry_points.value[0].path == "infer.py"
    assert f'<paper page="2">' in ext.seen_user and "<readme" in ext.seen_user


def test_extractor_failure_falls_back_to_static():
    card = build_method_card(_bundle(), FakeExtractor(error=ExtractionError("boom")))
    assert card.extractor.startswith("static (boom")
    assert card.params.value


def test_no_extractor_gives_static_card():
    card = build_method_card(_bundle(), None)
    assert card.extractor.startswith("static (no LLM configured")
    assert card.task.value is None and card.task.confidence == "unknown"


# ─── jobs + API ───────────────────────────────────────────────────────────────

def _store(tmp_path, resolver_factory=None, researcher_factory=lambda: None):
    from services.intake.jobs import IntakeJobStore
    return IntakeJobStore(
        jobs_dir=tmp_path / "jobs",
        resolver_factory=resolver_factory or (lambda: Resolver(http=FakeHttp(full_routes()))),
        extractor_factory=lambda: None,
        researcher_factory=researcher_factory,
    )


def test_job_runs_and_persists(tmp_path):
    store = _store(tmp_path)
    job = store.submit(ARXIV_ID, wait=True)
    assert job.status == "done"
    assert [(s.name, s.state) for s in job.stages] == [("resolving", "done"), ("researching", "skipped"), ("understanding", "done")]
    assert job.readiness.verdict == "ready" and job.method_card is not None
    from services.intake.jobs import IntakeJobStore
    reloaded = IntakeJobStore(jobs_dir=tmp_path / "jobs").get(job.id)
    assert reloaded and reloaded.readiness.verdict == "ready"


def test_job_failure_is_captured(tmp_path):
    class Boom:
        def resolve(self, *a):
            raise RuntimeError("resolver exploded")
    job = _store(tmp_path, lambda: Boom()).submit("x", wait=True)
    assert job.status == "failed" and "resolver exploded" in job.error
    assert job.stages[0].state == "failed"


def test_job_get_rejects_path_like_ids(tmp_path):
    assert _store(tmp_path).get("../../etc/passwd") is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from services.intake import api, jobs
    monkeypatch.setattr(jobs, "_store", _store(tmp_path))
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def test_api_roundtrip(client):
    res = client.post("/api/intake", json={"query": ARXIV_ID})
    assert res.status_code == 202
    job_id = res.json()["id"]
    import time
    for _ in range(50):
        job = client.get(f"/api/intake/{job_id}").json()
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert job["status"] == "done" and job["readiness"]["verdict"] == "ready"
    assert any(j["id"] == job_id for j in client.get("/api/intake").json())


def test_api_validation(client):
    assert client.post("/api/intake", json={"query": "  "}).status_code == 400
    assert client.get("/api/intake/doesnotexist").status_code == 404
    assert client.post("/api/intake/pdf", content=b"not a pdf").status_code == 400


def test_script_style_entry_without_main_guard_ranks_above_side_folders():
    script = 'import argparse\nparser = argparse.ArgumentParser()\nparser.add_argument("-i", "--data_path", type=str)\nargs = parser.parse_args()\n'
    side = 'import argparse\nif __name__ == "__main__":\n    argparse.ArgumentParser().parse_args()\n'
    scan = repo_scan.scan(["MedSAM_Inference.py", "comparisons/infer_baseline.py"],
                          {"MedSAM_Inference.py": script, "comparisons/infer_baseline.py": side})
    first, ev = scan.entry_points[0]
    assert (first.path, first.kind, first.line) == ("MedSAM_Inference.py", "cli", 4)
    assert ev.quote == "args = parser.parse_args()"


def test_paper_training_gpus_are_not_an_inference_requirement():
    routes = full_routes(**{"https://raw.githubusercontent.com/acme/segmodel/HEAD/README.md":
                            f"# SegModel\nOfficial code for arXiv {ARXIV_ID}.\n"})
    bundle = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID)
    card = static_card(bundle)
    assert card.hardware.value.min_vram_gb is None
    assert bundle.report.compute.est_vram_gb is None
    assert any("80 GB GPUs for training" in n for n in bundle.report.notes)


def test_dependency_link_loses_to_repo_found_by_method_name():
    """Like nnU-Net's arXiv paper, which links only its data-loader dependency."""
    routes = full_routes(**{
        f"https://arxiv.org/pdf/{ARXIV_ID}": _pdf([f"{TITLE}\nWe use https://github.com/acme/batchgen for loading."]),
        "https://raw.githubusercontent.com/acme/batchgen/HEAD/README.md": "# batchgen\nFast data augmentation.",
        f"https://api.github.com/search/repositories?q={ARXIV_ID}": {"items": []},
        "https://api.github.com/search/repositories?q=segmodel": {"items": [{"full_name": "acme/segmodel"}]},
        "https://raw.githubusercontent.com/acme/segmodel/HEAD/README.md": "# SegModel\nOrgan segmentation.",
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "segmodel"
    assert any("named after the method" in n for n in r.code.notes)
    assert any("Also considered acme/batchgen" in n for n in r.code.notes)


def test_commit_pinned_via_git_refs_without_api_call():
    refs = ("001e# service=git-upload-pack\n0000" + "0159" + "b" * 40 + " HEAD" + chr(0)
            + "multi_ack symref=HEAD:refs/heads/dev agent=git\n")
    routes = full_routes(**{"https://github.com/acme/segmodel.git/info/refs": refs})
    http = FakeHttp(routes)
    r = Resolver(http=http).resolve(ARXIV_ID).report
    assert r.code.items[0].commit == "b" * 40
    assert not any("/commits/" in u for u in http.calls)


def _no_code_routes(**extra):
    """A paper that links no repository (like the GPT-4 report or the original U-Net paper)."""
    routes = full_routes()
    routes[f"https://arxiv.org/pdf/{ARXIV_ID}"] = _pdf([f"{TITLE}\nNo code is released."])
    routes.update(extra)
    return routes


def test_reading_lists_and_reimplementations_are_not_code():
    awesome = "# Awesome segmentation\n" + "\n".join(f"- https://arxiv.org/abs/2401.{i:05d}" for i in range(1, 20))
    reimpl = f"# segmodel-pytorch\nUnofficial PyTorch implementation of SegModel (arXiv {ARXIV_ID})."
    routes = _no_code_routes(**{
        f"https://api.github.com/search/repositories?q={ARXIV_ID}": {"items": [{"full_name": "fan/awesome-seg"}]},
        "https://api.github.com/search/repositories?q=segmodel": {"items": [{"full_name": "someone/segmodel-pytorch"}]},
        "https://api.github.com/search/repositories?q=": {"items": []},
        "https://raw.githubusercontent.com/fan/awesome-seg/HEAD/README.md": awesome,
        "https://raw.githubusercontent.com/someone/segmodel-pytorch/HEAD/README.md": reimpl,
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.status == "missing" and r.verdict == "blocked"


def test_search_found_repo_that_only_cites_the_paper_is_rejected():
    routes = _no_code_routes(**{
        f"https://api.github.com/search/repositories?q={ARXIV_ID}": {"items": [{"full_name": "fan/uses-segmodel"}]},
        "https://api.github.com/search/repositories?q=": {"items": []},
        "https://raw.githubusercontent.com/fan/uses-segmodel/HEAD/README.md": f"# My project\nWe build on arXiv {ARXIV_ID}.",
    })
    assert Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report.verdict == "blocked"


def test_search_found_repo_from_unrelated_owner_is_flagged():
    routes = _no_code_routes(**{
        f"https://api.github.com/search/repositories?q={ARXIV_ID}": {"items": [{"full_name": "labx/organ-seg"}]},
        "https://api.github.com/search/repositories?q=": {"items": []},
        "https://raw.githubusercontent.com/labx/organ-seg/HEAD/README.md": f"# {TITLE}\nCode for arXiv {ARXIV_ID}.",
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "organ-seg" and r.code.items[0].found_via == "GitHub search"
    assert r.verdict == "blocked" and any("may be unofficial" in b for b in r.blockers)


def test_hf_model_card_link_beats_downstream_repo_linked_in_paper():
    """Like Prithvi: the paper links a downstream task repo first; the official model card links the real code."""
    routes = full_routes(**{
        f"https://arxiv.org/pdf/{ARXIV_ID}": _pdf([f"{TITLE}\nDownstream task code: https://github.com/lab/downstream-task"]),
        "https://raw.githubusercontent.com/lab/downstream-task/HEAD/README.md": "# Downstream\nFlood mapping fine-tuning scripts.",
        "https://huggingface.co/acme/segmodel-weights/raw/main/README.md":
            "Code: https://github.com/acme/segmodel and https://github.com/acme/segmodel#usage",
        "https://raw.githubusercontent.com/acme/segmodel/HEAD/README.md": "# Official code\nOrgan segmentation.",
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "segmodel"
    assert "Hugging Face model card" in r.code.items[0].found_via
    assert r.verdict == "ready"


def test_third_party_model_card_does_not_confirm_unrelated_repo():
    """Like GPT-4 / U-Net: unrelated HF models are tagged with famous papers and link their own repos."""
    routes = _no_code_routes(**{
        f"https://huggingface.co/api/models?filter=arxiv:{ARXIV_ID}": [{"id": "someone/chatbot", "downloads": 10**6}],
        "https://huggingface.co/someone/chatbot/raw/main/README.md": "Training code: https://github.com/someone/chatbot",
        "https://raw.githubusercontent.com/someone/chatbot/HEAD/README.md": f"# Chatbot\nCompared against arXiv {ARXIV_ID}.",
        "https://api.github.com/search/repositories?q=": {"items": []},
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.status == "missing" and r.verdict == "blocked"


def test_gated_model_linked_from_readme_is_gated():
    routes = full_routes(**{
        f"https://huggingface.co/api/models?filter=arxiv:{ARXIV_ID}": [],
        "https://huggingface.co/api/models/acme/segmodel-weights": {
            "id": "acme/segmodel-weights", "gated": "auto", "siblings": [{"rfilename": "model.safetensors"}], "tags": []},
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.weights.status == "gated" and r.verdict == "partial"


def _dependency_only_routes(search_items, readmes):
    routes = full_routes(**{
        f"https://arxiv.org/pdf/{ARXIV_ID}": _pdf([f"{TITLE}\nWe use https://github.com/acme/batchgen for loading."]),
        "https://raw.githubusercontent.com/acme/batchgen/HEAD/README.md": "# batchgen\nFast data augmentation.",
        f"https://api.github.com/search/repositories?q={ARXIV_ID}": {"items": []},
        "https://api.github.com/search/repositories?q=segmodel": {"items": search_items},
        "https://api.github.com/search/repositories?q=": {"items": []},
    })
    routes.update({f"https://raw.githubusercontent.com/{k}/HEAD/README.md": v for k, v in readmes.items()})
    return routes


def test_same_org_repo_wins_even_if_readme_says_implementation_of():
    """nnU-Net case: the official README's wording must not trip the re-implementation filter."""
    routes = _dependency_only_routes([{"full_name": "acme/segmodel", "stargazers_count": 9000}],
                                     {"acme/segmodel": "# SegModel\nThis is the implementation of SegModel."})
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "segmodel" and r.verdict == "ready"


def test_weak_paper_link_ranks_above_unrelated_search_hit():
    routes = _dependency_only_routes([{"full_name": "stranger/organ-seg", "stargazers_count": 5}],
                                     {"stranger/organ-seg": f"# {TITLE}\nCode for arXiv {ARXIV_ID}."})
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "batchgen"
    assert any("Weak code match" in b for b in r.blockers)
    assert r.verdict == "blocked" and r.code.status == "found"      # still listed (buildable once confirmed), not ready


def test_forks_skipped_and_most_starred_original_preferred():
    readme = f"# {TITLE}\nOfficial implementation. arXiv {ARXIV_ID}."
    routes = _dependency_only_routes(
        [{"full_name": "copycat/segmodel", "stargazers_count": 1, "fork": True},
         {"full_name": "mirror/segmodel", "stargazers_count": 2},
         {"full_name": "bigco/segmodel", "stargazers_count": 700}],
        {"copycat/segmodel": readme, "mirror/segmodel": readme, "bigco/segmodel": readme})
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].url == "https://github.com/bigco/segmodel"


def test_strong_evidence_search_hit_is_not_flagged():
    """DeepForest-by-DOI case: paywalled paper, but the repo is named after the method, cites it and is about it."""
    routes = _no_code_routes(**{
        "https://api.github.com/search/repositories?q=segmodel": {"items": [{"full_name": "labx/SegModel", "stargazers_count": 700}]},
        "https://api.github.com/search/repositories?q=": {"items": []},
        "https://raw.githubusercontent.com/labx/SegModel/HEAD/README.md": f"# {TITLE}\nBy Ada Lovelace. Cite: arXiv {ARXIV_ID}.",
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "SegModel" and r.verdict == "ready"


def test_uncredited_reimplementation_with_matching_name_is_flagged():
    """U-Net case: a popular Keras port is named after the method, cites it and uses it as the heading."""
    routes = _no_code_routes(**{
        "https://api.github.com/search/repositories?q=segmodel": {"items": [{"full_name": "fan/SegModel", "stargazers_count": 5000}]},
        "https://api.github.com/search/repositories?q=": {"items": []},
        "https://raw.githubusercontent.com/fan/SegModel/HEAD/README.md": f"# {TITLE}\nKeras version. Cite: arXiv {ARXIV_ID}.",
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.verdict == "blocked" and any("may be unofficial" in b for b in r.blockers)


def test_repo_only_on_third_party_model_card_is_flagged():
    """U-Net case: a popular re-implementation linked from someone else's model card must not look official."""
    routes = _no_code_routes(**{
        f"https://huggingface.co/api/models?filter=arxiv:{ARXIV_ID}": [{"id": "fan/segmodel-finetune", "downloads": 10**5}],
        "https://huggingface.co/fan/segmodel-finetune/raw/main/README.md": "Code: https://github.com/fan/pytorch-segmodel",
        "https://raw.githubusercontent.com/fan/pytorch-segmodel/HEAD/README.md": "# PyTorch SegModel\nCustomised version.",
        "https://api.github.com/search/repositories?q=": {"items": []},
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.code.items[0].repo == "pytorch-segmodel"
    assert r.verdict == "blocked" and any("may be unofficial" in b for b in r.blockers)


def test_rate_limited_releases_make_weights_unknown_not_missing():
    routes = full_routes(**{
        f"https://huggingface.co/api/models?filter=arxiv:{ARXIV_ID}": [],
        "https://raw.githubusercontent.com/acme/segmodel/HEAD/README.md": f"# SegModel\nOfficial code for arXiv {ARXIV_ID}.",
        "https://api.github.com/repos/acme/segmodel/releases": HttpError("https://api.github.com/repos/acme/segmodel/releases", 403),
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.weights.status == "unknown"
    assert any("releases could not be checked" in n for n in r.weights.notes)


def test_arxiv_outage_falls_back_to_hf_paper_metadata():
    routes = full_routes(**{
        f"https://export.arxiv.org/api/query?id_list={ARXIV_ID}": HttpError("https://export.arxiv.org/api/query", 429),
        f"https://huggingface.co/api/papers/{ARXIV_ID}": {
            "id": ARXIV_ID, "title": TITLE, "summary": "abstract", "publishedAt": "2024-01-01T00:00:00Z",
            "authors": [{"name": "Ada Lovelace"}]},
    })
    r = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID).report
    assert r.paper.title == TITLE and r.paper.authors == ["Ada Lovelace"]
    assert r.verdict == "ready"
    assert any("Hugging Face paper metadata" in n for n in r.notes)


def test_readme_training_hardware_is_not_an_inference_requirement():
    """MedSAM case: 'trained on ... A100 GPUs (80G)' in the README must not become min VRAM."""
    routes = full_routes(**{"https://raw.githubusercontent.com/acme/segmodel/HEAD/README.md":
                            f"# SegModel\nOfficial code for arXiv {ARXIV_ID}.\nThe model was trained on 20 A100 GPUs (80 GB).\n"})
    bundle = Resolver(http=FakeHttp(routes)).resolve(ARXIV_ID)
    assert bundle.report.compute.est_vram_gb != 80
    card = static_card(bundle)
    assert card.hardware.value.min_vram_gb is None
    assert any("for training" in n for n in bundle.report.notes)


def test_arxiv_feed_entries_with_old_style_ids():
    from services.intake.resolver import _parse_arxiv_feed
    xml = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/physics/0508025v5</id>'
           "<title>An index to quantify an individual's scientific research output</title>"
           "<published>2005-08-03T00:00:00Z</published><author><name>J. E. Hirsch</name></author></entry></feed>")
    [p] = _parse_arxiv_feed(xml)
    assert (p.arxiv_id, p.year, p.url) == ("physics/0508025", 2005, "https://arxiv.org/abs/physics/0508025")
