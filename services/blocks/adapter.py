"""The paper-block adapter contract (P3/P4, implementation_plan.md "P3/P4 implementation slice").

A block is a built image plus ``are_block.py``, which ARE runs as ``python /in/.are/are_block.py`` in the run sandbox
(no network, read-only root, ``/in`` read-only, ``/out`` writable, ``/tmp`` scratch). The adapter travels inside
``/in``, so editing it never rebuilds an image and the sandbox itself is unchanged.

Layout, for every port name ``p`` in ``block.json``:

    tables (Table, Detections, TimeSeries)   /in/p.parquet and /in/p.csv     →  /out/p.parquet or /out/p.csv
    files (Image2D, Volume, Raster, …)       /in/p/<files>                   →  /out/p/<files>
    JSON (EntityRef, Structure metadata)     /in/p.json                      →  /out/p.json
    parameters                               /in/.are/params.json
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pandas as pd

ADAPTER_NAME = "are_block.py"
COMMAND = ["python", f"/in/.are/{ADAPTER_NAME}"]
TABLE_TYPES = {"Table", "Detections", "TimeSeries"}
JSON_TYPES = {"EntityRef"}
FILE_TYPES = {"Raster", "Volume", "Image2D", "LabelMap", "Geometry", "Sequence", "Structure", "Audio", "Document"}
ALL_TYPES = TABLE_TYPES | JSON_TYPES | FILE_TYPES

CONTRACT = """ARE paper-block adapter contract.
ARE runs `python /in/.are/are_block.py` inside the block's image. Working directory: /opt/block/src (the repository,
installed). Downloaded weights, if any, are under /opt/block/weights. There is NO network: never download anything
(set offline flags, load weights from local paths only). The root filesystem is read-only; write only to /out and
/tmp. HOME=/tmp. CPU only unless told otherwise.
Inputs, for each input port named p:
  - table types (Table, Detections, TimeSeries): /in/p.parquet (also /in/p.csv)
  - file types (Image2D, Volume, Raster, LabelMap, Audio, Document, Geometry, Sequence, Structure): a folder /in/p/
    with one or more files; process every file in it (sorted by name) unless the port is documented as single-file
  - EntityRef: /in/p.json
  Volume files can be NIfTI (.nii/.nii.gz), MHA/NRRD or the repository's own format (e.g. .npz arrays): read what the
  repository uses and convert the others (SimpleITK or nibabel, when installed).
Parameters: /in/.are/params.json (a JSON object; use the declared defaults for missing keys).
Outputs, for each output port named q:
  - table types: write /out/q.csv (or /out/q.parquet)
  - file types: write files into the folder /out/q/ (create it), named after the input file they came from
  - EntityRef: /out/q.json
Print short progress lines to stdout. On failure raise an exception with a clear message (it is shown to the user).
If the method needs information the input does not carry (a prompt, an annotation), print one line
`NEEDS: <what is needed and where to put it>` to stderr and exit with code 3; never make the information up.
Keep it a plain script: imports at the top, a main() function, `if __name__ == "__main__": main()`."""


def port_kind(data_type: str) -> str:
    """The canvas port type that carries a block port of this data type."""
    if data_type in TABLE_TYPES:
        return "table"
    if data_type in JSON_TYPES:
        return "json"
    return "files"


def adapter_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:12]


def write_adapter(stage: Path, code: str, params: dict[str, Any]) -> None:
    are = stage / ".are"
    are.mkdir(parents=True, exist_ok=True)
    (are / ADAPTER_NAME).write_text(code, encoding="utf-8")
    (are / "params.json").write_text(json.dumps(params, default=str), encoding="utf-8")


def stage_table(stage: Path, port: str, parquet: Path) -> None:
    shutil.copyfile(parquet, stage / f"{port}.parquet")
    pd.read_parquet(parquet).to_csv(stage / f"{port}.csv", index=False)


def stage_files(stage: Path, port: str, folder: Path) -> None:
    shutil.copytree(folder, stage / port, dirs_exist_ok=True)


def stage_json(stage: Path, port: str, value: Any) -> None:
    (stage / f"{port}.json").write_text(json.dumps(value, default=str), encoding="utf-8")


class OutputMissing(ValueError):
    pass


def read_table(out: Path, port: str) -> pd.DataFrame:
    for name, reader in ((f"{port}.parquet", pd.read_parquet), (f"{port}.csv", pd.read_csv)):
        if (out / name).is_file():
            return reader(out / name)
    raise OutputMissing(f"the block wrote no table for output '{port}' (expected /out/{port}.csv or .parquet)")


def files_folder(out: Path, port: str) -> Path:
    folder = out / port
    if not folder.is_dir() or not any(p.is_file() for p in folder.rglob("*")):
        raise OutputMissing(f"the block wrote no files for output '{port}' (expected files in /out/{port}/)")
    return folder


def read_json(out: Path, port: str) -> Any:
    f = out / f"{port}.json"
    if not f.is_file():
        raise OutputMissing(f"the block wrote no JSON for output '{port}' (expected /out/{port}.json)")
    return json.loads(f.read_text(encoding="utf-8"))
