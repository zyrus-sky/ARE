"""Sharing paper blocks (services/registry, implementation_plan.md §22.2): bundles are signed and checked, tampering is
refused, and an install rebuilds and verifies the block here instead of trusting the publisher."""

from __future__ import annotations

import json
import shutil
from types import SimpleNamespace

import pytest

from services.blocks.registry import BlockRegistry
from services.common.are_types import BlockLicense, BlockManifest, BlockRuntime, BlockSource, PortSpec
from services.registry import install, share
from services.sandbox.container.builder import BuildResult

COMMIT = "dca509fe793f601edb92606367a655c15ac00fdf"


@pytest.fixture
def world(tmp_path, monkeypatch):
    reg = BlockRegistry(tmp_path / "blocks")
    monkeypatch.setattr("services.blocks.registry._registry", reg)
    m = BlockManifest(id="paper.sam.test", name="Segment Anything", version="dca509f+ae76ed63",
                      source=BlockSource(paper={"title": "Segment Anything"},
                                         repo={"url": "https://github.com/facebookresearch/segment-anything", "commit": COMMIT}),
                      inputs=[PortSpec(name="image", type="Image2D")], outputs=[PortSpec(name="masks", type="LabelMap")],
                      runtime=BlockRuntime(tier="container", image="localhost/are-block/sam:dca509fe793f"),
                      trust={"level": "example"}, license=BlockLicense(code="Apache-2.0"))
    reg.save(m, "print('adapter')", {"task": {"value": "segment"}},
             {"trust": "example", "example": {"inputs": {"image": "/opt/block/src/notebooks/images/dog.jpg"}},
              "weights": [{"file": "sam_vit_b.pth", "bytes": "375042383", "sha256": "ec2d" * 16}]}, "torch==2.4.0")
    keys = share.Keys(tmp_path / "registry")
    return SimpleNamespace(reg=reg, keys=keys, tmp=tmp_path, manifest=m)


def publish_to_index(w) -> str:
    out = share.make_bundle("paper.sam.test", w.reg, w.keys, w.tmp / "registry")
    idx = w.tmp / "index"
    (idx / "bundles").mkdir(parents=True)
    shutil.copy(out["bundle"], idx / "bundles" / out["bundle_name"])
    (idx / "index.json").write_text(json.dumps(share.merge_index(None, out["entry"])), encoding="utf-8")
    return str(idx / "index.json")


def test_publishing_signs_a_bundle_with_this_computers_key(world):
    me = world.keys.mine()
    assert world.keys.trusted()[me["key_id"]]["name"] == "you (this computer)"
    out = share.make_bundle("paper.sam.test", world.reg, world.keys, world.tmp / "registry")
    e = out["entry"]
    assert e["publisher"] == me["key_id"] and e["bundle"].startswith("bundles/paper.sam.test-") and e["commit"] == COMMIT
    assert world.keys.verify(e) == "you (this computer)"
    assert world.keys.verify({**e, "version": "other"}) is None                       # the signature covers the version
    assert world.keys.verify({**e, "bundle_sha256": "0" * 64}) is None
    files = share.open_bundle((world.tmp / "registry" / "outbox" / out["bundle_name"]).read_bytes(), e)
    assert set(files) == {"block.json", "are_block.py", "method_card.json", "verification.json", "lockfile.txt", "build.json"}
    assert json.loads(files["build.json"])["commit"] == COMMIT


def test_tampered_bundles_and_unknown_keys_are_refused(world):
    where = publish_to_index(world)
    entry = share.read_index(where, world.keys)["blocks"][0]
    assert entry["signed_by"] == "you (this computer)" and entry["installed_version"] == "dca509f+ae76ed63"
    data = (world.tmp / "index" / entry["bundle"]).read_bytes()
    with pytest.raises(share.ShareError, match="does not match the hash"):
        share.open_bundle(data + b"x", entry)
    stranger = share.Keys(world.tmp / "elsewhere")
    assert share.read_index(where, stranger)["blocks"][0]["signed_by"] is None
    with pytest.raises(share.ShareError, match="not signed by a key you trust"):
        share.as_trusted_entry(entry, stranger)
    with pytest.raises(share.ShareError):
        world.keys.trust("bad", "bm90IGEga2V5")
    with pytest.raises(share.ShareError):
        share.bundle_url(where, {**entry, "bundle": "../../secret.zip"})


class FakeBuilder:
    def __init__(self, status="built"):
        self.status, self.requests = status, []

    def build(self, req):
        self.requests.append(req)
        return BuildResult(status=self.status, image=f"are-block/{req.block_id}:{req.commit[:12]}" if self.status == "built" else None,
                           lockfile="torch==2.4.0", weights={"files": [{"path": "/opt/block/weights/sam_vit_b.pth", "sha256": "ffff" * 16}]},
                           notes=["dependency installation failed"] if self.status != "built" else [])


class FakeWraps:
    def __init__(self, reg):
        self.reg = reg

    def submit(self, image, block_id=None, mode="wrap", wait=False):
        v = self.reg.verification(block_id)
        self.reg.set_verification(block_id, {**v, "trust": "smoke", "levels": [{"level": "L0", "status": "pass"}]})
        return SimpleNamespace(status="done", trust="smoke", error=None)


def test_install_rebuilds_and_verifies_here(world):
    where = publish_to_index(world)
    world.reg.delete("paper.sam.test")                       # as on another computer
    builder = FakeBuilder()
    store = install.InstallStore(world.tmp / "registry", builder_factory=lambda: builder, keys=world.keys, registry=world.reg,
                                 wraps=FakeWraps(world.reg))
    job = store.start(where, "paper.sam.test", wait=True)
    assert job["status"] == "done", job["error"]
    assert [s["state"] for s in job["stages"]] == ["done", "done", "done"] and job["trust"] == "smoke"
    assert builder.requests[0].commit == COMMIT and builder.requests[0].repo_url.endswith("segment-anything")
    m = world.reg.get("paper.sam.test")
    assert m.runtime.image.startswith("are-block/facebookresearch-segment-anything:") and m.trust["level"] == "smoke"
    assert world.reg.adapter_code("paper.sam.test") == "print('adapter')"
    assert job["notes"] == ["weight file sam_vit_b.pth differs from the publisher's"]


def test_failed_builds_and_untrusted_signers_install_nothing(world):
    where = publish_to_index(world)
    world.reg.delete("paper.sam.test")
    job = install.InstallStore(world.tmp / "registry", builder_factory=lambda: FakeBuilder("failed"), keys=world.keys,
                               registry=world.reg, wraps=FakeWraps(world.reg)).start(where, "paper.sam.test", wait=True)
    assert job["status"] == "failed" and "the build failed" in job["error"] and world.reg.get("paper.sam.test") is None
    assert [s["state"] for s in job["stages"]] == ["done", "failed", "skipped"]
    job = install.InstallStore(world.tmp / "registry", builder_factory=FakeBuilder, keys=share.Keys(world.tmp / "other"),
                               registry=world.reg, wraps=FakeWraps(world.reg)).start(where, "paper.sam.test", wait=True)
    assert job["status"] == "failed" and "not signed by a key you trust" in job["error"]
