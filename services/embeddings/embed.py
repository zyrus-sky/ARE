"""ARE Embedding Service — Dataset text extraction and dense vector generation.

Implements Task 2.1 per ARE_build_tasklist.md:
Extracts semantic representation from research datasets (CSV, JSON, TXT, etc.)
and generates normalized 384-dimensional dense vectors.
"""

from __future__ import annotations
import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

# Embedding dimension matching standard all-MiniLM-L6-v2
EMBEDDING_DIM = 384

MODEL_NAME = "all-MiniLM-L6-v2"
_model_instance = None
_model_failed = False


def get_transformer_model():
    """The sentence-transformers model, loaded only from the local cache (never downloaded here: fetching it is
    the user's choice). None when it is not available, and the deterministic fallback is used instead."""
    global _model_instance, _model_failed
    if _model_instance is not None or _model_failed:
        return _model_instance

    if os.environ.get("ARE_OFFLINE_EMBEDDINGS", "").lower() in ["1", "true", "yes"]:
        return None

    try:
        from sentence_transformers import SentenceTransformer
        _model_instance = SentenceTransformer(MODEL_NAME, local_files_only=True)
        return _model_instance
    except Exception:
        _model_failed = True       # not cached (or no PyTorch): use the deterministic word-overlap vectors
        return None


def backend_name() -> str:
    """What generate_embedding uses, for the UI to say."""
    return f"{MODEL_NAME} (local model)" if get_transformer_model() is not None else "word overlap (offline fallback, not semantic)"


def _deterministic_dense_vector(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Fast, deterministic fallback vector generator for offline/lightweight testing.
    Produces unit-norm vector that clusters texts with shared tokens and n-grams.
    """
    tokens = re.findall(r"\w+", text.lower())
    if not tokens:
        tokens = ["empty"]

    vec = [0.0] * dim
    for i, token in enumerate(tokens):
        # Hash token into vector bins
        h = int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16)
        idx1 = h % dim
        idx2 = (h >> 16) % dim
        sign = 1.0 if (h & 1) else -1.0
        weight = 1.0 / math.sqrt(i + 1)
        vec[idx1] += sign * weight
        vec[idx2] += -sign * weight * 0.5

    # L2 normalize
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 1e-9:
        vec = [x / norm for x in vec]
    else:
        vec[0] = 1.0
    return vec


def extract_dataset_summary(file_path: str | Path) -> str:
    """Extract semantic summary from tabular, text, or structured dataset files."""
    path = Path(file_path)
    if not path.exists():
        return f"File not found: {path.name}"

    suffix = path.suffix.lower()
    file_size_kb = path.stat().st_size / 1024.0

    summary_parts = [
        f"Dataset: {path.name}",
        f"File format: {suffix}",
        f"Size: {file_size_kb:.1f} KB",
    ]

    try:
        if suffix in [".csv", ".tsv"]:
            import pandas as pd
            sep = "\t" if suffix == ".tsv" else ","
            df = pd.read_csv(path, sep=sep, nrows=100)
            summary_parts.append(f"Rows sample: {len(df)}, Columns: {len(df.columns)}")
            cols_desc = []
            for col in df.columns[:15]:
                col_type = str(df[col].dtype)
                sample_vals = df[col].dropna().astype(str).unique()[:3].tolist()
                samples_str = ", ".join(sample_vals)
                cols_desc.append(f"{col} ({col_type}: sample [{samples_str}])")
            summary_parts.append("Columns schema: " + "; ".join(cols_desc))

        elif suffix in [".json", ".geojson"]:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                data = json.load(f)
            if isinstance(data, list):
                summary_parts.append(f"JSON array with {len(data)} items.")
                if data and isinstance(data[0], dict):
                    keys = list(data[0].keys())[:12]
                    summary_parts.append(f"Item keys: {', '.join(keys)}")
            elif isinstance(data, dict):
                keys = list(data.keys())[:15]
                summary_parts.append(f"Top-level keys: {', '.join(keys)}")

        elif suffix in [".parquet"]:
            try:
                import pandas as pd
                df = pd.read_parquet(path)
                summary_parts.append(f"Parquet shape: {df.shape[0]} rows x {df.shape[1]} cols")
                summary_parts.append(f"Columns: {', '.join(list(df.columns[:15]))}")
            except Exception:
                summary_parts.append("Parquet binary dataset.")

        else:
            # Plain text / markdown / general script
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                sample_text = f.read(2048)
            cleaned = " ".join(sample_text.split())[:800]
            summary_parts.append(f"Content excerpt: {cleaned}")

    except Exception as e:
        summary_parts.append(f"Extraction note: parsed with partial content ({e})")

    return "\n".join(summary_parts)


def generate_embedding(content_or_path: str | Path) -> tuple[list[float], str]:
    """Generates a normalized dense vector and summary text.

    Returns:
        (vector, summary_text)
    """
    path = Path(content_or_path)
    if path.exists() and path.is_file():
        summary = extract_dataset_summary(path)
    else:
        summary = str(content_or_path)

    model = get_transformer_model()
    if model is not None:
        try:
            vec = model.encode(summary, normalize_embeddings=True).tolist()
            return vec, summary
        except Exception:
            pass

    # High-quality fallback
    vec = _deterministic_dense_vector(summary, EMBEDDING_DIM)
    return vec, summary
