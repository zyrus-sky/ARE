"""De-identification of clinical notes with obi/deid_roberta_i2b2 (token classification), offline."""

import re

import pandas as pd
import torch
from are_io import column, need, params, r, run, table, write_table
from transformers import AutoModelForTokenClassification, AutoTokenizer, pipeline

MODEL = "/opt/block/src/models/deid"


def merge(spans: list[dict]) -> list[dict]:
    """Merge overlapping or touching spans (sub-word pieces, adjacent tokens of one name)."""
    out: list[dict] = []
    for s in sorted(spans, key=lambda x: x["start"]):
        if out and s["start"] <= out[-1]["end"] + 1 and s["type"] == out[-1]["type"]:
            out[-1]["end"] = max(out[-1]["end"], s["end"])
            out[-1]["score"] = max(out[-1]["score"], s["score"])
        else:
            out.append(dict(s))
    return out


def main() -> None:
    p = params()
    df = table("notes")
    col = need(p, "text", "text column")
    texts = column(df, col, "text column").fillna("").astype(str)
    torch.manual_seed(0)
    tok = AutoTokenizer.from_pretrained(MODEL)
    tagger = pipeline("token-classification", model=AutoModelForTokenClassification.from_pretrained(MODEL), tokenizer=tok,
                      aggregation_strategy="simple", device=-1, stride=64)
    min_score = float(p.get("min_score") if p.get("min_score") is not None else 0.3)
    mode, keep = p.get("replacement") or "type_tag", bool(p.get("keep_found_text"))
    new_texts, counts, phi = [], [], []
    for i, text in enumerate(texts):
        spans = [{"type": re.sub(r"^[BIUL]-", "", e["entity_group"]).upper(), "start": int(e["start"]), "end": int(e["end"]),
                  "score": float(e["score"])} for e in (tagger(text) if text.strip() else []) if e["score"] >= min_score
                 and e["entity_group"] not in ("O",)]
        spans = merge(spans)
        out = text
        for s in sorted(spans, key=lambda x: -x["start"]):      # replace from the end so offsets stay valid
            rep = {"type_tag": f"[{s['type']}]", "stars": "*" * (s["end"] - s["start"]), "remove": ""}[mode]
            out = out[: s["start"]] + rep + out[s["end"]:]
            phi.append({"row": i, "type": s["type"], "start": s["start"], "end": s["end"], "score": r(s["score"], 4),
                        **({"text": text[s["start"]:s["end"]]} if keep else {})})
        new_texts.append(out)
        counts.append(len(spans))
    result = df.copy()
    result[col] = new_texts
    result["phi_found"] = counts
    write_table("deidentified", result)
    write_table("phi", pd.DataFrame(phi, columns=["row", "type", "start", "end", "score", *(["text"] if keep else [])]))
    print(f"{sum(counts)} PHI span(s) replaced in {len(texts)} note(s)")


if __name__ == "__main__":
    run(main)
