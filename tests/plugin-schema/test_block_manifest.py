"""Manifest v3 (kind: "block") validation — packages/plugin-sdk/validator.py."""

import copy
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("plugin_sdk_validator", Path("packages/plugin-sdk/validator.py"))
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
validate = _mod.validate_plugin_manifest

VALID = {
    "kind": "block",
    "id": "paper.arxiv-2304.12306.medsam",
    "name": "MedSAM",
    "version": "0.1.0",
    "source": {
        "paper": {"arxiv": "2304.12306"},
        "repo": {"url": "https://github.com/bowang-lab/MedSAM", "commit": "d71e8a1a" + "0" * 32},
        "weights": [{"uri": "hf://wanglab/medsam", "sha256": "a" * 64, "license": "apache-2.0"}],
    },
    "inputs": [{"name": "image", "type": "Image2D", "constraints": {"channels": 3}}],
    "outputs": [{"name": "mask", "type": "LabelMap"}],
    "params": [
        {"name": "threshold", "type": "float", "default": 0.5, "range": [0, 1]},
        {"name": "device", "type": "enum", "default": "cpu", "choices": ["cpu", "cuda"]},
    ],
    "runtime": {"tier": "container", "gpu": {"min_vram_gb": 8}, "cpu_fallback": True, "network": "none"},
    "trust": {"level": "example"},
    "license": {"code": "Apache-2.0", "weights": "apache-2.0", "commercial_use": True},
}


def _with(path: str, value):
    m = copy.deepcopy(VALID)
    node = m
    keys = path.split(".")
    for k in keys[:-1]:
        node = node[int(k)] if isinstance(node, list) else node[k]
    last = keys[-1]
    if value is _DELETE:
        del node[last]
    elif isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return m


_DELETE = object()


def test_valid_block_passes():
    ok, errors = validate(VALID)
    assert ok, errors


@pytest.mark.parametrize("path,value,expect", [
    ("runtime.network", "bridge", "cannot request network access"),
    ("runtime.tier", "host", "runtime.tier"),
    ("outputs", [], "non-empty"),
    ("inputs.0.type", "Spreadsheet", "inputs[0].type"),
    ("inputs.0.name", "bad name", "identifier"),
    ("params.0.default", "high", "does not match type"),
    ("params.0.range", [1, 0], "low <= high"),
    ("params.1.default", "tpu", "not one of its choices"),
    ("source.repo.commit", "main", "pinned 40-character"),
    ("source.weights.0.sha256", "abc", "64 hex"),
    ("trust.level", "trusted", "trust.level"),
    ("id", "../escape", "slug"),
    ("license", _DELETE, "Missing required block field: 'license'"),
])
def test_invalid_blocks_rejected(path, value, expect):
    ok, errors = validate(_with(path, value))
    assert not ok
    assert any(expect in e for e in errors), errors


def test_duplicate_port_names_rejected():
    m = copy.deepcopy(VALID)
    m["inputs"].append({"name": "image", "type": "Volume"})
    ok, errors = validate(m)
    assert not ok and any("duplicates" in e for e in errors)


def test_v2_plugins_still_validate_and_accept_container_tier():
    for path in Path("plugins").glob("*/plugin.json"):
        ok, errors = _mod.validate_manifest_file(path)
        assert ok, (path, errors)
    assert "container" in _mod.ALLOWED_SANDBOX_TIERS
