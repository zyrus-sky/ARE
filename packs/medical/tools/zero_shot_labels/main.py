"""Zero-shot labelling with BiomedCLIP loaded from local files (open_clip 'local-dir:')."""

import json
import os
import re
from pathlib import Path

import open_clip
import pandas as pd
import torch
from are_io import ToolInputError, files, need, params, r, run, write_table
from PIL import Image
from transformers import BertTokenizerFast

LOCAL = Path("/opt/block/src/models/biomedclip")
TEXT_TOWER = "/opt/block/src/models/biomedbert"      # PubMedBERT config + vocab: the text tower is built from these
WORK = Path("/tmp/biomedclip")


def local_model_dir() -> str:
    """open_clip builds BiomedCLIP's text tower from its Hugging Face name; point it at the local copy instead."""
    WORK.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((LOCAL / "open_clip_config.json").read_text(encoding="utf-8"))
    text = cfg["model_cfg"]["text_cfg"]
    text["hf_model_name"] = text["hf_tokenizer_name"] = TEXT_TOWER
    text["hf_model_pretrained"] = False                  # the trained weights come from the CLIP checkpoint
    (WORK / "open_clip_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    weights = WORK / "open_clip_pytorch_model.bin"
    if not weights.exists():
        os.symlink(LOCAL / "open_clip_pytorch_model.bin", weights)
    return f"local-dir:{WORK}"


def tokenize(texts: list[str]) -> torch.Tensor:
    tok = BertTokenizerFast.from_pretrained(TEXT_TOWER)
    return tok(texts, padding="max_length", truncation=True, max_length=256, return_tensors="pt").input_ids


def main() -> None:
    p = params()
    labels = [x.strip() for x in re.split(r"[\n;]+", need(p, "labels", "candidate labels")) if x.strip()]
    if len(labels) < 2:
        raise ToolInputError("give at least two candidate labels, one per line")
    template = p.get("template") or "this is a photo of {}"
    torch.manual_seed(0)
    model, preprocess = open_clip.create_model_from_pretrained(local_model_dir())
    model.eval()
    with torch.no_grad():
        text = model.encode_text(tokenize([template.format(x) for x in labels]))
        text = text / text.norm(dim=-1, keepdim=True)
    long, best = [], []
    for f in files("images", (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")):
        image = preprocess(Image.open(f).convert("RGB")).unsqueeze(0)
        with torch.no_grad():
            feat = model.encode_image(image)
            feat = feat / feat.norm(dim=-1, keepdim=True)
            probs = (model.logit_scale.exp() * feat @ text.T).softmax(dim=-1)[0].tolist()
        ranked = sorted(zip(labels, probs), key=lambda kv: -kv[1])
        long += [{"image": f.name, "label": lab, "probability": r(pr, 4)} for lab, pr in ranked]
        best.append({"image": f.name, "label": ranked[0][0], "probability": r(ranked[0][1], 4),
                     "runner_up": ranked[1][0], "runner_up_probability": r(ranked[1][1], 4)})
    write_table("labels", pd.DataFrame(long))
    write_table("best", pd.DataFrame(best))
    print(f"{len(best)} image(s) labelled against {len(labels)} labels")


if __name__ == "__main__":
    run(main)
