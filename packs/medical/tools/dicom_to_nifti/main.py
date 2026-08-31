"""DICOM series to NIfTI volumes with SimpleITK (GDCM series reader); one row per series."""

import re
from collections import defaultdict

import pandas as pd
import pydicom
import SimpleITK as sitk
from are_io import ToolInputError, files, out_dir, params, run, write_table


def main() -> None:
    p = params()
    candidates = files("dicom")
    series: dict[str, list] = defaultdict(list)
    meta: dict[str, dict] = {}
    skipped = 0
    for f in candidates:
        try:
            ds = pydicom.dcmread(str(f), stop_before_pixels=True)
        except Exception:
            skipped += 1
            continue
        uid = str(getattr(ds, "SeriesInstanceUID", "") or "unknown")
        if not hasattr(ds, "ImagePositionPatient"):
            skipped += 1      # e.g. dose reports, presentation states
            continue
        series[uid].append(str(f))
        meta.setdefault(uid, {"modality": str(getattr(ds, "Modality", "")), "description": str(getattr(ds, "SeriesDescription", "")),
                              "number": str(getattr(ds, "SeriesNumber", ""))})
    if not series:
        raise ToolInputError("no DICOM image series found in the input folder")
    out = out_dir("volumes")
    rows = []
    for i, (uid, names) in enumerate(sorted(series.items(), key=lambda kv: meta[kv[0]]["number"].zfill(6)), start=1):
        if len(names) < int(p.get("min_slices") or 2):
            continue
        reader = sitk.ImageSeriesReader()
        ordered = reader.GetGDCMSeriesFileNames(str(sitk_dir(names)), uid) or tuple(sorted(names))
        ordered = [n for n in ordered if n in set(names)] or sorted(names)
        reader.SetFileNames(ordered)
        image = reader.Execute()
        m = meta[uid]
        label = re.sub(r"[^A-Za-z0-9]+", "_", f"{m['number']}_{m['modality']}_{m['description']}").strip("_")[:60] or f"series_{i}"
        name = f"{label}.nii.gz"
        sitk.WriteImage(image, str(out / name), useCompression=True)
        size, spacing = image.GetSize(), image.GetSpacing()
        rows.append({"file": name, "modality": m["modality"], "series_description": m["description"], "series_number": m["number"],
                     "slices": size[2] if len(size) > 2 else 1, "rows": size[1], "columns": size[0],
                     "spacing_mm": "x".join(f"{s:.4g}" for s in spacing)})
    if not rows:
        raise ToolInputError("every series had fewer slices than the minimum")
    write_table("series", pd.DataFrame(rows))
    print(f"{len(rows)} series converted" + (f"; {skipped} non-image file(s) ignored" if skipped else ""))


def sitk_dir(names: list[str]) -> str:
    """The folder GDCM should scan: the common parent of the series' files."""
    import os
    return os.path.commonpath(names) if len(names) > 1 else os.path.dirname(names[0])


if __name__ == "__main__":
    run(main)
