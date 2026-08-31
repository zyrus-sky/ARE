"""Volumes (mL) and intensity statistics per label in NIfTI segmentations."""

import re
from pathlib import Path

import nibabel as nib
import numpy as np
import pandas as pd
from are_io import IN, ToolInputError, files, params, r, run, write_table

NIFTI = (".nii", ".nii.gz")


def scan_name(path: Path) -> str:
    name = path.name
    for s in NIFTI:
        if name.endswith(s):
            return name[: -len(s)]
    return path.stem


def parse_names(text: str) -> dict[int, str]:
    out = {}
    for part in re.split(r"[\n,;]+", text or ""):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip().lstrip("-").isdigit():
                out[int(k.strip())] = v.strip()
    return out


def main() -> None:
    p = params()
    names = parse_names(p.get("label_names") or "")
    if (IN / "names.parquet").is_file() or (IN / "names.csv").is_file():
        from are_io import table
        nt = table("names")
        if {"label", "name"} <= set(nt.columns):
            names.update({int(a): str(b) for a, b in zip(nt["label"], nt["name"])})
    masks = files("labels", NIFTI)
    images = {}
    if (IN / "images").is_dir():
        images = {scan_name(f): f for f in files("images", NIFTI)}
    rows = []
    # A folder per scan of binary masks (TotalSegmentator's default output) or one multi-label file per scan
    by_scan: dict[str, list[Path]] = {}
    for m in masks:
        rel = m.relative_to(IN / "labels")
        key = rel.parts[0] if len(rel.parts) > 1 else scan_name(m)
        by_scan.setdefault(key, []).append(m)
    for scan, paths in sorted(by_scan.items()):
        intensity = None
        if scan in images:
            intensity = np.asanyarray(nib.load(str(images[scan])).dataobj, dtype=np.float32)
        for path in sorted(paths):
            img = nib.load(str(path))
            data = np.asanyarray(img.dataobj)
            voxel_ml = float(np.prod(img.header.get_zooms()[:3])) / 1000.0
            separate = len(paths) > 1     # one binary mask per structure: the file name is the structure
            labels = [1] if separate else [int(v) for v in np.unique(data) if v != 0]
            for lab in labels:
                mask = (data > 0) if separate else (data == lab)
                n = int(mask.sum())
                if n == 0 and p.get("skip_empty", True):
                    continue
                row = {"scan": scan, "label": scan_name(path) if separate else lab,
                       "name": scan_name(path) if separate else names.get(lab, f"label {lab}"),
                       "voxels": n, "volume_ml": r(n * voxel_ml, 4)}
                if intensity is not None and intensity.shape == mask.shape and n:
                    vals = intensity[mask]
                    row.update(mean_intensity=r(float(vals.mean()), 3), sd_intensity=r(float(vals.std(ddof=1)) if n > 1 else 0.0, 3))
                rows.append(row)
    if not rows:
        raise ToolInputError("the masks contain no labelled voxels")
    write_table("volumes", pd.DataFrame(rows))
    print(f"{len(rows)} label volume(s) from {len(by_scan)} scan(s)")


if __name__ == "__main__":
    run(main)
