"""Running a block, and verifying it (S5): L0 smoke on synthetic input, L1 on the repository's own example.

Everything runs in the run sandbox (``run_in_block``: no network, read-only root, only ``/in`` and ``/out``).
"""

from __future__ import annotations

import json
import math
import shutil
import struct
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from services.blocks import adapter
from services.sandbox.container import policy
from services.sandbox.container import runner as _sandbox_runner
from services.sandbox.container.runner import RunResult, run_in_block
from services.sandbox.container.runtime import DockerCLI

BLOCK_LIMITS = policy.Limits(memory="4g", cpus="4", pids=512, timeout_s=1800.0, tmpfs_size="2g")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
LOG_TAIL = 4000


def execute(image: str, code: str, params: dict[str, Any], stage_inputs: Callable[[Path], None], work: Path,
            docker: DockerCLI | None = None, limits: policy.Limits = BLOCK_LIMITS) -> tuple[RunResult, Path]:
    """Stage the adapter, its parameters and the inputs under ``work/in``, run the block, return (result, out dir)."""
    stage, out = work / "in", work / "out"
    for d in (stage, out):
        shutil.rmtree(d, ignore_errors=True)
    stage.mkdir(parents=True)
    adapter.write_adapter(stage, code, params)
    stage_inputs(stage)
    if run_in_block is _sandbox_runner.run_in_block:   # the real sandbox (tests substitute a fake runner)
        docker = docker or DockerCLI()
        docker.available(retries=6, delay_s=5)     # ride out an engine busy with a build or a large commit
    return run_in_block(image, adapter.COMMAND, stage, out, limits=limits, docker=docker), out


def run_log(r: RunResult) -> str:
    text = (r.stdout.strip() + ("\n" if r.stdout.strip() and r.stderr.strip() else "") + r.stderr.strip())
    return text[-LOG_TAIL:]


# ─── synthetic inputs (L0) ────────────────────────────────────────────────────

def _image(path: Path, mode: str = "RGB") -> None:
    from PIL import Image, ImageDraw
    img = Image.new(mode, (256, 256), 0 if mode == "L" else (30, 30, 40))
    d = ImageDraw.Draw(img)
    fill = (lambda c: 255) if mode == "L" else (lambda c: c)
    d.ellipse((40, 50, 130, 140), fill=fill((220, 80, 60)))
    d.rectangle((150, 120, 220, 210), fill=fill((60, 180, 90)))
    d.polygon([(60, 220), (110, 170), (130, 235)], fill=fill((70, 110, 230)))
    img.save(path)


def _nifti(path: Path, shape: tuple[int, int, int] = (48, 48, 32)) -> None:
    """A minimal NIfTI-1 file (a bright sphere in a dark box), float32, identity affine."""
    x, y, z = np.ogrid[: shape[0], : shape[1], : shape[2]]
    c = [s / 2 for s in shape]
    vol = (((x - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2) < (min(shape) / 3) ** 2).astype(np.float32) * 400 - 100
    hdr = bytearray(352)
    struct.pack_into("<i", hdr, 0, 348)
    struct.pack_into("<8h", hdr, 40, 3, *shape, 1, 1, 1, 1)
    struct.pack_into("<hh", hdr, 70, 16, 32)                       # datatype float32, bitpix
    struct.pack_into("<8f", hdr, 76, 1, 1, 1, 1, 1, 1, 1, 1)       # pixdim (qfac 1, 1 mm)
    struct.pack_into("<fff", hdr, 108, 352.0, 1.0, 0.0)             # vox_offset, scl_slope, scl_inter
    struct.pack_into("<b", hdr, 123, 2)                            # xyzt_units: mm
    struct.pack_into("<hh", hdr, 252, 0, 1)                        # qform_code, sform_code
    struct.pack_into("<12f", hdr, 280, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
    hdr[344:348] = b"n+1\x00"
    path.write_bytes(bytes(hdr) + vol.transpose(2, 1, 0).tobytes())  # NIfTI is x-fastest


def _wav(path: Path, seconds: float = 3.0, rate: int = 16000) -> None:
    t = np.arange(int(seconds * rate)) / rate
    signal = 0.4 * np.sin(2 * math.pi * (220 + 200 * t) * t)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((signal * 32767).astype("<i2").tobytes())


def _table(data_type: str) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    if data_type == "TimeSeries":
        ts = pd.date_range("2024-01-01", periods=240, freq="h")
        return pd.DataFrame({"timestamp": ts, "value": np.sin(np.arange(240) / 12) * 10 + rng.normal(0, 1, 240)})
    if data_type == "Detections":
        x1 = rng.uniform(0, 200, 20)
        y1 = rng.uniform(0, 200, 20)
        return pd.DataFrame({"x1": x1, "y1": y1, "x2": x1 + 30, "y2": y1 + 30, "score": rng.uniform(0.3, 1, 20),
                             "label": rng.choice(["a", "b"], 20)})
    return pd.DataFrame({"id": range(1, 51), "x": rng.normal(0, 1, 50), "y": rng.normal(5, 2, 50),
                         "category": rng.choice(["a", "b", "c"], 50), "value": rng.uniform(0, 100, 50)})


def synthesize(data_type: str, stage: Path, port: str) -> str | None:
    """Write a synthetic input of ``data_type`` for ``port``; returns None, or why none could be made."""
    if data_type in adapter.TABLE_TYPES:
        df = _table(data_type)
        df.to_parquet(stage / f"{port}.parquet", index=False)
        df.to_csv(stage / f"{port}.csv", index=False)
        return None
    if data_type == "EntityRef":
        adapter.stage_json(stage, port, {"id": "example"})
        return None
    folder = stage / port
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if data_type == "Image2D":
            _image(folder / "synthetic.png")
        elif data_type == "LabelMap":
            _image(folder / "synthetic_mask.png", mode="L")
        elif data_type == "Raster":
            _image(folder / "synthetic.tif")
        elif data_type == "Volume":
            _nifti(folder / "synthetic.nii")
        elif data_type == "Audio":
            _wav(folder / "synthetic.wav")
        elif data_type == "Document":
            (folder / "synthetic.txt").write_text(
                "Methods. We measured nightly rainfall at twelve stations over two years and compared it with river "
                "levels downstream. Results. Higher rainfall preceded higher river levels by about a day.\n",
                encoding="utf-8")
        elif data_type == "Geometry":
            (folder / "synthetic.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [{
                "type": "Feature", "properties": {"name": "square"},
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}}]}),
                encoding="utf-8")
        elif data_type == "Sequence":
            (folder / "synthetic.fasta").write_text(">seq1\nMKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQAPILSRVGDGTQDNLSGAEKAVQVKVKALPDAQ\n",
                                                   encoding="utf-8")
        else:
            return f"no synthetic generator for {data_type}"
    except ImportError as e:
        return f"cannot make a synthetic {data_type} here ({e})"
    return None


# ─── output checks ────────────────────────────────────────────────────────────

def _image_constant(path: Path) -> bool | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            arr = np.asarray(im)
        return bool(arr.size) and bool((arr == arr.flat[0]).all())
    except Exception:  # not an image PIL can read (e.g. 16-bit TIFF variants): no opinion
        return None


def check_output(data_type: str, out: Path, port: str) -> str | None:
    """None when the output exists and is not degenerate, else what is wrong."""
    try:
        kind = adapter.port_kind(data_type)
        if kind == "table":
            df = adapter.read_table(out, port)
            if df.empty:
                return f"output '{port}' is an empty table"
            if df.isna().all().all():
                return f"output '{port}' has only missing values"
            return None
        if kind == "json":
            return None if adapter.read_json(out, port) not in (None, {}, [], "") else f"output '{port}' is empty JSON"
        folder = adapter.files_folder(out, port)
        files = [p for p in folder.rglob("*") if p.is_file()]
        if all(p.stat().st_size == 0 for p in files):
            return f"output '{port}' has only empty files"
        images = [p for p in files if p.suffix.lower() in IMAGE_SUFFIXES]
        verdicts = [v for v in (_image_constant(p) for p in images) if v is not None]
        if verdicts and all(verdicts):
            return f"output '{port}' images are all a single value"
        return None
    except adapter.OutputMissing as e:
        return str(e)
    except Exception as e:  # unreadable output
        return f"output '{port}' could not be read: {type(e).__name__}: {str(e)[:200]}"


# ─── comparing with the repository's expected output (L1) ────────────────────

def _compare_tables(got: pd.DataFrame, want: pd.DataFrame) -> str | None:
    if got.shape != want.shape:
        return f"shape {got.shape} vs expected {want.shape}"
    num = want.select_dtypes("number").columns
    for c in num:
        if c in got and not np.allclose(got[c].to_numpy(float), want[c].to_numpy(float), rtol=1e-3, atol=1e-6, equal_nan=True):
            return f"column '{c}' differs from the expected output"
    return None


def _compare_images(got: Path, want: Path) -> str | None:
    from PIL import Image
    with Image.open(got) as a, Image.open(want) as b:
        x, y = np.asarray(a), np.asarray(b)
    if x.shape != y.shape:
        return f"{got.name}: size {x.shape} vs expected {y.shape}"
    agree = float((x == y).mean())
    return None if agree >= 0.95 else f"{got.name}: {agree:.0%} of pixels match the expected output"


def compare(data_type: str, got_out: Path, want_out: Path, port: str) -> str | None:
    kind = adapter.port_kind(data_type)
    if kind == "table":
        return _compare_tables(adapter.read_table(got_out, port), adapter.read_table(want_out, port))
    if kind == "json":
        return None if adapter.read_json(got_out, port) == adapter.read_json(want_out, port) else "JSON differs"
    got = {p.name: p for p in adapter.files_folder(got_out, port).rglob("*") if p.is_file()}
    want = {p.name: p for p in adapter.files_folder(want_out, port).rglob("*") if p.is_file()}
    if len(got) != len(want):
        return f"{len(got)} output files vs {len(want)} expected"
    for name, w in want.items():
        g = got.get(name) or next(iter(got.values()))
        if w.suffix.lower() in IMAGE_SUFFIXES:
            if err := _compare_images(g, w):
                return err
        elif abs(g.stat().st_size - w.stat().st_size) > 0.01 * max(w.stat().st_size, 1):
            return f"{name}: size differs from the expected output"
    return None


_COPY_OUT = (
    "import json, shutil, sys\n"
    "from pathlib import Path\n"
    "for port, (src, kind) in json.loads(sys.argv[1]).items():\n"
    "    s = Path(src)\n"
    "    if not s.exists():\n"
    "        print(f'missing: {src}', file=sys.stderr); sys.exit(3)\n"
    "    if kind == 'files':\n"
    "        dst = Path('/out') / port\n"
    # copyfile, not copy: copying permission bits fails on some host mounts (e.g. Windows drives under Podman)
    "        if s.is_dir(): shutil.copytree(s, dst, copy_function=shutil.copyfile)\n"
    "        else: dst.mkdir(parents=True, exist_ok=True); shutil.copyfile(s, dst / s.name)\n"
    "    else:\n"
    "        shutil.copyfile(s, Path('/out') / (port + s.suffix))\n"
)


def copy_from_image(image: str, mapping: dict[str, tuple[str, str]], dest: Path, docker: DockerCLI | None = None) -> str | None:
    """Copy paths inside the image (the repo's example files) to ``dest``; tables as <port>.csv/.parquet."""
    shutil.rmtree(dest, ignore_errors=True)
    r = run_in_block(image, ["python", "-c", _COPY_OUT, json.dumps(mapping)], None, dest, limits=policy.RUN_LIMITS, docker=docker)
    if r.status != "ok":
        return f"could not copy the example out of the image: {run_log(r)[-400:]}"
    for port, (_src, kind) in mapping.items():
        if kind == "table":
            found = [p for p in dest.glob(f"{port}.*") if p.suffix in (".csv", ".parquet", ".tsv", ".json")]
            if found and found[0].suffix in (".tsv", ".json"):
                df = pd.read_csv(found[0], sep="\t") if found[0].suffix == ".tsv" else pd.read_json(found[0])
                df.to_csv(dest / f"{port}.csv", index=False)
    return None


# ─── verification ─────────────────────────────────────────────────────────────

@dataclass
class Verification:
    levels: list[dict] = field(default_factory=list)   # {level, status: pass|fail|ran|skipped, detail, seconds}
    trust: str = "unverified"                            # unverified | smoke | example
    log: str = ""                                        # sandbox output of the last failing run, for repair

    def to_dict(self) -> dict:
        return {"levels": self.levels, "trust": self.trust}


def verify(image: str, code: str, inputs: list[dict], outputs: list[dict], params: dict[str, Any], work: Path,
           example: dict | None = None, docker: DockerCLI | None = None) -> Verification:
    """L0 on synthetic inputs, then L1 on the repository's example (when the wrap proposal names one)."""
    v = Verification()
    # L0
    t0 = time.monotonic()
    reasons = [r for p in inputs if not p.get("optional") and (r := _probe(p["type"]))]
    if reasons:
        v.levels.append({"level": "L0", "status": "skipped", "detail": "; ".join(reasons), "seconds": 0})
    else:
        def stage(d: Path) -> None:
            for p in inputs:
                if not p.get("optional"):
                    synthesize(p["type"], d, p["name"])
        r, out = execute(image, code, params, stage, work / "l0", docker=docker)
        problems = [f"run {r.status}: {run_log(r)[-600:]}"] if r.status != "ok" else \
            [e for o in outputs if not o.get("optional") and (e := check_output(o["type"], out, o["name"]))]
        v.levels.append({"level": "L0", "status": "fail" if problems else "pass", "detail": "; ".join(problems)[:1500],
                         "seconds": round(time.monotonic() - t0, 1)})
        if problems:
            v.log = run_log(r)
            return v
        v.trust = "smoke"
    # L1
    ex_inputs = (example or {}).get("inputs") or {}
    if not ex_inputs:
        v.levels.append({"level": "L1", "status": "skipped", "detail": "the repository has no example input", "seconds": 0})
        return v
    t0 = time.monotonic()
    kinds = {p["name"]: adapter.port_kind(p["type"]) for p in [*inputs, *outputs]}
    err = copy_from_image(image, {k: (path, kinds.get(k, "files")) for k, path in ex_inputs.items()}, work / "l1-inputs", docker)
    if err:
        v.levels.append({"level": "L1", "status": "skipped", "detail": err, "seconds": round(time.monotonic() - t0, 1)})
        return v

    def stage_example(d: Path) -> None:
        for item in (work / "l1-inputs").iterdir():
            (shutil.copytree if item.is_dir() else shutil.copy)(item, d / item.name)
    r, out = execute(image, code, params, stage_example, work / "l1", docker=docker)
    problems = [f"run {r.status}: {run_log(r)[-600:]}"] if r.status != "ok" else \
        [e for o in outputs if not o.get("optional") and (e := check_output(o["type"], out, o["name"]))]
    expected = (example or {}).get("expected") or {}
    status = "fail" if problems else "ran"
    if not problems and expected:
        err = copy_from_image(image, {k: (path, kinds.get(k, "files")) for k, path in expected.items()}, work / "l1-expected", docker)
        if err:
            problems.append(err)
        else:
            diffs = [d for o in outputs if o["name"] in expected and (d := compare(o["type"], out, work / "l1-expected", o["name"]))]
            problems += diffs
            status = "fail" if diffs else "pass"
    v.levels.append({"level": "L1", "status": status, "detail": "; ".join(problems)[:1500] or
                     ("matches the repository's expected output" if status == "pass" else "ran on the repository's own example"),
                     "seconds": round(time.monotonic() - t0, 1)})
    if status == "pass":
        v.trust = "example"
    elif status == "fail":
        v.log = run_log(r)
    return v


def _probe(data_type: str) -> str | None:
    """Whether a synthetic input of this type can be made here (without writing it anywhere permanent)."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        return synthesize(data_type, Path(d), "probe")
