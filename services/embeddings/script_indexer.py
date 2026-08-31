"""
ARE Script Indexer — services/embeddings/script_indexer.py

Walks the script_library/ folder tree, extracts metadata from MANIFEST.json files
and from @param annotations in .py and .R source files, embeds descriptions into
LanceDB for semantic vector search.

Usage:
    python script_indexer.py                              # full index
    python script_indexer.py --check-only                # verify table exists
    ARE_OFFLINE_EMBEDDINGS=1 python script_indexer.py    # offline deterministic mode
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np

# ── Paths ─────────────────────────────────────────────────────────────────────
REPO_ROOT   = Path(__file__).resolve().parents[2]
SCRIPT_LIB  = REPO_ROOT / "script_library"
LANCEDB_DIR = REPO_ROOT / "data" / "lancedb" / "script_index"

OFFLINE_MODE = os.environ.get("ARE_OFFLINE_EMBEDDINGS", "0") == "1"
EMBEDDING_DIM = 768

# ── Manifest defaults per sector ─────────────────────────────────────────────
SECTOR_DEFAULTS: dict[str, list[str]] = {
    "data_science":  ["cleaning", "statistics", "preprocessing"],
    "psychology":    ["burnout", "MBI", "clinical", "qualitative"],
    "eia":           ["deforestation", "satellite", "environmental"],
    "social_media":  ["misinformation", "ragebait", "viral", "social"],
    "finance":       ["quant", "OHLCV", "risk", "portfolio"],
}


# ── Param annotation parser ───────────────────────────────────────────────────
_PARAM_RE = re.compile(
    r"#\s*@param\s+(\w+)\s*\{([^}]+)\}",
    re.MULTILINE,
)

def extract_params_from_source(source: str) -> list[dict[str, Any]]:
    """Extract @param annotations from Python/R script source."""
    params = []
    for m in _PARAM_RE.finditer(source):
        name = m.group(1)
        meta_str = m.group(2)
        meta: dict[str, Any] = {"name": name}
        for pair in meta_str.split(","):
            kv = pair.split(":", 1)
            if len(kv) == 2:
                k = kv[0].strip().strip('"')
                v = kv[1].strip().strip('"').replace("'", "")
                meta[k] = v
        params.append(meta)
    return params


# ── Walk script_library/ ─────────────────────────────────────────────────────

def _load_manifest(sector_dir: Path, script_stem: str) -> dict[str, Any]:
    """Load per-script manifest or fall back to sector MANIFEST.json or defaults."""
    # Check for a per-script manifest
    specific = sector_dir / f"{script_stem}.json"
    if specific.exists():
        with specific.open() as f:
            return json.load(f)
    # Fall back to sector manifest
    sector_manifest = sector_dir / "MANIFEST.json"
    if sector_manifest.exists():
        with sector_manifest.open() as f:
            return json.load(f)
    return {}


def collect_scripts() -> list[dict[str, Any]]:
    """Walk script_library/ and collect full metadata for each script."""
    records: list[dict[str, Any]] = []
    if not SCRIPT_LIB.exists():
        print(f"[Indexer] script_library/ not found at {SCRIPT_LIB}", file=sys.stderr)
        return records

    for sector_dir in sorted(SCRIPT_LIB.iterdir()):
        if not sector_dir.is_dir():
            continue
        sector = sector_dir.name

        for script_file in sorted(sector_dir.glob("*.py")) + sorted(sector_dir.glob("*.R")):
            source = script_file.read_text(encoding="utf-8", errors="replace")
            manifest = _load_manifest(sector_dir, script_file.stem)

            # Docstring extraction (first triple-quoted block)
            doc_match = re.search(r'"""(.+?)"""', source, re.DOTALL)
            docstring = doc_match.group(1).strip() if doc_match else ""
            # First non-empty line of docstring = short title
            lines = [l.strip() for l in docstring.splitlines() if l.strip()]
            title = manifest.get("name") or (lines[1] if len(lines) > 1 else script_file.stem)
            description = manifest.get("description") or "\n".join(lines)

            params  = extract_params_from_source(source)
            tags    = manifest.get("tags", SECTOR_DEFAULTS.get(sector, []))
            uid     = f"{sector}/{script_file.name}"
            content_hash = hashlib.sha256(source.encode()).hexdigest()[:16]

            records.append({
                "id":               uid,
                "sector":           sector,
                "language":         "R" if script_file.suffix == ".R" else "python",
                "name":             title,
                "description":      description,
                "tags":             tags,
                "params":           params,
                "requires_approval": manifest.get("requiresApproval", True),
                "file_path":        str(script_file.relative_to(REPO_ROOT)),
                "content_hash":     content_hash,
                "source_preview":   source[:500],
            })

    print(f"[Indexer] Collected {len(records)} scripts from {SCRIPT_LIB}")
    return records


# ── Embedding ─────────────────────────────────────────────────────────────────

def _offline_embed(text: str) -> list[float]:
    """Deterministic fake embedding for CI (no GPU/API required)."""
    digest = hashlib.sha256(text.encode()).digest()
    # Tile digest bytes to fill EMBEDDING_DIM floats in [-1, 1]
    arr = np.frombuffer(bytes(list(digest) * (EMBEDDING_DIM // 32 + 1)), dtype=np.uint8)
    arr = (arr[:EMBEDDING_DIM].astype(np.float32) / 127.5) - 1.0
    norm = np.linalg.norm(arr)
    return (arr / norm).tolist()


def embed_text(text: str) -> list[float]:
    """Embed text using SentenceTransformers or fall back to offline."""
    if OFFLINE_MODE:
        return _offline_embed(text)
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("all-MiniLM-L6-v2")
        return model.encode(text, normalize_embeddings=True).tolist()
    except ImportError:
        print("[Indexer] sentence-transformers not installed — using offline deterministic embedding")
        return _offline_embed(text)


# ── LanceDB Indexing ─────────────────────────────────────────────────────────

def index_scripts(force_rebuild: bool = False) -> None:
    try:
        import lancedb
        import pyarrow as pa
    except ImportError:
        print("[Indexer] lancedb or pyarrow not installed. Run: pip install lancedb pyarrow", file=sys.stderr)
        return

    LANCEDB_DIR.mkdir(parents=True, exist_ok=True)
    db = lancedb.connect(str(LANCEDB_DIR))

    TABLE_NAME = "scripts"
    scripts = collect_scripts()
    if not scripts:
        print("[Indexer] No scripts found to index.")
        return

    rows = []
    for s in scripts:
        embed_text_val = f"{s['name']} {s['description']} {' '.join(s['tags'])}"
        rows.append({
            "id":               s["id"],
            "sector":           s["sector"],
            "language":         s["language"],
            "name":             s["name"],
            "description":      s["description"],
            "tags":             json.dumps(s["tags"]),
            "params":           json.dumps(s["params"]),
            "requires_approval": s["requires_approval"],
            "file_path":        s["file_path"],
            "content_hash":     s["content_hash"],
            "source_preview":   s["source_preview"],
            "vector":           embed_text(embed_text_val),
        })

    schema = pa.schema([
        pa.field("id",               pa.string()),
        pa.field("sector",           pa.string()),
        pa.field("language",         pa.string()),
        pa.field("name",             pa.string()),
        pa.field("description",      pa.string()),
        pa.field("tags",             pa.string()),
        pa.field("params",           pa.string()),
        pa.field("requires_approval", pa.bool_()),
        pa.field("file_path",        pa.string()),
        pa.field("content_hash",     pa.string()),
        pa.field("source_preview",   pa.string()),
        pa.field("vector",           pa.list_(pa.float32(), EMBEDDING_DIM)),
    ])

    if TABLE_NAME in db.table_names() and not force_rebuild:
        table = db.open_table(TABLE_NAME)
        # Upsert by re-creating (LanceDB v0.5+ supports merge_insert but we keep it simple)
        table.add(rows)
        print(f"[Indexer] Added/updated {len(rows)} records in LanceDB table '{TABLE_NAME}'")
    else:
        if TABLE_NAME in db.table_names():
            db.drop_table(TABLE_NAME)
        db.create_table(TABLE_NAME, data=rows, schema=schema)
        print(f"[Indexer] Created LanceDB table '{TABLE_NAME}' with {len(rows)} records")


def search_scripts(query: str, k: int = 5, sector: str | None = None) -> list[dict[str, Any]]:
    """Semantic vector search over the script index. Returns top-k matches."""
    try:
        import lancedb
    except ImportError:
        return []

    if not LANCEDB_DIR.exists():
        # Fallback: keyword search over collect_scripts()
        scripts = collect_scripts()
        ql = query.lower()
        return [s for s in scripts if ql in s["name"].lower() or ql in s["description"].lower()][:k]

    db    = lancedb.connect(str(LANCEDB_DIR))
    if "scripts" not in db.table_names():
        return []
    table = db.open_table("scripts")
    vec   = embed_text(query)
    results = table.search(vec).limit(k)
    if sector:
        results = results.where(f"sector = '{sector}'")
    rows = results.to_list()
    out = []
    for r in rows:
        out.append({
            "id":               r["id"],
            "sector":           r["sector"],
            "language":         r["language"],
            "name":             r["name"],
            "description":      r["description"],
            "tags":             json.loads(r.get("tags", "[]")),
            "params":           json.loads(r.get("params", "[]")),
            "requires_approval": r.get("requires_approval", True),
            "file_path":        r["file_path"],
            "source_preview":   r.get("source_preview", ""),
        })
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ARE Script Library Indexer")
    parser.add_argument("--check-only", action="store_true", help="Only verify index exists")
    parser.add_argument("--rebuild",    action="store_true", help="Force full rebuild")
    args = parser.parse_args()

    if args.check_only:
        scripts = collect_scripts()
        print(f"[Indexer] Found {len(scripts)} indexable scripts")
    else:
        index_scripts(force_rebuild=args.rebuild)
