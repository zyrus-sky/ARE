"""ARE Plugin Manifest Validator.

Implements Task 5.1 & Task 6.1 per ARE_build_tasklist.md:
Validates plugin.json manifest files against the canonical schema from
ARE_architecture_v2.md §6. Rejects malformed manifests, missing required fields,
or unsafe capability declarations before extraction touches the tool registry.
"""

from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

REQUIRED_TOP_LEVEL_FIELDS = [
    "plugin_id",
    "name",
    "version",
    "sector",
    "ui_components",
    "backend_tools",
    "permissions",
]

ALLOWED_SANDBOX_TIERS = {"wasm", "e2b", "container"}
ALLOWED_REPORT_FORMATS = {"md", "pdf", "docx", "html"}

# ─── Manifest v3: kind "block" (implementation_plan.md §3 S6; packages/types/src/block.ts) ───
BLOCK_DATA_TYPES = {
    "Table", "Raster", "Volume", "Image2D", "LabelMap", "Detections", "Geometry",
    "TimeSeries", "Sequence", "Structure", "Audio", "Document", "EntityRef",
}
BLOCK_RUNTIME_TIERS = {"container", "wasm", "e2b", "core"}
BLOCK_PARAM_TYPES = {"int", "float", "bool", "string", "enum"}
BLOCK_TRUST_LEVELS = {"reproduced", "example", "smoke", "reimplemented", "modified", "unverified"}
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_ports(ports: Any, where: str, errors: list[str], require_one: bool) -> None:
    if not isinstance(ports, list) or (require_one and not ports):
        errors.append(f"'{where}' must be a{' non-empty' if require_one else 'n'} array of ports")
        return
    seen: set[str] = set()
    for i, port in enumerate(ports):
        if not isinstance(port, dict):
            errors.append(f"'{where}[{i}]' must be an object")
            continue
        name = port.get("name")
        if not isinstance(name, str) or not _IDENT_RE.match(name):
            errors.append(f"'{where}[{i}].name' must be an identifier")
        elif name in seen:
            errors.append(f"'{where}[{i}].name' duplicates '{name}'")
        else:
            seen.add(name)
        if port.get("type") not in BLOCK_DATA_TYPES:
            errors.append(f"'{where}[{i}].type' must be one of {sorted(BLOCK_DATA_TYPES)}, got {port.get('type')!r}")
        if "constraints" in port and not isinstance(port["constraints"], dict):
            errors.append(f"'{where}[{i}].constraints' must be an object")


def _validate_params(params: Any, errors: list[str]) -> None:
    if not isinstance(params, list):
        errors.append("'params' must be an array")
        return
    for i, p in enumerate(params):
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not _IDENT_RE.match(p["name"]):
            errors.append(f"'params[{i}]' needs an identifier 'name'")
            continue
        ptype = p.get("type")
        if ptype not in BLOCK_PARAM_TYPES:
            errors.append(f"'params[{i}].type' must be one of {sorted(BLOCK_PARAM_TYPES)}")
            continue
        default = p.get("default")
        expected = {"int": int, "float": (int, float), "bool": bool, "string": str, "enum": str}[ptype]
        if default is not None and (not isinstance(default, expected) or (ptype in ("int", "float") and isinstance(default, bool))):
            errors.append(f"'params[{i}].default' does not match type '{ptype}'")
        if ptype == "enum":
            choices = p.get("choices")
            if not isinstance(choices, list) or not choices or not all(isinstance(c, str) for c in choices):
                errors.append(f"'params[{i}].choices' must be a non-empty string array for enum parameters")
            elif default is not None and default not in choices:
                errors.append(f"'params[{i}].default' is not one of its choices")
        rng = p.get("range")
        if rng is not None and (not isinstance(rng, list) or len(rng) != 2
                                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in rng) or rng[0] > rng[1]):
            errors.append(f"'params[{i}].range' must be [low, high] with low <= high")


def validate_block_manifest(manifest: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validates a manifest v3 block (typed ports, runtime, trust, licence, provenance)."""
    errors: list[str] = []
    for field in ("id", "name", "version", "source", "inputs", "outputs", "runtime", "trust", "license"):
        if field not in manifest:
            errors.append(f"Missing required block field: '{field}'")
    if errors:
        return False, errors

    if not isinstance(manifest["id"], str) or not _SLUG_RE.match(manifest["id"]):
        errors.append("'id' must be a slug (letters, digits, '.', '_', '-')")
    _validate_ports(manifest["inputs"], "inputs", errors, require_one=False)
    _validate_ports(manifest["outputs"], "outputs", errors, require_one=True)
    _validate_params(manifest.get("params", []), errors)

    runtime = manifest["runtime"]
    if not isinstance(runtime, dict):
        errors.append("'runtime' must be an object")
    else:
        if runtime.get("tier") not in BLOCK_RUNTIME_TIERS:
            errors.append(f"'runtime.tier' must be one of {sorted(BLOCK_RUNTIME_TIERS)}")
        # Run-phase network is never granted by a manifest (implementation_plan.md §7)
        if runtime.get("network", "none") != "none":
            errors.append("'runtime.network' must be 'none': blocks cannot request network access at run time")
        gpu = runtime.get("gpu")
        if gpu is not None and (not isinstance(gpu, dict) or not isinstance(gpu.get("min_vram_gb", 0), (int, float))
                                or gpu.get("min_vram_gb", 0) < 0):
            errors.append("'runtime.gpu.min_vram_gb' must be a non-negative number")

    source = manifest["source"]
    if not isinstance(source, dict):
        errors.append("'source' must be an object")
    else:
        repo = source.get("repo")
        if repo is not None and (not isinstance(repo, dict) or not str(repo.get("url", "")).startswith("https://")
                                 or not _SHA1_RE.match(str(repo.get("commit", "")))):
            errors.append("'source.repo' needs an https 'url' and a pinned 40-character 'commit'")
        for i, w in enumerate(source.get("weights") or []):
            if not isinstance(w, dict) or not isinstance(w.get("uri"), str):
                errors.append(f"'source.weights[{i}]' needs a 'uri'")
            elif w.get("sha256") is not None and not _SHA256_RE.match(str(w["sha256"])):
                errors.append(f"'source.weights[{i}].sha256' must be 64 hex characters")

    trust = manifest["trust"]
    if not isinstance(trust, dict) or trust.get("level") not in BLOCK_TRUST_LEVELS:
        errors.append(f"'trust.level' must be one of {sorted(BLOCK_TRUST_LEVELS)}")
    lic = manifest["license"]
    if not isinstance(lic, dict) or not isinstance(lic.get("commercial_use", None), (bool, type(None))):
        errors.append("'license' must be an object; 'commercial_use' true, false or null")

    return (len(errors) == 0), errors


def validate_plugin_manifest(manifest: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validates a plugin manifest dictionary (v2 plugin, or v3 ``kind: "block"``).

    Returns:
        (is_valid: bool, error_messages: list[str])
    """
    if manifest.get("kind") == "block":
        return validate_block_manifest(manifest)
    errors: list[str] = []

    # 1. Check required top-level fields
    for field in REQUIRED_TOP_LEVEL_FIELDS:
        if field not in manifest:
            errors.append(f"Missing required manifest field: '{field}'")

    if errors:
        return False, errors

    # 2. Validate ui_components
    ui = manifest.get("ui_components", {})
    if not isinstance(ui, dict):
        errors.append("'ui_components' must be an object")
    else:
        for panel in ["left_panel", "right_panel"]:
            items = ui.get(panel, [])
            if not isinstance(items, list):
                errors.append(f"'ui_components.{panel}' must be an array")
            else:
                for idx, item in enumerate(items):
                    if not isinstance(item, dict) or "id" not in item or "label" not in item or "tool" not in item:
                        errors.append(f"'ui_components.{panel}[{idx}]' must contain 'id', 'label', and 'tool'")

    # 3. Validate backend_tools
    tools = manifest.get("backend_tools", [])
    if not isinstance(tools, list) or len(tools) == 0:
        errors.append("'backend_tools' must be a non-empty list of tools")
    else:
        for idx, tool in enumerate(tools):
            if not isinstance(tool, dict):
                errors.append(f"'backend_tools[{idx}]' must be an object")
                continue
            for required_tool_field in ["name", "entry", "sandbox_tier"]:
                if required_tool_field not in tool:
                    errors.append(f"'backend_tools[{idx}]' missing '{required_tool_field}'")
            tier = tool.get("sandbox_tier")
            if tier not in ALLOWED_SANDBOX_TIERS:
                errors.append(f"'backend_tools[{idx}].sandbox_tier' must be one of {ALLOWED_SANDBOX_TIERS}, got '{tier}'")

    # 4. Validate permissions boundary
    perms = manifest.get("permissions", {})
    if not isinstance(perms, dict):
        errors.append("'permissions' must be an object")
    else:
        fs = perms.get("filesystem")
        if fs != "sandbox-scoped-only":
            errors.append(f"'permissions.filesystem' must be 'sandbox-scoped-only', got '{fs}'")

    # 5. Validate knowledge_bank if present (Task 6.1)
    if "knowledge_bank" in manifest:
        kb = manifest["knowledge_bank"]
        if not isinstance(kb, dict):
            errors.append("'knowledge_bank' must be an object")
        else:
            for kb_field in ["index", "namespace"]:
                if kb_field not in kb or not kb[kb_field]:
                    errors.append(f"'knowledge_bank' missing required field: '{kb_field}'")

    # 6. Validate report_templates if present (Task 6.1)
    if "report_templates" in manifest:
        templates = manifest["report_templates"]
        if not isinstance(templates, list):
            errors.append("'report_templates' must be a list")
        else:
            for idx, tmpl in enumerate(templates):
                if not isinstance(tmpl, dict):
                    errors.append(f"'report_templates[{idx}]' must be an object")
                    continue
                for req in ["id", "label", "file", "output_formats", "sections"]:
                    if req not in tmpl:
                        errors.append(f"'report_templates[{idx}]' missing required field: '{req}'")
                formats = tmpl.get("output_formats", [])
                if not isinstance(formats, list) or not any(f in ALLOWED_REPORT_FORMATS for f in formats):
                    errors.append(f"'report_templates[{idx}].output_formats' contains unsupported format: {formats}")

    return (len(errors) == 0), errors


def validate_manifest_file(file_path: str | Path) -> tuple[bool, list[str]]:
    """Loads and validates a plugin.json file."""
    path = Path(file_path)
    if not path.exists():
        return False, [f"Manifest file not found: {path}"]
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return validate_plugin_manifest(data)
    except json.JSONDecodeError as e:
        return False, [f"Invalid JSON syntax in manifest: {e}"]
