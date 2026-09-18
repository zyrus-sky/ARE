"""Input/output helpers for pack tools (the ARE adapter contract, services/blocks/adapter.py).

Inputs: /in/<port>.parquet|csv (tables), /in/<port>/ (files), /in/<port>.json. Parameters: /in/.are/params.json.
Outputs: /out/<port>.csv, /out/<port>/, /out/<port>.json. ARE_IN / ARE_OUT override the folders for local tests.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import pandas as pd

IN = Path(os.environ.get("ARE_IN", "/in"))
OUT = Path(os.environ.get("ARE_OUT", "/out"))


class ToolInputError(ValueError):
    """A problem with the user's inputs or parameters: the message is shown on the node."""


def params() -> dict[str, Any]:
    f = IN / ".are" / "params.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def table(port: str) -> pd.DataFrame:
    for name, reader in ((f"{port}.parquet", pd.read_parquet), (f"{port}.csv", pd.read_csv)):
        if (IN / name).is_file():
            return reader(IN / name)
    raise ToolInputError(f"connect a table to input '{port}'")


def files(port: str, suffixes: tuple[str, ...] | None = None) -> list[Path]:
    folder = IN / port
    if not folder.is_dir():
        raise ToolInputError(f"connect files to input '{port}'")
    found = sorted(p for p in folder.rglob("*") if p.is_file() and (not suffixes or p.name.lower().endswith(suffixes)))
    if not found:
        raise ToolInputError(f"no {'/'.join(suffixes) if suffixes else ''} files on input '{port}'")
    return found


def out_dir(port: str) -> Path:
    d = OUT / port
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_table(port: str, df: pd.DataFrame) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT / f"{port}.csv", index=False)


def write_json(port: str, value: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{port}.json").write_text(json.dumps(value, indent=1, default=_json_default), encoding="utf-8")


def _json_default(v: Any) -> Any:
    if hasattr(v, "item"):
        return v.item()
    return str(v)


def need(p: dict, key: str, what: str = "") -> Any:
    v = p.get(key)
    if v in (None, "", []):
        raise ToolInputError(f"set the '{key}' parameter{(' (' + what + ')') if what else ''}")
    return v


def column(df: pd.DataFrame, name: str, role: str = "column") -> pd.Series:
    if name not in df.columns:
        raise ToolInputError(f"{role} '{name}' is not in the input (columns: {', '.join(map(str, df.columns[:20]))})")
    return df[name]


def binary(series: pd.Series, positive: Any = None, role: str = "column") -> pd.Series:
    """0/1 from a binary column: numbers, booleans or two labels (``positive`` names the event/positive label)."""
    s = series.dropna()
    if positive not in (None, ""):
        return (series.astype(str) == str(positive)).astype(int).where(series.notna())
    if s.isin([0, 1, True, False]).all():
        return series.astype(float)
    labels = sorted(s.astype(str).unique())
    if len(labels) != 2:
        raise ToolInputError(f"{role} '{series.name}' must have two values (found {len(labels)}); set which one is positive")
    return (series.astype(str) == labels[1]).astype(int).where(series.notna())


def r(x: Any, digits: int = 6) -> Any:
    """Round floats for tidy output tables (keeps None/NaN as empty)."""
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return None
        return round(float(x), digits)
    except (TypeError, ValueError):
        return x


def run(main) -> None:
    """Run a tool's main(); input problems become a one-line error instead of a traceback."""
    import sys
    try:
        main()
    except ToolInputError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(2)
