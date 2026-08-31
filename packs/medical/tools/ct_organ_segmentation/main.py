"""TotalSegmentator (fast, 3 mm) on CPU with the weights baked into the runtime image; no network, no telemetry."""

import json
import os
import shutil
from pathlib import Path

import pandas as pd
from are_io import files, out_dir, params, run, write_table

WEIGHTS = Path("/opt/block/src/models/totalseg")
HOME = Path("/tmp/totalseg_home")


def setup() -> None:
    # TotalSegmentator keeps a config next to its weights and may write there: use a writable copy of the layout
    # (links to the read-only weights) and switch off its usage statistics, which would need the network.
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "config.json").write_text(json.dumps({"totalseg_id": "are-sandbox", "send_usage_stats": False,
                                                  "prediction_counter": 0}), encoding="utf-8")
    weights = HOME / "nnunet" / "results"
    weights.mkdir(parents=True, exist_ok=True)
    for d in WEIGHTS.iterdir():
        target = weights / d.name
        if not target.exists():
            os.symlink(d, target)
    os.environ["TOTALSEG_HOME_DIR"] = str(HOME)
    os.environ["TOTALSEG_WEIGHTS_PATH"] = str(weights)


def scan_name(path: Path) -> str:
    for s in (".nii.gz", ".nii"):
        if path.name.endswith(s):
            return path.name[: -len(s)]
    return path.stem


def main() -> None:
    p = params()
    setup()
    from totalsegmentator.map_to_binary import class_map
    from totalsegmentator.python_api import totalsegmentator
    roi = [x.strip() for x in (p.get("roi_subset") or "").split(",") if x.strip()] or None
    out = out_dir("masks")
    scans = files("scans", (".nii", ".nii.gz"))
    for f in scans:
        print(f"segmenting {f.name}")
        totalsegmentator(str(f), str(out / f"{scan_name(f)}.nii.gz"), ml=True, fast=True, device="cpu", roi_subset=roi,
                         quiet=True, nr_thr_resamp=2, nr_thr_saving=1)
    shutil.rmtree(HOME / "tmp", ignore_errors=True)
    names = class_map["total"]
    write_table("label_names", pd.DataFrame([{"label": k, "name": v} for k, v in sorted(names.items())]))
    print(f"{len(scans)} scan(s) segmented")


if __name__ == "__main__":
    run(main)
