"""Running pack tools in the run sandbox, and checking them against their golden tests (§13).

A tool uses the paper-block adapter contract (services/blocks/adapter.py): inputs under ``/in``, parameters in
``/in/.are/params.json``, outputs under ``/out``. Its code is staged under ``/in/.are/tool/`` and run on the tool's
runtime image with no network.

Golden tests: ``tests/<case>/case.json`` names input files, parameters and expected outputs whose values are known
independently of the tool (a textbook dataset, a hand-computed 2x2 table). Tables are compared column by column with
a relative tolerance; only the columns listed in the expectation are compared.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from services.blocks import adapter
from services.blocks.verify import BLOCK_LIMITS, run_log
from services.packs.registry import LIB_SUFFIXES, PackRegistry, Tool
from services.sandbox.container.runner import RunResult, run_in_block
from services.sandbox.container.runtime import DockerCLI

Runner = Callable[..., RunResult]


class ToolError(RuntimeError):
    pass


def command(tool: Tool) -> list[str]:
    entry = f"/in/.are/tool/{tool.spec.entry}"
    return ["Rscript", entry] if tool.spec.language == "r" else ["python", entry]


def execute(tool: Tool, image: str, params: dict[str, Any], stage_inputs: Callable[[Path], None], work: Path,
            runner: Runner = run_in_block, docker: DockerCLI | None = None) -> tuple[RunResult, Path]:
    stage, out = work / "in", work / "out"
    for d in (stage, out):
        shutil.rmtree(d, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copytree(tool.folder, stage / ".are" / "tool", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    if tool.lib:                                     # the pack's shared helpers in the tool's language (are_io.py / are_io.R)
        keep = LIB_SUFFIXES[tool.spec.language]
        shutil.copytree(tool.lib, stage / ".are" / "tool", dirs_exist_ok=True,
                        ignore=lambda d, names: [n for n in names if n == "__pycache__" or
                                                 (Path(d, n).is_file() and Path(n).suffix.lower() not in keep)])
    (stage / ".are" / "params.json").write_text(json.dumps(params, default=str), encoding="utf-8")
    stage_inputs(stage)
    if runner is run_in_block:
        docker = docker or DockerCLI()
        docker.available(retries=6, delay_s=5)  # ride out an engine busy with a build or a large commit
    return runner(image, command(tool), stage, out, limits=BLOCK_LIMITS, docker=docker), out


def defaults(tool: Tool) -> dict[str, Any]:
    return {p.name: p.default for p in tool.spec.params if p.default is not None}


# ─── golden tests ─────────────────────────────────────────────────────────────

def _stage_case(tool: Tool, case_dir: Path, case: dict) -> Callable[[Path], None]:
    def stage(d: Path) -> None:
        for port in tool.spec.inputs:
            name = (case.get("inputs") or {}).get(port.name)
            if name is None:
                if port.optional:
                    continue
                raise ToolError(f"test case {case_dir.name} gives no input for '{port.name}'")
            src = case_dir / name
            kind = adapter.port_kind(port.type)
            if kind == "table":
                df = pd.read_csv(src) if src.suffix == ".csv" else pd.read_parquet(src)
                df.to_parquet(d / f"{port.name}.parquet", index=False)
                df.to_csv(d / f"{port.name}.csv", index=False)
            elif kind == "files":
                (shutil.copytree if src.is_dir() else lambda s, t: (t.mkdir(parents=True), shutil.copy(s, t / s.name)))(src, d / port.name)
            else:
                shutil.copy(src, d / f"{port.name}.json")
    return stage


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _keystr(v: Any) -> str:
    n = _num(v)
    return f"{n:g}" if n is not None else str(v).strip()


def _keys(df: pd.DataFrame, key: str | list[str]) -> pd.Index:
    cols = [key] if isinstance(key, str) else list(key)
    return pd.Index(["|".join(_keystr(df[c].iloc[i]) for c in cols) for i in range(len(df))])


def read_nifti(path: Path) -> np.ndarray:
    """Voxel array of a NIfTI-1 file (.nii or .nii.gz), for comparing label maps on the host without nibabel."""
    import gzip
    raw = gzip.decompress(path.read_bytes()) if path.name.endswith(".gz") else path.read_bytes()
    import struct
    endian = "<" if struct.unpack("<i", raw[:4])[0] == 348 else ">"
    dims = struct.unpack(endian + "8h", raw[40:56])
    code = struct.unpack(endian + "h", raw[70:72])[0]
    offset = int(struct.unpack(endian + "f", raw[108:112])[0])
    slope, inter = struct.unpack(endian + "ff", raw[112:120])
    dtype = {2: "u1", 4: "i2", 8: "i4", 16: "f4", 64: "f8", 256: "i1", 512: "u2", 768: "u4"}[code]
    shape = tuple(int(d) for d in dims[1:1 + dims[0]])
    data = np.frombuffer(raw, dtype=np.dtype(endian + dtype), count=int(np.prod(shape)), offset=offset)
    data = data.reshape(shape[::-1]).transpose()
    return data * slope + inter if slope not in (0, 1) or inter else data


def dice_by_label(got: np.ndarray, want: np.ndarray) -> dict[int, float]:
    out = {}
    for lab in np.unique(want):
        if lab == 0:
            continue
        a, b = got == lab, want == lab
        out[int(lab)] = float(2 * (a & b).sum() / max(a.sum() + b.sum(), 1))
    return out


def compare_table(got: pd.DataFrame, expect: dict, case_dir: Path) -> list[str]:
    """``expect``: {"file": "x.csv", "rtol": 1e-3, "atol": 0, "key": "id column" or [columns], "columns": [...]},
    {"rows": n}, {"min_rows": n}, {"has_columns": [...]}, {"contains": {"column": ["text", ...]}}."""
    problems: list[str] = []
    if "rows" in expect and len(got) != expect["rows"]:
        problems.append(f"{len(got)} rows, expected {expect['rows']}")
    if "min_rows" in expect and len(got) < expect["min_rows"]:
        problems.append(f"{len(got)} rows, expected at least {expect['min_rows']}")
    for c in expect.get("has_columns", []):
        if c not in got.columns:
            problems.append(f"missing column '{c}'")
    for c, texts in (expect.get("contains") or {}).items():
        blob = " ".join(map(str, got[c].tolist())) if c in got.columns else ""
        problems += [f"column '{c}' does not contain {t!r}" for t in texts if t not in blob]
    for c, (lo, hi) in (expect.get("range") or {}).items():
        vals = pd.to_numeric(got[c], errors="coerce") if c in got.columns else pd.Series(dtype=float)
        if vals.isna().all() or (vals < lo).any() or (vals > hi).any():
            problems.append(f"column '{c}' has values outside [{lo}, {hi}]")
    for c, texts in (expect.get("not_contains") or {}).items():
        blob = " ".join(map(str, got[c].tolist())) if c in got.columns else ""
        problems += [f"column '{c}' still contains {t!r}" for t in texts if t in blob]
    if "file" not in expect:
        return problems
    want = pd.read_csv(case_dir / expect["file"])
    rtol, atol = float(expect.get("rtol", 1e-3)), float(expect.get("atol", 0))
    key = expect.get("key")
    if key:
        missing_cols = [c for c in ([key] if isinstance(key, str) else key) if c not in got.columns]
        if missing_cols:
            return problems + [f"missing key column(s) {missing_cols}"]
        got = got.set_index(_keys(got, key))
        want = want.set_index(_keys(want, key))
        missing = [k for k in want.index if k not in got.index]
        if missing:
            return problems + [f"missing rows {missing[:5]}"]
        got = got.loc[want.index]
    elif len(got) != len(want):
        return problems + [f"{len(got)} rows, expected {len(want)}"]
    keycols = [key] if isinstance(key, str) else list(key or [])
    for c in expect.get("columns") or [c for c in want.columns if c not in keycols]:
        if c not in got.columns:
            problems.append(f"missing column '{c}'")
            continue
        for i, (g, w) in enumerate(zip(got[c].tolist(), want[c].tolist())):
            gw, ww = _num(g), _num(w)
            if ww is None or (isinstance(w, float) and np.isnan(w)):
                if str(g).strip() != str(w).strip() and not (pd.isna(g) and pd.isna(w)):
                    problems.append(f"{c}[{want.index[i]}] = {g!r}, expected {w!r}")
            elif gw is None or not np.isclose(gw, ww, rtol=rtol, atol=atol):
                problems.append(f"{c}[{want.index[i]}] = {g!r}, expected {w!r}")
            if len(problems) > 8:
                return problems
    return problems


def run_tests(tool: Tool, image: str, work: Path, runner: Runner = run_in_block, docker: DockerCLI | None = None,
              log_fn: Callable[[str], None] = lambda m: None) -> dict:
    """Every golden test of the tool. Returns {status: pass|fail|none, cases: [...]}."""
    cases = sorted(p for p in (tool.folder / "tests").glob("*/case.json")) if (tool.folder / "tests").is_dir() else []
    if not cases:
        return {"status": "none", "cases": []}
    results = []
    for case_file in cases:
        case_dir = case_file.parent
        case = json.loads(case_file.read_text(encoding="utf-8"))
        t0 = time.monotonic()
        problems: list[str] = []
        try:
            r, out = execute(tool, image, {**defaults(tool), **(case.get("params") or {})}, _stage_case(tool, case_dir, case),
                             work / case_dir.name, runner, docker)
            if r.status != "ok":
                problems.append(f"run {r.status}: {run_log(r)[-800:]}")
            else:
                for port, expect in (case.get("expected") or {}).items():
                    spec = next((p for p in tool.spec.outputs if p.name == port), None)
                    if spec is None:
                        problems.append(f"expected output '{port}' is not declared")
                        continue
                    kind = adapter.port_kind(spec.type)
                    try:
                        if kind == "table":
                            problems += [f"{port}: {p}" for p in compare_table(adapter.read_table(out, port), expect, case_dir)]
                        elif kind == "files":
                            files = [p for p in adapter.files_folder(out, port).rglob("*") if p.is_file()]
                            if "count" in expect and len(files) != expect["count"]:
                                problems.append(f"{port}: {len(files)} files, expected {expect['count']}")
                            if "nifti_dice" in expect:     # {"file": reference, "min_mean": 0.95, "min_each": 0.8}
                                want = read_nifti(case_dir / expect["nifti_dice"]["file"])
                                got_file = next((f for f in files if f.name == Path(expect["nifti_dice"]["file"]).name), files[0])
                                d = dice_by_label(np.rint(read_nifti(got_file)).astype(int), np.rint(want).astype(int))
                                mean = float(np.mean(list(d.values()))) if d else 0.0
                                worst = min(d.items(), key=lambda kv: kv[1]) if d else (None, 0.0)
                                log_fn(f"{tool.key} · {case_dir.name}: mean Dice {mean:.4f} over {len(d)} labels, lowest {worst}")
                                if mean < expect["nifti_dice"].get("min_mean", 0.95):
                                    problems.append(f"{port}: mean Dice {mean:.3f} below {expect['nifti_dice'].get('min_mean', 0.95)}")
                                if worst[1] < expect["nifti_dice"].get("min_each", 0.0):
                                    problems.append(f"{port}: label {worst[0]} Dice {worst[1]:.3f} below {expect['nifti_dice']['min_each']}")
                        else:
                            value = adapter.read_json(out, port)
                            for k, w in (expect.get("values") or {}).items():
                                g = value.get(k) if isinstance(value, dict) else None
                                if _num(w) is not None and (_num(g) is None or not np.isclose(_num(g), _num(w), rtol=float(expect.get("rtol", 1e-3)))):
                                    problems.append(f"{port}.{k} = {g!r}, expected {w!r}")
                    except adapter.OutputMissing as e:
                        problems.append(str(e))
        except ToolError as e:
            problems.append(str(e))
        except (ValueError, OSError) as e:      # a case whose files cannot be read fails alone, not the whole run
            problems.append(f"the test case could not be staged: {type(e).__name__}: {str(e)[:300]}")
        status = "fail" if problems else "pass"
        log_fn(f"{tool.key} · {case_dir.name}: {status}" + (f" ({problems[0][:200]})" if problems else ""))
        results.append({"case": case_dir.name, "status": status, "problems": problems[:10],
                        "description": case.get("description", ""), "seconds": round(time.monotonic() - t0, 1)})
    return {"status": "pass" if all(c["status"] == "pass" for c in results) else "fail", "cases": results}


def test_tool(registry: PackRegistry, tool: Tool, work: Path, runner: Runner = run_in_block,
              log_fn: Callable[[str], None] = lambda m: None) -> dict:
    image = registry.runtime_image(tool.pack, tool.spec.runtime)
    if not image:
        raise ToolError(f"runtime {tool.pack}-{tool.spec.runtime} is not built yet")
    result = run_tests(tool, image, work, runner, log_fn=log_fn)
    registry.set_tool_state(tool, hash=tool.hash, image=image, **result)
    return result
