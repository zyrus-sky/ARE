"""TorchXRayVision DenseNet-121 (densenet121-res224-all) scores for 18 chest X-ray findings, offline."""

import numpy as np
import pandas as pd
import skimage.io
import torch
import torchvision
import torchxrayvision as xrv
from are_io import files, params, r, run, write_table

WEIGHTS_DIR = "/opt/block/src/models/txv/"


def load(path) -> np.ndarray:
    img = skimage.io.imread(str(path))
    if img.ndim == 3:
        img = img[..., :3].mean(axis=2)          # to grey
    img = xrv.datasets.normalize(img.astype(np.float32), 255 if img.max() > 1 else 1)
    return img[None, ...]


def main() -> None:
    p = params()
    torch.manual_seed(0)
    model = xrv.models.DenseNet(weights="densenet121-res224-all", cache_dir=WEIGHTS_DIR).eval()
    prep = torchvision.transforms.Compose([xrv.datasets.XRayCenterCrop(), xrv.datasets.XRayResizer(224)])
    thr = float(p.get("threshold") if p.get("threshold") is not None else 0.6)
    long, per = [], []
    for f in files("images", (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")):
        x = torch.from_numpy(prep(load(f))).unsqueeze(0)
        with torch.no_grad():
            out = model(x)[0].numpy()
        scores = {k: float(v) for k, v in zip(model.pathologies, out) if k}
        for k, v in sorted(scores.items(), key=lambda kv: -kv[1]):
            long.append({"image": f.name, "finding": k, "score": r(v, 4), "flagged": v >= thr})
        top = max(scores, key=scores.get)
        per.append({"image": f.name, "top_finding": top, "top_score": r(scores[top], 4), "flagged": sum(v >= thr for v in scores.values())})
    write_table("findings", pd.DataFrame(long))
    write_table("per_image", pd.DataFrame(per))
    print(f"{len(per)} image(s) scored for {len(model.pathologies)} findings")


if __name__ == "__main__":
    run(main)
