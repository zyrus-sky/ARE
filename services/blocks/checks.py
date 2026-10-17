"""Stronger checks of a registered block (implementation_plan.md §21.12), on data the user brings (uploaded folders):

- **L2, the paper's reported metric:** the block runs on the paper's evaluation data with its ground truth, and the
  measured metric (mean Dice for masks; precision and recall for detections) is compared with the value the paper
  reports. Within ``L2_TOLERANCE`` of it, the block is *reproduced*.
- **Domain shift:** the block runs on a second dataset. With ground truth, its metric is compared with L1's on the
  authors' example; without, what the outputs look like (how much of each image a mask covers, how many detections) is
  compared with the authors' example.
- **Spot-check:** up to ``SPOT_MAX`` inputs and the block's outputs, as previews side by side, for the user to confirm
  (their verdict is recorded with the block).

Every run is the block in the run sandbox with no network, exactly as in verification (services/blocks/verify.py).
"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from services.blocks import adapter, verify
from services.sandbox.container.runtime import DockerCLI

L2_TOLERANCE = 0.05             # absolute, on metrics between 0 and 1
SHIFT_DROP = 0.10               # a metric this much below L1's on the new data is a domain-shift failure
SPOT_MAX = 4
PREVIEW_PX = 360
PREVIEW_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


class CheckError(ValueError):
    pass


def reported_value(text: str | None) -> float | None:
    """A reported metric as a number between 0 and 1: "0.88", "88.1%", "Dice 0.874 (BTCV)" → 0.88, 0.881, 0.874."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(%?)", text or "")
    if not m:
        return None
    v = float(m.group(1))
    if m.group(2) == "%" or 1 < v <= 100:
        v /= 100
    return v if 0 <= v <= 1 else None


def _ports(inputs: list[dict], outputs: list[dict]) -> tuple[dict, dict]:
    file_in = next((p for p in inputs if adapter.port_kind(p["type"]) == "files" and not p.get("optional")), None)
    if not file_in:
        raise CheckError("these checks run a block on a folder of files; this block takes no file input")
    out = next((p for p in outputs if p["type"] in ("LabelMap", "Detections")), None) or \
        next((p for p in outputs if adapter.port_kind(p["type"]) == "files"), None)
    if not out:
        raise CheckError("this block has no mask, detections or file output to check")
    return file_in, out


def run_on(image: str, code: str, params: dict[str, Any], port: str, folder: Path, work: Path,
           docker: DockerCLI | None = None) -> tuple[verify.RunResult, Path]:
    def stage(d: Path) -> None:
        shutil.copytree(folder, d / port)
    return verify.execute(image, code, params, stage, work, docker=docker)


def metric(image: str, out: Path, out_port: dict, truth: Path, work: Path, docker: DockerCLI | None) -> tuple[float, str, dict]:
    """(value, description, measured) of the outputs against the ground truth in ``truth``."""
    if out_port["type"] == "Detections":
        try:
            got = adapter.read_table(out, out_port["name"])
            want = pd.concat([pd.read_csv(f) for f in sorted(truth.rglob("*.csv"))], ignore_index=True)
        except (ValueError, adapter.OutputMissing) as e:
            raise CheckError(f"could not read the boxes: {e}") from e
        tp, n_pred, n_true = verify.match_boxes(got, want)
        p, r = (tp / n_pred if n_pred else 0.0), (tp / n_true if n_true else 0.0)
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return f1, f"F1 {f1:.3f} (precision {p:.3f}, recall {r:.3f}) against {n_true} annotated boxes", \
            {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4)}
    per, err = verify.dice_against_truth(image, adapter.files_folder(out, out_port["name"]), truth, None, work, docker)
    if err:
        raise CheckError(err)
    vals = [d for d in per.values() if d is not None]
    if not vals:
        raise CheckError("no output matched a ground-truth file (by name and shape)")
    mean = float(np.mean(vals))
    return mean, f"mean Dice {mean:.3f} over {len(vals)} file(s) (lowest {min(vals):.3f})", per


def profile(out: Path, out_port: dict) -> dict[str, float]:
    """What the outputs look like, for comparing two datasets without ground truth."""
    if out_port["type"] == "Detections":
        try:
            t = adapter.read_table(out, out_port["name"])
        except adapter.OutputMissing:
            return {}
        per_image = t.groupby("image_path").size() if "image_path" in t.columns else pd.Series([len(t)])
        return {"detections per image": round(float(per_image.mean()), 2)} if len(per_image) else {"detections per image": 0.0}
    try:
        folder = adapter.files_folder(out, out_port["name"])
    except adapter.OutputMissing:
        return {}
    from PIL import Image
    covered = []
    for f in sorted(folder.rglob("*")):
        if f.suffix.lower() in PREVIEW_SUFFIXES:
            with Image.open(f) as im:
                a = np.asarray(im.convert("L"))
            covered.append(float((a > 0).mean()))
    out_d = {"files": float(sum(1 for f in folder.rglob("*") if f.is_file()))}
    if covered:
        out_d["mask cover"] = round(float(np.mean(covered)), 4)
    return out_d


def _example_folder(image: str, example: dict | None, port: str, work: Path, docker: DockerCLI | None) -> Path | None:
    path = ((example or {}).get("inputs") or {}).get(port)
    if not path:
        return None
    err = verify.copy_from_image(image, {port: (path, "files")}, work, docker)
    return None if err else work / port


def check_l2(image: str, code: str, inputs: list[dict], outputs: list[dict], params: dict, folder: Path, truth: Path,
             reported: str | None, work: Path, docker: DockerCLI | None = None) -> dict:
    """L2: the paper's evaluation data and its ground truth; the measured metric against the reported one."""
    t0 = time.monotonic()
    port, out_port = _ports(inputs, outputs)
    r, out = run_on(image, code, params, port["name"], folder, work / "run", docker)
    if r.status != "ok":
        return {"level": "L2", "status": "fail", "detail": f"run {r.status}: {verify.run_log(r)[-600:]}", "seconds": round(time.monotonic() - t0, 1)}
    value, described, measured = metric(image, out, out_port, truth, work / "metric", docker)
    want = reported_value(reported)
    level = {"level": "L2", "measured": measured, "seconds": round(time.monotonic() - t0, 1), "reported": reported or None}
    if want is None:
        level.update(status="ran", detail=f"{described} on the evaluation data you gave; no reported value to compare with")
    else:
        ok = value >= want - L2_TOLERANCE
        level.update(status="pass" if ok else "fail",
                     detail=f"{described} on the evaluation data you gave; the paper reports {reported} "
                            f"({'within' if ok else 'more than'} {L2_TOLERANCE:.2f} {'of' if ok else 'below'} it)")
    return level


def check_shift(image: str, code: str, inputs: list[dict], outputs: list[dict], params: dict, folder: Path,
                truth: Path | None, l1: dict | None, example: dict | None, work: Path, docker: DockerCLI | None = None) -> dict:
    """Domain shift: the block on a second dataset, compared with its result on the authors' example."""
    t0 = time.monotonic()
    port, out_port = _ports(inputs, outputs)
    r, out = run_on(image, code, params, port["name"], folder, work / "run", docker)
    if r.status != "ok":
        return {"level": "shift", "status": "fail", "detail": f"run {r.status}: {verify.run_log(r)[-600:]}",
                "seconds": round(time.monotonic() - t0, 1)}
    if truth is not None:
        value, described, measured = metric(image, out, out_port, truth, work / "metric", docker)
        base_vals = [v for v in ((l1 or {}).get("measured") or {}).values() if isinstance(v, (int, float))]
        if out_port["type"] == "Detections":
            m1 = (l1 or {}).get("measured") or {}
            p, rc = m1.get("precision"), m1.get("recall")
            base = 2 * p * rc / (p + rc) if isinstance(p, (int, float)) and isinstance(rc, (int, float)) and p + rc else None
        else:
            base = float(np.mean(base_vals)) if base_vals else None
        level = {"level": "shift", "measured": measured, "seconds": round(time.monotonic() - t0, 1)}
        if base is None:
            level.update(status="ran", detail=f"{described} on your data; the authors' example has no measured value to compare with")
        else:
            drop = base - value
            level.update(status="fail" if drop > SHIFT_DROP else "pass",
                         detail=f"{described} on your data, against {base:.3f} on the authors' example "
                                f"({'down' if drop > 0 else 'up'} {abs(drop):.3f})")
        return level
    here = profile(out, out_port)
    ex = _example_folder(image, example, port["name"], work / "example-in", docker)
    there: dict[str, float] = {}
    if ex is not None:
        r2, out2 = run_on(image, code, {**params, **((example or {}).get("params") or {})}, port["name"], ex, work / "example-run", docker)
        if r2.status == "ok":
            there = profile(out2, out_port)
    parts = [f"{k} {v:g} here" + (f" vs {there[k]:g} on the authors' example" if k in there else "") for k, v in here.items() if k != "files"]
    return {"level": "shift", "status": "ran", "seconds": round(time.monotonic() - t0, 1), "measured": {"here": here, "example": there},
            "detail": ("; ".join(parts) or "ran on your data") + " (no ground truth: compare the numbers, or spot-check the outputs)"}


def _preview(src: Path, dest: Path, label_map: bool = False) -> bool:
    from PIL import Image
    try:
        with Image.open(src) as im:
            if label_map:
                a = np.asarray(im)
                a = a if a.ndim == 2 else a[..., 0]
                im2 = Image.fromarray(((a > 0) * 255).astype(np.uint8))
            else:
                im2 = im.convert("RGB")
            im2.thumbnail((PREVIEW_PX, PREVIEW_PX))
            im2.save(dest, format="PNG")
        return True
    except Exception:
        return False


def _boxes_preview(src: Path, boxes: pd.DataFrame, dest: Path) -> bool:
    from PIL import Image, ImageDraw
    try:
        with Image.open(src) as im:
            im2 = im.convert("RGB")
        d = ImageDraw.Draw(im2)
        for _, b in boxes.iterrows():
            d.rectangle([b["xmin"], b["ymin"], b["xmax"], b["ymax"]], outline=(230, 159, 0), width=max(2, im2.width // 200))
        im2.thumbnail((PREVIEW_PX, PREVIEW_PX))
        im2.save(dest, format="PNG")
        return True
    except Exception:
        return False


def spot_check(image: str, code: str, inputs: list[dict], outputs: list[dict], params: dict, folder: Path | None,
               example: dict | None, dest: Path, work: Path, docker: DockerCLI | None = None) -> dict:
    """Up to SPOT_MAX inputs and their outputs as previews in ``dest`` (input-<n>.png, output-<n>.png)."""
    t0 = time.monotonic()
    port, out_port = _ports(inputs, outputs)
    src = folder if folder is not None else _example_folder(image, example, port["name"], work / "example-in", docker)
    if src is None:
        raise CheckError("give a folder of inputs (the block has no example input to show)")
    picked = sorted(f for f in src.rglob("*") if f.is_file())[:SPOT_MAX]
    if not picked:
        raise CheckError("the folder has no files")
    sample = work / "sample"
    shutil.rmtree(sample, ignore_errors=True)
    sample.mkdir(parents=True)
    for f in picked:
        shutil.copy2(f, sample / f.name)
    r, out = run_on(image, code, {**params, **(((example or {}).get("params") or {}) if folder is None else {})},
                    port["name"], sample, work / "run", docker)
    if r.status != "ok":
        return {"status": "fail", "detail": f"run {r.status}: {verify.run_log(r)[-600:]}", "pairs": []}
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    pairs = []
    boxes = None
    if out_port["type"] == "Detections":
        try:
            boxes = adapter.read_table(out, out_port["name"])
        except adapter.OutputMissing:
            boxes = pd.DataFrame(columns=list(verify.BOX_COLS))
    else:
        try:
            outs = {f.stem: f for f in adapter.files_folder(out, out_port["name"]).rglob("*") if f.is_file()}
        except adapter.OutputMissing:
            outs = {}
    for n, f in enumerate(picked, 1):
        shown_in = f.suffix.lower() in PREVIEW_SUFFIXES and _preview(f, dest / f"input-{n}.png")
        if boxes is not None:
            mine = boxes[boxes["image_path"].astype(str).str.endswith(f.name)] if "image_path" in boxes.columns else boxes
            shown_out = shown_in and _boxes_preview(f, mine, dest / f"output-{n}.png")
            note = f"{len(mine)} detection(s)"
        else:
            o = outs.get(f.stem) or next((v for k, v in outs.items() if k.startswith(f.stem)), None)
            shown_out = bool(o) and o.suffix.lower() in PREVIEW_SUFFIXES and _preview(o, dest / f"output-{n}.png",
                                                                                   label_map=out_port["type"] == "LabelMap")
            note = o.name if o else "no output with this name"
        pairs.append({"n": n, "input": f.name, "input_preview": f"input-{n}.png" if shown_in else None,
                      "output_preview": f"output-{n}.png" if shown_out else None, "note": note})
    return {"status": "ran", "pairs": pairs, "seconds": round(time.monotonic() - t0, 1),
            "detail": f"{len(pairs)} input(s) and the block's outputs; confirm they look right"}
