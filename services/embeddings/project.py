"""ARE Dimensionality Reduction & Similarity Graph Projection.

Implements Task 2.3 and Task 2.5 per ARE_build_tasklist.md:
Projects high-dimensional embeddings to 2D canvas coordinates using UMAP / PCA,
computes pairwise similarity edges above threshold, and generates top
contributing explanatory terms for edge tooltips.
"""

from __future__ import annotations
import math
import re
from collections import Counter
from typing import Any, Dict, List, Tuple

DEFAULT_SIMILARITY_THRESHOLD = 0.70
CANVAS_SPREAD = 450.0  # Max canvas world coordinate spread in pixels

_STOPWORDS = {
    "the", "a", "an", "and", "or", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "is", "are", "was", "were", "file", "dataset", "data", "format",
    "columns", "rows", "sample", "size", "kb", "content", "excerpt"
}


def _cosine_similarity(v1: list[float], v2: list[float]) -> float:
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    if n1 <= 1e-9 or n2 <= 1e-9:
        return 0.0
    return max(-1.0, min(1.0, dot / (n1 * n2)))


def _extract_contributing_terms(text1: str, text2: str, top_k: int = 4) -> list[str]:
    """Finds top common descriptive terms between two texts to explain similarity edge."""
    tokens1 = set(re.findall(r"\b[a-zA-Z]{3,}\b", text1.lower())) - _STOPWORDS
    tokens2 = set(re.findall(r"\b[a-zA-Z]{3,}\b", text2.lower())) - _STOPWORDS
    common = list(tokens1.intersection(tokens2))

    if not common:
        # Fallback to key category tokens
        return ["shared_domain_schema", "semantic_proximity"]

    # Sort by length and specificity
    common.sort(key=lambda t: (len(t), t), reverse=True)
    return common[:top_k]


class CanvasProjector:
    """Projects embeddings to 2D canvas coordinates and computes similarity edges."""

    def __init__(self, similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD):
        self.similarity_threshold = similarity_threshold
        self._umap_model = None

    def project_nodes(
        self,
        nodes: list[dict[str, Any]],
        existing_coords: dict[str, tuple[float, float]] | None = None,
    ) -> dict[str, Any]:
        """Calculates 2D canvas coordinates and similarity edges for all active nodes.

        Args:
            nodes: List of dicts with keys 'id', 'vector', 'label', 'text_summary', 'skipped'.
            existing_coords: Optional map of node_id -> (x, y) to keep existing nodes stable.

        Returns:
            {
                "coordinates": { node_id: {"x": float, "y": float} },
                "edges": [
                    {
                        "fromId": str,
                        "toId": str,
                        "similarity": float,
                        "contributingTerms": list[str]
                    }
                ]
            }
        """
        if not nodes:
            return {"coordinates": {}, "edges": []}

        existing_coords = existing_coords or {}
        active_nodes = [n for n in nodes if not n.get("skipped", False) and "vector" in n]
        skipped_nodes = [n for n in nodes if n.get("skipped", False)]

        coordinates: dict[str, dict[str, float]] = {}

        # 1. Coordinate projection for embedded nodes
        if len(active_nodes) == 1:
            n_id = active_nodes[0]["id"]
            orig = existing_coords.get(n_id, (0.0, 0.0))
            coordinates[n_id] = {"x": float(orig[0]), "y": float(orig[1])}

        elif len(active_nodes) == 2:
            # Place two nodes symmetrically or preserve existing
            n1_id, n2_id = active_nodes[0]["id"], active_nodes[1]["id"]
            sim = _cosine_similarity(active_nodes[0]["vector"], active_nodes[1]["vector"])
            dist = (1.0 - sim) * CANVAS_SPREAD
            coordinates[n1_id] = {"x": -dist / 2.0, "y": 0.0}
            coordinates[n2_id] = {"x": dist / 2.0, "y": 0.0}

        elif len(active_nodes) >= 3:
            vectors = [n["vector"] for n in active_nodes]
            raw_2d = self._compute_2d_projection(vectors)

            for n, (px, py) in zip(active_nodes, raw_2d):
                coordinates[n["id"]] = {
                    "x": round(float(px * CANVAS_SPREAD), 1),
                    "y": round(float(py * CANVAS_SPREAD), 1),
                }

        # 2. Assign positions for skipped / raw nodes (spread off to the left or keep user drop pos)
        for i, sn in enumerate(skipped_nodes):
            sn_id = sn["id"]
            if sn_id in existing_coords:
                coordinates[sn_id] = {"x": existing_coords[sn_id][0], "y": existing_coords[sn_id][1]}
            else:
                coordinates[sn_id] = {"x": -350.0 + (i * 30), "y": 200.0 + (i * 40)}

        # 3. Compute pairwise similarity edges for embedded nodes
        edges = []
        for i in range(len(active_nodes)):
            for j in range(i + 1, len(active_nodes)):
                n1 = active_nodes[i]
                n2 = active_nodes[j]
                sim = _cosine_similarity(n1["vector"], n2["vector"])

                if sim >= self.similarity_threshold:
                    terms = _extract_contributing_terms(
                        n1.get("text_summary", "") + " " + n1.get("label", ""),
                        n2.get("text_summary", "") + " " + n2.get("label", ""),
                    )
                    edges.append({
                        "fromId": n1["id"],
                        "toId": n2["id"],
                        "similarity": round(sim, 4),
                        "contributingTerms": terms,
                    })

        return {"coordinates": coordinates, "edges": edges}

    def _compute_2d_projection(self, vectors: list[list[float]]) -> list[tuple[float, float]]:
        """Project high-dim vectors to [-1, 1] 2D space using UMAP or PCA."""
        import numpy as np

        X = np.array(vectors, dtype=np.float32)

        # Try UMAP first if available
        try:
            import umap
            n_neighbors = min(len(vectors) - 1, 15)
            if n_neighbors >= 2:
                reducer = umap.UMAP(
                    n_components=2,
                    n_neighbors=n_neighbors,
                    min_dist=0.3,
                    metric="cosine",
                    random_state=42,
                )
                proj = reducer.fit_transform(X)
                # Normalize to [-1, 1]
                p_max = np.max(np.abs(proj))
                if p_max > 1e-6:
                    proj = proj / p_max
                return [(float(p[0]), float(p[1])) for p in proj]
        except Exception:
            pass

        # Fallback to PCA (already installed via scikit-learn)
        try:
            from sklearn.decomposition import PCA
            pca = PCA(n_components=2, random_state=42)
            proj = pca.fit_transform(X)
            p_max = np.max(np.abs(proj))
            if p_max > 1e-6:
                proj = proj / p_max
            return [(float(p[0]), float(p[1])) for p in proj]
        except Exception:
            pass

        # Pure mathematical fallback if neither is available
        coords = []
        for i, vec in enumerate(vectors):
            # Deterministic projection using orthogonal projections
            cx = sum(vec[k] * math.cos(k) for k in range(min(50, len(vec))))
            cy = sum(vec[k] * math.sin(k) for k in range(min(50, len(vec))))
            coords.append((float(cx % 1.0 - 0.5) * 2, float(cy % 1.0 - 0.5) * 2))
        return coords
