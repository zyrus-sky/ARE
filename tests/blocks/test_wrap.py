"""P3/P4: proposal checks, synthetic inputs, output checks, registry ↔ canvas sync, the wrap repair loop, block nodes.

No container engine needed: sandbox runs are replaced by fakes that follow the adapter contract.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from services.blocks import adapter, verify, wrap
from services.blocks.registry import BlockRegistry
from services.common.are_types import BlockManifest, BlockRuntime, BlockSource, BlockLicense, ParamSpec, PortSpec
from services.flow import engine, nodes_blocks
from services.flow.core import REGISTRY

GOOD_ADAPTER = '''import json, os
from pathlib import Path
from PIL import Image

def main():
    params = json.load(open("/in/.are/params.json"))
    out = Path("/out/mask"); out.mkdir(parents=True, exist_ok=True)
    for f in sorted(Path("/in/image").iterdir()):
        im = Image.open(f).convert("L")
        im.point(lambda v: 255 if v > params.get("threshold", 50) else 0).save(out / (f.stem + ".png"))

if __name__ == "__main__":
    main()
'''


def proposal(code: str = GOOD_ADAPTER, **over) -> dict:
    raw = {"summary": "Thresholds images into masks.",
           "inputs": [{"name": "image", "type": "Image2D", "doc": "photos"}],
           "outputs": [{"name": "mask", "type": "LabelMap", "doc": "binary masks"}],
           "params": [{"name": "threshold", "type": "int", "default": "50", "min": 0, "max": 255, "doc": "cut-off",
                       "evidence": "README §Usage"}],
           "adapter": code, "example": {"inputs": {"image": "assets/dog.png"}}, "notes": []}
    raw.update(over)
    return raw


# ─── fakes for the sandbox ────────────────────────────────────────────────────

def fake_run(stage: Path, out: Path) -> verify.RunResult:
    """Execute the adapter's logic on the host with /in and /out remapped (the test adapters are trusted)."""
    code = (stage / ".are" / adapter.ADAPTER_NAME).read_text(encoding="utf-8")
    if "raise" in code.split("def main")[1]:
        return verify.RunResult("error", 1, "", "Traceback ...\nRuntimeError: model weights not found", 0.1)
    code = code.replace('"/in/', f'"{stage.as_posix()}/').replace('"/out/', f'"{out.as_posix()}/')
    out.mkdir(parents=True, exist_ok=True)
    ns: dict = {"__name__": "__main__"}
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            exec(compile(code, "are_block.py", "exec"), ns)
    except SystemExit as e:
        return verify.RunResult("error", int(e.code or 0), "", err.getvalue(), 0.1)
    return verify.RunResult("ok", 0, "done", err.getvalue(), 0.1)


TRUTH_BOX = {"box": (16, 16, 48, 48)}     # where the "repository's" ground-truth mask marks the object


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    def run_in_block(image, command, inputs_dir, outputs_dir, **kw):
        if command[:2] == ["python", "-c"]:          # copy the repo's example (or its ground truth) out of the "image"
            outputs_dir.mkdir(parents=True, exist_ok=True)
            for port in json.loads(command[3]) if len(command) > 3 else ["image"]:
                (outputs_dir / port).mkdir()
                if port == "truth":
                    mask = Image.new("L", (64, 64), 0)
                    mask.paste(255, TRUTH_BOX["box"])
                    mask.save(outputs_dir / port / "dog.png")
                else:
                    img = Image.new("RGB", (64, 64), (10, 10, 10))
                    img.paste((240, 240, 240), (16, 16, 48, 48))
                    img.save(outputs_dir / port / "dog.png")
            return verify.RunResult("ok", 0, "", "", 0.1)
        if command[1] == "/in/dice.py":              # the ground-truth comparison, run on the host
            args = [str(inputs_dir) + a[3:] if a.startswith("/in") else a for a in command[1:]]
            r = subprocess.run([sys.executable, *args], capture_output=True, text=True, timeout=60)
            return verify.RunResult("ok" if r.returncode == 0 else "error", r.returncode, r.stdout, r.stderr, 0.1)
        return fake_run(Path(inputs_dir), Path(outputs_dir))
    monkeypatch.setattr(verify, "run_in_block", run_in_block)
    return tmp_path


@pytest.fixture
def registry(tmp_path, monkeypatch):
    reg = BlockRegistry(tmp_path / "registry")
    monkeypatch.setattr("services.blocks.registry._registry", reg)
    reg.on_change(nodes_blocks.sync)
    yield reg
    for k in [k for k in REGISTRY if k.startswith("block:")]:
        REGISTRY.pop(k)


# ─── proposal checks ──────────────────────────────────────────────────────────

def test_check_proposal_normalises_and_reports():
    p, problems = wrap.check_proposal(proposal())
    assert problems == []
    assert p["params"][0]["default"] == 50 and p["params"][0]["range"] == (0.0, 255.0)
    assert p["example"] == {"inputs": {"image": "/opt/block/src/assets/dog.png"}, "expected": {}}
    _, problems = wrap.check_proposal(proposal(code="def main(:\n", inputs=[{"name": "x", "type": "Photo", "doc": ""}],
                                               params=[{"name": "mode", "type": "enum", "doc": ""}]))
    text = " | ".join(problems)
    assert "syntax error" in text and "unknown type 'Photo'" in text and "enum 'mode' needs choices" in text


def test_pick_files_prefers_entry_points_and_packages():
    tree = [["segment_anything/__init__.py", 300], ["segment_anything/predictor.py", 9000], ["notebooks/x.py", 10],
            ["scripts/amg.py", 5000], ["setup.py", 800], ["huge.py", 900_000]]
    assert wrap.pick_files(tree, ["scripts/amg.py"])[:3] == ["scripts/amg.py", "segment_anything/__init__.py",
                                                             "segment_anything/predictor.py"]


# ─── synthetic inputs and output checks ───────────────────────────────────────

@pytest.mark.parametrize("data_type", sorted(adapter.ALL_TYPES))
def test_synthetic_input_for_every_type(tmp_path, data_type):
    why = verify.synthesize(data_type, tmp_path, "x")
    if why:
        assert data_type in ("Structure",), why
        return
    assert (tmp_path / "x.parquet").is_file() or (tmp_path / "x.json").is_file() or any((tmp_path / "x").iterdir())


def test_synthetic_volume_is_a_readable_nifti(tmp_path):
    verify.synthesize("Volume", tmp_path, "ct")
    raw = (tmp_path / "ct" / "synthetic.nii").read_bytes()
    assert int.from_bytes(raw[:4], "little") == 348 and raw[344:347] == b"n+1"
    assert len(raw) == 352 + 48 * 48 * 32 * 4


def test_check_output_catches_missing_and_degenerate(tmp_path):
    out = tmp_path / "out"
    assert "wrote no files" in verify.check_output("LabelMap", out, "mask")
    (out / "mask").mkdir(parents=True)
    Image.new("L", (8, 8), 0).save(out / "mask" / "a.png")
    assert verify.check_output("LabelMap", out, "mask") is None      # all background: nothing found is a valid mask
    (out / "render").mkdir()
    Image.new("RGB", (8, 8), (40, 40, 40)).save(out / "render" / "a.png")
    assert "single value" in verify.check_output("Image2D", out, "render")
    Image.fromarray(np.eye(8, dtype=np.uint8) * 255).convert("RGB").save(out / "render" / "b.png")
    assert verify.check_output("Image2D", out, "render") is None
    pd.DataFrame({"a": [None, None]}).to_csv(out / "stats.csv", index=False)
    assert "only missing values" in verify.check_output("Table", out, "stats")
    pd.DataFrame(columns=["xmin", "ymin", "xmax", "ymax", "score"]).to_csv(out / "boxes.csv", index=False)
    assert verify.check_output("Detections", out, "boxes") is None     # no objects in the image
    assert "empty table" in verify.check_output("Table", out, "boxes")


# ─── verification and the wrap loop ───────────────────────────────────────────

def test_verify_runs_smoke_then_example(sandbox):
    p, _ = wrap.check_proposal(proposal())
    v = verify.verify("are-block/x:1", p["adapter"], p["inputs"], p["outputs"], {"threshold": 50}, sandbox / "w", p["example"])
    assert [(lv["level"], lv["status"]) for lv in v.levels] == [("L0", "pass"), ("L1", "ran")]
    assert v.trust == "smoke"


def test_ground_truth_agreement_earns_example_trust(sandbox):
    p, problems = wrap.check_proposal(proposal(example={"inputs": {"image": "assets/dog.png"}, "params": {"threshold": 60, "ghost": 1},
                                                        "truth": {"output": "mask", "path": "assets/dog_mask.png"}}))
    assert not problems and p["example"]["params"] == {"threshold": 60}
    assert p["example"]["truth"] == {"output": "mask", "path": "/opt/block/src/assets/dog_mask.png"}
    v = verify.verify("are-block/x:1", p["adapter"], p["inputs"], p["outputs"], {"threshold": 50}, sandbox / "w", p["example"])
    l1 = v.levels[1]
    assert (l1["status"], v.trust, l1["measured"]) == ("pass", "example", {"dog.png": 1.0})
    assert "mean Dice 1.000 against the repository's ground truth" in l1["detail"]


def test_output_that_contradicts_the_ground_truth_is_unverified(sandbox, monkeypatch):
    monkeypatch.setitem(TRUTH_BOX, "box", (0, 0, 12, 12))     # the object is elsewhere: Dice 0
    p, _ = wrap.check_proposal(proposal(example={"inputs": {"image": "assets/dog.png"}, "truth": {"output": "mask", "path": "m.png"}}))
    v = verify.verify("are-block/x:1", p["adapter"], p["inputs"], p["outputs"], {"threshold": 50}, sandbox / "w", p["example"])
    assert (v.levels[1]["status"], v.trust) == ("fail", "unverified") and "mean Dice 0.000" in v.levels[1]["detail"]
    _, problems = wrap.check_proposal(proposal(example={"inputs": {"image": "a.png"}, "truth": {"output": "image", "path": "m.png"}}))
    assert problems == ["example.truth needs a mask or Detections output port and either an example input port or a path"]


def test_wrap_does_not_register_a_block_that_contradicts_the_ground_truth(sandbox, registry, monkeypatch):
    monkeypatch.setitem(TRUTH_BOX, "box", (0, 0, 12, 12))
    monkeypatch.setattr(wrap, "inspect_image", lambda image, want, docker=None, digest=False: {
        "tree": [], "readme": "", "python": "3.11", "files": {}, "weights": [], "packages": []})
    bad = proposal(example={"inputs": {"image": "assets/dog.png"}, "truth": {"output": "mask", "path": "m.png"}})
    model = Model(bad, bad, bad)
    job = wrap.WrapStore(sandbox / "wraps", registry=registry, complete=model, docker_factory=lambda: None).submit("are-block/t:1", wait=True)
    assert job.status == "failed" and "agreed with the repository's example" in job.error and "mean Dice 0.000" in job.error
    assert "mean Dice 0.000" in model.prompts[1] and registry.list() == []


PROMPTED_ADAPTER = GOOD_ADAPTER.replace("""    params = json.load(open("/in/.are/params.json"))
""", """    params = json.load(open("/in/.are/params.json"))
    if params.get("prompt_source") != "ground_truth":
        import sys
        print("NEEDS: a box prompt for each object (prompt_source=ground_truth uses the example's masks)", file=sys.stderr)
        sys.exit(3)
""")


def test_a_prompted_method_is_verified_on_the_authors_example_instead_of_synthetic_input(sandbox):
    p, problems = wrap.check_proposal(proposal(
        code=PROMPTED_ADAPTER,
        params=[{"name": "prompt_source", "type": "enum", "default": "user", "choices": ["user", "ground_truth"], "doc": "where prompts come from"}],
        example={"inputs": {"image": "assets/dog.png"}, "params": {"prompt_source": "ground_truth"}, "truth": {"output": "mask", "path": "m.png"}}))
    assert not problems
    v = verify.verify("are-block/x:1", p["adapter"], p["inputs"], p["outputs"], {"prompt_source": "user"}, sandbox / "w", p["example"])
    (l0, l1) = v.levels
    assert l0["status"] == "skipped" and "a box prompt for each object" in l0["detail"]
    assert (l1["status"], v.trust) == ("pass", "example")
    v = verify.verify("are-block/x:1", p["adapter"], p["inputs"], p["outputs"], {"prompt_source": "user"}, sandbox / "w2", None)
    assert v.trust == "unverified"              # no example to stand in for the synthetic run: nothing shows it works


class Model:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def __call__(self, system, user, schema, timeout):
        self.prompts.append(user)
        return self.answers.pop(0), "fake"


def test_wrap_repairs_from_sandbox_errors_and_registers(sandbox, registry, monkeypatch):
    monkeypatch.setattr(wrap, "inspect_image", lambda image, want, docker=None, digest=False: {
        "tree": [["thresh/__init__.py", 10], ["thresh/predict.py", 100]], "readme": "Thresholding", "python": "3.11",
        "files": {w: "def predict(): ..." for w in want}, "packages": ["pillow==11.0"],
        "weights": [["/opt/block/weights/thresh/model.pt", 2048, "ab" * 32 if digest else ""]]})
    broken = GOOD_ADAPTER.replace("    params = json.load", "    raise RuntimeError('no weights')\n    params = json.load")
    model = Model(proposal(code="def main(:"), proposal(code=broken), proposal())
    store = wrap.WrapStore(sandbox / "wraps", registry=registry, complete=model, docker_factory=lambda: None)
    job = store.submit("are-block/thresh:abc1234", wait=True)
    assert job.status == "done", job.log
    assert job.attempts == 3 and job.trust == "smoke"
    assert [(st["key"], st["state"]) for st in job.stages] == [
        ("inspecting", "done"), ("writing", "done"), ("verifying", "done"), ("registering", "done")]
    assert all(st["started"] and st["finished"] >= st["started"] for st in job.stages)
    assert "syntax error" in model.prompts[1] and "model weights not found" in model.prompts[2]
    m = registry.get(job.block_id)
    assert m.trust["level"] == "smoke" and m.inputs[0].type == "Image2D" and m.params[0].default == 50
    assert registry.adapter_code(m.id) == GOOD_ADAPTER
    want = [{"file": "thresh/model.pt", "bytes": "2048", "sha256": "ab" * 32}]          # fingerprinted when wrapping
    assert m.source.weights == want and registry.verification(m.id)["weights"] == want
    spec = REGISTRY[f"block:{m.id}"]                                  # the canvas catalog follows the registry
    assert spec.category == "Paper blocks" and spec.badge["trust"] == "smoke"
    assert [(p.id, p.type, p.data_type) for p in spec.inputs] == [("image", "files", "Image2D")]
    assert spec.params[0].type == "integer" and "README §Usage" in spec.params[0].help


def test_wrap_gives_up_when_nothing_passes(sandbox, registry, monkeypatch):
    monkeypatch.setattr(wrap, "inspect_image", lambda image, want, docker=None, digest=False: {
        "tree": [], "readme": "", "python": "3.11", "files": {}, "weights": [], "packages": []})
    broken = GOOD_ADAPTER.replace("    params = json.load", "    raise RuntimeError('x')\n    params = json.load")
    store = wrap.WrapStore(sandbox / "wraps", registry=registry, complete=Model(*[proposal(code=broken)] * 3),
                           docker_factory=lambda: None)
    job = store.submit("are-block/thresh:abc1234", wait=True)
    assert job.status == "failed" and "passed the smoke test" in job.error
    assert [st["state"] for st in job.stages] == ["done", "done", "failed", "skipped"]
    assert "passed the smoke test" in job.stages[2]["detail"]
    assert registry.list() == []


# ─── canvas: folders, block nodes, edits ──────────────────────────────────────

def manifest(block_id: str = "paper.test.threshold") -> BlockManifest:
    return BlockManifest(id=block_id, name="Threshold", version="abc1234+0", source=BlockSource(),
                         inputs=[PortSpec(name="image", type="Image2D")], outputs=[PortSpec(name="mask", type="LabelMap")],
                         params=[ParamSpec(name="threshold", type="int", default=50, range=(0, 255))],
                         runtime=BlockRuntime(tier="container", image="are-block/thresh:abc1234"),
                         trust={"level": "smoke"}, license=BlockLicense())


@pytest.fixture
def flow_root(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    return tmp_path


def run_graph(graph):
    return engine.execute(engine.Run(id="t", graph=graph, target=None))


def test_folder_to_paper_block_to_statistics(sandbox, registry, flow_root):
    photos = flow_root / "photos"
    photos.mkdir()
    for i in range(3):
        a = np.zeros((32, 32, 3), dtype=np.uint8)
        a[8:8 + 4 * (i + 1), 8:24] = 200
        Image.fromarray(a).save(photos / f"p{i}.png")
    registry.save(manifest(), GOOD_ADAPTER, None, {"trust": "smoke"})
    g = {"nodes": [{"id": "src", "type": "file_source", "data": {"params": {"folder": str(photos), "pattern": "*.png"}}},
                   {"id": "blk", "type": "block:paper.test.threshold", "data": {"params": {"threshold": 100}}},
                   {"id": "stats", "type": "files_table", "data": {"params": {}}}],
         "edges": [{"source": "src", "sourceHandle": "out", "target": "blk", "targetHandle": "image"},
                   {"source": "blk", "sourceHandle": "mask", "target": "stats", "targetHandle": "in"}]}
    r = run_graph(g)
    assert r.status == "done", {k: v.error for k, v in r.states.items()}
    assert r.states["blk"].outputs["mask"]["value"]["count"] == 3
    df = pd.read_parquet(engine.load_output(r.states["stats"].key, "out").path)
    assert list(df["file"]) == ["p0.png", "p1.png", "p2.png"]
    assert df["foreground_fraction"].round(4).tolist() == [round(64 / 1024, 4), round(128 / 1024, 4), round(192 / 1024, 4)]
    # cached on a second run; a changed file or an edited adapter invalidates exactly what depends on it
    assert run_graph(g).states["blk"].status == "cached"
    time.sleep(0.01)
    Image.fromarray(np.full((32, 32, 3), 250, dtype=np.uint8)).save(photos / "p0.png")
    os.utime(photos / "p0.png", None)
    assert run_graph(g).states["src"].status == "done"
    registry.update_adapter("paper.test.threshold", GOOD_ADAPTER + "\n# tweak\n")
    assert REGISTRY["block:paper.test.threshold"].badge["trust"] == "modified"
    r2 = run_graph(g)
    assert r2.states["src"].status == "cached" and r2.states["blk"].status == "done"


def test_block_node_reports_the_sandbox_error(sandbox, registry, flow_root):
    photos = flow_root / "photos"
    photos.mkdir()
    Image.new("RGB", (8, 8)).save(photos / "a.png")
    broken = GOOD_ADAPTER.replace("    params = json.load", "    raise RuntimeError('x')\n    params = json.load")
    registry.save(manifest(), broken, None, {"trust": "smoke"})
    r = run_graph({"nodes": [{"id": "src", "type": "file_source", "data": {"params": {"folder": str(photos)}}},
                             {"id": "blk", "type": "block:paper.test.threshold", "data": {"params": {}}}],
                   "edges": [{"source": "src", "sourceHandle": "out", "target": "blk", "targetHandle": "image"}]})
    assert r.states["blk"].status == "error" and "model weights not found" in r.states["blk"].error
    registry.delete("paper.test.threshold")
    assert "block:paper.test.threshold" not in REGISTRY


def test_file_preview_endpoint(sandbox, registry, flow_root):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.flow.api import router
    photos = flow_root / "photos"
    photos.mkdir()
    Image.fromarray((np.arange(64).reshape(8, 8) % 3).astype(np.uint8)).save(photos / "labels.png")   # values 0-2
    r = run_graph({"nodes": [{"id": "src", "type": "file_source", "data": {"params": {"folder": str(photos)}}}], "edges": []})
    key = r.states["src"].key
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    res = c.get(f"/api/flow/outputs/{key}/file", params={"name": "labels.png", "preview": True})
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"
    from io import BytesIO
    assert np.asarray(Image.open(BytesIO(res.content))).max() == 255            # label values stretched to be visible
    assert c.get(f"/api/flow/outputs/{key}/file", params={"name": "../../secret.txt"}).status_code == 404
    # label maps get one colour per instance, background black
    r = run_graph({"nodes": [{"id": "src", "type": "file_source", "data": {"params": {"folder": str(photos), "data_type": "LabelMap"}}}],
                   "edges": []})
    res = c.get(f"/api/flow/outputs/{r.states['src'].key}/file", params={"name": "labels.png", "preview": True})
    rgb = np.asarray(Image.open(BytesIO(res.content)))
    assert rgb.shape == (8, 8, 3) and (rgb[0, 0] == 0).all() and len({tuple(p) for p in rgb.reshape(-1, 3)}) == 3


def test_files_from_table_and_converter_listing(sandbox, registry, flow_root, monkeypatch):
    photos = flow_root / "photos"
    photos.mkdir()
    for name in ("a.png", "b.png"):
        Image.new("RGB", (4, 4)).save(photos / name)
    (flow_root / "list.csv").write_text("path\na.png\nb.png\nmissing.png\n", encoding="utf-8")
    from services.data import api as data_api, ingest
    from services.data.catalog import Catalog
    cat = Catalog(flow_root / "datasets")
    monkeypatch.setattr(data_api, "_catalog", cat)
    ds = ingest.import_file(cat, flow_root / "list.csv")[0].id
    r = run_graph({"nodes": [{"id": "d", "type": "dataset_source", "data": {"params": {"dataset": ds}}},
                             {"id": "f", "type": "files_from_table", "data": {"params": {"path": "path", "base_folder": str(photos)}}},
                             {"id": "s", "type": "files_table", "data": {"params": {}}}],
                   "edges": [{"source": "d", "sourceHandle": "out", "target": "f", "targetHandle": "in"},
                             {"source": "f", "sourceHandle": "out", "target": "s", "targetHandle": "in"}]})
    assert r.status == "done", {k: v.error for k, v in r.states.items()}
    assert r.states["f"].outputs["out"]["value"]["count"] == 2
    assert any("not found" in line for line in r.states["f"].logs)
    from services.flow.api import converters
    pairs = {(c["node"], c["from"]["type"], c["to"]["type"]) for c in converters()}
    assert ("files_from_table", "table", "files") in pairs and ("files_table", "files", "table") in pairs


def test_dice_never_scores_the_ground_truth_an_output_passes_along(sandbox):
    gt = np.zeros((4, 8, 8), np.uint8)
    gt[:, 2:6, 2:6] = 1
    pred = np.zeros_like(gt)
    pred[:, 2:6, 2:4] = 1                                   # half the object: Dice 2*32/(32+64) = 0.667
    (sandbox / "seg").mkdir()
    (sandbox / "truth").mkdir()
    np.savez(sandbox / "seg" / "case1.npz", gts=gt, segs=pred)  # the copy of the truth comes first in the file
    np.savez(sandbox / "truth" / "case1.npz", imgs=gt * 100, gts=gt)
    per, err = verify.dice_against_truth("img", sandbox / "seg", sandbox / "truth", "gts", sandbox / "d")
    assert err is None and per == {"case1.npz": 0.6667}


def test_detections_are_matched_to_the_authors_boxes():
    truth = pd.DataFrame({"xmin": [0, 50, 100], "ymin": [0, 50, 100], "xmax": [10, 60, 110], "ymax": [10, 60, 110], "image_path": "a.png"})
    pred = pd.DataFrame({"xmin": [1, 50, 300, 0], "ymin": [0, 51, 300, 0], "xmax": [11, 60, 310, 10], "ymax": [10, 61, 310, 10],
                         "score": [0.9, 0.8, 0.7, 0.6], "image_path": "/data/a.png"})
    # two true positives; the duplicate of the first box and the far box are false positives; one tree is missed
    assert verify.match_boxes(pred, truth) == (2, 4, 3)


def test_a_stopped_engine_fails_the_check_without_recording_it(registry, tmp_path, monkeypatch):
    """With no container engine, nothing ran: the job fails at verifying and the block keeps its last verification."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.blocks import api
    from services.sandbox.container import runner as sandbox_runner

    class Offline:
        def available(self, retries=1, delay_s=0):
            return False
    monkeypatch.setattr(verify, "run_in_block", sandbox_runner.run_in_block)     # the real runner: the engine is checked
    m = registry.save(manifest(), GOOD_ADAPTER, None, {"trust": "smoke", "levels": [{"level": "L0", "status": "pass"}]})
    store = wrap.WrapStore(tmp_path / "wraps", registry=registry, docker_factory=Offline)
    job = store.submit(m.runtime.image, block_id=m.id, mode="verify", wait=True)
    assert job.status == "failed" and verify.NO_ENGINE in job.error
    assert [(s["key"], s["state"]) for s in job.stages] == [("verifying", "failed")]
    assert registry.verification(m.id)["trust"] == "smoke"

    monkeypatch.setattr(api, "DockerCLI", Offline)
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    assert c.post(f"/api/blocks/registry/{m.id}/verify", headers={"X-ARE-Client": "t"}).status_code == 503
    assert c.post("/api/blocks/wrap", json={"image": "are-block/thresh:abc1234"}, headers={"X-ARE-Client": "t"}).status_code == 503


# ─── further checks on the user's data (§21.12) ───────────────────────────────

from services.blocks import checks  # noqa: E402


def _square_images(folder: Path, names, box=(16, 16, 48, 48), mode="RGB") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        if mode == "RGB":
            img = Image.new("RGB", (64, 64), (10, 10, 10))
            img.paste((240, 240, 240), box)
        else:
            img = Image.new("L", (64, 64), 0)
            img.paste(255, box)
        img.save(folder / f"{n}.png")
    return folder


def _checked_block(registry):
    m = registry.save(manifest(), GOOD_ADAPTER, None, {
        "trust": "example", "example": {"inputs": {"image": "/opt/block/src/assets/dog.png"}},
        "levels": [{"level": "L0", "status": "pass"}, {"level": "L1", "status": "pass", "measured": {"dog.png": 0.95}}]})
    return m


def test_reported_values_read_as_fractions():
    assert checks.reported_value("0.88") == 0.88 and checks.reported_value("88.1%") == pytest.approx(0.881)
    assert checks.reported_value("Dice 87.4 on BTCV") == pytest.approx(0.874) and checks.reported_value("n/a") is None


def test_l2_against_the_reported_metric_makes_a_block_reproduced(sandbox, registry):
    m = _checked_block(registry)
    imgs = _square_images(sandbox / "eval" / "img", ["a", "b"])
    truth = _square_images(sandbox / "eval" / "truth", ["a", "b"], mode="L")
    store = wrap.WrapStore(sandbox / "wraps", registry=registry, docker_factory=lambda: None)
    job = store.submit(m.runtime.image, block_id=m.id, mode="check", wait=True,
                       check={"kind": "l2", "folder": str(imgs), "truth": str(truth), "reported": "0.90", "files": 2})
    assert job.status == "done", job.error
    v = registry.verification(m.id)
    l2 = v["checks"]["l2"]
    assert l2["status"] == "pass" and "mean Dice 1.000 over 2 file(s)" in l2["detail"] and "the paper reports 0.90" in l2["detail"]
    assert v["trust"] == "reproduced" and registry.get(m.id).trust["level"] == "reproduced" and l2["adapter"]
    assert [s["state"] for s in job.stages] == ["done"]
    # a later L2 that misses the reported value takes "reproduced" away again
    off = _square_images(sandbox / "eval2" / "truth", ["a", "b"], box=(16, 16, 40, 40), mode="L")
    job = store.submit(m.runtime.image, block_id=m.id, mode="check", wait=True,
                       check={"kind": "l2", "folder": str(imgs), "truth": str(off), "reported": "90%"})
    v = registry.verification(m.id)
    assert v["checks"]["l2"]["status"] == "fail" and "more than 0.05 below it" in v["checks"]["l2"]["detail"]
    assert v["trust"] == "example"


def test_domain_shift_with_and_without_ground_truth(sandbox, registry):
    m = _checked_block(registry)
    store = wrap.WrapStore(sandbox / "wraps", registry=registry, docker_factory=lambda: None)
    other = _square_images(sandbox / "other" / "img", ["x"], box=(0, 0, 60, 60))
    truth = _square_images(sandbox / "other" / "truth", ["x"], box=(0, 0, 60, 60), mode="L")
    store.submit(m.runtime.image, block_id=m.id, mode="check", wait=True, check={"kind": "shift", "folder": str(other), "truth": str(truth)})
    shift = registry.verification(m.id)["checks"]["shift"][0]
    assert shift["status"] == "pass" and "against 0.950 on the authors' example (up 0.050)" in shift["detail"]
    store.submit(m.runtime.image, block_id=m.id, mode="check", wait=True, check={"kind": "shift", "folder": str(other)})
    shifts = registry.verification(m.id)["checks"]["shift"]
    assert len(shifts) == 2 and shifts[0]["status"] == "ran"
    here, there = shifts[0]["measured"]["here"]["mask cover"], shifts[0]["measured"]["example"]["mask cover"]
    assert here == pytest.approx(3600 / 4096, abs=1e-3) and there == pytest.approx(1024 / 4096, abs=1e-3)
    assert "mask cover 0.8789 here vs 0.25 on the authors' example" in shifts[0]["detail"]


def test_spot_check_shows_inputs_and_outputs_and_keeps_the_verdict(sandbox, registry):
    m = _checked_block(registry)
    store = wrap.WrapStore(sandbox / "wraps", registry=registry, docker_factory=lambda: None)
    folder = _square_images(sandbox / "spot" / "img", ["p1", "p2", "p3", "p4", "p5"])
    job = store.submit(m.runtime.image, block_id=m.id, mode="check", wait=True, check={"kind": "spot", "folder": str(folder)})
    assert job.status == "done", job.error
    spot = registry.verification(m.id)["checks"]["spot"]
    assert [p["input"] for p in spot["pairs"]] == ["p1.png", "p2.png", "p3.png", "p4.png"]          # at most four
    assert all(p["input_preview"] and p["output_preview"] for p in spot["pairs"])
    assert (registry._dir(m.id) / "spot" / "output-1.png").is_file()
    assert store.spot_verdict(m.id, "right", "masks follow the squares")["verdict"]["verdict"] == "right"
    assert registry.verification(m.id)["checks"]["spot"]["verdict"]["note"] == "masks follow the squares"


def test_check_api_takes_only_uploaded_folders(sandbox, registry, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from services.blocks import api
    monkeypatch.setattr(engine, "ROOT", tmp_path / "flow")
    m = _checked_block(registry)

    class Online:
        def available(self, retries=1, delay_s=0):
            return True
    monkeypatch.setattr(api, "DockerCLI", Online)
    submitted = []

    class Store(wrap.WrapStore):          # the real store, without starting a sandbox run
        def submit(self, image, **k):
            submitted.append(k)
            return WrapJob_like(k)
    store = Store(tmp_path / "wraps", registry=registry, docker_factory=lambda: None)
    monkeypatch.setattr(wrap, "get_store", lambda: store)
    app = FastAPI()
    app.include_router(api.router)
    c = TestClient(app)
    H = {"X-ARE-Client": "t"}
    outside = _square_images(tmp_path / "elsewhere", ["a"])
    assert c.post(f"/api/blocks/registry/{m.id}/check", json={"kind": "shift", "folder": str(outside)}, headers=H).status_code == 400
    up = _square_images(tmp_path / "flow" / "uploads" / "u1", ["a"])
    assert c.post(f"/api/blocks/registry/{m.id}/check", json={"kind": "l2", "folder": str(up)}, headers=H).status_code == 400
    r = c.post(f"/api/blocks/registry/{m.id}/check", json={"kind": "shift", "folder": str(up)}, headers=H)
    assert r.status_code == 202 and submitted[0]["check"]["files"] == 1 and submitted[0]["mode"] == "check"
    assert c.get(f"/api/blocks/registry/{m.id}/spot/../block.json").status_code == 404
    assert c.post(f"/api/blocks/registry/{m.id}/spot-check", json={"verdict": "right"}, headers=H).status_code == 400


def WrapJob_like(k):
    from services.common.are_types import WrapJob
    return WrapJob(id="j1", mode="check", image="x", block_id=k.get("block_id"), check=k.get("check"), created_at="t", updated_at="t")
