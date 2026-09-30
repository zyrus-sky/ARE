"""Paper blocks on the canvas (P4), and the nodes that feed them folders of files.

Every registered block (services/blocks/registry.py) becomes a node in the "Paper blocks" category with its typed
ports, its parameters and its trust level. Running the node runs the block's adapter in the run sandbox
(services/blocks/verify.py ``execute``: no network, read-only root).
"""

from __future__ import annotations

import fnmatch
import hashlib
import shutil
from pathlib import Path
from typing import Any

import numpy as np

from services.blocks import adapter
from services.blocks.registry import get_registry
from services.common.are_types import BlockManifest
from services.flow.core import REGISTRY, Artifact, Ctx, NodeError, NodeSpec, Param, Port, node

FILE_TYPES = sorted(adapter.FILE_TYPES)
MAX_FOLDER_FILES = 5000
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}
BLOCK_PREFIX = "block:"
PARAM_TYPES = {"int": "integer", "float": "number", "bool": "boolean", "string": "string", "enum": "select"}


# ─── a folder of files ────────────────────────────────────────────────────────

def _matches(folder: Path, pattern: str, recursive: bool) -> list[Path]:
    if not folder.is_dir():
        raise NodeError(f"folder not found: {folder}")
    walker = folder.rglob("*") if recursive else folder.glob("*")
    pats = [p.strip() for p in (pattern or "*").split(",") if p.strip()] or ["*"]
    files = sorted(p for p in walker if p.is_file() and any(fnmatch.fnmatch(p.name.lower(), x.lower()) for x in pats))
    return files[:MAX_FOLDER_FILES]


def _folder_fingerprint(params: dict[str, Any]) -> str:
    """Names, sizes and modification times: changing a file in the folder re-runs everything downstream."""
    try:
        folder = Path(str(params.get("folder") or "")).expanduser()
        files = _matches(folder, params.get("pattern") or "*", bool(params.get("recursive")))
        blob = "|".join(f"{p.relative_to(folder)}:{p.stat().st_size}:{p.stat().st_mtime_ns}" for p in files)
    except (NodeError, OSError):
        return "missing"
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


@node("file_source", "File folder", "Input / output",
      "Files from a local folder (images, volumes, audio, documents…), for paper blocks and the file nodes.",
      inputs=[], outputs=[Port("out", "Files", "files")], icon="📁",
      params=[Param("folder", "Folder", "string", "", required=True,
                    help="A folder on the computer running ARE, or upload files or a folder"),
              Param("pattern", "File names", "string", "*", help="Glob patterns, comma-separated, e.g. *.png, *.jpg"),
              Param("data_type", "Data type", "select", "Image2D", options=FILE_TYPES),
              Param("recursive", "Include subfolders", "boolean", False),
              Param("limit", "At most N files (0: all)", "integer", 0)])
def file_source(ctx: Ctx, i, p):
    folder = Path(str(p.get("folder") or "")).expanduser()
    files = _matches(folder, p.get("pattern") or "*", bool(p.get("recursive")))
    if p.get("limit"):
        files = files[: int(p["limit"])]
    if not files:
        raise NodeError(f"no files matching {p.get('pattern') or '*'} in {folder}")
    dest = ctx.out_dir / "files"
    for f in files:
        ctx.check()
        target = dest / f.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
    ctx.log(f"copied {len(files)} file(s) from {folder}")
    return {"out": ctx.files_artifact(dest, p.get("data_type"))}


REGISTRY["file_source"].fingerprint = _folder_fingerprint


def _image_stats(path: Path) -> dict[str, Any]:
    from PIL import Image
    with Image.open(path) as im:
        arr = np.asarray(im)
        mode = im.mode
    flat = arr.astype("float64")
    out: dict[str, Any] = {"width": int(arr.shape[1]) if arr.ndim >= 2 else None, "height": int(arr.shape[0]),
                           "channels": int(arr.shape[2]) if arr.ndim == 3 else 1, "mode": mode,
                           "mean": float(flat.mean()), "min": float(flat.min()), "max": float(flat.max())}
    if arr.ndim == 2 and len(np.unique(arr)) <= 256:   # a mask or label map: how much of the image is labelled
        out["labels"] = int(len(np.unique(arr[arr > 0])))
        out["foreground_fraction"] = float((arr > 0).mean())
    return out


@node("files_table", "File statistics", "Transform",
      "One row per file: name, size and, for images and masks, size in pixels, intensity and labelled fraction.",
      inputs=[Port("in", "Files", "files")], outputs=[Port("out", "Table", "table")], icon="▤")
def files_table(ctx: Ctx, i, p):
    import pandas as pd
    art = i["in"]
    if art.kind != "files" or not art.path:
        raise NodeError("connect a node that outputs files")
    folder = Path(art.path)
    rows = []
    for f in sorted(x for x in folder.rglob("*") if x.is_file()):
        ctx.check()
        row: dict[str, Any] = {"file": str(f.relative_to(folder)).replace("\\", "/"), "suffix": f.suffix.lower(),
                               "size_bytes": f.stat().st_size}
        if f.suffix.lower() in IMAGE_SUFFIXES:
            try:
                row.update(_image_stats(f))
            except Exception as e:  # unreadable image: keep the row, say why
                row["error"] = f"{type(e).__name__}: {e}"[:200]
        rows.append(row)
    if not rows:
        raise NodeError("the folder is empty")
    return {"out": ctx.write_df(pd.DataFrame(rows))}


@node("files_from_table", "Files from table", "Transform",
      "Collects the files whose paths are listed in a table column (e.g. a dataset of image paths) into a folder output, "
      "for paper blocks and file tools.", icon="🗂",
      inputs=[Port("in", "Table")], outputs=[Port("out", "Files", "files")],
      params=[Param("path", "Path column", "column", None, required=True),
              Param("base_folder", "Base folder for relative paths", "string", ""),
              Param("data_type", "Data type", "select", "Image2D", options=FILE_TYPES)])
def files_from_table(ctx: Ctx, i, p):
    col = ctx.require_columns(i["in"], p.get("path"))[0]
    base = Path(str(p.get("base_folder") or "")).expanduser()
    dest = ctx.out_dir / "files"
    dest.mkdir(parents=True, exist_ok=True)
    missing, used = [], set()
    for raw in ctx.df(i["in"])[col].dropna().astype(str):
        src = Path(raw).expanduser()
        src = src if src.is_absolute() or not str(base) else base / src
        if not src.is_file():
            missing.append(raw)
            continue
        name, k = src.name, 1
        while name in used:                 # same file name in different folders
            name, k = f"{src.stem}_{k}{src.suffix}", k + 1
        used.add(name)
        shutil.copy2(src, dest / name)
        ctx.check()
    if not used:
        raise NodeError(f"none of the listed files exist (first: {missing[0] if missing else 'no paths'})")
    if missing:
        ctx.log(f"{len(missing)} listed file(s) not found, e.g. {missing[0]}")
    return {"out": ctx.files_artifact(dest, p.get("data_type"))}


# ─── registered paper blocks ──────────────────────────────────────────────────

def _port(p, data_type: str) -> Port:
    return Port(p.name, p.name.replace("_", " "), adapter.port_kind(data_type), bool(getattr(p, "optional", False)), data_type)


def _param(p) -> Param:
    t = PARAM_TYPES.get(p.type, "string")
    doc = " ".join(x for x in (p.doc or "", f"Range {p.range[0]:g}–{p.range[1]:g}." if p.range else "",
                               f"Evidence: {p.evidence}" if p.evidence else "") if x)
    return Param(p.name, p.name.replace("_", " "), t, p.default, options=p.choices if t == "select" else None, help=doc)


def _runner(block_id: str):
    def run(ctx: Ctx, inputs: dict[str, Artifact], params: dict[str, Any]) -> dict[str, Artifact]:
        from services.blocks import verify
        reg = get_registry()
        m = reg.get(block_id)
        if not m or not m.runtime.image:
            raise NodeError(f"paper block {block_id} is no longer registered")
        code = reg.adapter_code(block_id)

        def stage(d: Path) -> None:
            for p in m.inputs:
                art = inputs.get(p.name)
                if art is None:
                    if p.optional:
                        continue
                    raise NodeError(f"connect input '{p.name}' ({p.type})")
                kind = adapter.port_kind(p.type)
                if kind == "table":
                    if art.kind != "table" or not art.path:
                        raise NodeError(f"input '{p.name}' needs a table")
                    adapter.stage_table(d, p.name, Path(art.path))
                elif kind == "files":
                    if art.kind != "files" or not art.path:
                        raise NodeError(f"input '{p.name}' needs files ({p.type}): connect a File folder node")
                    got = (art.value or {}).get("data_type")
                    if got and got != p.type:
                        ctx.log(f"note: input '{p.name}' is {got}, the block expects {p.type}")
                    adapter.stage_files(d, p.name, Path(art.path))
                else:
                    adapter.stage_json(d, p.name, art.value)

        work = ctx.out_dir / "_run"
        r, out = verify.execute(m.runtime.image, code, params, stage, work)
        text = verify.run_log(r)
        if text:
            ctx.log(text[-3000:])
        if r.status != "ok":
            raise NodeError(f"the block {'timed out' if r.status == 'timeout' else r.status}: {text[-600:] or 'no output'}")
        outputs: dict[str, Artifact] = {}
        try:
            for p in m.outputs:
                kind = adapter.port_kind(p.type)
                if kind == "table":
                    outputs[p.name] = ctx.write_df(adapter.read_table(out, p.name))
                elif kind == "files":
                    dest = ctx.out_dir / p.name
                    shutil.move(str(adapter.files_folder(out, p.name)), str(dest))
                    outputs[p.name] = ctx.files_artifact(dest, p.type)
                else:
                    outputs[p.name] = Artifact(kind="json", value=adapter.read_json(out, p.name))
        except adapter.OutputMissing as e:
            raise NodeError(str(e)) from e
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return outputs
    return run


def spec_for(m: BlockManifest) -> NodeSpec:
    level = m.trust.get("level", "unverified")
    summary = m.trust.get("summary") or ""
    return NodeSpec(id=f"{BLOCK_PREFIX}{m.id}", label=m.name[:60], category="Paper blocks",
                    description=(summary + " " if summary else "") + f"Paper block ({level}).",
                    inputs=[_port(p, p.type) for p in m.inputs], outputs=[_port(p, p.type) for p in m.outputs],
                    params=[_param(p) for p in m.params], run=_runner(m.id), icon="📄",
                    version=f"{m.version}|{m.runtime.image}", badge={"trust": level, "block_id": m.id})


def sync() -> None:
    """Make the canvas catalog match the block registry."""
    for key in [k for k in REGISTRY if k.startswith(BLOCK_PREFIX)]:
        REGISTRY.pop(key, None)
    for m in get_registry().list():
        REGISTRY[f"{BLOCK_PREFIX}{m.id}"] = spec_for(m)


get_registry().on_change(sync)
sync()
