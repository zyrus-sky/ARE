"""Pipeline export: a runnable script plus the SQL each node ran."""

from __future__ import annotations

import json
import re
from pathlib import Path

from services.flow.engine import Run

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def script(graph: dict, name: str, run: Run | None = None) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "pipeline"
    clean = {"nodes": [{"id": n["id"], "type": n["type"], "data": {"params": (n.get("data") or {}).get("params") or {}},
                        "label": (n.get("data") or {}).get("label")} for n in graph.get("nodes") or []],
             "edges": [{k: e.get(k) for k in ("source", "sourceHandle", "target", "targetHandle")} for e in graph.get("edges") or []]}
    lines = [
        f'"""ARE pipeline “{name}”, exported for re-running outside the app.',
        "",
        "Re-runs this exact graph with ARE's engine and writes every node output to ./<name>_outputs",
        "(tables as Parquet and CSV, other outputs as JSON). Needs the ARE repository and its Python",
        "dependencies (duckdb, pandas, scikit-learn, statsmodels…). Dataset nodes read from your ARE data folder.",
        '"""',
        "import json",
        "import shutil",
        "import sys",
        "from pathlib import Path",
        "",
        f"ARE_ROOT = Path(r\"{_PROJECT_ROOT}\")  # change if the repository moves",
        "sys.path.insert(0, str(ARE_ROOT))",
        "",
        "from services.flow.engine import Run, execute, load_output  # noqa: E402",
        "",
        f"GRAPH = json.loads(r'''{json.dumps(clean, indent=1)}''')",
        "",
        "",
        "def main() -> None:",
        f"    out = Path(\"{safe}_outputs\")",
        "    out.mkdir(exist_ok=True)",
        "    run = execute(Run(id='script', graph=GRAPH, target=None), use_cache=False)",
        "    for node_id, st in run.states.items():",
        "        print(f'{node_id}: {st.status}' + (f' — {st.error}' if st.error else ''))",
        "        for port in st.outputs:",
        "            art = load_output(st.key, port)",
        "            stem = out / f'{node_id}_{port}'",
        "            if art.kind == 'table':",
        "                shutil.copy2(art.path, stem.with_suffix('.parquet'))",
        "                import pandas as pd",
        "                pd.read_parquet(art.path).to_csv(stem.with_suffix('.csv'), index=False)",
        "            elif art.kind != 'model':",
        "                stem.with_suffix('.json').write_text(json.dumps(art.value, indent=1, default=str))",
        "    if run.status != 'done':",
        "        sys.exit(1)",
        "",
        "",
        "if __name__ == '__main__':",
        "    main()",
    ]
    if run:
        sql_parts = []
        for nid, st in run.states.items():
            for q in st.queries:
                sql_parts.append(f"-- node {nid}\n{q};")
        if sql_parts:
            lines += ["", "", "# ── SQL each node ran in the last run (DuckDB; inputs are the upstream nodes' Parquet files) ──",
                      "SQL_LOG = r'''", *"\n\n".join(sql_parts).splitlines(), "'''"]
    return "\n".join(lines) + "\n"
