"""ARE Vector Store — LanceDB integration for research datasets and knowledge banks.

Implements Task 2.2 per ARE_build_tasklist.md:
Stores vectors with metadata (namespace, embedded, skipped) and provides
nearest-neighbor cosine similarity queries.
"""

from __future__ import annotations
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = Path.home() / ".are" / "lancedb"
TABLE_NAME = "research_vectors"
EMBEDDING_DIM = 384


def _cosine_similarity(v1: list[float], v2: list[float]) -> float:
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    if n1 <= 1e-9 or n2 <= 1e-9:
        return 0.0
    return max(-1.0, min(1.0, dot / (n1 * n2)))


class VectorStore:
    """Manages vector persistence using LanceDB with fallback to structured file storage."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.mkdir(parents=True, exist_ok=True)
        self._lance_db = None
        self._lance_table = None
        self._memory_fallback: Dict[str, Dict[str, Any]] = {}
        self._init_backend()

    def _init_backend(self):
        try:
            import lancedb
            import pyarrow as pa

            self._lance_db = lancedb.connect(str(self.db_path))

            schema = pa.schema([
                pa.field("id", pa.string()),
                pa.field("vector", pa.list_(pa.float32(), EMBEDDING_DIM)),
                pa.field("label", pa.string()),
                pa.field("text_summary", pa.string()),
                pa.field("namespace", pa.string()),
                pa.field("embedded", pa.bool_()),
                pa.field("skipped", pa.bool_()),
                pa.field("metadata_json", pa.string()),
            ])

            existing_tables = (
                self._lance_db.list_tables()
                if hasattr(self._lance_db, "list_tables")
                else self._lance_db.table_names()
            )
            if TABLE_NAME in existing_tables:
                self._lance_table = self._lance_db.open_table(TABLE_NAME)
            else:
                self._lance_table = self._lance_db.create_table(TABLE_NAME, schema=schema)
        except Exception as e:
            # Load from JSON file cache if lancedb native is not available
            self._load_fallback_cache()

    def _load_fallback_cache(self):
        cache_file = self.db_path / "vectors_cache.json"
        if cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    self._memory_fallback = json.load(f)
            except Exception:
                self._memory_fallback = {}

    def _save_fallback_cache(self):
        cache_file = self.db_path / "vectors_cache.json"
        try:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(self._memory_fallback, f)
        except Exception:
            pass

    def add_node_vector(
        self,
        node_id: str,
        vector: list[float],
        label: str,
        text_summary: str,
        namespace: str = "workspace",
        embedded: bool = True,
        skipped: bool = False,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Inserts or updates a node vector in the store."""
        if len(vector) != EMBEDDING_DIM:
            # Pad or truncate to expected dimension
            if len(vector) < EMBEDDING_DIM:
                vector = vector + [0.0] * (EMBEDDING_DIM - len(vector))
            else:
                vector = vector[:EMBEDDING_DIM]

        record = {
            "id": node_id,
            "vector": [float(x) for x in vector],
            "label": label,
            "text_summary": text_summary,
            "namespace": namespace,
            "embedded": embedded,
            "skipped": skipped,
            "metadata_json": json.dumps(metadata or {}),
        }

        if self._lance_table is not None:
            try:
                # Delete existing if updating
                try:
                    self._lance_table.delete(f"id = '{node_id}'")
                except Exception:
                    pass
                self._lance_table.add([record])
                return record
            except Exception:
                pass

        # Fallback storage
        self._memory_fallback[node_id] = record
        self._save_fallback_cache()
        return record

    def search_similarity(
        self,
        query_vector: list[float],
        limit: int = 10,
        namespace: Optional[str] = None,
        include_skipped: bool = False,
    ) -> list[dict[str, Any]]:
        """Finds nearest neighbor nodes by cosine similarity."""
        results: list[dict[str, Any]] = []

        if self._lance_table is not None:
            try:
                query = self._lance_table.search(query_vector).metric("cosine")
                if namespace:
                    query = query.where(f"namespace = '{namespace}'")
                if not include_skipped:
                    query = query.where("skipped = false")

                df = query.limit(limit).to_pandas()
                for _, row in df.iterrows():
                    dist = float(row.get("_distance", 0.0))
                    # Cosine distance to cosine similarity: sim = 1.0 - dist
                    sim = max(0.0, min(1.0, 1.0 - dist))
                    results.append({
                        "id": str(row["id"]),
                        "label": str(row["label"]),
                        "text_summary": str(row["text_summary"]),
                        "namespace": str(row["namespace"]),
                        "embedded": bool(row["embedded"]),
                        "skipped": bool(row["skipped"]),
                        "similarity": round(sim, 4),
                        "metadata": json.loads(str(row["metadata_json"])),
                    })
                return results
            except Exception:
                pass

        # Fallback in-memory search
        scored: list[tuple[float, dict[str, Any]]] = []
        for n_id, item in self._memory_fallback.items():
            if namespace and item.get("namespace") != namespace:
                continue
            if not include_skipped and item.get("skipped", False):
                continue
            sim = _cosine_similarity(query_vector, item["vector"])
            scored.append((sim, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        for sim, item in scored[:limit]:
            results.append({
                "id": item["id"],
                "label": item["label"],
                "text_summary": item["text_summary"],
                "namespace": item["namespace"],
                "embedded": item["embedded"],
                "skipped": item["skipped"],
                "similarity": round(sim, 4),
                "metadata": json.loads(item["metadata_json"]),
            })
        return results

    def get_all(self, namespace: Optional[str] = None) -> list[dict[str, Any]]:
        """Retrieves all indexed records."""
        if self._lance_table is not None:
            try:
                df = self._lance_table.to_pandas()          # every row (search() without a query stops at 10)
                if namespace:
                    df = df[df["namespace"] == namespace]
                res = []
                for _, row in df.iterrows():
                    res.append({
                        "id": str(row["id"]),
                        "vector": list(row["vector"]),
                        "label": str(row["label"]),
                        "text_summary": str(row["text_summary"]),
                        "namespace": str(row["namespace"]),
                        "embedded": bool(row["embedded"]),
                        "skipped": bool(row["skipped"]),
                        "metadata": json.loads(str(row["metadata_json"])),
                    })
                return res
            except Exception:
                pass

        return [
            {**v, "metadata": json.loads(v["metadata_json"])}
            for v in self._memory_fallback.values()
            if not namespace or v.get("namespace") == namespace
        ]

    def delete(self, node_id: str) -> bool:
        if self._lance_table is not None:
            try:
                self._lance_table.delete(f"id = '{node_id}'")
            except Exception:
                pass
        if node_id in self._memory_fallback:
            del self._memory_fallback[node_id]
            self._save_fallback_cache()
            return True
        return False
