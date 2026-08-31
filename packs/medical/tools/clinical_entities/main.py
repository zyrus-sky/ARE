"""Biomedical named-entity recognition (d4data/biomedical-ner-all) on a text column, offline."""

import pandas as pd
import torch
from are_io import column, need, params, r, run, table, write_table
from transformers import AutoModelForTokenClassification, AutoTokenizer, pipeline

MODEL = "/opt/block/src/models/ner"


def merge(text: str, ents: list[dict]) -> list[dict]:
    """Join pieces of one word or one phrase the model labelled separately (same type, nothing but letters between)."""
    out: list[dict] = []
    for e in sorted(ents, key=lambda x: x["start"]):
        if out and e["entity_group"] == out[-1]["entity_group"] and e["start"] - out[-1]["end"] <= 1 \
                and text[out[-1]["end"]:e["start"]].strip() == "":
            out[-1]["end"] = e["end"]
            out[-1]["score"] = min(out[-1]["score"], e["score"])
        else:
            out.append(dict(e))
    return out


def main() -> None:
    p = params()
    df = table("notes")
    texts = column(df, need(p, "text", "text column"), "text column").fillna("").astype(str)
    ids = column(df, p["id"], "id column").astype(str) if p.get("id") else pd.Series(range(len(df)), index=df.index).astype(str)
    if p.get("max_documents"):
        texts, ids = texts.iloc[: int(p["max_documents"])], ids.iloc[: int(p["max_documents"])]
    torch.manual_seed(0)
    tok = AutoTokenizer.from_pretrained(MODEL)
    ner = pipeline("token-classification", model=AutoModelForTokenClassification.from_pretrained(MODEL), tokenizer=tok,
                   aggregation_strategy="first", device=-1, stride=64)     # word-level labels: no split words
    min_score = float(p.get("min_score") if p.get("min_score") is not None else 0.5)
    rows = []
    for i, (doc_id, text) in enumerate(zip(ids, texts)):
        if not text.strip():
            continue
        for e in merge(text, ner(text)):
            if e["score"] >= min_score:
                rows.append({"row": i, "id": doc_id, "entity": e["entity_group"], "text": text[e["start"]:e["end"]],
                             "score": r(float(e["score"]), 4), "start": int(e["start"]), "end": int(e["end"])})
    ents = pd.DataFrame(rows, columns=["row", "id", "entity", "text", "score", "start", "end"])
    write_table("entities", ents)
    if len(ents):
        counts = (ents.assign(key=ents["text"].str.lower())
                  .groupby(["entity", "key"]).agg(text=("text", "first"), mentions=("row", "size"), documents=("row", "nunique"))
                  .reset_index().drop(columns="key").sort_values(["mentions", "documents"], ascending=False))
    else:
        counts = pd.DataFrame(columns=["entity", "text", "mentions", "documents"])
    write_table("counts", counts)
    print(f"{len(ents)} entities in {len(texts)} document(s)")


if __name__ == "__main__":
    run(main)
